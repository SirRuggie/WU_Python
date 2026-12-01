"""Bot lifecycle and Discord transport for opt-in family war boards."""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import logging

import coc
import hikari
import lightbulb

from utils import coc_maintenance
from utils.background import cancel_and_wait, log_failure, run_periodic
from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.mongo import MongoClient
from utils.war_feed_store import WarFeedStore, board_key
from utils.war_reminder_health import settings_identity

loader = lightbulb.Loader()
_log = logging.getLogger(__name__)
_task = None
_channel_locks = {}
SCAN_INTERVAL_SECONDS = 60
FETCH_CONCURRENCY = 4


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def current_settings(store, config, channel_id):
    fresh = await store.get_settings(config["_id"])
    return bool(fresh and fresh.get("enabled") and await store.clan_exists(config["_id"])
                and settings_identity(fresh.get("updated_at"), fresh.get("version"))
                == settings_identity(config.get("updated_at"), config.get("version"))
                and channel_id in (fresh.get("channel_id"), fresh.get("cwl_channel_id")))


def _attachment(serialized):
    if "attachment://Gold_Footer.png" in json.dumps(serialized):
        return {"attachment": hikari.File("assets/Gold_Footer.png")}
    return {}


async def _create(store, bot, config, channel_id, key, index, payload, digest, claim, attachment):
    """Claim exists before this call; uncertainty permanently prevents a retry."""
    token = claim["token"]
    if coc_maintenance.in_maintenance():
        await store.finish_part(key, index, token, state="failed")
        raise coc.Maintenance()
    if not await current_settings(store, config, channel_id):
        await store.finish_part(key, index, token, state="failed")
        return False
    try:
        message = await bot.rest.create_message(
            int(channel_id), components=payload, flags=hikari.MessageFlag.IS_COMPONENTS_V2,
            mentions_everyone=False, role_mentions=False, user_mentions=False,
            nonce=store.nonce(key, index, claim.get("reposts", 0)), **attachment)
        await store.finish_part(key, index, token, state="sent", digest=digest, message_id=message.id)
        return True
    except asyncio.CancelledError:
        # A durable sending claim is also interpreted as uncertain after restart.
        raise
    except (hikari.BadRequestError, hikari.ForbiddenError, hikari.NotFoundError):
        await store.finish_part(key, index, token, state="failed")
        raise
    except Exception:
        await store.finish_part(key, index, token, state="unconfirmed")
        raise


async def publish_board(store, bot, config, snapshot, opponent=None, *, client=None):
    from utils import war_feed as feed
    channel_id = config.get("cwl_channel_id") if snapshot["is_cwl"] else config.get("channel_id")
    if not channel_id:
        return
    lock = _channel_locks.setdefault(int(channel_id), asyncio.Lock())
    async with lock:
        if not await current_settings(store, config, channel_id):
            return
        channel = await bot.rest.fetch_channel(int(channel_id))
        if (int(getattr(channel, "guild_id", 0)) != WARRIORS_UNITED_GUILD_ID
                or channel.type not in (hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS)):
            raise ValueError("Select a text or announcement channel in this server.")
        board = await store.ensure_board(snapshot, channel_id, opponent)
        if (board["state"] == "final" or max((a["order"] for a in snapshot["attacks"]), default=0)
                < board["last_order"]):
            return
        if board["channel_id"] != str(channel_id):
            raise ValueError("The board uses a previous channel. Check the existing board.")
        if board.get("opponent_state") == "pending" and client is not None:
            if await store.claim_opponent(board["_id"]):
                try:
                    card = feed.opponent_card(await client.get_clan(snapshot["opponent_tag"]))
                except asyncio.CancelledError:
                    raise
                except coc.Maintenance:
                    coc_maintenance.note_maintenance()
                    raise
                except Exception:
                    card = {}
                await store.finish_opponent(board["_id"], card)
            board = await store.get_board(board["_id"])
        if board.get("opponent_state") == "fetching":
            # An interrupted metadata read does not authorize another API read.
            # Partial details are displayed as unavailable by the renderer.
            board = {**board, "opponent": {}}
        payloads = feed.render_board(snapshot, opponent=board.get("opponent"))
        serialized = feed.serialize_board(payloads)
        hashes = [_hash(payload) for payload in serialized]
        key = board_key(snapshot)
        for index, (payload, digest) in enumerate(zip(payloads, hashes)):
            if coc_maintenance.in_maintenance():
                raise coc.Maintenance()
            if not await current_settings(store, config, channel_id):
                return
            board = await store.get_board(key)
            if board["state"] == "final":
                return
            parts = board["parts"]
            if index >= len(parts):
                claim = await store.claim_part(key, index, digest)
                if not claim:
                    return
                if not await _create(store, bot, config, channel_id, key, index, payload, digest, claim,
                                     _attachment(serialized[index])):
                    return
                continue
            part = parts[index]
            if part["state"] != "sent":
                return
            if part["hash"] == digest:
                continue
            claim = await store.claim_edit(key, index, digest)
            if not claim:
                return
            if not await current_settings(store, config, channel_id):
                await store.finish_part(key, index, claim["token"], state="sent")
                return
            if coc_maintenance.in_maintenance():
                await store.finish_part(key, index, claim["token"], state="sent")
                raise coc.Maintenance()
            try:
                await bot.rest.edit_message(
                    int(channel_id), int(claim["message_id"]), components=payload,
                    mentions_everyone=False, role_mentions=False, user_mentions=False,
                    **_attachment(serialized[index]))
            except hikari.NotFoundError:
                replacement = await store.claim_replacement(key, index, claim["token"], digest)
                if not replacement or replacement.get("blocked"):
                    return
                if not await _create(store, bot, config, channel_id, key, index, payload, digest, replacement,
                                     _attachment(serialized[index])):
                    return
            except asyncio.CancelledError:
                raise
            except Exception:
                await store.finish_part(key, index, claim["token"], state="unconfirmed")
                raise
            else:
                await store.finish_part(key, index, claim["token"], state="sent", digest=digest)
        await store.finish_scan(key, snapshot, hashes)


async def _round_number(client, clan_tag, war, board):
    if not getattr(war, "is_cwl", False):
        return None
    if board and board.get("round_number") is not None:
        return board["round_number"]
    group = await client.get_league_group(clan_tag)
    war_tag = getattr(war, "war_tag", None)
    matches = [index for index, tags in enumerate(group.rounds, 1) if war_tag in tags]
    if len(matches) != 1 or not 1 <= matches[0] <= 7:
        raise ValueError("CWL round could not be verified.")
    return matches[0]


async def scan_clan(db, client, bot, config):
    from utils import war_feed as feed
    store = WarFeedStore(db)
    tag = config["_id"]

    async def status(error=None, detail="Monitoring this clan.", **extra):
        await store.record_status(
            tag, settings_updated_at=config.get("updated_at"),
            settings_version=config.get("version"), checked_at=datetime.now(timezone.utc),
            error=error, detail=detail, **extra)

    if not await store.clan_exists(tag):
        return
    try:
        if coc_maintenance.in_maintenance():
            await status("Maintenance", "War feed continues when maintenance ends.")
            return False
        war = await client.get_current_war(tag)
        coc_maintenance.note_success()
        if coc_maintenance.in_maintenance():
            await status("Maintenance", "War feed continues when maintenance ends.")
            return False
        snapshot = feed.snapshot(war, tag)
        if snapshot is None:
            await status(detail="Waiting for an active war.")
            return
        if snapshot["is_cwl"] and not config.get("cwl_channel_id"):
            await status(detail="CWL not posted.")
            return
        board = await store.get_board(board_key(snapshot))
        if board and board["state"] == "final":
            await status(detail="Final board saved.", war_start=snapshot["start"])
            return
        if snapshot["is_cwl"]:
            snapshot["round_number"] = await _round_number(client, tag, war, board)
        await publish_board(store, bot, config, snapshot, client=client)
        await status(detail="Tracking this war.", war_start=snapshot["start"])
    except asyncio.CancelledError:
        raise
    except coc.Maintenance:
        coc_maintenance.note_maintenance()
        await status("Maintenance", "War feed continues when maintenance ends.")
        return False
    except Exception as error:
        log_failure(_log, "war-feed.clan", error)
        await status(type(error).__name__, "Could not check or update the war board.")
        return False


async def loop(db, client, bot):
    store = WarFeedStore(db)
    indexed = False
    semaphore = asyncio.Semaphore(FETCH_CONCURRENCY)

    async def scan():
        nonlocal indexed
        if not indexed:
            await store.ensure_indexes()
            indexed = True
        tasks = []

        async def one(config):
            async with semaphore:
                try:
                    return await scan_clan(db, client, bot, config)
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    log_failure(_log, "war-feed.state-update", error)
                    return False

        try:
            for config in await store.enabled_settings():
                tasks.append(asyncio.create_task(one(config)))
            results = await asyncio.gather(*tasks)
            return all(result is not False for result in results)
        finally:
            await cancel_and_wait(tasks)

    await run_periodic("war-feed", scan, SCAN_INTERVAL_SECONDS, logger=_log)


@loader.listener(hikari.StartedEvent)
@lightbulb.di.with_di
async def start(
    event: hikari.StartedEvent,
    mongo: MongoClient = lightbulb.di.INJECTED,
    coc_client: coc.Client = lightbulb.di.INJECTED,
    bot: hikari.GatewayBot = lightbulb.di.INJECTED,
):
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(loop(mongo, coc_client, bot), name="war-feed")


@loader.listener(hikari.StoppingEvent)
async def stop(event: hikari.StoppingEvent):
    if _task:
        await cancel_and_wait([_task])
