"""Daily bounded clan history; unusable observations stop only local chains."""
from utils.clan_directory import active_clan_query, awaiting_clan_tags
import pymongo

import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from utils.constants import WARRIORS_UNITED_GUILD_ID
from utils.fwa_war_plan_store import WarPlanStore
from utils.player_activity_store import PlayerActivityStore
from utils.strike_store import StrikeService, tag, stamp, validate_war, war_key
from utils.strike_tracking import StrikeTracking, preparation_identity
from utils.ints import strict_int

log = logging.getLogger(__name__)
HISTORY_VERSION = 5
HISTORY_TIMEOUT_SECONDS = 600


def recent_wars(existing, incoming):
    # A successful refresh replaces old gap markers. Neutral decisions survive
    # ledger retention, while all timestamps normalize BSON's naive UTC values.
    indexed, identities = {}, {}
    for row in [*(r for r in existing if not r.get("unusable") or r.get("neutral")), *incoming]:
        key = row.get("war_key")
        if not isinstance(key, str) or not 1 <= len(key) <= 256:
            raise ValueError("Invalid war observation key")
        value = {"war_key": key, "occurred_at": stamp(row["occurred_at"])}
        if row.get("unusable"):
            value["unusable"] = True
            if row.get("neutral") or indexed.get(key, {}).get("neutral"):
                value["neutral"] = True
        else:
            used, available = row.get("attacks_used"), row.get("attacks_available")
            if not strict_int(used) or available != 2 or not 0 <= used <= 2:
                raise ValueError("Incomplete player war observation")
            value.update(
                attacks_used=int(used),
                attacks_available=2,
                neutral=bool(row.get("neutral") or indexed.get(key, {}).get("neutral")),
            )
        parts = key.split(':')
        clan_part = parts[1] if parts[0] == 'unusable' and len(parts) > 2 else parts[0]
        try:
            clan = tag(clan_part) if len(parts) > 1 else None
        except (TypeError, ValueError):
            clan = None
        if clan is not None:
            identity = (clan, value["occurred_at"])
            previous_key = identities.get(identity)
            if previous_key is not None and previous_key != key:
                previous = indexed.pop(previous_key, None)
                if previous and previous.get("neutral"):
                    value["neutral"] = True
            identities[identity] = key
        indexed[key] = value
    return sorted(indexed.values(), key=lambda r: (r["occurred_at"], r["war_key"]), reverse=True)[
        :14
    ]


def ignored(war):
    return war.get("war_type", war.get("type", "regular")) not in (None, "regular", "random")


def barrier_time(row, now):
    try:
        return stamp(row.get("end_time") or row.get("occurred_at"))
    except (ValueError, TypeError, AttributeError):
        return now


async def _backfill(mongo, fetch, now):
    from utils.player_activity_polling import active_clan, CLAN_SCAN_FIELDS

    store = PlayerActivityStore(mongo)
    players = await store.all_players(view='history')
    if not players:
        return {"players": 0, "wars": 0, "retryable": 0}
    with pymongo.timeout(30):
        clans = [
            r
            for r in await mongo.clans.find(active_clan_query({}), CLAN_SCAN_FIELDS).to_list(length=None)
            if r.get("tag") and active_clan(r)
        ]
    if len(clans) > 100:
        raise RuntimeError("Activity history clan budget exceeded")
    tags = {tag(r["tag"]) for r in clans}
    paused_tags = {tag(value) for value in await awaiting_clan_tags(mongo)}
    await store.retire_history_clans(tags | paused_tags, now=now)
    states = {r["clan_tag"]: r for r in await store.history_clans()}
    semaphore, plans = asyncio.Semaphore(3), WarPlanStore(mongo)

    async def read(clan, retry=0):
        key = tag(clan["tag"])
        previous = (await store.history_clan(key) or {}) if retry else states.get(key, {})
        new_member = any(
            p.get("current_clan_tag") == key
            and p.get("tracking_started_at")
            and previous.get("captured_at")
            and stamp(p["tracking_started_at"]) > stamp(previous["captured_at"])
            for p in players
        )
        if (
            not retry
            and previous.get("version") == HISTORY_VERSION
            and not previous.get("left_at")
            and previous.get("next_read_at")
            and stamp(previous["next_read_at"]) > now
            and not new_member
        ):
            return
        async with semaphore:
            # Whole-clan failures retry; fallback receipts remain consumed.
            current = await store.history_clan(key)
            previous = current or {}
            wars, unusable = previous.get("wars", []), []
            read_failed = False
            expected_revision = current.get("revision", 0) if current else -1
            pending = False
            try:
                async with asyncio.timeout(120):
                    report = await fetch(key, days=60)
                    expected_revision = report.get("receipt_revision", expected_revision)
                    pending = bool(report.get("pending"))
                    unusable = [
                        barrier_time(r, now)
                        for r in report.get("skipped", [])
                        if not r.get("ignored") and not ignored(r)
                    ]
                    cached = {}
                    for war in report["wars"]:
                        if ignored(war):
                            continue
                        try:
                            validate_war(war, now=now)
                        except (ValueError, TypeError, KeyError):
                            unusable.append(barrier_time(war, now))
                            continue
                        if not now - timedelta(days=60) <= stamp(war["end_time"]) <= now:
                            continue
                        outcome = None
                        if clan.get("type") == "FWA":
                            try:
                                outcome, _ = await plans.outcome(WARRIORS_UNITED_GUILD_ID, war)
                            except Exception:
                                outcome = None
                        cached[war_key(war)] = {
                            "war_key": war_key(war),
                            "occurred_at": stamp(war["end_time"]),
                            "neutral": clan.get("type") == "CWL" or (clan.get("type") == "FWA" and outcome != "win"),
                            "members": [
                                {"tag": tag(m["tag"]), "attacks_used": m["attacks"]}
                                for m in war["members"]
                            ],
                        }
                    wars = sorted(cached.values(), key=lambda w: w["occurred_at"], reverse=True)[
                        :60
                    ]
            except asyncio.CancelledError:
                raise
            except Exception:
                read_failed = True
                unusable = [now]
            prior_failures = previous.get("failed_attempts", 0) if previous.get("version") == HISTORY_VERSION else 0
            failures = int(prior_failures) + 1 if read_failed else 0
            delay = timedelta(days=1) if not read_failed else (
                timedelta(hours=6)
                if failures >= 3
                else timedelta(minutes=5 * failures) if failures else timedelta(days=1)
            )
            if pending and not read_failed:
                delay = timedelta(0)
            saved = await store.save_history_clan(
                key,
                {
                    "version": HISTORY_VERSION,
                    "wars": wars,
                    "unusable": sorted(set(unusable), reverse=True)[:60],
                    "failed_attempts": failures,
                    "next_read_at": now + delay,
                    "captured_at": now,
                },
                now=now,
                expected_revision=expected_revision,
            )
            if expected_revision is not None and not saved:
                if read_failed:
                    return  # A newer read owns this clan; do not replace it.
                if retry >= 4:
                    raise RuntimeError("Clan history changed concurrently")
                return False
            if failures:
                log.warning(
                    "Player activity history unavailable: clan=%s failures=%d", key, failures
                )

    async def refresh(clan):
        for retry in range(5):
            if await read(clan, retry=retry) is not False:
                return

    await asyncio.gather(*(refresh(clan) for clan in clans))
    states = [r for r in await store.history_clans() if r["clan_tag"] in tags]
    observed = defaultdict(list)
    # Pausing is not a successful empty refresh: leave cached gaps, observations
    # and receipt timestamps byte-identical until this clan is active again.
    selected = {p["_id"] for p in players if p.get("current_clan_tag") not in paused_tags}
    exclusions = await StrikeService(mongo).history_exclusions(WARRIORS_UNITED_GUILD_ID, selected)
    for state in states:
        for war in state.get("wars", []):
            if stamp(war["occurred_at"]) < now - timedelta(days=60):
                continue
            for member in war["members"]:
                player = member["tag"]
                if player in selected:
                    observed[player].append(
                        {
                            "war_key": war["war_key"],
                            "occurred_at": war["occurred_at"],
                            "attacks_used": member["attacks_used"],
                            "attacks_available": 2,
                            "neutral": bool(
                                war.get("neutral")
                                or war["war_key"] in exclusions.get(player, set())
                            ),
                        }
                    )
        for p in players:
            if p.get("current_clan_tag") == state["clan_tag"]:
                observed[p["_id"]].extend(
                    {
                        "war_key": "unusable:" + state["clan_tag"] + ":" + stamp(t).isoformat(),
                        "occurred_at": stamp(t),
                        "unusable": True,
                    }
                    for t in state.get("unusable", [])
                    if stamp(t) >= now - timedelta(days=60)
                )
    for player in selected:
        await store.save_recent_wars(player, observed[player], version=HISTORY_VERSION, now=now)
    return {
        "players": len(players),
        "wars": sum(map(len, observed.values())),
        "retryable": sum(bool(s.get("failed_attempts")) for s in states),
    }


async def _fallback_war(clan, snapshot, *, now):
    """Read one targeted page and verify both summary and complete detail."""
    from utils import clashperk_reads
    from utils.strike_wars import normalize, _date

    ended = stamp(snapshot['end_time'])
    opponent = tag((snapshot.get('war') or {}).get('opponent_tag')
                   or snapshot.get('opponent_tag'))
    page = await clashperk_reads.war_page(
        clan, before=int((ended + timedelta(seconds=1)).timestamp() * 1000))
    if not isinstance(page, dict) or not isinstance(page.get('items'), list):
        return None
    identifier = None
    for summary in page['items'][:50]:
        try:
            if not isinstance(summary, dict) or _date(summary['endTime']) != ended:
                continue
            sides = [summary.get('clan'), summary.get('opponent')]
            side_tags = {tag(side['tag']) for side in sides if isinstance(side, dict)}
            if side_tags != {clan, opponent} or summary.get('warType') != 1:
                continue
            candidate = summary.get('id')
            if not isinstance(candidate, (str, int)) or isinstance(candidate, bool):
                continue
            identifier = candidate
            break
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    if identifier is None:
        return None
    raw = await clashperk_reads.war_detail(clan, identifier)
    if not isinstance(raw, dict):
        return None
    for field in ('type', 'warType'):
        value = raw.get(field)
        if isinstance(value, bool) or value not in (None, 'regular', 'random', 1):
            return None
    war = normalize({**raw, 'warType': 'regular'}, clan, now=now)
    if war['opponent_tag'] == opponent and stamp(war['end_time']) == ended:
        return war
    return None


def _without_superseded_snapshots(rows, clan, *, since, now):
    """Retain one moved-war observation, preserving a gap until a usable copy exists."""
    clan = tag(clan)
    preparations, finalized_ends = {}, defaultdict(list)
    for index, row in enumerate(rows):
        war = row.get('war')
        if (not isinstance(war, dict) or ignored(war)
                or row.get('status') == 'observing'):
            continue
        try:
            ended = stamp(war['end_time'])
            if not since <= ended <= now:
                continue
            if tag(war['clan_tag']) != clan:
                continue
            opponent = tag(war['opponent_tag'])
        except (KeyError, TypeError, ValueError):
            continue
        usable = True
        try:
            validate_war(war, now=now)
        except (KeyError, TypeError, ValueError):
            usable = False
        if not usable and row.get('status') not in ('incomplete', 'abandoned'):
            continue
        identity = preparation_identity(war)
        if identity is not None:
            # A usable sibling wins. Otherwise keep the latest terminal copy
            # as one genuine gap, with stable tie-breaking for moved end times.
            rank = (usable, row.get('status') not in ('incomplete', 'abandoned'),
                    ended, str(row.get('_id') or ''), -index)
            if identity not in preparations or rank > preparations[identity][0]:
                preparations[identity] = (rank, index)
        if row.get('status') == 'finalized':
            finalized_ends[opponent].append(ended)

    retained = []
    for index, row in enumerate(rows):
        war = row.get('war')
        superseded = False
        if row.get('status') in ('incomplete', 'abandoned') and isinstance(war, dict):
            identity = preparation_identity(war)
            sibling = preparations.get(identity)
            superseded = sibling is not None and sibling[1] != index
            if not superseded and war.get('preparation_start_time') is None:
                try:
                    if tag(war['clan_tag']) == clan and war.get('type') == 'regular':
                        opponent = tag(war['opponent_tag'])
                        ended = stamp(war['end_time'])
                        superseded = any(
                            abs(other - ended) <= timedelta(hours=3)
                            for other in finalized_ends[opponent]
                        )
                except (KeyError, TypeError, ValueError):
                    pass
        if not superseded:
            retained.append(row)
    return retained


async def _saved_history(mongo, clan, *, days, now):
    rows = await StrikeTracking(mongo).activity_history(
        WARRIORS_UNITED_GUILD_ID, clan, since=now-timedelta(days=days), before=now)
    store = PlayerActivityStore(mongo)
    await store.prune_history_fallbacks(clan, HISTORY_VERSION, now=now)
    usable, gaps = [], []
    pending = False
    since = now - timedelta(days=min(days, 60))
    for row in _without_superseded_snapshots(rows, clan, since=since, now=now):
        war = row.get('war')
        if isinstance(war, dict) and ignored(war):
            continue
        if row.get('status') == 'observing':
            pending = True
            continue
        if isinstance(war, dict):
            try:
                validate_war(war, now=now)
                usable.append(war)
                continue
            except (ValueError, TypeError, KeyError):
                pass
        ended = barrier_time(row, now)
        identity = str(row.get('_id') or f"{clan}:{ended.isoformat()}")
        key = store.history_fallback_key(identity, HISTORY_VERSION)
        gaps.append((ended, key))
        if row.get('status') not in ('incomplete', 'abandoned', 'resolved'):
            continue
        key, claimed = await store.claim_history_fallback(
            clan, identity, HISTORY_VERSION, ended=ended, now=now)
        if claimed:
            try:
                recovered = await _fallback_war(clan, row, now=now)
            except asyncio.CancelledError:
                raise
            except Exception:
                recovered = None
            await store.finish_history_fallback(clan, key, recovered)
    # Rebuild from one receipt snapshot. The cache CAS rejects a stale gap if a
    # concurrent resolver succeeds between this read and the cache write.
    state = await store.history_clan(clan)
    receipts = (state or {}).get('fallback_receipts', {})
    skipped = []
    for ended, key in gaps:
        recovered = receipts.get(key, {}).get('war')
        if isinstance(recovered, dict):
            usable.append(recovered)
        else:
            skipped.append({'end_time': ended, 'ignored': False})
    result = {'wars': usable, 'skipped': skipped, 'pending': pending}
    if state is not None:
        result['receipt_revision'] = state.get('revision', 0)
    return result


async def backfill_recent_wars(mongo, *, fetch=None, now=None):
    now = now or datetime.now(timezone.utc)
    if fetch is None:
        async def fetch(clan, *, days):
            return await _saved_history(mongo, clan, days=days, now=now)
    async with asyncio.timeout(HISTORY_TIMEOUT_SECONDS):
        return await _backfill(mongo, fetch, now or datetime.now(timezone.utc))
