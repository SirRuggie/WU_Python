import asyncio
from pathlib import Path
import subprocess
from unittest.mock import AsyncMock
import pytest
from utils import clashperk_reads, clashperk_links
from utils.strike_dm_service import StrikeDMService
from utils.strike_store import import_source_label


def non_link_clashking_sources(root):
    allowed = {'utils/clash_links.py', 'utils/link_management.py', 'utils/gold_loot.py'}
    tracked = subprocess.check_output(
        ['git', 'ls-files', '-z', '--', '*.py', '*.ts', '*.tsx'], cwd=root)
    violations = []
    for name in tracked.decode().split('\0'):
        if not name:
            continue
        path = Path(name)
        is_test = ('tests' in path.parts or 'test' in path.parts
                   or path.name.startswith('test_') or '.test.' in path.name
                   or '.spec.' in path.name)
        if not is_test and name not in allowed:
            if 'clashk.ing' in (root / path).read_text():
                violations.append(name)
    return violations


def test_non_link_clashking_endpoints_are_retired():
    assert non_link_clashking_sources(Path(__file__).parents[1]) == []


def test_endpoint_guard_covers_tracked_root_and_tool_sources(tmp_path):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    sources = {
        'main.py': "ENDPOINT = 'https://api.clashk.ing'",
        'tools/maintenance/example.py': "ENDPOINT = 'https://api.clashk.ing'",
        'web/other.ts': "const endpoint = 'https://api.clashk.ing';",
        'utils/clash_links.py': "ENDPOINT = 'https://api.clashk.ing'",
        'tests/test_example.py': "ENDPOINT = 'https://api.clashk.ing'",
        'web/cwl/src/example.test.tsx': "const endpoint = 'https://api.clashk.ing';",
    }
    for name, text in sources.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(['git', 'add', '--', *sources], cwd=tmp_path, check=True)
    untracked = tmp_path / 'untracked.py'
    untracked.write_text("ENDPOINT = 'https://api.clashk.ing'")
    assert non_link_clashking_sources(tmp_path) == [
        'main.py', 'tools/maintenance/example.py', 'web/other.ts']


@pytest.mark.parametrize('source', ['clashking_import', 'clashperk_import'])
def test_both_import_sources_never_send_dm(source):
    assert not StrikeDMService.eligible({'kind':'strike','source':'war','capture_source':source})
    assert import_source_label({'capture_source': source}) == (
        'ClashPerk (import)' if source == 'clashperk_import' else 'ClashKing (import)')


def test_read_refreshes_once_and_hides_provider_errors(monkeypatch):
    class Response:
        def __init__(self, status): self.status = status
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def json(self): return {'items': []}
    class Session:
        def __init__(self, statuses): self.statuses = iter(statuses); self.calls = []
        def get(self, path, **kwargs):
            self.calls.append((path,kwargs))
            return Response(next(self.statuses))
    async def run():
        token = AsyncMock(side_effect=['first','second'])
        monkeypatch.setattr(clashperk_links, 'get_access_token', token)
        session=Session([401,200])
        assert await clashperk_reads.war_page('#PYL',before=123,session=session)=={'items':[]}
        assert len(session.calls)==2
        assert session.calls[0][1]['params']=={'limit':50,'before':123}
        token.assert_awaited_with(session,rejected='first')
        monkeypatch.setattr(clashperk_links,'get_access_token',AsyncMock(return_value='fixture'))
        monkeypatch.setattr(clashperk_reads, '_retry_delay', lambda *_: 0)
        assert await clashperk_reads.last_seen('#PYL',session=Session([404])) is None
        with pytest.raises(clashperk_reads.ReadUnavailable,match='War history unavailable'):
            await clashperk_reads.last_seen('#PYL',session=Session([503] * 5))
    asyncio.run(run())


def test_import_pages_details_types_and_cutoff(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from tests.test_strike_backend import raw_war
    from utils.strike_wars import fetch_history_report
    now = datetime.now(timezone.utc)
    ended = now-timedelta(days=1)
    regular = raw_war(ended)
    cwl = raw_war(ended-timedelta(hours=1))
    cwl.update(attacksPerMember=1, tag='#P2Y')
    invalid = raw_war(ended)
    invalid['opponent']['members'] = []
    summaries = [
        {'id':'regular','endTime':regular['endTime'],'warType':1,'state':'warEnded'},
        {'id':'cwl','endTime':cwl['endTime'],'warType':3,'warTag':'#P2Y','state':'warEnded'},
        {'id':'friendly','endTime':regular['endTime'],'warType':2,'state':'warEnded'},
        {'id':'invalid','endTime':regular['endTime'],'warType':1,'state':'warEnded'},
    ]
    pages = AsyncMock(side_effect=[{'items':summaries,'next':456},
        {'items':[{'id':'old','endTime':(now-timedelta(days=8)).isoformat(),'warType':1,'state':'warEnded'}], 'next':789}])
    details = AsyncMock(side_effect=[regular,cwl,invalid])
    monkeypatch.setattr(clashperk_reads,'war_page',pages)
    monkeypatch.setattr(clashperk_reads,'war_detail',details)
    report=asyncio.run(fetch_history_report('#2UVGQU9',session=object()))
    assert len(report['wars'])==len(report['cwl_wars'])==1
    assert len(report['skipped'])==2
    assert any(row['ignored'] for row in report['skipped'])
    assert pages.await_count==2 and details.await_count==3
    assert pages.await_args.kwargs['before']==456
    assert report['source']=='clashperk' and report['complete_90_days']


def test_activity_history_uses_usable_local_snapshots_without_provider(monkeypatch):
    from datetime import timedelta
    from types import SimpleNamespace
    from tests.test_strike_streaks import setup,war,NOW,PLAYER,CLAN,Collection
    from tests.test_player_activity_store import ActivityCollection
    from utils.player_activity_store import PlayerActivityStore
    from utils.player_activity_history import backfill_recent_wars
    from utils.strike_tracking import StrikeTracking
    async def run():
        db,_=setup()
        db.clans.rows['clan']['type']='War'
        db.player_activity=ActivityCollection()
        db.fwa_war_plans=Collection()
        db.strike_war_snapshots=Collection()
        store=PlayerActivityStore(db)
        await store.record({'tag':PLAYER,'attackWins':1},CLAN,now=NOW)
        one=war(1,0)
        one['preparation_start_time']=one['end_time']-timedelta(days=2)
        two=war(2,0)
        two['preparation_start_time']=two['end_time']-timedelta(days=2)
        await db.strike_war_snapshots.insert_one({'_id':'final','guild_id':644963518025826315,
            'clan_tag':CLAN,'end_time':one['end_time'],'status':'finalized','war':one})
        await db.strike_war_snapshots.insert_one({'_id':'bad','guild_id':644963518025826315,
            'clan_tag':CLAN,'end_time':two['end_time'],'status':'abandoned','war':two})
        await db.strike_war_snapshots.insert_one({'_id':'old','guild_id':644963518025826315,
            'clan_tag':CLAN,'end_time':NOW-timedelta(days=61),'status':'incomplete'})
        monkeypatch.setattr('aiohttp.ClientSession',lambda **_: (_ for _ in ()).throw(AssertionError('network')))
        pages=AsyncMock(side_effect=AssertionError('usable local war needs no fallback'))
        details=AsyncMock(side_effect=AssertionError('usable local war needs no fallback'))
        monkeypatch.setattr(clashperk_reads,'war_page',pages)
        monkeypatch.setattr(clashperk_reads,'war_detail',details)
        await backfill_recent_wars(db,now=NOW)
        player=await store.get(PLAYER)
        assert len(player['recent_wars'])==2
        assert not any(row.get('unusable') for row in player['recent_wars'])
        assert all(row['attacks_used']==0 for row in player['recent_wars'])
        assert {row['occurred_at'] for row in player['recent_wars']}=={one['end_time'],two['end_time']}
        pages.assert_not_awaited()
        details.assert_not_awaited()
        db.strike_war_snapshots.rows.clear()
        await backfill_recent_wars(db,now=NOW+timedelta(days=2))
        state=(await store.history_clans())[0]
        assert state['wars']==[] and state['unusable']==[]
    asyncio.run(run())


def test_seed_uses_single_membership_snapshot(monkeypatch):
    from datetime import timedelta
    from types import SimpleNamespace
    from tests.test_player_activity import NOW
    from tests.test_player_activity_store import PLAYER,CLAN
    from utils.player_activity_seed import seed_from_clashperk
    async def run():
        store=SimpleNamespace(all_players=AsyncMock(side_effect=[[
            {'_id':PLAYER,'current_clan_tag':CLAN}, {'_id':'#PYY'}], AssertionError('second roster read')]),
            seed=AsyncMock(return_value=True),mark_seed_attempt=AsyncMock())
        lookup=AsyncMock(return_value={'items':[{'tag':PLAYER,'lastSeen':(NOW-timedelta(days=1)).isoformat()},
                                                {'tag':'#PYY','lastSeen':(NOW+timedelta(days=1)).isoformat()}]})
        monkeypatch.setattr(clashperk_reads,'last_seen',lookup)
        await seed_from_clashperk(store,now=NOW)
        store.all_players.assert_awaited_once()
        store.seed.assert_awaited_once_with(PLAYER,NOW-timedelta(days=1))
        store.mark_seed_attempt.assert_awaited_once()
    asyncio.run(run())


def test_new_seed_version_records_first_attempt_atomically():
    from types import SimpleNamespace
    from tests.test_player_activity_store import ActivityCollection,PLAYER,CLAN
    from utils.player_activity_store import PlayerActivityStore
    from utils.player_activity_seed import SEED_VERSION
    async def run():
        collection=ActivityCollection()
        await collection.insert_one({'_id':PLAYER,'tag':PLAYER,'current_clan_tag':CLAN,
                                     'seed_job_version':1,'seed_status':'unavailable','seed_attempts':3})
        original=collection.update_one
        calls=[]
        async def update(query,value,**kwargs):
            calls.append((query,value))
            return await original(query,value,**kwargs)
        collection.update_one=update
        store=PlayerActivityStore(SimpleNamespace(player_activity=collection))
        await store.mark_seed_attempt(PLAYER,'non_200',SEED_VERSION)
        assert len(calls)==1
        saved=await store.get(PLAYER)
        assert saved['seed_job_version']==SEED_VERSION
        assert saved['seed_status']=='non_200' and saved['seed_attempts']==1
        await store.mark_seed_attempt(PLAYER,'timeout',SEED_VERSION)
        assert (await store.get(PLAYER))['seed_attempts']==2
    asyncio.run(run())


def test_v4_snapshot_wins_same_clan_end_and_keeps_v3_when_no_snapshot():
    from datetime import timedelta
    from types import SimpleNamespace
    from tests.test_player_activity_store import ActivityCollection,PLAYER,CLAN
    from tests.test_player_activity import NOW
    from utils.player_activity_store import PlayerActivityStore
    async def run():
        collection=ActivityCollection()
        old={'war_key':CLAN+':legacy:'+NOW.isoformat(),'occurred_at':NOW,
             'attacks_used':0,'attacks_available':2,'neutral':True}
        await collection.insert_one({'_id':PLAYER,'tag':PLAYER,'revision':1,
            'recent_wars_version':3,'recent_wars':[old]})
        store=PlayerActivityStore(SimpleNamespace(player_activity=collection))
        await store.save_recent_wars(PLAYER,[],version=4,now=NOW)
        assert (await store.get(PLAYER))['recent_wars']==[old]
        new={**old,'war_key':CLAN+':official:'+NOW.isoformat(),'attacks_used':2,'neutral':False}
        await store.save_recent_wars(PLAYER,[new],version=4,now=NOW)
        assert (await store.get(PLAYER))['recent_wars']==[{**new,'neutral':True}]
    asyncio.run(run())


def test_friendly_import_preview_is_ignored_not_incomplete(monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from cwl_web import strikes
    from utils import strike_wars
    @asynccontextmanager
    async def mongo(_): yield object()
    ledger=SimpleNamespace(preview_import=AsyncMock(return_value={
        'items':[],'preview_id':'fixture','war_list':[],'summary':{},'wars':0,'cwl_wars':0}))
    monkeypatch.setattr(strikes.shared,'mongo',mongo)
    monkeypatch.setattr(strikes,'service',AsyncMock(return_value=ledger))
    monkeypatch.setattr(strikes,'clan_rows',AsyncMock(return_value=[{'tag':'#PYL','name':'Fixture'}]))
    monkeypatch.setattr(strike_wars,'fetch_history_report',AsyncMock(return_value={
        'wars':[],'cwl_wars':[],'source_count':1,
        'skipped':[{'reason':'Friendly war.','ignored':True}]}))
    result=asyncio.run(strikes._preview_work({},'fixture',7))
    assert result['incomplete_wars']==0
    assert result['coverage'][0]['skipped']==0


def test_v4_dedup_preserves_other_clans_and_unparseable_history():
    from tests.test_player_activity import NOW
    from tests.test_player_activity_store import CLAN
    from utils.player_activity_history import recent_wars
    old={'war_key':CLAN+':legacy','occurred_at':NOW,'attacks_used':0,'attacks_available':2}
    cross={**old,'war_key':'#PYY:legacy'}
    unknown={**old,'war_key':'unparseable-legacy'}
    barrier={'war_key':'unusable:'+CLAN+':'+NOW.isoformat(),'occurred_at':NOW,'unusable':True}
    merged=recent_wars([old,cross,unknown],[barrier])
    assert {row['war_key'] for row in merged} == {cross['war_key'],unknown['war_key'],barrier['war_key']}
    assert next(row for row in merged if row.get('unusable'))==barrier


@pytest.mark.parametrize('same_key', [True, False])
def test_v4_keeps_sticky_neutral_while_replacing_key_and_attacks(same_key):
    from tests.test_player_activity import NOW
    from tests.test_player_activity_store import CLAN
    from utils.player_activity_history import recent_wars
    old={'war_key':CLAN+':legacy','occurred_at':NOW,'attacks_used':0,
         'attacks_available':2,'neutral':True}
    new={**old,'war_key':old['war_key'] if same_key else CLAN+':official',
         'attacks_used':2,'neutral':False}
    merged=recent_wars([old],[new])
    assert merged==[{**new,'neutral':True}]


def test_neutral_survives_an_unusable_snapshot_until_resolution():
    from tests.test_player_activity import NOW
    from tests.test_player_activity_store import CLAN
    from utils.player_activity_history import recent_wars
    old={'war_key':CLAN+':legacy','occurred_at':NOW,'attacks_used':0,
         'attacks_available':2,'neutral':True}
    barrier={'war_key':'unusable:'+CLAN+':'+NOW.isoformat(),
             'occurred_at':NOW,'unusable':True}
    first=recent_wars([old],[barrier])
    assert first==[{**barrier,'neutral':True}]
    assert recent_wars(first,[])==first
    assert recent_wars(first,[barrier])==first
    new={**old,'war_key':CLAN+':official','attacks_used':2,'neutral':False}
    assert recent_wars(first,[new])==[{**new,'neutral':True}]
