"""Return reminder expiry, results and source checks use synthetic saved lists."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import coc
import pytest

from utils import lazy_cwl_store as store
from utils.lazy_cwl_schema import JSON_SCHEMA
from utils.return_schedule import validate_window, window_end
from utils.return_reminder_status import return_status
from extensions.commands.fwa import lazy_cwl_service as service
from test_lazy_cwl_store import _Mongo, _list_doc
from test_lazy_cwl_service import _wire, _fake_mongo, FakeBot, FakeCoc, FakeClan, FakeScheduler

JAN2 = datetime(2027, 1, 2, tzinfo=timezone.utc)
EXPIRY = datetime(2027, 1, 16, tzinfo=timezone.utc)


def test_actual_validator_allows_additional_reminder_result_fields():
    assert JSON_SCHEMA.get('additionalProperties', True) is True
    reminders = JSON_SCHEMA['properties']['reminders']
    assert reminders.get('additionalProperties', True) is True
    assert not {'last_run_at', 'last_result', 'last_error'} & set(reminders['required'])


@pytest.mark.parametrize('day', [2, 14])
def test_start_now_reaches_saved_list_expiry(day):
    now = JAN2.replace(day=day)
    doc = _list_doc('jan', expires_at=EXPIRY)
    mongo = _Mongo([doc])
    saved = asyncio.run(store.set_reminders(mongo, '#ABC', enabled=True, every_minutes=60,
                                            expected_list_id='jan', start_now=True, now=now))
    assert window_end(saved['reminders']) == EXPIRY
    assert saved['reminders']['schedule_start_at'] == now


def test_running_saved_end_survives_resume_and_explicit_edits_can_extend_and_shorten():
    old_end = JAN2 + timedelta(days=7)
    doc = _list_doc('jan', expires_at=EXPIRY)
    doc['reminders'].update(started_at=JAN2, schedule_end_at=old_end)
    mongo = _Mongo([doc])
    saved = asyncio.run(store.set_reminders(mongo, '#ABC', enabled=True, every_minutes=60,
                                            now=JAN2+timedelta(days=1), start_now=True))
    assert window_end(saved['reminders']) == old_end
    for end in (EXPIRY, JAN2+timedelta(days=3)):
        saved = asyncio.run(store.set_reminders(mongo, '#ABC', enabled=True, every_minutes=60,
            now=JAN2+timedelta(days=1), schedule={'start':JAN2.isoformat(),'end':end.isoformat()}))
        assert window_end(saved['reminders']) == end
    with pytest.raises(ValueError, match='seasonal cutoff'):
        validate_window(JAN2.isoformat(), (EXPIRY+timedelta(seconds=1)).isoformat(), doc, now=JAN2)


def test_future_season_capture_and_replace_use_selected_expiry():
    assert store.expires_at_for(JAN2, cwl_season='2027-02') == datetime(2027,2,16,tzinfo=timezone.utc)
    mongo = _Mongo()
    saved = asyncio.run(store.save_list(mongo, clan_tag='#ABC', clan_name='Funnies', players=[],
                                       saved_by=1, now=JAN2, cwl_season='2027-02'))
    assert saved['expires_at'] == datetime(2027,2,16,tzinfo=timezone.utc)
    assert saved['purge_at'] == saved['expires_at']+store.PURGE_RETENTION
    assert store.expires_at_for(JAN2, cwl_season='2026-12') == EXPIRY


def test_legacy_start_has_no_implicit_stop_and_restart_keeps_long_window(monkeypatch):
    now = datetime.now(timezone.utc)
    doc = _list_doc('long', expires_at=now+timedelta(days=6))
    doc['reminders'].update(enabled=True, every_minutes=60, started_at=now-timedelta(days=8))
    assert window_end(doc['reminders']) is None
    mongo = _fake_mongo([doc])
    schedule = FakeScheduler()
    _wire(monkeypatch,mongo=mongo,scheduler=schedule,links={})
    asyncio.run(service.restore_reminder_jobs())
    assert 'lazycwl_reminder_long' in schedule.jobs
    assert asyncio.run(store.get_by_id(mongo,'long'))['reminders']['enabled']


@pytest.mark.parametrize('expired', [False, True])
def test_manual_send_beyond_schedule_respects_hard_list_expiry(monkeypatch, expired):
    now=datetime.now(timezone.utc)
    doc=_list_doc('manual', expires_at=now+timedelta(days=-1 if expired else 2))
    doc['reminders'].update(started_at=now-timedelta(days=10), schedule_end_at=now-timedelta(days=2))
    doc['players']=[dict(tag='#P2Y',name='Fixture',town_hall=15,discord_id=1)]
    bot=FakeBot()
    mongo=_fake_mongo([doc],clans=[dict(_id='clan',tag='#ABC',role_id=1)])
    _wire(monkeypatch,mongo=mongo,coc_client=FakeCoc(clan=FakeClan('#ABC','Funnies',[])),bot=bot,links={})
    result=asyncio.run(service.remind_now('#ABC'))
    assert result['ok'] is not expired
    assert len(bot.rest.sent)==int(not expired)


@pytest.mark.parametrize('reason', ['Account links','Channel','Clash','Maintenance'])
def test_failed_run_is_saved_and_good_run_clears_attention(monkeypatch, reason):
    now=datetime.now(timezone.utc)
    doc=_list_doc('result', expires_at=now+timedelta(days=2))
    doc['reminders'].update(enabled=True,started_at=now)
    mongo=_fake_mongo([doc])
    _wire(monkeypatch,mongo=mongo,links={})
    error=service.ReminderPreflightError('Fixture source unavailable',reason)
    monkeypatch.setattr(service,'_remind_now',AsyncMock(side_effect=error))
    with pytest.raises(service.ReminderPreflightError):asyncio.run(service.remind_now('#ABC'))
    saved=asyncio.run(store.get_by_id(mongo,'result'))
    state=return_status(saved,'FWA',now=now)
    assert state['state']=='scheduled' and state['attention'] and state['last_error']==reason
    assert state['last_run_at'] and state['automatic_enabled']
    monkeypatch.setattr(service,'_remind_now',AsyncMock(return_value=dict(ok=True,sent=False)))
    asyncio.run(service.remind_now('#ABC'))
    saved=asyncio.run(store.get_by_id(mongo,'result'))
    assert saved['reminders']['last_result']=='nobody_away'
    assert saved['reminders']['last_error'] is None
    assert return_status(saved,'FWA',now=now)['label']=='Running'


def test_result_does_not_overwrite_a_later_attempt():
    doc=_list_doc('result', expires_at=EXPIRY)
    doc['reminders'].update(last_run_at=JAN2+timedelta(hours=1),last_result='sent')
    mongo=_Mongo([doc])
    asyncio.run(store.record_reminder_result(mongo,'result',result='failed',reason='Clash',now=JAN2))
    saved=asyncio.run(store.get_by_id(mongo,'result'))
    assert saved['reminders']['last_result']=='sent'


def test_recipient_change_after_review_sends_nothing(monkeypatch):
    from utils.return_bulk import recipient_revision
    now=datetime.now(timezone.utc)
    doc=_list_doc('reviewed', expires_at=now+timedelta(days=2))
    doc['players']=[dict(tag='#P2Y',name='Fixture',town_hall=15,discord_id=1)]
    bot=FakeBot()
    mongo=_fake_mongo([doc],clans=[dict(_id='clan',tag='#ABC',role_id=1)])
    _wire(monkeypatch,mongo=mongo,coc_client=FakeCoc(clan=FakeClan('#ABC','Funnies',[])),bot=bot,links={'#P2Y':'2'})
    reviewed=recipient_revision([dict(tag='#P2Y',discord_id=1)])
    result=asyncio.run(service.remind_now('#ABC',expected_recipient_revision=reviewed))
    assert result['stale'] and not bot.rest.sent


def test_expiry_during_recipient_read_blocks_all_messages(monkeypatch):
    now=datetime.now(timezone.utc)
    doc=_list_doc('deadline', expires_at=now+timedelta(days=1))
    doc['players']=[dict(tag='#P2Y',name='Fixture',town_hall=15,discord_id=1)]
    bot=FakeBot()
    mongo=_fake_mongo([doc])
    _wire(monkeypatch,mongo=mongo,bot=bot,links={})
    async def recipients(current):
        current['expires_at']=now-timedelta(seconds=1)
        return current['players']
    monkeypatch.setattr(service,'reminder_recipients',recipients)
    result=asyncio.run(service.remind_now('#ABC'))
    assert result['stale'] and not bot.rest.sent


def test_zero_recipient_run_records_nobody_away(monkeypatch):
    now=datetime.now(timezone.utc)
    doc=_list_doc('home', expires_at=now+timedelta(days=2))
    mongo=_fake_mongo([doc])
    _wire(monkeypatch,mongo=mongo,coc_client=FakeCoc(clan=FakeClan('#ABC','Funnies',[])),bot=FakeBot(),links={})
    result=asyncio.run(service.remind_now('#ABC'))
    saved=asyncio.run(store.get_by_id(mongo,'home'))
    assert result['ok'] and not result['sent']
    assert saved['reminders']['last_result']=='nobody_away'


def test_two_staff_resumes_cannot_overwrite_later_schedule():
    now=JAN2+timedelta(days=1)
    doc=_list_doc('resume',expires_at=EXPIRY)
    doc['reminders'].update(started_at=JAN2,schedule_end_at=EXPIRY,enabled=False)
    before=dict(doc['reminders'])
    mongo=_Mongo([doc])
    first=asyncio.run(store.set_reminders(mongo,'#ABC',enabled=True,every_minutes=120,
        expected_list_id='resume',expected_reminders=before,now=now))
    second=asyncio.run(store.set_reminders(mongo,'#ABC',enabled=True,every_minutes=60,
        expected_list_id='resume',expected_reminders=before,now=now))
    assert first['reminders']['every_minutes']==120 and second is None
    assert asyncio.run(store.get_by_id(mongo,'resume'))['reminders']==first['reminders']


def test_capture_source_failure_is_retryable_before_any_write(monkeypatch):
    mongo=_fake_mongo([])
    _wire(monkeypatch,mongo=mongo,coc_client=FakeCoc(),links={})
    monkeypatch.setattr(service.coc_client,'get_clan',AsyncMock(side_effect=RuntimeError('fixture Clash outage')))
    write=AsyncMock()
    monkeypatch.setattr(store,'save_list',write)
    with pytest.raises(service.ReminderPreflightError) as failure:
        asyncio.run(service.save_list('#ABC',1))
    assert failure.value.reason=='Clash'
    write.assert_not_awaited()


def test_native_controls_use_expiry_and_explicit_stop_after_a_long_start():
    from extensions.commands import lazycwl_dashboard as dashboard
    doc=_list_doc('native',expires_at=EXPIRY)
    doc['reminders'].update(enabled=True,every_minutes=60,started_at=JAN2-timedelta(days=8))
    rows=dashboard._ping_controls([doc],'token','#ABC',JAN2,123)
    text=rows[0].content
    assert 'Stops: '+dashboard._fmt_time(EXPIRY) in text
    assert '7 days' not in text
    saved_stop=JAN2+timedelta(days=3)
    doc['reminders']['schedule_end_at']=saved_stop
    rows=dashboard._ping_controls([doc],'token','#ABC',JAN2,123)
    assert 'Stops: '+dashboard._fmt_time(saved_stop) in rows[0].content


def test_expiry_after_one_chunk_is_uncertain_and_never_sends_a_second(monkeypatch):
    now=datetime.now(timezone.utc)
    class Clock(datetime):
        expired=False
        @classmethod
        def now(cls,tz=None):return now+timedelta(days=2) if cls.expired else now
    doc=_list_doc('partial',expires_at=now+timedelta(days=1))
    away=[dict(tag=f'#P{i}',name='Long fixture name '*10,discord_id=i+1) for i in range(50)]
    bot=FakeBot()
    original=bot.rest.create_message
    async def first(**kwargs):
        await original(**kwargs)
        Clock.expired=True
    bot.rest.create_message=first
    mongo=_fake_mongo([doc],clans=[dict(_id='clan',tag='#ABC',role_id=1)])
    _wire(monkeypatch,mongo=mongo,bot=bot,links={})
    monkeypatch.setattr(service,'datetime',Clock)
    with pytest.raises(service.ReminderDeliveryError):asyncio.run(service._send_reminder_message(doc,away))
    assert len(bot.rest.sent)==1
    assert not issubclass(service.ReminderDeliveryError,ValueError)


@pytest.mark.parametrize('newer_first', [False, True])
def test_concurrent_attempt_results_retain_newest_in_both_cas_orders(monkeypatch, newer_first):
    async def run():
        doc=_list_doc('race',expires_at=EXPIRY)
        mongo=_Mongo([doc])
        collection=mongo.lazy_cwl_lists
        read=collection.find_one
        write=collection.find_one_and_update
        both=asyncio.Event()
        first_written=asyncio.Event()
        reads=0
        async def simultaneous(query):
            nonlocal reads
            value=await read(query)
            reads+=1
            if reads<=2:
                if reads==2:both.set()
                await both.wait()
            return value
        async def ordered(query, update, **kwargs):
            newest=update['$set']['reminders.last_run_at']==JAN2+timedelta(hours=1)
            if newest != newer_first:await first_written.wait()
            value=await write(query,update,**kwargs)
            if newest==newer_first:first_written.set()
            return value
        monkeypatch.setattr(collection,'find_one',simultaneous)
        monkeypatch.setattr(collection,'find_one_and_update',ordered)
        await asyncio.gather(
            store.record_reminder_result(mongo,'race',result='failed',reason='Clash',now=JAN2),
            store.record_reminder_result(mongo,'race',result='sent',now=JAN2+timedelta(hours=1)))
        final=await read({'_id':'race'})
        assert final['reminders']['last_result']=='sent'
        assert final['reminders']['last_run_at']==JAN2+timedelta(hours=1)
    asyncio.run(run())


@pytest.mark.parametrize('restore', [False, True])
def test_staff_extension_wins_over_stale_expiry_disable(monkeypatch, restore):
    now=datetime.now(timezone.utc)
    doc=_list_doc('extend',expires_at=now+timedelta(days=2))
    doc['reminders'].update(enabled=True,every_minutes=60,started_at=now-timedelta(days=1),
                             schedule_end_at=now-timedelta(minutes=1))
    mongo=_fake_mongo([doc])
    scheduler=FakeScheduler()
    if not restore:scheduler.jobs['lazycwl_reminder_extend']=(None,{})
    _wire(monkeypatch,mongo=mongo,scheduler=scheduler,links={})
    original=store.set_reminders
    async def staff_extended(*args,**kwargs):
        mongo.lazy_cwl_lists.documents['extend']['reminders']['schedule_end_at']=now+timedelta(days=1)
        return await original(*args,**kwargs)
    monkeypatch.setattr(store,'set_reminders',staff_extended)
    asyncio.run(service.restore_reminder_jobs() if restore else service.reminder_job('extend'))
    current=asyncio.run(store.get_by_id(mongo,'extend'))
    assert current['reminders']['enabled']
    assert current['reminders']['schedule_end_at']==now+timedelta(days=1)
    assert 'lazycwl_reminder_extend' in scheduler.jobs
    assert 'lazycwl_reminder_extend' not in scheduler.removed


def test_staff_resume_after_disable_keeps_new_job(monkeypatch):
    now=datetime.now(timezone.utc)
    doc=_list_doc('resume-late',expires_at=now+timedelta(days=2))
    doc['reminders'].update(enabled=True,every_minutes=60,started_at=now-timedelta(days=1),
                             schedule_end_at=now-timedelta(minutes=1))
    mongo=_fake_mongo([doc])
    scheduler=FakeScheduler()
    scheduler.jobs['lazycwl_reminder_resume-late']=(None,{})
    _wire(monkeypatch,mongo=mongo,scheduler=scheduler,links={})
    original=store.get_by_id
    count=0
    async def changed_before_remove(*args,**kwargs):
        nonlocal count
        count+=1
        if count==2:
            mongo.lazy_cwl_lists.documents['resume-late']['reminders'].update(
                enabled=True,schedule_end_at=now+timedelta(days=1))
        return await original(*args,**kwargs)
    monkeypatch.setattr(store,'get_by_id',changed_before_remove)
    asyncio.run(service.reminder_job('resume-late'))
    assert 'lazycwl_reminder_resume-late' in scheduler.jobs
    assert not scheduler.removed


def test_start_january_seven_reopens_january_five_end_to_january_sixteen():
    doc=_list_doc('ended',expires_at=EXPIRY)
    doc['reminders'].update(enabled=False,every_minutes=30,started_at=JAN2,
                             schedule_end_at=JAN2.replace(day=5))
    mongo=_Mongo([doc])
    saved=asyncio.run(store.set_reminders(mongo,'#ABC',enabled=True,every_minutes=None,
        start_now=True,expected_reminders=doc['reminders'],now=JAN2.replace(day=7)))
    assert saved['reminders']['schedule_start_at']==JAN2.replace(day=7)
    assert saved['reminders']['schedule_end_at']==EXPIRY
    assert saved['reminders']['started_at']==JAN2
    assert saved['reminders']['every_minutes']==30
    with pytest.raises(ValueError,match='expired'):
        asyncio.run(store.set_reminders(mongo,'#ABC',enabled=True,every_minutes=None,
                                       start_now=True,now=EXPIRY))


@pytest.mark.parametrize('mode', ['idle','paused','future','ended'])
def test_failure_mark_preserves_state_and_restart_stop(mode):
    doc=_list_doc('state',expires_at=EXPIRY)
    settings=doc['reminders']
    settings.update(enabled=False,last_result='failed',last_error='Channel',last_run_at=JAN2)
    expected=mode
    if mode=='paused':settings['started_at']=JAN2
    if mode=='future':
        settings.update(enabled=True,started_at=JAN2.replace(day=9),schedule_start_at=JAN2.replace(day=9),schedule_end_at=JAN2.replace(day=12))
        expected='scheduled'
    if mode=='ended':
        settings.update(started_at=JAN2,schedule_end_at=JAN2.replace(day=5))
        expected='expired'
    result=return_status(doc,'FWA',now=JAN2.replace(day=7))
    assert result['state']==expected and result['attention']
    assert not result['list_expired']
    assert result['future_start']==(mode=='future')
    stop=JAN2.replace(day=12) if mode=='future' else EXPIRY
    assert result['start_expires_at']==stop.isoformat()
    if mode=='ended':assert result['label']=='Window ended'


def test_resume_uses_own_frequency_and_expired_refusal_is_preflight(monkeypatch):
    now=datetime.now(timezone.utc)
    doc=_list_doc('cadence',expires_at=now+timedelta(days=2))
    doc['reminders'].update(every_minutes=30,started_at=now-timedelta(hours=1),enabled=False)
    mongo=_fake_mongo([doc])
    scheduler=FakeScheduler()
    _wire(monkeypatch,mongo=mongo,scheduler=scheduler,links={})
    result=asyncio.run(service.set_reminders('#ABC',True,None,expected_list_id='cadence'))
    assert result['ok']
    assert scheduler.jobs['lazycwl_reminder_cadence'][1]['trigger'].interval==timedelta(minutes=30)
    mongo.lazy_cwl_lists.documents['cadence']['expires_at']=now-timedelta(seconds=1)
    with pytest.raises(service.ReminderPreflightError):
        asyncio.run(service.set_reminders('#ABC',True,None,start_now=True))
