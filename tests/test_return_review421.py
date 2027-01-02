"""Synthetic return HTTP reviews bind counts, destinations and worker capability."""
import asyncio
import copy
import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from cwl_web import manage_return_bulk as api
from cwl_web.manage_content import fingerprint
from utils import return_bulk
from tests.test_return_bulk_api_redteam import Collection, request, setup_api


def seeded(monkeypatch, *, capable=True):
    db = setup_api(monkeypatch)
    now = time.time()
    db.bot_config.rows[api.WORKER_ID] = dict(
        _id=api.WORKER_ID, checked_at=now,
        return_recipient_review_at=now if capable else now - 30,
    )
    current = dict(_id='saved', clan_tag='#P2Y', clan_name='Funnies',
                   expires_at=datetime.now(timezone.utc) + timedelta(days=10),
                   players=[dict(tag='#Q2Y', name='Away'), dict(tag='#G2Y', name='Home')],
                   reminders=dict(enabled=False,started_at=datetime.now(timezone.utc)-timedelta(days=1)))
    item = dict(section='FWA', tag='#P2Y', name='Funnies',
                revision=fingerprint(current), active=True, reminders_enabled=False,reminders_started=True)
    items = {'FWA:#P2Y': item}
    monkeypatch.setattr(api, 'available', AsyncMock(return_value=items))
    monkeypatch.setattr(api.store, 'get_active', AsyncMock(return_value=current))
    monkeypatch.setattr(api.destinations, 'load', AsyncMock(return_value={}))
    monkeypatch.setattr(api.destinations, 'destination', AsyncMock(return_value=123))
    monkeypatch.setattr(api.destinations, 'channels', lambda _:dict(MAIN=111,FWA=123))
    db.clans = SimpleNamespace(find_one=AsyncMock(return_value=dict(type='FWA')))
    providers = SimpleNamespace(
        clan_roster=AsyncMock(return_value=dict(members=[dict(tag='#G2Y')])),
        home_roster_links=AsyncMock(return_value=[('#Q2Y', '456', True)]),
    )
    return db, current, items, providers


def preview_request(items, providers):
    value = request(dict(revision=fingerprint(dict(items=items, channels={})),
                         values=dict(clans=['FWA:#P2Y'])), operation='send')
    value.app = {'providers': providers}
    return value


def test_send_preview_is_read_only_and_binds_link_identity(monkeypatch):
    async def run():
        db, current, items, providers = seeded(monkeypatch)
        before = copy.deepcopy(db.bot_config.rows)
        reply = json.loads((await api.send_preview(preview_request(items, providers))).text)
        clan = reply['clans'][0]
        assert clan['away_count'] == 1 and clan['clan_name'] == 'Funnies'
        assert clan['destination'] == '123'
        assert clan['recipient_revision'] == return_bulk.recipient_revision(
            [dict(tag='#Q2Y', discord_id=456)])
        assert db.bot_config.rows == before
        queue = AsyncMock(return_value='queued')
        monkeypatch.setattr(return_bulk, 'queue', queue)
        values = dict(clans=['FWA:#P2Y'],send_preview={'FWA:#P2Y':clan})
        await api.run(request(dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
                                   revision=reply['revision'],values=values), operation='send'))
        child = queue.call_args.kwargs['items'][0]
        assert child['expected_recipient_revision'] == clan['recipient_revision']
        assert child['destination'] == 123
    asyncio.run(run())


@pytest.mark.parametrize('mutation', ['count','recipient','destination'])
def test_forged_or_stale_send_review_never_queues(monkeypatch, mutation):
    async def run():
        db, current, items, providers = seeded(monkeypatch)
        reply=json.loads((await api.send_preview(preview_request(items,providers))).text)
        clan=reply['clans'][0]
        if mutation=='count': clan['away_count']=2
        if mutation=='recipient': clan['recipient_revision']='0'*64
        if mutation=='destination':
            monkeypatch.setattr(api.destinations,'load',AsyncMock(return_value={'fwa_channel_id':124}))
        queue=AsyncMock()
        monkeypatch.setattr(return_bulk,'queue',queue)
        with pytest.raises(web.HTTPConflict):
            await api.run(request(dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
                                       revision=reply['revision'],
                                       values=dict(clans=['FWA:#P2Y'],send_preview={'FWA:#P2Y':clan})),operation='send'))
        queue.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('source', ['clash','links'])
def test_preview_failure_never_queues_or_invents_zero(monkeypatch,source):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        lookup=providers.clan_roster if source=='clash' else providers.home_roster_links
        lookup.side_effect=TimeoutError()
        before=copy.deepcopy(db.bot_config.rows)
        with pytest.raises(web.HTTPServiceUnavailable):
            await api.send_preview(preview_request(items,providers))
        assert db.bot_config.rows==before
    asyncio.run(run())


def test_old_worker_allows_legacy_send_and_rejects_reviewed_send(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch,capable=False)
        with pytest.raises(web.HTTPServiceUnavailable):
            await api.send_preview(preview_request(items,providers))
        providers.clan_roster.assert_not_awaited()
        revision=fingerprint(dict(items=items,channels={}))
        base=dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',revision=revision,
                  values=dict(clans=['FWA:#P2Y']))
        await api.run(request(base,operation='send'))
        children=[row for row in db.bot_config.rows.values() if row.get('parent_id')]
        assert len(children)==1 and 'expected_recipient_revision' not in children[0]['values']
        assert not await api.recipient_review_available(db)
        row=db.bot_config.rows[api.WORKER_ID]
        row['return_recipient_review_at']=row['checked_at']
        assert await api.recipient_review_available(db)
        row['checked_at']+=1
        assert not await api.recipient_review_available(db)
    asyncio.run(run())


def test_worker_non_sending_error_is_retryable_and_send_error_stays_uncertain(monkeypatch):
    async def run():
        from extensions.commands.fwa import lazy_cwl_service as service
        from utils import manage_web_worker as worker
        current=dict(_id='saved',clan_name='Funnies')
        monkeypatch.setattr(api.store,'get_active',AsyncMock(return_value=current))
        monkeypatch.setattr(api.destinations,'destination',AsyncMock(return_value=123))
        row=dict(section='cwl_rosters',action='away',values=dict(clan_tag='#P2Y',section='FWA'),
                 revision=fingerprint(current),user_id='123')
        monkeypatch.setattr(service,'away_players',AsyncMock(side_effect=TimeoutError()))
        with pytest.raises(ValueError):
            await worker.dispatch(None,object(),row,None)
        row['action']='send'
        row['values']['destination']=123
        monkeypatch.setattr(service,'remind_now',AsyncMock(side_effect=TimeoutError()))
        with pytest.raises(RuntimeError):
            await worker.dispatch(None,object(),row,None)
    asyncio.run(run())


def test_worker_away_and_nobody_send_messages_and_resume_cas(monkeypatch):
    async def run():
        from extensions.commands.fwa import lazy_cwl_service as service
        from utils import manage_web_worker as worker
        current=dict(_id='saved',clan_name='Funnies',reminders=dict(enabled=False))
        monkeypatch.setattr(api.store,'get_active',AsyncMock(return_value=current))
        monkeypatch.setattr(api.destinations,'destination',AsyncMock(return_value=123))
        row=dict(section='cwl_rosters',action='away',values=dict(clan_tag='#P2Y',section='FWA'),
                 revision=fingerprint(current),user_id='123')
        monkeypatch.setattr(service,'away_players',AsyncMock(return_value=[dict(tag='#Q2Y',name='Away')]))
        assert (await worker.dispatch(None,object(),row,None))['message']=='Funnies: 1 away'
        row['action']='send'
        row['values'].update(destination=123,expected_recipient_revision='a'*64)
        send=AsyncMock(return_value=dict(ok=True,sent=False,away_count=0))
        monkeypatch.setattr(service,'remind_now',send)
        assert (await worker.dispatch(None,object(),row,None))['message']=='Nobody away. Nothing sent.'
        assert send.call_args.kwargs['expected_recipient_revision']=='a'*64
        row['action']='resume'
        setter=AsyncMock(return_value=dict(ok=True))
        monkeypatch.setattr(service,'set_reminders',setter)
        await worker.dispatch(None,object(),row,None)
        assert setter.call_args.kwargs['expected_reminders']==current['reminders']
    asyncio.run(run())


def test_pause_receipt_remembers_already_paused_clans(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        body=dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
                  revision=fingerprint(dict(items=items,channels={})),values=dict(clans=['FWA:#P2Y']))
        await api.run(request(body,operation='pause'))
        parent=next(row for row in db.bot_config.rows.values() if row.get('kind')==return_bulk.BATCH_KIND)
        assert parent['items'][0]['paused_before_group_pause'] is True
        response=await api.page(request({},operation='resume'))
        doc=json.loads(response.text)
        assert doc['fields'][0]['options'][0]['paused_before_group_pause'] is True
        assert 'seven-day' not in response.text
    asyncio.run(run())


def test_single_preview_and_send_bind_the_same_recipient_review(monkeypatch):
    async def run():
        from contextlib import asynccontextmanager
        from cwl_web import manage_returns as single
        db,current,items,providers=seeded(monkeypatch)
        @asynccontextmanager
        async def mongo(_): yield db
        monkeypatch.setattr(single,'mongo',mongo)
        monkeypatch.setattr(single,'require_manage',AsyncMock())
        single_request=request(dict(revision=fingerprint(current)),pool='FWA',tag='#P2Y')
        single_request.app={'providers':providers}
        reply=json.loads((await single.send_preview(single_request)).text)
        queued=AsyncMock()
        monkeypatch.setattr(single,'queue_action',queued)
        values=dict(send_preview={'FWA:#P2Y':reply['clans'][0]})
        await single.action(request(dict(revision=fingerprint(current),values=values),
                                    pool='FWA',tag='#P2Y',action='send'))
        payload=queued.call_args.args[3]
        assert payload['expected_recipient_revision']==reply['clans'][0]['recipient_revision']
        assert payload['destination']==123 and 'send_preview' not in payload
        assert queued.call_args.args[2] == 'send_reviewed'
    asyncio.run(run())


def test_preview_rejects_expired_list_and_changed_destination(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        current['expires_at']=datetime.now(timezone.utc)-timedelta(seconds=1)
        items['FWA:#P2Y']['revision']=fingerprint(current)
        with pytest.raises(web.HTTPConflict):
            await api.send_preview(preview_request(items,providers))
        providers.clan_roster.assert_not_awaited()
        current['expires_at']=datetime.now(timezone.utc)+timedelta(days=1)
        items['FWA:#P2Y']['revision']=fingerprint(current)
        monkeypatch.setattr(api.destinations,'load',AsyncMock(side_effect=[{}, {'fwa_channel_id':124}]))
        with pytest.raises(web.HTTPConflict):
            await api.send_preview(preview_request(items,providers))
    asyncio.run(run())


def test_recipient_revision_normalizes_and_rejects_invalid_or_duplicate_accounts():
    assert return_bulk.recipient_revision([dict(tag='q2y',discord_id=456)]) == return_bulk.recipient_revision(
        [dict(tag='#Q2Y',discord_id='456')])
    for rows in ([dict(tag='garbage',discord_id=None)],
                 [dict(tag='#Q2Y'),dict(tag='Q2Y')],
                 [dict(tag='#Q2Y',discord_id='@everyone')]):
        with pytest.raises(ValueError):
            return_bulk.recipient_revision(rows)



def test_nobody_away_bulk_result_uses_actual_outcome():
    result = return_bulk.summary(dict(items=[1]), [
        dict(status='done',clan_name='Funnies',values=dict(clan_tag='#P2Y'),
             message='Nobody away. Nothing sent.')])
    assert result['result']['details'] == 'Funnies: Nobody away. Nothing sent.'



def test_reviewed_queue_uses_distinct_internal_action():
    async def run():
        db=SimpleNamespace(bot_config=Collection())
        item=dict(section='FWA',tag='#P2Y',revision='r',name='Funnies',
                  destination=123,expected_recipient_revision='a'*64)
        parent=await return_bulk.queue(db,user_id='123',guild_id=1,request_id='unique',
                                      operation='send',items=[item])
        assert db.bot_config.rows[parent]['operation']=='send'
        child=db.bot_config.rows[parent+':0']
        assert child['action']=='send_reviewed'
        assert child['values']['expected_recipient_revision']=='a'*64
    asyncio.run(run())


def test_current_worker_requires_target_revision_for_reviewed_action(monkeypatch):
    async def run():
        from utils import manage_web_worker as worker
        getter=AsyncMock()
        monkeypatch.setattr(api.store,'get_active',getter)
        row=dict(section='cwl_rosters',action='send_reviewed',values={})
        with pytest.raises(ValueError,match='Review the away players'):
            await worker.dispatch(None,object(),row,None)
        getter.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('operation',['start','schedule'])
@pytest.mark.parametrize('capable',[False,True])
def test_expiry_window_actions_require_current_worker(monkeypatch,operation,capable):
    async def run():
        db,current,items,providers=seeded(monkeypatch,capable=capable)
        values=dict(clans=['FWA:#P2Y'])
        if operation=='schedule':
            now=datetime.now(timezone.utc)
            values.update(schedule_start=now.isoformat(),schedule_end=current['expires_at'].isoformat())
        body=dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
                  revision=fingerprint(dict(items=items,channels={})),values=values)
        if not capable:
            with pytest.raises(web.HTTPServiceUnavailable) as stopped:
                await api.run(request(body,operation=operation))
            assert 'WU Wizard update' in stopped.value.text
            assert not any(x.get('parent_id') for x in db.bot_config.rows.values())
        else:
            await api.run(request(body,operation=operation))
            child=next(x for x in db.bot_config.rows.values() if x.get('parent_id'))
            assert child['action']==operation+'_expiry'
            if operation=='schedule':
                assert child['values']['schedule_end']==current['expires_at'].isoformat()
        doc=json.loads((await api.page(request({},operation=operation))).text)
        assert doc['return_expiry_window_available'] is capable
    asyncio.run(run())


@pytest.mark.parametrize('action',['start_expiry','schedule_expiry'])
def test_expiry_internal_actions_use_existing_guarded_service(monkeypatch,action):
    async def run():
        from utils import manage_web_worker as worker
        from extensions.commands.fwa import lazy_cwl_service as service
        now=datetime.now(timezone.utc)
        expiry=now+timedelta(days=13)
        current=dict(_id='saved',expires_at=expiry,reminders=dict(enabled=False))
        monkeypatch.setattr(api.store,'get_active',AsyncMock(return_value=current))
        setter=AsyncMock(return_value=dict(ok=True))
        monkeypatch.setattr(service,'set_reminders',setter)
        row=dict(section='cwl_rosters',action=action,user_id='123',revision=fingerprint(current),
                 values=dict(clan_tag='#P2Y',section='FWA',every_minutes=60,
                             schedule_start=now.isoformat(),schedule_end=expiry.isoformat()))
        await worker.dispatch(None,object(),row,None)
        assert setter.call_args.kwargs['expected_reminders']==current['reminders']
        if action=='schedule_expiry':
            assert setter.call_args.kwargs['schedule']['end']==expiry.isoformat()
        else:assert setter.call_args.kwargs['start_now'] is True
    asyncio.run(run())



@pytest.mark.parametrize('action',['start_expiry','schedule_expiry','send_reviewed'])
def test_internal_actions_cannot_bypass_single_http_capability_guard(monkeypatch,action):
    async def run():
        from cwl_web import manage_returns as single
        monkeypatch.setattr(single,'require_manage',AsyncMock())
        queue=AsyncMock()
        monkeypatch.setattr(single,'queue_action',queue)
        with pytest.raises(web.HTTPBadRequest):
            await single.action(request(dict(values={}),action=action,pool='FWA',tag='#P2Y'))
        queue.assert_not_awaited()
    asyncio.run(run())



def test_group_pause_marks_previously_started_paused_only(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        rows = {
            'FWA:#P2Y':dict(items['FWA:#P2Y'],reminders_enabled=True,reminders_started=True,name='Running'),
            'FWA:#Q2Y':dict(items['FWA:#P2Y'],tag='#Q2Y',reminders_enabled=False,reminders_started=True,name='Previously paused'),
            'FWA:#G2Y':dict(items['FWA:#P2Y'],tag='#G2Y',reminders_enabled=False,reminders_started=False,name='Never started'),
        }
        monkeypatch.setattr(api,'available',AsyncMock(return_value=rows))
        body=dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
                  revision=fingerprint(dict(items=rows,channels={})),values=dict(clans=list(rows)))
        await api.run(request(body,operation='pause'))
        parent=next(row for row in db.bot_config.rows.values() if row.get('kind')==return_bulk.BATCH_KIND)
        assert {row['name']:row['paused_before_group_pause'] for row in parent['items']} == {
            'Running':False,'Previously paused':True,'Never started':False}
        assert {row['name']:row['reminders_started'] for row in parent['items']} == {
            'Running':True,'Previously paused':True,'Never started':False}
        doc=json.loads((await api.page(request({},operation='resume'))).text)
        marked=[row['value'] for row in doc['fields'][0]['options'] if row['paused_before_group_pause']]
        assert marked==['FWA:#Q2Y']
        # Historical receipts without start evidence remain readable without inventing a paused history.
        parent['items'][1].pop('reminders_started')
        historical=json.loads((await api.page(request({},operation='resume'))).text)
        assert not any(row['paused_before_group_pause'] for row in historical['fields'][0]['options'])
    asyncio.run(run())


def test_available_preserves_schedule_start_evidence(monkeypatch):
    async def run():
        db=SimpleNamespace(clans=SimpleNamespace(
            find_one=AsyncMock(return_value=dict(type='FWA')),
            find=lambda _:type('Cursor',(),{'to_list':AsyncMock(return_value=[])})()))
        now=datetime.now(timezone.utc)
        docs=[
            dict(clan_tag='#P2Y',reminders=dict(enabled=True,started_at=now)),
            dict(clan_tag='#Q2Y',reminders=dict(enabled=False,started_at=now)),
            dict(clan_tag='#G2Y',reminders=dict(enabled=False,started_at=None,last_sent_at=now)),
            dict(clan_tag='#R2Y',reminders=dict(enabled=False,schedule_start_at=now)),
        ]
        monkeypatch.setattr(api.store,'list_active',AsyncMock(side_effect=[[],docs]))
        rows=await api.available(db)
        assert [rows['FWA:'+doc['clan_tag']]['reminders_started'] for doc in docs]==[True,True,False,True]
    asyncio.run(run())


@pytest.mark.parametrize('count',[51,53])
def test_large_away_list_preview_to_queue(monkeypatch,count):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        alphabet='0289PYLQGRJCUV'
        current['players']=[dict(tag='#PY'+alphabet[i//14]+alphabet[i%14]+'8',name='Player') for i in range(count)]
        items['FWA:#P2Y'].update(revision=fingerprint(current),saved_player_count=count)
        providers.clan_roster.return_value={'members':[]}
        providers.home_roster_links.return_value=[]
        result=json.loads((await api.send_preview(preview_request(items,providers))).text)
        preview=result['clans'][0]
        assert preview['away_count']==count
        await api.run(request(dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
                                  revision=result['revision'],
                                  values=dict(clans=list(items),send_preview={'FWA:#P2Y':preview})),operation='send'))
        child=next(x for x in db.bot_config.rows.values() if x.get('parent_id'))
        assert child['action']=='send_reviewed'
        assert child['values']['expected_recipient_revision']==preview['recipient_revision']
    asyncio.run(run())


def test_selected_reviews_limit_four_and_keep_order(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        keys=['FWA:#'+tag for tag in ['P2Y','Q2Y','G2Y','R2Y','J2Y','C2Y','V2Y']]
        rows={key:dict(items['FWA:#P2Y'],tag=key.split(':')[1]) for key in keys}
        monkeypatch.setattr(api,'available',AsyncMock(return_value=rows))
        active=0;maximum=0
        async def preview(request,db,item,current):
            nonlocal active,maximum
            active+=1;maximum=max(maximum,active)
            await asyncio.sleep(.01 if item['tag']=='#P2Y' else .001)
            active-=1
            return {'key':'FWA:'+item['tag']}
        monkeypatch.setattr(api,'preview_clan',preview)
        req=request(dict(revision=fingerprint(dict(items=rows,channels={})),values=dict(clans=keys)))
        req.app={'providers':providers}
        result=json.loads((await api.send_preview(req)).text)
        assert maximum==4
        assert [row['key'] for row in result['clans']]==keys
    asyncio.run(run())


def test_all_home_send_rejected_and_mixed_home_child_never_dispatched(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        providers.clan_roster.return_value={'members':current['players']}
        reply=json.loads((await api.send_preview(preview_request(items,providers))).text)
        body=dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',revision=reply['revision'],
                  values=dict(clans=list(items),send_preview={'FWA:#P2Y':reply['clans'][0]}))
        with pytest.raises(web.HTTPBadRequest):
            await api.run(request(body,operation='send'))
        assert not any(x.get('parent_id') for x in db.bot_config.rows.values())
        home=dict(section='FWA',tag='#P2Y',name='Home',revision='r',nobody_away=True)
        away=dict(section='FWA',tag='#Q2Y',name='Away',revision='r',expected_recipient_revision='a'*64)
        key=await return_bulk.queue(db,user_id='123',guild_id=1,request_id='mixed',operation='send',items=[home,away])
        assert db.bot_config.rows[key+':0']['status']=='done'
        assert db.bot_config.rows[key+':1']['status']=='pending'
    asyncio.run(run())






def test_preview_waits_for_other_selected_reads_before_reporting_failure(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        keys=['FWA:#P2Y','FWA:#Q2Y']
        rows={key:dict(items['FWA:#P2Y'],tag=key.split(':')[1]) for key in keys}
        monkeypatch.setattr(api,'available',AsyncMock(return_value=rows))
        finished=[]
        async def preview(request,db,item,current):
            if item['tag']=='#P2Y':
                raise web.HTTPServiceUnavailable()
            await asyncio.sleep(.01)
            finished.append(item['tag'])
            return {}
        monkeypatch.setattr(api,'preview_clan',preview)
        req=request(dict(revision=fingerprint(dict(items=rows,channels={})),values=dict(clans=keys)))
        req.app={'providers':providers}
        with pytest.raises(web.HTTPServiceUnavailable):
            await api.send_preview(req)
        assert finished==['#Q2Y']
    asyncio.run(run())


def test_failed_send_retry_uses_new_review_after_real_saved_result(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        current.update(status='active',section='FWA')
        stable=return_bulk.retry_list_revision(current)
        old_revision=fingerprint(current)
        from utils import lazy_cwl_store as store
        from tests.test_lazy_cwl_service import _fake_mongo
        persisted=dict(current,status='active',section='FWA')
        saved_db=_fake_mongo([persisted])
        await store.record_reminder_result(saved_db,current['_id'],result='failed',reason='Clash',
                                          now=datetime.now(timezone.utc))
        current.update(await store.get_by_id(saved_db,current['_id']))
        parent=dict(_id='batch',kind=return_bulk.BATCH_KIND,user_id='123',operation='send',minutes=60,items=[1])
        db.bot_config.rows['batch']=parent
        db.bot_config.rows['child']=dict(_id='child',parent_id='batch',status='failed',clan_name='Funnies',
            revision=old_revision,values=dict(section='FWA',clan_tag='#P2Y',destination=123,
            retry_list_revision=stable,expected_recipient_revision='0'*64))
        rows=await return_bulk.children(db,parent)
        req=request(dict(revision=fingerprint(rows)),batch_id='batch');req.app={'providers':providers}
        preview=json.loads((await api.retry_preview(req)).text)
        assert preview['clans'][0]['away_count']==1
        body=dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',revision=fingerprint(rows),
                  values=dict(send_preview={'FWA:#P2Y':preview['clans'][0]}))
        await api.retry(request(body,batch_id='batch'))
        child=next(row for row in db.bot_config.rows.values() if row.get('parent_id') and row['parent_id']!='batch')
        assert child['revision']==fingerprint(current)
        assert child['values']['expected_recipient_revision']==preview['clans'][0]['recipient_revision']
        assert child['values']['expected_recipient_revision']!='0'*64
    asyncio.run(run())


def test_shared_revision_keeps_result_fields_and_resume_keeps_each_frequency(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        before=fingerprint(current)
        current['reminders']['last_result']='failed'
        assert fingerprint(current)!=before
        rows={'FWA:#P2Y':dict(items['FWA:#P2Y'],every_minutes=30),
              'FWA:#Q2Y':dict(items['FWA:#P2Y'],tag='#Q2Y',every_minutes=120)}
        monkeypatch.setattr(api,'available',AsyncMock(return_value=rows))
        await api.run(request(dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
            revision=fingerprint(dict(items=rows,channels={})),values=dict(clans=list(rows),every_minutes='keep')),operation='resume'))
        children=[r for r in db.bot_config.rows.values() if r.get('parent_id')]
        assert [r['values']['every_minutes'] for r in children]==[30,120]
        doc=json.loads((await api.page(request({},operation='resume'))).text)
        field=next(f for f in doc['fields'] if f['key']=='every_minutes')
        assert field['value']=='keep'
        assert field['options'][0]['value']=='keep'
    asyncio.run(run())


@pytest.mark.parametrize('action',['start','resume','schedule'])
def test_known_refused_window_action_is_failed_before_send(monkeypatch,action):
    async def run():
        from utils import manage_web_worker as worker
        from extensions.commands.fwa import lazy_cwl_service as service
        db,current,items,providers=seeded(monkeypatch)
        setter=AsyncMock(side_effect=service.ReminderPreflightError('Saved end is invalid.','Channel'))
        monkeypatch.setattr(service,'set_reminders',setter)
        now=datetime.now(timezone.utc)
        row=dict(section='cwl_rosters',action=action,user_id='123',revision=fingerprint(current),
                 values=dict(section='FWA',clan_tag='#P2Y',every_minutes=60,
                             schedule_start=now.isoformat(),schedule_end=current['expires_at'].isoformat()))
        with pytest.raises(ValueError):
            await worker.dispatch(None,db,row,None)
        setter.assert_awaited_once()
    asyncio.run(run())


def test_two_tabs_with_different_fresh_retry_targets_share_one_batch(monkeypatch):
    async def run():
        db,current,items,providers=seeded(monkeypatch)
        original=dict(_id='batch',kind=return_bulk.BATCH_KIND,user_id='123',operation='send',minutes=60,items=[1])
        db.bot_config.rows['batch']=original
        db.bot_config.rows['child']=dict(_id='child',parent_id='batch',status='failed',clan_name='Funnies',
            revision=fingerprint(current),values=dict(section='FWA',clan_tag='#P2Y',destination=123,
            retry_list_revision=return_bulk.retry_list_revision(current)))
        rows=await return_bulk.children(db,original)
        revision=fingerprint(rows)
        item=dict(section='FWA',tag='#P2Y',revision=fingerprint(current))
        first=dict(away_count=1,recipient_revision='a'*64,
                   review_token=return_bulk.send_review_token(item,123,'a'*64,1))
        second=dict(away_count=2,recipient_revision='b'*64,
                    review_token=return_bulk.send_review_token(item,123,'b'*64,2))
        body=lambda preview,rid:dict(request_id=rid,revision=revision,values=dict(send_preview={'FWA:#P2Y':preview}))
        original_queue=return_bulk.queue
        both=asyncio.Event()
        arrived=0
        async def simultaneous_queue(*args,**kwargs):
            nonlocal arrived
            arrived+=1
            if arrived==2:both.set()
            await both.wait()
            return await original_queue(*args,**kwargs)
        monkeypatch.setattr(return_bulk,'queue',simultaneous_queue)
        one,concurrent=await asyncio.gather(
            api.retry(request(body(first,'5529ece3-9d38-4c0f-9c80-92b5c1e63456'),batch_id='batch')),
            api.retry(request(body(second,'171170c3-349b-4b96-a2e4-0cc594819dd3'),batch_id='batch')))
        assert one.text==concurrent.text
        monkeypatch.setattr(return_bulk,'queue',original_queue)
        first_parent=next(r for r in db.bot_config.rows.values() if r.get('retry_of')=='batch')
        chosen=first_parent['items'][0]['expected_recipient_revision']
        # A manifest interrupted before release must recover its original recipients.
        first_parent['state']='building'
        two=await api.retry(request(body(second,'171170c3-349b-4b96-a2e4-0cc594819dd3'),batch_id='batch'))
        assert one.text==two.text
        retry_parents=[r for r in db.bot_config.rows.values() if r.get('retry_of')=='batch']
        assert len(retry_parents)==1
        retry_children=[r for r in db.bot_config.rows.values() if r.get('parent_id')==first_parent['_id']]
        assert len(retry_children)==1
        assert retry_children[0]['values']['expected_recipient_revision']==chosen
        assert first_parent['state']=='queued'
        retry_children[0]['status']='done'
        again=await api.retry(request(body(second,'171170c3-349b-4b96-a2e4-0cc594819dd3'),batch_id='batch'))
        assert again.text==one.text
        assert retry_children[0]['status']=='done'
    asyncio.run(run())


@pytest.mark.parametrize('operation,selected',[('resume',30),('resume',60),('resume',120),
                                              ('resume','keep'),('start',30),('start',120)])
def test_real_available_cadences_obey_explicit_or_keep_and_retry(monkeypatch,operation,selected):
    async def run():
        actual_available=api.available
        db,current,items,providers=seeded(monkeypatch)
        from tests.test_return_bulk_api_redteam import Cursor
        docs=[dict(current,clan_tag=tag,clan_name='Clan '+tag,
                   _id='saved'+tag,reminders=dict(current['reminders'],every_minutes=rate))
              for tag,rate in [('#P2Y',60),('#Q2Y',30),('#G2Y',120)]]
        db.clans.find=lambda _:Cursor([])
        monkeypatch.setattr(api.store,'list_active',AsyncMock(side_effect=lambda db,section:docs if section=='FWA' else []))
        monkeypatch.setattr(api,'available',actual_available)
        monkeypatch.setattr(api.store,'get_active',AsyncMock(side_effect=lambda db,tag,section:next(row for row in docs if row['clan_tag']==tag)))
        real_items=api.eligible(await api.available(db),operation)
        assert [item['every_minutes'] for item in real_items.values()]==[60,30,120]
        body=dict(request_id='5529ece3-9d38-4c0f-9c80-92b5c1e63456',
                  revision=fingerprint(dict(items=real_items,channels={})),
                  values=dict(clans=list(real_items),every_minutes=selected))
        response=await api.run(request(body,operation=operation))
        parent=next(row for row in db.bot_config.rows.values() if row.get('kind')==return_bulk.BATCH_KIND)
        expected=[60,30,120] if selected=='keep' else [selected]*3
        children=await return_bulk.children(db,parent)
        assert [row['values']['every_minutes'] for row in children]==expected
        assert [item.get('every_minutes') for item in parent['items']]==([60,30,120] if selected=='keep' else [None]*3)
        for row in db.bot_config.rows.values():
            if row.get('parent_id')==parent['_id']:
                row['status']='failed'
        failed=await return_bulk.children(db,parent)
        await api.retry(request(dict(request_id='171170c3-349b-4b96-a2e4-0cc594819dd3',
                                     revision=fingerprint(failed)),batch_id=parent['_id']))
        retry_parent=next(row for row in db.bot_config.rows.values() if row.get('retry_of')==parent['_id'])
        retry_children=await return_bulk.children(db,retry_parent)
        assert [row['values']['every_minutes'] for row in retry_children]==expected
        assert [item.get('every_minutes') for item in retry_parent['items']]==([60,30,120] if selected=='keep' else [None]*3)
    asyncio.run(run())
