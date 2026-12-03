"""Synthetic automatic return-list fills and resumable receipts."""
import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

from utils import home_roster_returns as service, home_roster_snapshots as snapshots
from tests.test_home_roster_snapshots import seeded as snapshot_fixture, rows, NOW
from tests.test_lazy_cwl_store import _Mongo


def player(tag='#P2Y'):
    return dict(tag=tag, name='Home player', town_hall=16, discord_id=None)


def seeded(tmp_path):
    store = snapshot_fixture(tmp_path)
    with store.tx() as db:
        db.execute('UPDATE member_season SET season_id=1 WHERE id=1')
    return store


def mongo():
    result = _Mongo()
    result.lazy_cwl_lists.unique_partial_field = (
        [('section', 1), ('clan_tag', 1)], {'status': 'active'})
    result.lazy_cwl_lists.index_information = AsyncMock(return_value={
        service.lists.ONE_ACTIVE_PER_CLAN_INDEX: {
            'key': [('section', 1), ('clan_tag', 1)],
            'unique': True, 'partialFilterExpression': {'status': 'active'},
        },
    })
    return result


def test_fill_creates_disabled_fwa_list_and_idempotent_rerun():
    async def run():
        db = mongo()
        result = await service.fill_clan(db, home='#R2Y', name='Home', players=[player()], saved_by=42, cycle='2026-12',season_id=1)
        assert result == {'created': 1, 'added': 1}
        current = await service.lists.get_active(db, '#R2Y', section='FWA')
        assert current['saved_by'] == 42 and current['cwl_season'] == '2026-12'
        assert current['reminders']['enabled'] is False
        assert await service.fill_clan(db, home='#R2Y', name='Home', players=[player()], saved_by=42, cycle='2026-12',season_id=1) == {'created': 1, 'added': 1}
    asyncio.run(run())


def test_fill_only_adds_and_keeps_active_schedule_and_main_list():
    async def run():
        db = mongo()
        current = await service.lists.save_list(db, clan_tag='#R2Y', clan_name='Home', players=[player('#Q2Y')], saved_by=7, section='FWA', cwl_season='2026-12')
        await service.lists.save_list(db, clan_tag='#R2Y', clan_name='Main', players=[player('#G2Y')], saved_by=8, section='MAIN', cwl_season='2026-12')
        before = dict(current['reminders'])
        await service.fill_clan(db, home='#R2Y', name='Home', players=[player()], saved_by=42, cycle='2026-12',season_id=1)
        after = await service.lists.get_active(db, '#R2Y', section='FWA')
        assert {p['tag'] for p in after['players']} == {'#Q2Y', '#P2Y'}
        assert after['reminders'] == before and after['_id'] == current['_id']
        assert [p['tag'] for p in (await service.lists.get_active(db, '#R2Y', section='MAIN'))['players']] == ['#G2Y']
    asyncio.run(run())


def test_unique_disputed_and_unavailable_links_keep_all_players():
    async def run():
        values = [dict(player_tag='#P2Y', name='One', town_hall=16), dict(player_tag='#Q2Y', name='Two', town_hall=16)]
        linked = AsyncMock(return_value=[('#P2Y','11',True),('#P2Y','11',True),('#Q2Y','22',True),('#Q2Y','33',True)])
        result = await service.linked_players(values, linked)
        assert [p['discord_id'] for p in result] == [11, None]
        result = await service.linked_players(values, AsyncMock(side_effect=TimeoutError()))
        assert [p['discord_id'] for p in result] == [None, None]
    asyncio.run(run())


def test_fill_progress_restart_and_retry_backoff(tmp_path):
    store = seeded(tmp_path)
    with store.tx() as db:
        snapshots.request(db, 1, 1, now=NOW)
        snapshots.save(db, 1, rows(), now=NOW)
        claim = snapshots.claim_fill(db, 1, now=NOW)
        assert claim['return_lists_attempts'] == 1
        snapshots.fill_progress(db, 1, 1, '#R2Y', {'created':1,'added':1})
        snapshots.finish_fill(db, 1, 1, error=TimeoutError(), now=NOW)
    with store.read() as db:
        assert snapshots.fill_due(db, now=NOW) == []
    reopened = type(store)(store.path)
    with reopened.tx() as db:
        claim = snapshots.claim_fill(db, 1, now=NOW+timedelta(minutes=1))
        assert claim['return_lists_attempts'] == 2
        assert '"#R2Y"' in claim['return_lists_progress']
        snapshots.finish_fill(db, 1, 2, now=NOW+timedelta(minutes=1))
        assert snapshots.get(db,1)['return_lists_filled_at']
        assert snapshots.fill_due(db,now=NOW+timedelta(hours=1)) == []
        assert snapshots.get(db,2) is None


def test_old_schema_migration_does_not_queue_saved_snapshots(tmp_path):
    store = seeded(tmp_path)
    with store.tx() as db:
        snapshots.request(db,1,1,now=NOW)
        snapshots.save(db,1,rows(),now=NOW)
        db.execute('UPDATE home_roster_snapshots SET return_lists_state=NULL,return_lists_next_at=NULL')
        snapshots.migrate(db)
        assert snapshots.fill_due(db,now=NOW) == []


def test_partial_fill_retries_missing_tags_without_duplicates(monkeypatch):
    async def run():
        db = mongo()
        original = service.lists.add_player
        await service.lists.save_list(db,clan_tag='#R2Y',clan_name='Home',players=[player()],saved_by=1,section='FWA',cwl_season='2026-12')
        async def failing(*args, **kwargs):
            if args[2]['tag'] == '#G2Y':
                raise TimeoutError()
            return await original(*args, **kwargs)
        monkeypatch.setattr(service.lists,'add_player',failing)
        import pytest
        with pytest.raises(TimeoutError):
            await service.fill_clan(db,home='#R2Y',name='Home',players=[player('#Q2Y'),player('#G2Y')],saved_by=1,cycle='2026-12',season_id=1)
        monkeypatch.setattr(service.lists,'add_player',original)
        await service.fill_clan(db,home='#R2Y',name='Home',players=[player('#Q2Y'),player('#G2Y')],saved_by=1,cycle='2026-12',season_id=1)
        saved = await service.lists.get_active(db,'#R2Y',section='FWA')
        assert sorted(p['tag'] for p in saved['players']) == ['#G2Y','#P2Y','#Q2Y']
    asyncio.run(run())


def test_worker_restarts_at_unfinished_clan_and_records_completion(tmp_path, monkeypatch):
    from cwl_web.home_roster import advance
    from tests.test_home_roster_snapshots import Providers
    db = seeded(tmp_path)
    with db.tx() as sql:
        sql.execute("INSERT INTO roster_publications(season_id,version,revision,published_by,published_at,joining_instructions,assigned_count,unassigned_count,clans_json) VALUES(1,1,0,'42',?,'',0,0,'[]')", (NOW.isoformat(),))
        snapshots.request(sql,1,1,now=NOW)
        snapshots.save(sql,1,rows()+[{**rows()[0], 'clan_tag':'#G2Y','player_tag':'#Q2Y'}],now=NOW)
    upstream = Providers()
    upstream.home_roster_directory = AsyncMock(return_value={'status':'ok','clans':[{'tag':'#G2Y','name':'First','type':'FWA'},{'tag':'#R2Y','name':'Second','type':'FWA'}]})
    fill = AsyncMock(side_effect=[{'created':1,'added':1}, TimeoutError(), {'created':0,'added':1}])
    monkeypatch.setattr(service,'fill_clan',fill)
    monkeypatch.setattr(service.lists,'ensure_indexes',AsyncMock())
    fake_mongo = object()
    async def run():
        assert await advance({'store':db,'providers':upstream,'server_management_mongo':fake_mongo},now=NOW) is False
        restored = type(db)(db.path)
        assert await advance({'store':restored,'providers':upstream,'server_management_mongo':fake_mongo},now=NOW+timedelta(minutes=1)) is True
        assert [call.kwargs['home'] for call in fill.await_args_list] == ['#G2Y','#R2Y','#R2Y']
        with restored.read() as sql:
            state = snapshots.get(sql,1)
            assert state['return_lists_state'] == 'filled'
            assert state['return_lists_filled_at']
        assert await advance({'store':restored,'providers':upstream,'server_management_mongo':fake_mongo},now=NOW+timedelta(hours=1)) is True
        assert fill.await_count == 3
    asyncio.run(run())


def test_fill_and_staff_add_same_player_uses_existing_atomic_dedupe():
    async def run():
        db = mongo()
        await service.lists.ensure_indexes(db)
        active = await service.lists.save_list(db,clan_tag='#R2Y',clan_name='Home',players=[],saved_by=1,section='FWA',cwl_season='2026-12')
        async def staff_add():
            try:
                await service.lists.add_player(db,'#R2Y',player(),expected_list_id=active['_id'],section='FWA')
            except service.lists.PlayerAlreadyListedError:
                pass
        await asyncio.gather(service.fill_clan(db,home='#R2Y',name='Home',players=[player()],saved_by=1,cycle='2026-12',season_id=1),staff_add())
        final = await service.lists.get_active(db,'#R2Y',section='FWA')
        assert [p['tag'] for p in final['players']] == ['#P2Y']
    asyncio.run(run())


def saved_fill_job(store):
    with store.tx() as db:
        db.execute("INSERT INTO roster_publications(season_id,version,revision,published_by,published_at,joining_instructions,assigned_count,unassigned_count,clans_json) VALUES(1,1,0,'42',?,'',0,0,'[]')", (NOW.isoformat(),))
        snapshots.request(db,1,1,now=NOW)
        snapshots.save(db,1,rows(),now=NOW)


def test_old_pending_season_is_neither_claimed_nor_written(tmp_path, monkeypatch):
    from cwl_web.home_roster import advance
    from tests.test_home_roster_snapshots import Providers
    store=seeded(tmp_path)
    saved_fill_job(store)
    with store.tx() as db:
        db.execute('UPDATE member_season SET season_id=2,revision=revision+1 WHERE id=1')
        assert snapshots.fill_due(db,now=NOW)==[]
        assert snapshots.claim_fill(db,1,now=NOW) is None
    fill=AsyncMock()
    monkeypatch.setattr(service,'fill_clan',fill)
    assert asyncio.run(advance({'store':store,'providers':Providers(),'server_management_mongo':mongo()},now=NOW))
    fill.assert_not_awaited()
    with store.read() as db:
        assert snapshots.get(db,1)['return_lists_attempts']==0


def test_member_season_switch_during_link_lookup_blocks_list_writes(tmp_path):
    from cwl_web.home_roster import advance
    from tests.test_home_roster_snapshots import Providers
    store=seeded(tmp_path)
    saved_fill_job(store)
    class SwitchingProviders(Providers):
        async def home_roster_links(self,tags):
            with store.tx() as db:
                db.execute('UPDATE member_season SET season_id=2,revision=revision+1 WHERE id=1')
            return await super().home_roster_links(tags)
    target=mongo()
    assert asyncio.run(advance({'store':store,'providers':SwitchingProviders(),'server_management_mongo':target},now=NOW)) is False
    assert target.lazy_cwl_lists.documents=={}
    with store.read() as db:
        assert snapshots.get(db,1)['return_lists_filled_at'] is None
        assert snapshots.get(db,2) is None


def test_member_season_guard_rechecked_after_mongo_read_before_mutation(tmp_path,monkeypatch):
    store=seeded(tmp_path)
    saved_fill_job(store)
    with store.tx() as db:
        claim=snapshots.claim_fill(db,1,now=NOW)
    target=mongo()
    original=service.lists.get_active
    async def switch(*args,**kwargs):
        active=await original(*args,**kwargs)
        with store.tx() as db:
            db.execute('UPDATE member_season SET season_id=2 WHERE id=1')
        return active
    monkeypatch.setattr(service.lists,'get_active',switch)
    def current():
        with store.read() as db:
            return snapshots.fill_current(db,1,claim['return_lists_attempts'])
    import pytest
    with pytest.raises(service.lists.StaleListError):
        asyncio.run(service.fill_clan(target,home='#R2Y',name='Home',players=[player()],saved_by=42,cycle='2026-12',season_id=1,before_write=current))
    assert target.lazy_cwl_lists.documents=={}


def test_mongo_success_before_sql_receipt_failure_recovers_original_counts(tmp_path,monkeypatch):
    from cwl_web.home_roster import advance
    from tests.test_home_roster_snapshots import Providers
    import json
    store=seeded(tmp_path)
    saved_fill_job(store)
    target=mongo()
    original=snapshots.fill_progress
    calls=0
    def lost_receipt(*args,**kwargs):
        nonlocal calls
        calls+=1
        if calls==1:
            raise RuntimeError('simulated lost SQLite mirror')
        return original(*args,**kwargs)
    monkeypatch.setattr(snapshots,'fill_progress',lost_receipt)
    async def run():
        assert await advance({'store':store,'providers':Providers(),'server_management_mongo':target},now=NOW) is False
        active=await service.lists.get_active(target,'#R2Y',section='FWA')
        assert active['home_snapshot_fills']['1']=={'created':1,'added':1,'complete':True}
        assert await advance({'store':store,'providers':Providers(),'server_management_mongo':target},now=NOW+timedelta(minutes=1))
        assert len(target.lazy_cwl_lists.documents)==1
        with store.read() as db:
            assert json.loads(snapshots.get(db,1)['return_lists_progress'])=={'#R2Y':{'created':1,'added':1}}
    asyncio.run(run())


def test_increment_survives_failure_after_atomic_player_write(monkeypatch):
    async def run():
        target=mongo()
        await service.lists.save_list(target,clan_tag='#R2Y',clan_name='Home',players=[],saved_by=42,section='FWA',cwl_season='2026-12')
        original=target.lazy_cwl_lists.find_one_and_update
        failed=False
        async def unconfirmed(query,update,**kwargs):
            nonlocal failed
            result=await original(query,update,**kwargs)
            if '$push' in update and not failed:
                failed=True
                raise TimeoutError('acknowledgment lost after committed push and counter')
            return result
        monkeypatch.setattr(target.lazy_cwl_lists,'find_one_and_update',unconfirmed)
        import pytest
        with pytest.raises(TimeoutError):
            await service.fill_clan(target,home='#R2Y',name='Home',players=[player(),player('#Q2Y')],saved_by=42,cycle='2026-12',season_id=1)
        result=await service.fill_clan(target,home='#R2Y',name='Home',players=[player(),player('#Q2Y')],saved_by=42,cycle='2026-12',season_id=1)
        assert result=={'created':0,'added':2}
        active=await service.lists.get_active(target,'#R2Y',section='FWA')
        assert len(active['players'])==2
        assert active['home_snapshot_fills']['1']['complete'] is True
    asyncio.run(run())


def test_completed_mongo_receipt_does_not_refill_staff_successor():
    async def run():
        target=mongo()
        await service.fill_clan(target,home='#R2Y',name='Home',players=[player()],saved_by=42,cycle='2026-12',season_id=1)
        active=await service.lists.get_active(target,'#R2Y',section='FWA')
        target.lazy_cwl_lists.documents[active['_id']]['status']='finished'
        successor=await service.lists.save_list(target,clan_tag='#R2Y',clan_name='New staff list',players=[],saved_by=99,section='FWA',cwl_season='2026-12')
        result=await service.fill_clan(target,home='#R2Y',name='Home',players=[player()],saved_by=42,cycle='2026-12',season_id=1)
        assert result=={'created':1,'added':1}
        assert (await service.lists.get_by_id(target,successor['_id']))['players']==[]
    asyncio.run(run())


def test_missing_or_wrong_unique_guard_blocks_fill_without_index_repair(monkeypatch):
    async def run():
        for metadata in ({}, {service.lists.ONE_ACTIVE_PER_CLAN_INDEX:{'key':[('clan_tag',1)],'unique':True,'partialFilterExpression':{'status':'active'}}}, {service.lists.ONE_ACTIVE_PER_CLAN_INDEX:{'key':[('section',1),('clan_tag',1)],'unique':False,'partialFilterExpression':{'status':'active'}}}, {service.lists.ONE_ACTIVE_PER_CLAN_INDEX:{'key':[('section',1),('clan_tag',1)],'unique':True,'partialFilterExpression':{'status':{'$in':['active','finished']}}}}):
            target=mongo()
            target.lazy_cwl_lists.index_information.return_value=metadata
            index_writer=AsyncMock()
            monkeypatch.setattr(target.lazy_cwl_lists,'create_index',index_writer)
            import pytest
            with pytest.raises(RuntimeError,match='uniqueness guard'):
                await service.fill_clan(target,home='#R2Y',name='Home',players=[player()],saved_by=42,cycle='2026-12',season_id=1)
            assert target.lazy_cwl_lists.documents=={}
            index_writer.assert_not_awaited()
    asyncio.run(run())


def test_missing_unique_guard_leaves_job_retryable(tmp_path):
    from cwl_web.home_roster import advance
    from tests.test_home_roster_snapshots import Providers
    store=seeded(tmp_path)
    saved_fill_job(store)
    target=mongo()
    target.lazy_cwl_lists.index_information.return_value={}
    assert asyncio.run(advance({'store':store,'providers':Providers(),'server_management_mongo':target},now=NOW)) is False
    with store.read() as db:
        row=snapshots.get(db,1)
        assert row['return_lists_state']=='pending'
        assert row['return_lists_error']=='RuntimeError'
        assert row['return_lists_next_at']>NOW.isoformat()
    assert target.lazy_cwl_lists.documents=={}


def test_pointer_writer_waits_for_inflight_mongo_command(tmp_path,monkeypatch):
    from cwl_web.home_roster import advance
    from tests.test_home_roster_snapshots import Providers
    store=seeded(tmp_path)
    saved_fill_job(store)
    target=mongo()
    # An existing empty list requires begin, add and complete commands.
    async def run():
        await service.lists.save_list(target,clan_tag='#R2Y',clan_name='Home',players=[],saved_by=42,section='FWA',cwl_season='2026-12')
        original=target.lazy_cwl_lists.find_one_and_update
        entered=asyncio.Event()
        release=asyncio.Event()
        writes=[]
        async def blocked(query,update,**kwargs):
            if '$push' in update:
                entered.set()
                await release.wait()
                assert store.member_season()['season_id']==1
            writes.append(store.member_season()['season_id'])
            return await original(query,update,**kwargs)
        monkeypatch.setattr(target.lazy_cwl_lists,'find_one_and_update',blocked)
        fill=asyncio.create_task(advance({'store':store,'providers':Providers(),'server_management_mongo':target},now=NOW))
        await entered.wait()
        switch=asyncio.create_task(store.run_writer(lambda:store.set_member_season(2,0,'42')))
        await asyncio.sleep(0.02)
        assert not switch.done()
        assert store.member_season()['season_id']==1
        release.set()
        await switch
        await fill
        assert store.member_season()['season_id']==2
        final=await service.lists.get_active(target,'#R2Y',section='FWA')
        assert [p['tag'] for p in final['players']]==['#P2Y']
        assert writes and all(season==1 for season in writes)
        count=len(writes)
        await advance({'store':store,'providers':Providers(),'server_management_mongo':target},now=NOW+timedelta(minutes=2))
        assert len(writes)==count
    asyncio.run(run())


def test_cancelled_pointer_guard_waiter_releases_its_eventual_lock(tmp_path):
    store=seeded(tmp_path)
    async def run():
        entered=asyncio.Event()
        release=asyncio.Event()
        async def holder():
            async with store.member_season_guard():
                entered.set()
                await release.wait()
        async def waiter():
            async with store.member_season_guard():
                raise AssertionError('cancelled waiter entered the body')
        held=asyncio.create_task(holder())
        await entered.wait()
        pending=asyncio.create_task(waiter())
        await asyncio.sleep(0.01)
        pending.cancel()
        await asyncio.sleep(0.01)
        pending.cancel()
        release.set()
        await held
        import pytest
        with pytest.raises(asyncio.CancelledError):
            await pending
        async with asyncio.timeout(1):
            async with store.member_season_guard():
                pass
    asyncio.run(run())


def test_readied_unique_guard_resolves_two_competing_background_creates(monkeypatch):
    async def run():
        target=mongo()
        original=target.lazy_cwl_lists.insert_one
        both_ready=asyncio.Event()
        arrivals=0
        async def simultaneous(document):
            nonlocal arrivals
            arrivals+=1
            if arrivals==2:
                both_ready.set()
            await both_ready.wait()
            return await original(document)
        monkeypatch.setattr(target.lazy_cwl_lists,'insert_one',simultaneous)
        async def fill():
            return await service.fill_clan(target,home='#R2Y',name='Home',players=[player()],saved_by=42,cycle='2026-12',season_id=1)
        async with asyncio.timeout(2):
            results=await asyncio.gather(fill(),fill())
        assert results==[{'created':1,'added':1},{'created':1,'added':1}]
        assert len(target.lazy_cwl_lists.documents)==1
        active=await service.lists.get_active(target,'#R2Y',section='FWA')
        assert len(active['players'])==1
    asyncio.run(run())


def test_multiple_cancellation_drains_owner_command_before_pointer_guard_releases(tmp_path,monkeypatch):
    from cwl_web.home_roster import advance
    from tests.test_home_roster_snapshots import Providers
    store=seeded(tmp_path)
    saved_fill_job(store)
    target=mongo()
    async def run():
        entered=asyncio.Event()
        finish=asyncio.Event()
        original=target.lazy_cwl_lists.insert_one
        completed=[]
        async def paused(document):
            entered.set()
            await finish.wait()
            assert store.member_season()['season_id']==1
            result=await original(document)
            completed.append(True)
            return result
        monkeypatch.setattr(target.lazy_cwl_lists,'insert_one',paused)
        fill=asyncio.create_task(advance({'store':store,'providers':Providers(),'server_management_mongo':target},now=NOW))
        await entered.wait()
        fill.cancel()
        switch=asyncio.create_task(store.run_writer(lambda:store.set_member_season(2,0,'42')))
        await asyncio.sleep(0.02)
        fill.cancel()
        await asyncio.sleep(0.02)
        assert not fill.done() and not switch.done()
        assert not completed and store.member_season()['season_id']==1
        finish.set()
        import pytest
        with pytest.raises(asyncio.CancelledError):
            await fill
        await switch
        assert completed==[True]
        assert store.member_season()['season_id']==2
        active=await service.lists.get_active(target,'#R2Y',section='FWA')
        assert active['home_snapshot_fills']['1']=={'created':1,'added':1,'complete':True}
        async with asyncio.timeout(1):
            async with store.member_season_guard():
                pass
    asyncio.run(run())
