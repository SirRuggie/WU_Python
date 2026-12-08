"""Bot lifecycle and Discord transport for opt-in family war boards."""
import asyncio
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from types import SimpleNamespace

import coc
import hikari
import lightbulb

from utils import coc_maintenance
from utils.background import cancel_and_wait, log_failure, run_periodic
from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.mongo import MongoClient
from utils.war_feed_store import WarFeedStore, board_key, board_needs_attention
from utils.war_reminder_health import settings_identity

loader = lightbulb.Loader()
_log = logging.getLogger(__name__)
_task = None
_channel_locks = {}
_map_position_warnings = OrderedDict()
SCAN_INTERVAL_SECONDS = 60
FETCH_CONCURRENCY = 4


def _log_map_positions(feed, error, tag, read_kind, war):
    if not isinstance(error, getattr(feed, 'MapPositionError', ())):
        return
    key = (tag, error.signature)
    if key in _map_position_warnings:
        return
    _map_position_warnings[key] = None
    while len(_map_position_warnings) > 256:
        _map_position_warnings.popitem(last=False)
    selected = war.clan if war.clan.tag == tag else war.opponent
    opponent = war.opponent if selected is war.clan else war.clan
    _log.warning(
        'War map positions rejected clan=%s read=%s state=%s is_cwl=%s '
        'team_size=%s clan_members=%s opponent_members=%s side=%s raw_positions=[%s]',
        tag, read_kind, getattr(war.state, 'value', war.state), bool(getattr(war, 'is_cwl', False)),
        war.team_size, _member_count(selected), _member_count(opponent),
        error.side, ', '.join(error.positions))


def _member_count(side):
    members = getattr(side, 'members', None)
    return len(members) if isinstance(members, (list, tuple)) else None


@asynccontextmanager
async def delivery_client():
    """Feature-owned REST client; ambiguous HTTP failures must reach the store."""
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise RuntimeError("War feed credentials are unavailable.")
    app = hikari.impl.RESTApp(
        max_retries=0, http_settings=hikari.impl.HTTPSettings(max_redirects=None))
    await app.start()
    try:
        async with app.acquire(token, hikari.TokenType.BOT) as rest:
            yield rest
    finally:
        await app.close()


async def run_worker(db, client):
    try:
        async with delivery_client() as rest:
            await loop(db, client, SimpleNamespace(rest=rest))
    except asyncio.CancelledError:
        raise
    except Exception as error:
        log_failure(_log, "war-feed.lifecycle", error)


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


async def _ready(store, config, channel_id, key, index, claim, guard):
    """Undo only a known-unsent claim if admission changes before transport."""
    try:
        if coc_maintenance.in_maintenance():
            raise coc.Maintenance()
        ready = await current_settings(store, config, channel_id)
    except BaseException:
        await asyncio.shield(store.abort_part(key, index, claim["token"], guard=guard))
        raise
    if not ready:
        await store.abort_part(key, index, claim["token"], guard=guard)
        return False
    try:
        return bool(await store.begin_attempt(key, index, claim["token"], guard=guard))
    except BaseException:
        # No REST invocation occurred: an uncertain Mongo acknowledgement alone
        # must not turn a known-unsent part into an ambiguous Discord delivery.
        await asyncio.shield(store.abort_admission(key, index, claim["token"], guard=guard))
        raise


async def _create(store, bot, config, channel_id, key, index, payload, digest, claim, attachment, guard):
    """Only an atomic attempt marker authorizes REST; uncertainty never retries."""
    token = claim["token"]
    if not await _ready(store, config, channel_id, key, index, claim, guard):
        return False
    try:
        message = await bot.rest.create_message(
            int(channel_id), components=payload, flags=hikari.MessageFlag.IS_COMPONENTS_V2,
            mentions_everyone=False, role_mentions=False, user_mentions=False,
            nonce=store.nonce(key, index, claim.get("reposts", 0)), **attachment)
        return bool(await store.finish_part(key, index, token, guard=guard,
                                           state="sent", digest=digest, message_id=message.id))
    except asyncio.CancelledError:
        # The guard is deliberately non-expiring while Discord may be in flight.
        raise
    except (hikari.BadRequestError, hikari.ForbiddenError, hikari.NotFoundError):
        await store.finish_part(key, index, token, guard=guard, state="failed")
        raise
    except Exception:
        await store.finish_part(key, index, token, guard=guard, state="unconfirmed")
        raise


async def publish_board(store, bot, config, snapshot, opponent=None, *, client=None, sequence=None):
    channel_id = config.get("cwl_channel_id") if snapshot["is_cwl"] else config.get("channel_id")
    if not channel_id:
        return
    if sequence is None:
        sequence = await store.next_scan(snapshot["tag"])
    lock = _channel_locks.setdefault(int(channel_id), asyncio.Lock())
    async with lock:
        if not await current_settings(store, config, channel_id):
            return
        channel = await bot.rest.fetch_channel(int(channel_id))
        if (int(getattr(channel, "guild_id", 0)) != WARRIORS_UNITED_GUILD_ID
                or channel.type not in (hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS)):
            raise ValueError("Select a text or announcement channel in this server.")
        board = await store.ensure_board(snapshot, channel_id, opponent)
        if board["channel_id"] != str(channel_id):
            raise ValueError("The board uses a previous channel. Check the existing board.")
        key = board["_id"]
        guard = await store.acquire_guard(key, snapshot, sequence)
        if not guard:
            return
        try:
            await _publish_parts(store, bot, config, snapshot, board, channel_id, guard, client)
        finally:
            # Planning is recoverable; attempting is never released by cleanup.
            await asyncio.shield(store.release_guard(key, guard))


async def _publish_parts(store, bot, config, snapshot, board, channel_id, guard, client):
    from utils import war_feed as feed
    key = board["_id"]
    if board.get("opponent_state") == "pending" and client is not None:
        if await store.claim_opponent(key):
            try:
                card = feed.opponent_card(await client.get_clan(snapshot["opponent_tag"]))
            except asyncio.CancelledError:
                raise
            except coc.Maintenance:
                coc_maintenance.note_maintenance()
                raise
            except Exception:
                card = {}
            await store.finish_opponent(key, card)
        board = await store.get_board(key)
    if board.get("opponent_state") == "fetching":
        board = {**board, "opponent": {}}
    payloads = feed.render_board(snapshot, opponent=board.get("opponent"))
    serialized = feed.serialize_board(payloads)
    hashes = [_hash(payload) for payload in serialized]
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
            claim = await store.claim_part(key, index, digest, guard=guard)
            if not claim or not await _create(
                    store, bot, config, channel_id, key, index, payload, digest, claim,
                    _attachment(serialized[index]), guard):
                return
            continue
        part = parts[index]
        if part["state"] == "missing":
            claim = await store.claim_replacement(key, index, None, digest, guard=guard)
            if not claim or claim.get("blocked") or not await _create(
                    store, bot, config, channel_id, key, index, payload, digest, claim,
                    _attachment(serialized[index]), guard):
                return
            continue
        if part["state"] != "sent":
            return
        if part["hash"] == digest:
            continue
        claim = await store.claim_edit(key, index, digest, guard=guard)
        if not claim or not await _ready(store, config, channel_id, key, index, claim, guard):
            return
        try:
            await bot.rest.edit_message(
                int(channel_id), int(claim["message_id"]), components=payload,
                mentions_everyone=False, role_mentions=False, user_mentions=False,
                **_attachment(serialized[index]))
        except hikari.NotFoundError:
            replacement = await store.claim_replacement(key, index, claim["token"], digest, guard=guard)
            if not replacement or replacement.get("blocked") or not await _create(
                    store, bot, config, channel_id, key, index, payload, digest, replacement,
                    _attachment(serialized[index]), guard):
                return
        except asyncio.CancelledError:
            raise
        except Exception:
            await store.finish_part(key, index, claim["token"], guard=guard, state="unconfirmed")
            raise
        else:
            if not await store.finish_part(key, index, claim["token"], guard=guard, state="sent", digest=digest):
                return
    await store.finish_scan(key, snapshot, hashes, guard=guard)


async def _round_number(client, clan_tag, war, board):
    if not getattr(war, "is_cwl", False):
        return None
    if board and board.get("round_number") is not None:
        return board["round_number"]
    group = getattr(war, "league_group", None)
    if group is None:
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
        extra.setdefault("preparation_error", None)
        await store.record_status(
            tag, settings_updated_at=config.get("updated_at"),
            settings_version=config.get("version"), observation_sequence=sequence,
            checked_at=datetime.now(timezone.utc),
            error=error, detail=detail, **extra)

    if not await store.clan_exists(tag):
        return
    sequence = await store.next_scan(tag)
    try:
        if coc_maintenance.in_maintenance():
            await status("Maintenance", "War feed continues when maintenance ends.")
            return False
        current = await client.get_current_war(tag)
        wars = [('current', current)]
        preparation_error = None
        if current is None or getattr(current, "state", None) == "notInWar" or getattr(current, "is_cwl", False):
            try:
                preparation = await client.get_current_war(tag, cwl_round=coc.WarRound.current_preparation)
            except coc.Maintenance:
                raise
            except Exception as error:
                log_failure(_log, "war-feed.preparation", error)
                preparation_error = type(error).__name__
            else:
                wars.append(('preparation', preparation))
        coc_maintenance.note_success()
        if coc_maintenance.in_maintenance():
            await status("Maintenance", "War feed continues when maintenance ends.")
            return False
        seen = set()
        tracked = False
        final_only = True
        needs_attention = False
        last_start = None
        current_error = None
        cwl_not_posted = False
        for read_kind, war in wars:
            try:
                snapshot = feed.snapshot(war, tag)
            except ValueError as error:
                _log_map_positions(feed, error, tag, read_kind, war)
                if read_kind == 'preparation':
                    log_failure(_log, 'war-feed.preparation', error)
                    preparation_error = 'ValueError'
                else:
                    log_failure(_log, 'war-feed.clan', error)
                    current_error = 'ValueError'
                continue
            if snapshot is None:
                continue
            if snapshot["is_cwl"] and not config.get("cwl_channel_id"):
                cwl_not_posted = True
                continue
            key = board_key(snapshot)
            if key in seen:
                continue
            seen.add(key)
            tracked = True
            last_start = snapshot["start"]
            board = await store.get_board(key)
            if board and board["state"] == "final":
                continue
            final_only = False
            if snapshot["is_cwl"]:
                snapshot["round_number"] = await _round_number(client, tag, war, board)
            await publish_board(store, bot, config, snapshot, client=client, sequence=sequence)
            needs_attention = needs_attention or board_needs_attention(await store.get_board(key))
        if current_error:
            await status(current_error, 'Could not check or update the war board.',
                         preparation_error=preparation_error, war_start=last_start)
            return False
        elif needs_attention:
            await status("BoardUnconfirmed", "A war board update was not confirmed. Check the channel.",
                         preparation_error=preparation_error, war_start=last_start)
            return False
        elif preparation_error:
            await status("PreparationUnavailable", "Current war checked; CWL preparation could not be checked.",
                         preparation_error=preparation_error, war_start=last_start)
            return False
        elif cwl_not_posted:
            await status(detail="CWL not posted.")
        elif not tracked:
            await status(detail="Waiting for an active war.")
        else:
            await status(detail="Final board saved." if final_only else "Tracking this war.", war_start=last_start)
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
):
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(run_worker(mongo, coc_client), name="war-feed")


@loader.listener(hikari.StoppingEvent)
async def stop(event: hikari.StoppingEvent):
    if _task:
        await cancel_and_wait([_task])
