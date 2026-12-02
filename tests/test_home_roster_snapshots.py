"""Synthetic home snapshot contracts, recovery and fail-closed read behavior."""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from functools import wraps
import unittest

import pytest

from cwl_web.store import Store
from cwl_web.home_roster import advance
from utils import home_roster_snapshots as storage
from utils.home_roster_service import collect, view
from tools.backfill_home_roster_snapshot import run as backfill
from tests import test_cwl_web_roster as fixtures

def async_test(function):
    @wraps(function)
    def run(*args, **kwargs):
        return asyncio.run(function(*args, **kwargs))
    return run


NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)


def member(tag, name='Player'):
    return dict(tag=tag, name=name, town_hall=16, role='member')


class Providers:
    def __init__(self):
        self.rosters = {'#R2Y': [member('#P2Y')], '#J2Y': [member('#Q2Y')], '#C2Y': [member('#G2Y')]}
        self.wars = {'#R2Y': dict(type='regular', complete=True, clan_tag='#R2Y',
                                 preparation_start_time=NOW - timedelta(days=2), team_size=3,
                                 members=[member('#P2Y'), member('#Q2Y', 'Moved'), member('#V2Y', 'Removed')])}
        self.fail = None

    async def family_clans(self):
        return dict(status='ok', clans=[dict(tag='#R2Y', name='Home', type='FWA'),
                                       dict(tag='#J2Y', name='CWL', type='CWL'),
                                       dict(tag='#C2Y', name='Other home', type='Other')])

    async def home_roster_directory(self):
        return await self.family_clans()

    async def clan_roster(self, tag):
        if self.fail == tag:
            raise TimeoutError('private upstream payload')
        return dict(tag=tag, members=self.rosters[tag])

    async def home_roster_war(self, tag, before):
        return self.wars.get(tag)

    async def home_roster_links(self, tags):
        return [(tag, '123456789012345678', True) for tag in tags]

    async def home_roster_member_names(self, ids):
        return {'123456789012345678': 'Fixture member'}


def seeded(tmp_path):
    store = Store(tmp_path / 'fixture.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES (1,'December 2026'),(2,'January 2027')")
    return store


def rows():
    return [dict(clan_tag='#R2Y', player_tag='#P2Y', name='Fixture', town_hall=16, role='member', source='clan')]


def test_request_once_saved_immutable_restart_and_other_seasons(tmp_path):
    store = seeded(tmp_path)
    with store.tx() as db:
        assert storage.request(db, 1, 1, now=NOW)
        first = storage.get(db, 1)
        assert not storage.request(db, 1, 2, now=NOW + timedelta(hours=1))
        assert storage.get(db, 1) == first
        assert storage.save(db, 1, rows(), now=NOW)
        assert not storage.save(db, 1, [], now=NOW)
        assert storage.players(db, 1) == rows()
        assert storage.get(db, 2) is None
    reopened = Store(store.path)
    with reopened.read() as db:
        assert storage.get(db, 1)['status'] == 'saved'
        assert storage.players(db, 1) == rows()


def test_claim_retry_deadline_and_stale_writer(tmp_path):
    store = seeded(tmp_path)
    with store.tx() as db:
        storage.request(db, 1, 1, now=NOW)
        first = storage.claim(db, 1, now=NOW)
        assert first['attempts'] == 1
        assert storage.claim(db, 1, now=NOW) is None
        storage.retry(db, 1, 1, TimeoutError('secret'), now=NOW)
        assert storage.get(db, 1)['next_attempt_at'] == (NOW + timedelta(minutes=1)).isoformat()
        second = storage.claim(db, 1, now=NOW + timedelta(minutes=1))
        assert second['attempts'] == 2
        assert not storage.save(db, 1, rows(), attempt=1, now=NOW)
        storage.retry(db, 1, 2, TimeoutError(), now=NOW + timedelta(minutes=1))
        assert storage.get(db, 1)['next_attempt_at'] == (NOW + timedelta(minutes=3)).isoformat()
        assert storage.claim(db, 1, now=NOW + timedelta(hours=6)) is None
        failed = storage.get(db, 1)
        assert failed['status'] == 'failed' and failed['next_attempt_at'] is None
        assert failed['last_error_class'] == 'RetryDeadlineExceeded'
        assert storage.players(db, 1) == []


@async_test
async def test_collect_keeps_current_and_cwl_moved_excludes_removed():
    result = await collect(Providers(), NOW)
    assert [(r['player_tag'], r['source']) for r in result] == [('#P2Y', 'clan'), ('#Q2Y', 'war')]


@async_test
async def test_partial_failure_no_rows_and_restart_resumes(tmp_path):
    store = seeded(tmp_path)
    with store.tx() as db:
        storage.request(db, 1, 1, now=NOW)
    providers = Providers()
    providers.fail = '#J2Y'
    assert await advance({'store': store, 'providers': providers}, now=NOW) is False
    with store.read() as db:
        assert storage.players(db, 1) == []
        assert storage.get(db, 1)['attempts'] == 1
        assert storage.get(db, 1)['last_error_class'] == 'TimeoutError'
    providers.fail = None
    reopened = Store(store.path)
    assert await advance({'store': reopened, 'providers': providers}, now=NOW + timedelta(minutes=1))
    with reopened.read() as db:
        assert storage.get(db, 1)['status'] == 'saved'
        assert len(storage.players(db, 1)) == 2


@async_test
async def test_invalid_latest_war_refuses_partial_snapshot():
    providers = Providers()
    providers.wars['#R2Y']['complete'] = False
    with pytest.raises(ValueError):
        await collect(providers, NOW)
    providers = Providers()
    providers.rosters['#C2Y'].append(member('#P2Y'))
    with pytest.raises(ValueError):
        await collect(providers, NOW)


@async_test
async def test_view_only_away_resolves_unique_disputed_and_unavailable():
    providers = Providers()
    saved = await collect(providers, NOW)
    result = await view(providers, '#R2Y', saved)
    assert len(result['players']) == 1
    player = result['players'][0]
    assert player['player_tag'] == '#Q2Y' and player['current_clan_name'] == 'CWL'
    assert player['discord_name'] == 'Fixture member'
    assert player['discord_mention'] == '<@123456789012345678>'
    providers.home_roster_links = AsyncMock(return_value=[('#Q2Y', '1', True), ('#Q2Y', '2', True)])
    player = (await view(providers, '#R2Y', saved))['players'][0]
    assert player['link_status'] == 'disputed' and player['discord_mention'] is None
    providers.home_roster_links = AsyncMock(side_effect=TimeoutError())
    player = (await view(providers, '#R2Y', saved))['players'][0]
    assert player['link_status'] == 'unavailable' and player['discord_mention'] is None
    providers.home_roster_links = AsyncMock(return_value=[])
    assert (await view(providers, '#R2Y', saved))['players'][0]['link_status'] == 'unlinked'


@async_test
async def test_december_backfill_dry_no_write_then_apply_once(tmp_path):
    store = seeded(tmp_path)
    before = Path(store.path).read_bytes()
    dry = await backfill(store.path, 1, Providers())
    assert dry['applied'] is False and dry['players'] == 1
    assert dry['clans'] == {'#R2Y': 1}
    assert Path(store.path).read_bytes() == before
    result = await backfill(store.path, 1, Providers(), apply=True)
    assert result == dict(dry, applied=True)
    with store.read() as db:
        assert storage.players(db, 1)[0]['source'] == 'war'
        assert storage.get(db, 2) is None
    with pytest.raises(ValueError, match='already exists'):
        await backfill(store.path, 1, Providers(), apply=True)
    with pytest.raises(ValueError, match='December'):
        await backfill(store.path, 2, Providers(), apply=True)


class HomeRosterHTTP(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.RosterTests.asyncSetUp
    asyncTearDown = fixtures.RosterTests.asyncTearDown
    auth = fixtures.RosterTests.auth
    call = fixtures.RosterTests.call
    revision = fixtures.RosterTests.revision
    signup = fixtures.RosterTests.signup
    host = fixtures.RosterTests.host

    async def test_first_publish_requests_once_with_same_response_and_withdraw_preserves(self):
        await self.signup('main', '#P2Y')
        path = f'/seasons/{self.sid}/publication'
        body = dict(revision=await self.revision(), acknowledge_unassigned=True, joining_instructions='Fixture')
        response = await self.call('POST', path, self.owner, json=body)
        assert response.status == 201
        assert set(await response.json()) == {'published', 'image_update_queued_pools', 'image_update_confirmation_pending_pools'}
        with self.app['store'].read() as db:
            first = storage.get(db, self.sid)
            assert first['publication_version'] == 1
        response = await self.call('POST', path + '/withdraw', self.owner,
                                   json=dict(revision=await self.revision(), version=1))
        assert response.status == 200
        body['revision'] = await self.revision()
        assert (await self.call('POST', path, self.owner, json=body)).status == 201
        with self.app['store'].read() as db:
            assert storage.get(db, self.sid)['publication_version'] == 1
            assert storage.get(db, self.sid)['requested_at'] == first['requested_at']

    async def test_endpoint_auth_validation_missing_and_staff_status(self):
        path = f'/seasons/{self.sid}/home-roster?clan=%23R2Y'
        assert (await self.call('GET', path)).status == 401
        assert (await self.call('GET', path, self.member)).status == 403
        result = await self.call('GET', path, self.owner)
        assert result.status == 200 and (await result.json())['snapshot'] is None
        assert (await self.call('GET', f'/seasons/{self.sid}/home-roster?clan=wrong', self.owner)).status == 400
        seasons = await (await self.call('GET', '/seasons', self.owner)).json()
        assert 'home_snapshot' in seasons['seasons'][0]
        seasons = await (await self.call('GET', '/seasons', self.member)).json()
        assert all('home_snapshot' not in row for row in seasons['seasons'])

@async_test
async def test_backfill_checkpoint_is_published_before_local_commit(tmp_path):
    from utils.cwl_dashboard_state import encode
    store = seeded(tmp_path)

    class Durability:
        def acquire(self):
            with store.read() as db:
                return encode(db)

        def publish(self, db):
            assert storage.get(db, 1)['status'] == 'saved'
            assert len(storage.players(db, 1)) == 1
            with store.read() as other:
                assert storage.get(other, 1) is None
            self.published = True

    durable = Durability()
    result = await backfill(store.path, 1, Providers(), apply=True, durability=durable)
    assert result['applied'] and durable.published


@async_test
async def test_backfill_checkpoint_mismatch_or_publish_failure_rolls_back(tmp_path):
    from utils.cwl_dashboard_state import encode
    store = seeded(tmp_path)

    class Durability:
        mismatch = True

        def acquire(self):
            with store.read() as db:
                return dict(encode(db), sha256='wrong') if self.mismatch else encode(db)

        def publish(self, db):
            raise TimeoutError('private checkpoint payload')

    durable = Durability()
    with pytest.raises(ValueError, match='checkpoint'):
        await backfill(store.path, 1, Providers(), apply=True, durability=durable)
    durable.mismatch = False
    with pytest.raises(TimeoutError):
        await backfill(store.path, 1, Providers(), apply=True, durability=durable)
    with store.read() as db:
        assert storage.get(db, 1) is None
        assert storage.players(db, 1) == []


@async_test
async def test_regular_war_read_selects_latest_prep_before_cutoff():
    from utils.strike_tracking import regular_before_prep
    source = AsyncMock()
    source.find_one.return_value = {'war': {'fixture': True}}
    assert await regular_before_prep(source, 644963518025826315, '#R2Y', NOW) == {'fixture': True}
    args, kwargs = source.find_one.call_args
    assert args[0] == {'guild_id': 644963518025826315, 'clan_tag': '#R2Y',
                       'war.type': {'$nin': ['cwl', 'friendly']}, 'war.preparation_start_time': {'$lt': NOW}}
    assert kwargs['sort'] == [('war.preparation_start_time', -1), ('_id', -1)]


@async_test
async def test_actual_strike_writer_bson_shape_feeds_home_snapshot():
    from bson import BSON
    from test_strike_official import real_war, CLAN, PLAYER, tracking
    from utils.strike_official import normalize
    from utils.strike_tracking import regular_before_prep
    official = normalize(real_war('warEnded', end=NOW - timedelta(hours=1)), CLAN)
    writer = tracking()
    await writer.observe(644963518025826315, official, now=NOW)
    saved = next(iter(writer.mongo.strike_war_snapshots.rows.values()))
    decoded = BSON.encode(saved).decode()
    assert decoded['war']['preparation_start_time'].tzinfo is None
    collection = AsyncMock()
    collection.find_one.return_value = decoded
    selected = await regular_before_prep(collection, 644963518025826315, CLAN, NOW)
    assert selected['preparation_start_time'].tzinfo is timezone.utc
    assert selected['complete'] is True and selected['team_size'] == 1
    assert selected['members'][0]['town_hall'] == 17
    providers = Providers()
    providers.family_clans = AsyncMock(return_value=dict(status='ok', clans=[
        dict(tag=CLAN, name='Home', type='FWA'), dict(tag='#J2Y', name='CWL', type='CWL')]))
    providers.rosters = {CLAN: [], '#J2Y': [member(PLAYER)]}
    providers.wars = {CLAN: selected}
    result = await collect(providers, NOW)
    assert result == [dict(clan_tag=CLAN, player_tag=PLAYER, name='Player', town_hall=17, role=None, source='war')]


@async_test
async def test_backfill_reports_zero_kept_fwa_clans(tmp_path):
    store = seeded(tmp_path)
    providers = Providers()
    original = providers.family_clans

    async def directory():
        value = await original()
        value['clans'][2]['type'] = 'FWA'
        return value

    providers.family_clans = directory
    providers.wars['#C2Y'] = dict(type='regular', complete=True, clan_tag='#C2Y',
        preparation_start_time=NOW - timedelta(days=2), team_size=1, members=[member('#V2Y')])
    result = await backfill(store.path, 1, providers)
    assert result['clans'] == {'#C2Y': 0, '#R2Y': 1}
    with store.read() as db:
        assert storage.get(db, 1) is None


@pytest.mark.parametrize('field', ['town_hall', 'role'])
@async_test
async def test_partial_official_home_roster_retries_without_saving(tmp_path, field):
    store = seeded(tmp_path)
    providers = Providers()
    providers.rosters['#R2Y'][0][field] = None
    with store.tx() as db:
        storage.request(db, 1, 1, now=NOW)
    assert await advance({'store': store, 'providers': providers}, now=NOW) is False
    with store.read() as db:
        assert storage.get(db, 1)['status'] == 'pending'
        assert storage.get(db, 1)['attempts'] == 1
        assert storage.players(db, 1) == []

@async_test
async def test_feature_directory_refuses_partial_records_without_changing_default_adapter():
    from types import SimpleNamespace
    from cwl_web.providers import LiveProviders, ProviderUnavailable
    source = SimpleNamespace(find=lambda *args, **kwargs: SimpleNamespace(to_list=AsyncMock(return_value=[
        dict(tag='#R2Y', name='Home', type='FWA'), dict(tag='invalid', name='Missing home', type='FWA')])))
    provider = LiveProviders(mongo_uri='mongodb://fixture.invalid')
    provider.bind_mongo(object())
    with patch('cwl_web.providers.collection_for', return_value=source):
        assert len((await provider.family_clans())['clans']) == 1
        with pytest.raises(ProviderUnavailable):
            await provider.home_roster_directory()


@async_test
async def test_newest_unknown_war_blocks_older_regular_and_retries_without_partial_rows(tmp_path):
    from copy import deepcopy
    from types import SimpleNamespace
    from utils.strike_tracking import regular_before_prep
    providers = Providers()
    known = providers.wars['#R2Y']
    unknown = dict(deepcopy(known), type='unknown', preparation_start_time=NOW - timedelta(days=1))
    cwl = dict(deepcopy(known), type='cwl', preparation_start_time=NOW - timedelta(hours=12))
    documents = [dict(_id=str(i), guild_id=644963518025826315, clan_tag='#R2Y', war=war)
                 for i, war in enumerate((known, unknown, cwl))]

    async def selected(query, *, sort):
        assert query['war.type'] == {'$nin': ['cwl', 'friendly']}
        candidates = [row for row in documents
                      if row['guild_id'] == query['guild_id'] and row['clan_tag'] == query['clan_tag']
                      and row['war']['type'] not in query['war.type']['$nin']
                      and row['war']['preparation_start_time'] < query['war.preparation_start_time']['$lt']]
        return max(candidates, key=lambda row: (row['war']['preparation_start_time'], row['_id']))

    source = SimpleNamespace(find_one=selected)
    result = await regular_before_prep(source, 644963518025826315, '#R2Y', NOW)
    assert result['type'] == 'unknown'

    async def war(home, cutoff):
        return await regular_before_prep(source, 644963518025826315, home, cutoff)

    providers.home_roster_war = war
    store = seeded(tmp_path)
    with store.tx() as db:
        storage.request(db, 1, 1, now=NOW)
    assert await advance({'store': store, 'providers': providers}, now=NOW) is False
    with store.read() as db:
        assert storage.get(db, 1)['status'] == 'pending'
        assert storage.get(db, 1)['attempts'] == 1
        assert storage.get(db, 1)['last_error_class'] == 'ValueError'
        assert storage.players(db, 1) == []


@async_test
async def test_newest_friendly_before_cutoff_selects_older_regular():
    from copy import deepcopy
    from types import SimpleNamespace
    from utils.strike_tracking import regular_before_prep
    providers = Providers()
    known = providers.wars['#R2Y']
    friendly = dict(deepcopy(known), type='friendly', preparation_start_time=NOW - timedelta(days=1))
    documents = [dict(_id=str(i), guild_id=644963518025826315, clan_tag='#R2Y', war=war)
                 for i, war in enumerate((known, friendly))]

    async def selected(query, *, sort):
        assert query['war.type'] == {'$nin': ['cwl', 'friendly']}
        candidates = [row for row in documents
                      if row['guild_id'] == query['guild_id'] and row['clan_tag'] == query['clan_tag']
                      and row['war']['type'] not in query['war.type']['$nin']
                      and row['war']['preparation_start_time'] < query['war.preparation_start_time']['$lt']]
        return max(candidates, key=lambda row: (row['war']['preparation_start_time'], row['_id']))

    result = await regular_before_prep(SimpleNamespace(find_one=selected), 644963518025826315, '#R2Y', NOW)
    assert result == known
    assert result['preparation_start_time'] < friendly['preparation_start_time'] < NOW

@async_test
async def test_december_all_war_players_keeps_home_and_no_family_players_only_from_fwa(tmp_path):
    store = seeded(tmp_path)
    providers = Providers()
    original = providers.family_clans

    async def directory():
        value = await original()
        value['clans'][2]['name'] = 'Warriors United'
        value['clans'][2]['type'] = 'Tactical'
        return value

    providers.family_clans = directory
    providers.wars['#C2Y'] = dict(type='regular', complete=True, clan_tag='#C2Y',
        preparation_start_time=NOW - timedelta(days=2), team_size=1, members=[member('#G2Y')])
    normal = await backfill(store.path, 1, providers)
    assert normal['all_war_players'] is False
    assert normal['players'] == 1
    dry = await backfill(store.path, 1, providers, all_war_players=True)
    assert dry['all_war_players'] is True and dry['players'] == 3
    assert dry['clans'] == {'#R2Y': 3}
    with store.read() as db:
        assert storage.get(db, 1) is None
    applied = await backfill(store.path, 1, providers, apply=True, all_war_players=True)
    assert applied == dict(dry, applied=True)
    with store.read() as db:
        saved = storage.players(db, 1)
        assert {row['player_tag'] for row in saved} == {'#P2Y', '#Q2Y', '#V2Y'}
        assert {row['clan_tag'] for row in saved} == {'#R2Y'}
        assert {row['source'] for row in saved} == {'war'}
        assert storage.get(db, 2) is None


@async_test
async def test_all_war_players_is_december_only_and_cannot_change_future_publish_collection(tmp_path):
    store = seeded(tmp_path)
    providers = Providers()
    providers.home_roster_directory = AsyncMock(side_effect=AssertionError('No upstream reads expected'))
    with pytest.raises(ValueError, match='December'):
        await backfill(store.path, 2, providers, all_war_players=True)
    providers.home_roster_directory.assert_not_called()
    with pytest.raises(ValueError, match='December backfill'):
        await collect(providers, NOW, all_war_players=True)
    providers.home_roster_directory.assert_not_called()
    default = await collect(Providers(), NOW)
    assert [(row['player_tag'], row['source']) for row in default] == [('#P2Y', 'clan'), ('#Q2Y', 'war')]


@pytest.mark.parametrize('extra, expected', [([], False), (['--all-war-players'], True)])
def test_all_war_players_cli_argument_is_explicit_and_default_off(extra, expected, capsys):
    from tools import backfill_home_roster_snapshot as cli
    providers = Providers()
    providers.close = AsyncMock()
    fake_run = AsyncMock(return_value={'fixture': True})
    with patch('cwl_web.providers.LiveProviders', return_value=providers), patch.object(cli, 'run', fake_run):
        assert cli.main(['--season', '1', '--db', '/tmp/synthetic-home.sqlite', '--dry-run', *extra]) == 0
    fake_run.assert_awaited_once_with('/tmp/synthetic-home.sqlite', 1, providers,
                                    apply=False, durability=None, all_war_players=expected)
    providers.close.assert_awaited_once()
    assert 'fixture' in capsys.readouterr().out

@async_test
async def test_all_war_players_partial_war_failure_writes_nothing(tmp_path):
    store = seeded(tmp_path)
    providers = Providers()
    providers.wars['#R2Y']['complete'] = False
    with pytest.raises(ValueError, match='Incomplete'):
        await backfill(store.path, 1, providers, apply=True, all_war_players=True)
    with store.read() as db:
        assert storage.get(db, 1) is None
        assert storage.players(db, 1) == []

@async_test
async def test_unregistered_host_is_kept_and_named_in_current_view():
    providers = Providers()
    providers.rosters['#J2Y'] = []
    providers.rosters['#L2Y'] = [member('#Q2Y')]
    original = providers.clan_roster

    async def roster(value):
        result = await original(value)
        if value == '#L2Y':
            result['name'] = 'W. U. Lazy.127'
        return result

    providers.clan_roster = roster
    hosts = [dict(tag='#L2Y', name='Stored Lazy host')]
    default = await collect(providers, NOW)
    assert [row['player_tag'] for row in default] == ['#P2Y']
    rows = await collect(providers, NOW, hosting_clans=hosts)
    assert [(row['player_tag'], row['source']) for row in rows] == [('#P2Y', 'clan'), ('#Q2Y', 'war')]
    current = await view(providers, '#R2Y', rows, hosting_clans=hosts)
    assert len(current['players']) == 1
    assert current['players'][0]['current_clan_tag'] == '#L2Y'
    assert current['players'][0]['current_clan_name'] == 'W. U. Lazy.127'


@async_test
async def test_unregistered_host_incomplete_read_fails_whole_collection():
    providers = Providers()
    hosts = [dict(tag='#L2Y', name='Lazy host')]
    providers.rosters['#L2Y'] = []
    with pytest.raises(ValueError, match='name unavailable'):
        await collect(providers, NOW, hosting_clans=hosts)
    providers.fail = '#L2Y'
    with pytest.raises(TimeoutError):
        await collect(providers, NOW, hosting_clans=hosts)


def seed_hosting_lineup(store):
    with store.tx() as db:
        db.execute("INSERT INTO clans(tag,name,pool) VALUES ('#L2Y','Stored Lazy host','main'),('#Y2Y','Stored Main host','main'),('#U2Y','Other season host','lazy')")
        db.execute("INSERT INTO lineup(season_id,tag) VALUES (1,'#L2Y'),(1,'#Y2Y'),(2,'#U2Y')")
        db.execute("INSERT INTO lineup_rules(season_id,tag,pool,capacity) VALUES (1,'#L2Y','lazy',30)")


def hosted_providers():
    providers = Providers()
    providers.rosters['#J2Y'] = []
    providers.rosters['#L2Y'] = [member('#Q2Y')]
    providers.rosters['#Y2Y'] = [member('#V2Y')]
    original = providers.clan_roster

    async def roster(value):
        result = await original(value)
        result['name'] = {'#L2Y': 'W. U. Lazy.127', '#Y2Y': 'Fixture Main host'}.get(value, 'Family clan')
        return result

    providers.clan_roster = roster
    return providers


@async_test
async def test_season_hosting_owner_includes_both_pools_and_worker_keeps_unregistered_players(tmp_path):
    store = seeded(tmp_path)
    seed_hosting_lineup(store)
    with store.tx() as db:
        hosts = storage.hosting_clans(db, 1)
        assert hosts == [dict(tag='#L2Y', name='Stored Lazy host', pool='lazy'),
                         dict(tag='#Y2Y', name='Stored Main host', pool='main')]
        assert storage.hosting_clans(db, 2) == [dict(tag='#U2Y', name='Other season host', pool='lazy')]
        protected = {table: [tuple(row) for row in db.execute('SELECT * FROM ' + table)]
                     for table in ('signups', 'roster_entries', 'lineup', 'lineup_rules', 'roster_publications')}
        storage.request(db, 1, 1, now=NOW)
    assert await advance({'store': store, 'providers': hosted_providers()}, now=NOW)
    with store.read() as db:
        assert storage.get(db, 1)['status'] == 'saved'
        assert {row['player_tag'] for row in storage.players(db, 1)} == {'#P2Y', '#Q2Y', '#V2Y'}
        assert storage.get(db, 2) is None
        assert {table: [tuple(row) for row in db.execute('SELECT * FROM ' + table)] for table in protected} == protected


@async_test
async def test_hosting_roster_failure_keeps_pending_and_no_partial_rows(tmp_path):
    store = seeded(tmp_path)
    seed_hosting_lineup(store)
    providers = hosted_providers()
    providers.fail = '#L2Y'
    with store.tx() as db:
        storage.request(db, 1, 1, now=NOW)
    assert await advance({'store': store, 'providers': providers}, now=NOW) is False
    with store.read() as db:
        assert storage.get(db, 1)['status'] == 'pending'
        assert storage.get(db, 1)['attempts'] == 1
        assert storage.players(db, 1) == []


@async_test
async def test_default_december_backfill_uses_season_hosts_without_all_war_flag(tmp_path):
    store = seeded(tmp_path)
    seed_hosting_lineup(store)
    result = await backfill(store.path, 1, hosted_providers())
    assert result['all_war_players'] is False
    assert result['players'] == 2 and result['clans'] == {'#R2Y': 2}
    with store.read() as db:
        assert storage.get(db, 1) is None


class HostingHomeRosterHTTP(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.RosterTests.asyncSetUp
    asyncTearDown = fixtures.RosterTests.asyncTearDown
    auth = fixtures.RosterTests.auth
    call = fixtures.RosterTests.call

    async def test_saved_view_reads_unregistered_host_name_and_retains_staff_auth(self):
        self.app['providers'] = hosted_providers()
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO seasons(id,label) VALUES (2,'January 2027')")
        seed_hosting_lineup(self.app['store'])
        with self.app['store'].tx() as db:
            storage.request(db, self.sid, 1, now=NOW)
            storage.save(db, self.sid, [dict(clan_tag='#R2Y', player_tag='#Q2Y', name='Moved', town_hall=16, role=None, source='war')], now=NOW)
        path = f'/seasons/{self.sid}/home-roster?clan=%23R2Y'
        response = await self.call('GET', path, self.owner)
        assert response.status == 200
        body = await response.json()
        assert body['players'][0]['current_clan_tag'] == '#L2Y'
        assert body['players'][0]['current_clan_name'] == 'W. U. Lazy.127'
        assert (await self.call('GET', path, self.member)).status == 403
