"""Hourly player polling, spread evenly; failed reads never become observations."""
from utils.clan_directory import active_clan_query, awaiting_clan_tags, is_active_clan
import pymongo
import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta
import coc

from utils.player_activity_store import PlayerActivityStore
from utils.player_activity_raids import capture_raids
from utils.player_activity_seed import seed_from_clashperk
from utils.strike_store import tag, utc
from utils.ints import strict_int

log = logging.getLogger(__name__)


class PacedOfficialClient:
    """One logical official API call per second across this feature's reads."""
    def __init__(self, client, *, sleep=asyncio.sleep, clock=time.monotonic):
        self.client = client
        self.sleep = sleep
        self.clock = clock
        self.next_at = 0.0
        self.lock = asyncio.Lock()

    async def request(self, method, *args, **kwargs):
        async with self.lock:
            await self.sleep(max(0, self.next_at - self.clock()))
            self.next_at = self.clock() + 1
            return await getattr(self.client, method)(*args, **kwargs)

    async def get_clan(self, clan):
        return await self.request('get_clan', clan, cls=CompleteActivityClan)

    async def get_player(self, player):
        return await self.request('get_player', player, cls=ActivityPlayer)

    async def get_raid_log(self, clan, **kwargs):
        return await self.request('get_raid_log', clan, **kwargs)


class CompleteActivityClan(coc.Clan):
    def __init__(self, *, data, client, **kwargs):
        if not isinstance(data.get('memberList'), list):
            raise ValueError('Clan response has no complete member list')
        super().__init__(data=data, client=client, **kwargs)


class ActivityPlayer(coc.Player):
    """Retain raw unit completeness before coc.py fills missing lists."""
    def __init__(self, *, data, client, **kwargs):
        unit_fields = ('troops', 'spells', 'heroes')
        self.upgrade_units_complete = all(isinstance(data.get(key), list) for key in unit_fields)
        # A partial unit response still provides useful activity counters. Pets
        # and siege machines are part of the official troops array.
        safe_data = dict(data)
        for key in unit_fields:
            if not isinstance(safe_data.get(key), list):
                safe_data[key] = []
        super().__init__(data=safe_data, client=client, **kwargs)


@dataclass
class RosterSweep:
    members: dict
    clan_tags: list
    complete: bool
    clans: dict = field(default_factory=dict)
    paused_clan_tags: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TownHallUpgrade:
    player_tag: str
    player_name: str
    clan_tag: str
    clan_name: str
    channel_id: object
    town_hall: int
    player: object
    settings_revision: str | None = None


def town_hall_upgraded(previous, player, now):
    """Compare only a recent, continuous successful player baseline."""
    if not previous or previous.get('left_at'):
        return False
    previous_baseline = previous.get('baseline')
    if not isinstance(previous_baseline, dict):
        return False
    old_level = previous_baseline.get('townHallLevel')
    new_level = player.get('townHallLevel')
    if not strict_int(old_level) or type(new_level) is not int or not 0 < old_level < new_level:
        return False
    try:
        updated = utc(previous['updated_at'])
        age = utc(now) - updated
        # Reconciliation clears left_at before polling, but sets family_since on
        # a rejoin. This existing field keeps that boundary safe across restarts.
        rejoined = previous.get('family_since') and utc(previous['family_since']) > updated
        return not rejoined and timedelta(0) <= age <= timedelta(days=7)
    except (KeyError, TypeError, ValueError):
        return False


CLAN_SCAN_FIELDS = {
    "_id": 0, "tag": 1, "archived": 1, "removed": 1, "deleted": 1,
    "removed_at": 1, "deleted_at": 1, "active": 1, "status": 1,
    "type": 1, "chat_channel_id": 1, "name": 1,
}


def active_clan(row):
    return is_active_clan(row) and not (row.get('archived') or row.get('removed') or row.get('deleted')
                or row.get('removed_at') or row.get('deleted_at') or row.get('active') is False
                or row.get('status') in ('archived', 'removed', 'deleted'))


async def family_members(mongo, client):
    """A failed clan does not stop healthy polls or authorize departures."""
    with pymongo.timeout(30):
        rows = await mongo.clans.find(active_clan_query({'tag': {'$type': 'string'}}), CLAN_SCAN_FIELDS).to_list(length=None)
    paused = await awaiting_clan_tags(mongo)
    clans = [row for row in rows if active_clan(row)]
    members = {}
    clan_tags = []
    observed_clans = {}
    complete = bool(clans)
    for row in clans:
        try:
            clan_tag = tag(row['tag'])
        except ValueError:
            complete = False
            log.warning('Player activity configured clan tag is invalid')
            continue
        clan_tags.append(clan_tag)
        try:
            clan = await client.get_clan(clan_tag)
            roster = clan.members
            count = getattr(clan, 'member_count', None)
            if type(count) is not int or count != len(roster) or tag(clan.tag) != clan_tag:
                raise ValueError('Incomplete clan roster')
            for player in roster:
                members[tag(player.tag)] = clan_tag
            observed_clans[clan_tag] = row
        except asyncio.CancelledError:
            raise
        except Exception:
            complete = False
            log.warning('Player activity clan roster unavailable: %s', clan_tag)
            try:
                for player, last_clan in (await PlayerActivityStore(mongo).known_members(clan_tag)).items():
                    members.setdefault(player, last_clan)
            except Exception:
                log.warning('Player activity saved roster unavailable: %s', clan_tag)
    if not members:
        complete = False
        log.warning('Player activity family roster is empty; departures suppressed')
    return RosterSweep(members, clan_tags, complete, observed_clans, paused)


def player_payload(player):
    if isinstance(player, dict):
        return player
    fields = {'tag': 'tag', 'name': 'name', 'attackWins': 'attack_wins',
              'donations': 'donations', 'warPreference': 'war_opted_in',
              'builderBaseTrophies': 'builder_base_trophies', 'trophies': 'trophies',
              'expLevel': 'exp_level', 'townHallLevel': 'town_hall'}
    result = {key: getattr(player, attr) for key, attr in fields.items()
              if getattr(player, attr, None) is not None}
    for key, attr in (('heroes', 'heroes'), ('heroEquipment', 'equipment'),
                      ('troops', 'troops'), ('spells', 'spells')):
        result[key] = [{'name': unit.name, 'level': unit.level,
                        'village': getattr(unit, 'village', 'home')}
                       for unit in getattr(player, attr, [])]
    result['achievements'] = [{'name': item.name, 'value': item.value}
                              for item in getattr(player, 'achievements', [])]
    return result


def _upgrade_observer(clan, clan_tag, player, on_upgrade, settings_revision=None):
    """Prepare a synchronous consumer only for a verified active FWA roster."""
    if on_upgrade is None or not clan or clan.get('type') != 'FWA' or not active_clan(clan):
        return None
    player_clan = player.get('clan') if isinstance(player, dict) else getattr(player, 'clan', None)
    player_clan_tag = (player_clan.get('tag') if isinstance(player_clan, dict)
                       else getattr(player_clan, 'tag', None))
    try:
        if tag(player_clan_tag) != clan_tag:
            return None
    except (TypeError, ValueError, AttributeError):
        return None

    channel_id = clan.get('chat_channel_id')
    channel_id = (int(channel_id) if isinstance(channel_id, int)
                  and not isinstance(channel_id, bool) and channel_id > 0 else None)

    def observed(previous, payload, now):
        if town_hall_upgraded(previous, payload, now):
            on_upgrade(TownHallUpgrade(
                player_tag=tag(payload['tag']),
                player_name=payload.get('name', ''),
                clan_tag=clan_tag,
                clan_name=clan.get('name', ''),
                channel_id=channel_id,
                town_hall=payload['townHallLevel'],
                player=player,
                settings_revision=settings_revision,
            ))

    return observed


async def poll_hour(store, members, fetch_player, *, sleep=asyncio.sleep, clock=time.monotonic,
                    duration=3600, clans=None, on_upgrade=None, upgrade_settings=None):
    start = clock()
    count = len(members)
    success = failure = 0
    previous_start = start - 1
    for index, (player_tag, clan_tag) in enumerate(sorted(members.items())):
        await sleep(max(0, max(start + index * duration / max(count, 1), previous_start + 1) - clock()))
        previous_start = clock()
        try:
            player = await fetch_player(player_tag)
            payload = player_payload(player)
            if payload.get('tag') != player_tag:
                raise ValueError('Player response identity mismatch')
            alert_callback, alert_revision = on_upgrade, None
            eligible_alert = _upgrade_observer((clans or {}).get(clan_tag), clan_tag, player, on_upgrade)
            if eligible_alert is not None and upgrade_settings is not None:
                try:
                    from utils.clan_log_settings import settings, revision
                    alert_config = await upgrade_settings(clan_tag)
                    alert_revision = revision(alert_config)
                    if not settings(alert_config)['enabled']:
                        alert_callback = None
                except Exception:
                    # Keep the activity baseline advancing while alert settings fail closed.
                    alert_callback = None
                    log.warning('Town Hall alert settings unavailable')
            observer = _upgrade_observer((clans or {}).get(clan_tag), clan_tag, player, alert_callback, alert_revision)
            if observer is None:
                await store.record(payload, clan_tag)
            else:
                await store.record(payload, clan_tag, on_observation=observer)
            success += 1
        except asyncio.CancelledError:
            raise
        except Exception:
            failure += 1
            # Never log raw upstream URLs, exceptions or credential material.
            log.warning('Player activity read failed')
    return {'success': success, 'failure': failure}


async def run(mongo, client, *, on_upgrade=None):
    client = PacedOfficialClient(client)
    store = PlayerActivityStore(mongo)
    alert_settings = None
    if on_upgrade is not None:
        from utils.th_upgrade_alerts import ThUpgradeAlertStore
        alert_settings = ThUpgradeAlertStore(mongo).get_settings
    indexes_ready = False
    seed_task = None
    seed_paused_tags = frozenset()
    history_task = None
    try:
        while True:
            started = time.monotonic()
            try:
                if not indexes_ready:
                    indexes_ready = await store.ensure_indexes()
                sweep = await family_members(mongo, client)
                members = sweep.members
                if sweep.complete:
                    await store.reconcile_membership(members, paused_clan_tags=sweep.paused_clan_tags)
                if history_task is None or history_task.done():
                    if history_task is not None and not history_task.cancelled() and history_task.exception():
                        log.warning('Player activity history state unavailable')
                    from utils.player_activity_history import backfill_recent_wars
                    history_task = asyncio.create_task(backfill_recent_wars(mongo), name='player-activity-history')
                counts = await poll_hour(store, members, client.get_player,
                                         clans=sweep.clans, on_upgrade=on_upgrade, upgrade_settings=alert_settings,
                                         duration=max(1, 3600 - (time.monotonic() - started)))
                await capture_raids(store, client, sweep.clan_tags)
                if (seed_task is None or (seed_task.done() and not seed_task.cancelled()
                                           and seed_task.exception() is None
                                           and (seed_task.result().get('pending', 0)
                                                or seed_task.result().get('retryable', 0)
                                                or seed_paused_tags != sweep.paused_clan_tags))):
                    seed_paused_tags = sweep.paused_clan_tags
                    seed_task = asyncio.create_task(
                        seed_from_clashperk(store, paused_clan_tags=seed_paused_tags),
                        name='player-activity-seed',
                    )
                elif seed_task.done() and not seed_task.cancelled() and seed_task.exception():
                    log.warning('Player activity seed state unavailable')
                log.info('Player activity hourly sweep: members=%d success=%d failure=%d',
                         len(members), counts['success'], counts['failure'])
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning('Player activity family sweep unavailable')
            await asyncio.sleep(max(1, 3600 - (time.monotonic() - started)))

    finally:
        if history_task is not None:
            history_task.cancel()
            await asyncio.gather(history_task, return_exceptions=True)
        if seed_task is not None:
            seed_task.cancel()
            await asyncio.gather(seed_task, return_exceptions=True)
