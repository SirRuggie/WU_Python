"""Per-clan switches use isolated Mongo and transport fixtures throughout."""
import asyncio
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from aiohttp import web
import pytest

from tests.test_war_feed_worker_store import Rows
from tests.test_fwa_war_plan_automation import fixture, post
from tests.test_th_upgrade_alert_transport import setup
from utils.clan_log_settings import settings, revision, SettingsConflict
from utils.fwa_war_plan_auto import WarPlanAutomationStore
from utils.th_upgrade_alerts import ThUpgradeAlertStore
from cwl_web import fwa_war_plans, th_upgrade_alerts
from cwl_web import clan_log_settings as api
from cwl_web.server_management import GUILD_ID


def run(value):
    return asyncio.run(value)


def database():
    collections = {}
    db = NS(clans=Rows())
    db.bot_config = NS(database=NS(get_collection=lambda name, **options: collections.setdefault(name, Rows())))
    db.fwa_war_plan_auto = Rows()
    db.fwa_war_plan_alerts = Rows()
    db.th_upgrade_alerts = Rows()
    db.fwa_points = Rows()
    db.clans.rows['clan'] = {'tag': '#P0Y', 'name': 'Fixture', 'type': 'FWA', 'guild_id': GUILD_ID}
    return db, collections


@pytest.mark.parametrize('store_type', [WarPlanAutomationStore, ThUpgradeAlertStore])
def test_default_save_conflict_and_history(store_type):
    async def scenario():
        db, collections = database()
        store = store_type(db)
        assert settings(await store.get_settings('#P0Y')) == {'enabled': True}
        assert await store.enabled('#P0Y')
        saved = await store.save_settings('#P0Y', None, {'enabled': False}, '123',
            history_context=(db.clans.rows['clan'], {'user_id': '123'}))
        assert revision(saved) == '1'
        assert not await store.enabled('#P0Y')
        with pytest.raises(SettingsConflict):
            await store.save_settings('#P0Y', None, {'enabled': True}, '456',
                history_context=(db.clans.rows['clan'], {'user_id': '456'}))
        history = collections['clan_dashboard_history'].rows.values()
        assert len(list(history)) == 2
        assert sum(row.get('confirmed') is True for row in history) == 1
        assert sum(row.get('abandoned') is True for row in history) == 1
        before = await store.get_settings('#P0Y')
        await store.save_settings('#P0Y', before, {'enabled': True}, '123',
            history_context=(db.clans.rows['clan'], {'user_id': '123'}))
        assert await store.enabled('#P0Y')
        assert revision(await store.get_settings('#P0Y')) == '2'
    run(scenario())


@pytest.mark.parametrize('row', [{}, {'enabled': True}, {'enabled': False}])
def test_known_missing_field_default_on(row):
    assert settings(row)['enabled'] is row.get('enabled', True)


@pytest.mark.parametrize('value', [None, 0, 1, 'false', {}, []])
def test_malformed_stored_boolean_is_unavailable(value):
    with pytest.raises(ValueError):
        settings({'enabled': value})


@pytest.mark.parametrize('handler', [fwa_war_plans.save, th_upgrade_alerts.save])
@pytest.mark.parametrize('body', [{}, {'revision': 0, 'settings': {'enabled': True}},
    {'revision': '0', 'settings': {'enabled': 'false'}},
    {'revision': '0', 'settings': {'enabled': True, 'channel_id': '1'}}])
def test_endpoint_rejects_malformed_payload(monkeypatch, handler, body):
    async def scenario():
        monkeypatch.setattr(api, 'require_manage', AsyncMock(return_value={'user_id': '123'}))
        from cwl_web import app
        monkeypatch.setattr(app, '_json', AsyncMock(return_value=body))
        with pytest.raises(web.HTTPBadRequest):
            await handler(NS(match_info={'tag': 'P0Y'}))
    run(scenario())


@pytest.mark.parametrize('handler', [fwa_war_plans.save, th_upgrade_alerts.save])
def test_endpoint_auth_and_current_conflict(monkeypatch, handler):
    async def scenario():
        actor={'user_id': '123'}
        auth=AsyncMock(return_value=actor)
        monkeypatch.setattr(api, 'require_manage', auth)
        from cwl_web import app
        payload={'revision': '0', 'settings': {'enabled': False}}
        monkeypatch.setattr(app, '_json', AsyncMock(side_effect=lambda _: dict(payload)))
        db, collections=database()
        @asynccontextmanager
        async def mongo(_):
            yield db
        monkeypatch.setattr(api, 'mongo', mongo)
        request=NS(match_info={'tag': 'P0Y'})
        response=await handler(request)
        assert json.loads(response.text)=={'settings': {'enabled': False}, 'revision': '1'}
        auth.assert_awaited_with(request, 'clans', write=True)
        response=await handler(request)
        assert response.status==409
        assert json.loads(response.text)['settings']=={'enabled': False}
        assert len(collections['clan_dashboard_history'].rows)==1
        auth.side_effect=web.HTTPForbidden()
        with pytest.raises(web.HTTPForbidden):
            await handler(request)
        assert len(collections['clan_dashboard_history'].rows)==1
    run(scenario())


@pytest.mark.parametrize('changes', [{'type':'CWL'}, {'archived':True}, {'guild_id': 1}])
def test_endpoint_rejects_wrong_clan(monkeypatch, changes):
    async def scenario():
        monkeypatch.setattr(api, 'require_manage', AsyncMock(return_value={'user_id': '123'}))
        from cwl_web import app
        monkeypatch.setattr(app, '_json', AsyncMock(return_value={'revision':'0','settings':{'enabled':False}}))
        db,_=database();db.clans.rows['clan'].update(changes)
        @asynccontextmanager
        async def mongo(_): yield db
        monkeypatch.setattr(api,'mongo',mongo)
        with pytest.raises(web.HTTPNotFound):
            await fwa_war_plans.save(NS(match_info={'tag':'P0Y'}))
    run(scenario())


def test_automatic_fwa_off_blocks_manual_still_posts():
    async def scenario():
        f=fixture()
        f.db.fwa_points.rows['config']={'_id':'config','auto_post_enabled':True}
        store=WarPlanAutomationStore(f.db)
        store.settings_collection.rows[f.clan['tag']]={'_id':f.clan['tag'],'enabled':False,'version':1}
        result=await post(f,automatic=True)
        assert result.state=='blocked'
        assert not f.rest.create_message.called
        result=await post(f)
        assert result.state in ('sent','partial')
        assert f.rest.create_message.called
    run(scenario())


def test_th_queue_is_dropped_before_claim_while_off(monkeypatch):
    async def scenario():
        worker,rest,event,_=setup(monkeypatch)
        worker.store.event_enabled=AsyncMock(return_value=False)
        worker.enqueue(event);await worker.tick()
        assert not worker.store.claims
        rest.create_message.assert_not_awaited()
    run(scenario())


def test_th_disable_after_preparation_prevents_claim(monkeypatch):
    async def scenario():
        worker,rest,event,_=setup(monkeypatch)
        worker.store.event_enabled=AsyncMock(side_effect=[True,False])
        worker.enqueue(event);await worker.tick()
        assert not worker.store.claims
        rest.create_message.assert_not_awaited()
    run(scenario())


def test_th_disable_after_claim_prevents_send(monkeypatch):
    async def scenario():
        worker,rest,event,_=setup(monkeypatch)
        worker.store.event_enabled=AsyncMock(side_effect=[True,True,False])
        worker.enqueue(event);await worker.tick()
        assert worker.store.suppressed
        assert not worker.store.failed
        rest.create_message.assert_not_awaited()
    run(scenario())


def test_th_old_revision_does_not_replay_after_reenable():
    async def scenario():
        db,_=database();store=ThUpgradeAlertStore(db)
        event=NS(clan_tag='#P0Y',settings_revision='0')
        assert await store.event_enabled(event)
        store.settings_collection.rows['#P0Y']={'_id':'#P0Y','enabled':False,'version':1}
        assert not await store.event_enabled(event)
        store.settings_collection.rows['#P0Y'].update(enabled=True,version=2)
        assert not await store.event_enabled(event)
        event.settings_revision='2'
        assert await store.event_enabled(event)
    run(scenario())


@pytest.mark.parametrize('family,clan_enabled', [(False, True), (False, False), (True, False)])
def test_fwa_both_switches_are_required(family, clan_enabled):
    async def scenario():
        f=fixture()
        f.db.fwa_points.rows['config']={'_id':'config','auto_post_enabled':family}
        store=WarPlanAutomationStore(f.db)
        store.settings_collection.rows[f.clan['tag']]={'_id':f.clan['tag'],'enabled':clan_enabled,'version':1}
        assert (await post(f,automatic=True)).state=='blocked'
        f.rest.create_message.assert_not_awaited()
        assert not f.db.fwa_war_plan_auto.rows
    run(scenario())


def test_fwa_per_clan_flag_is_read_again_immediately_before_send(monkeypatch):
    async def scenario():
        f=fixture()
        f.db.fwa_points.rows['config']={'_id':'config','auto_post_enabled':True}
        enabled=AsyncMock(side_effect=[True,False])
        monkeypatch.setattr(WarPlanAutomationStore,'enabled',enabled)
        result=await post(f,automatic=True)
        assert result.state=='blocked'
        f.rest.create_message.assert_not_awaited()
        assert enabled.await_count==2
        assert list(f.db.fwa_war_plan_auto.rows.values())[0]['send_attempted'] is False
    run(scenario())


def test_suppressed_claim_is_permanent_and_hidden_from_history():
    async def scenario():
        from tests.test_th_upgrade_alerts_dashboard import Rows as HistoryRows
        db,_=database()
        event=NS(clan_tag='#P0Y',player_tag='#P0Y',town_hall=16)
        store=ThUpgradeAlertStore(db)
        assert await store.claim(event,123,'user')
        await store.mark_suppressed(event)
        assert not await store.claim(event,123,'user')
        assert db.th_upgrade_alerts.rows['#P0Y:16']['state']=='suppressed'
        db.th_upgrade_alerts=HistoryRows(list(db.th_upgrade_alerts.rows.values()))
        db.player_activity=HistoryRows([])
        store=ThUpgradeAlertStore(db)
        assert await store.latest_alert('#P0Y') is None
        assert await store.recent_alerts('#P0Y')==[]
    run(scenario())


@pytest.mark.parametrize('setting', [{'enabled':False,'version':1}, RuntimeError('fixture outage')])
def test_disabled_or_failed_setting_keeps_poll_baseline_and_never_replays(setting):
    async def scenario():
        from datetime import datetime,timedelta,timezone
        from tests.test_th_upgrade_polling import ReadCountingCollection,no_sleep
        from tests.test_player_activity_store import CLAN,PLAYER
        from utils.player_activity_store import PlayerActivityStore
        from utils.player_activity_polling import poll_hour
        store=PlayerActivityStore(NS(player_activity=ReadCountingCollection()))
        await store.record({'tag':PLAYER,'townHallLevel':15},CLAN,now=datetime.now(timezone.utc)-timedelta(hours=1))
        events=[]
        config=AsyncMock(side_effect=setting) if isinstance(setting,Exception) else AsyncMock(return_value=setting)
        async def fetch(_): return {'tag':PLAYER,'townHallLevel':16,'clan':{'tag':CLAN}}
        options=dict(sleep=no_sleep,clans={CLAN:{'type':'FWA','name':'Fixture','chat_channel_id':123}},on_upgrade=events.append)
        assert await poll_hour(store,{PLAYER:CLAN},fetch,upgrade_settings=config,**options)=={'success':1,'failure':0}
        assert events==[]
        assert store.collection.rows[PLAYER]['baseline']['townHallLevel']==16
        await poll_hour(store,{PLAYER:CLAN},fetch,upgrade_settings=AsyncMock(return_value={'enabled':True,'version':2}),**options)
        assert events==[]
    run(scenario())


def test_poll_settings_are_not_read_without_upgrade_callback_or_eligible_fwa():
    async def scenario():
        from tests.test_th_upgrade_polling import ReadCountingCollection,no_sleep
        from tests.test_player_activity_store import CLAN,PLAYER
        from utils.player_activity_store import PlayerActivityStore
        from utils.player_activity_polling import poll_hour
        async def fetch(_):return {'tag':PLAYER,'townHallLevel':16,'clan':{'tag':CLAN}}
        lookup=AsyncMock()
        for callback,kind in [(None,'FWA'),([].append,'CWL')]:
            store=PlayerActivityStore(NS(player_activity=ReadCountingCollection()))
            await poll_hour(store,{PLAYER:CLAN},fetch,sleep=no_sleep,
                clans={CLAN:{'type':kind}},on_upgrade=callback,upgrade_settings=lookup)
        lookup.assert_not_awaited()
    run(scenario())


def test_fwa_failed_post_claim_setting_read_records_no_attempt(monkeypatch):
    async def scenario():
        f=fixture()
        f.db.fwa_points.rows['config']={'_id':'config','auto_post_enabled':True}
        monkeypatch.setattr(WarPlanAutomationStore,'enabled',AsyncMock(side_effect=[True,RuntimeError('fixture unavailable')]))
        with pytest.raises(ValueError,match='settings are unavailable'):
            await post(f,automatic=True)
        f.rest.create_message.assert_not_awaited()
        claim=list(f.db.fwa_war_plan_auto.rows.values())[0]
        assert claim['state']=='idle' and claim['send_attempted'] is False
        assert claim['detail']=='Auto-post settings unavailable before send'
    run(scenario())


def test_history_uses_feature_name_for_each_setting():
    from cwl_web.clan_history import public_changes
    for action,label in [('fwa_war_plans','FWA war plans'),('th_upgrade_alerts','TH upgrades')]:
        row={'action':action,'confirmed':True,'changes':[{'field':'enabled','before':True,'after':False}]}
        assert public_changes(row)==[{'field':label,'before':'On','after':'Off'}]


def test_th_off_committed_inside_claim_insert_is_suppressed(monkeypatch):
    async def scenario():
        worker,rest,event,_=setup(monkeypatch)
        enabled=True
        async def current(_):return enabled
        worker.store.event_enabled=current
        original=worker.store.claim
        async def concurrent_off(*args, **kwargs):
            nonlocal enabled
            enabled=False
            return await original(*args, **kwargs)
        worker.store.claim=concurrent_off
        worker.enqueue(event);await worker.tick()
        assert worker.store.suppressed==[worker.store.key(event)]
        rest.create_message.assert_not_awaited()
        enabled=True
        worker.enqueue(event);await worker.tick()
        rest.create_message.assert_not_awaited()
    run(scenario())


def test_th_postclaim_setting_read_failure_does_not_claim_unknown_delivery(monkeypatch):
    async def scenario():
        worker,rest,event,_=setup(monkeypatch)
        worker.store.event_enabled=AsyncMock(side_effect=[True,True,RuntimeError('fixture unavailable')])
        worker.enqueue(event);await worker.tick()
        assert worker.store.suppressed and not worker.store.failed
        rest.create_message.assert_not_awaited()
    run(scenario())


@pytest.mark.parametrize('interruption', [False, RuntimeError('fixture settings unavailable')])
def test_fwa_idle_presend_settings_interruption_can_reenable_same_war(monkeypatch, interruption):
    async def scenario():
        f=fixture()
        f.db.fwa_points.rows['config']={'_id':'config','auto_post_enabled':True}
        gate=AsyncMock(side_effect=[True,interruption,True,True])
        monkeypatch.setattr(WarPlanAutomationStore,'enabled',gate)
        if isinstance(interruption,Exception):
            with pytest.raises(ValueError,match='settings are unavailable'):
                await post(f,automatic=True)
        else:
            assert (await post(f,automatic=True)).state=='blocked'
        f.rest.create_message.assert_not_awaited()
        claim=list(f.db.fwa_war_plan_auto.rows.values())[0]
        assert claim['state']=='idle' and claim['send_attempted'] is False
        result=await post(f,automatic=True)
        assert result.state in ('sent','partial')
        assert f.rest.create_message.await_count==1
    run(scenario())


def test_fwa_family_master_is_visible_to_clan_staff_without_points_edit(monkeypatch):
    async def scenario():
        store=NS(overview=AsyncMock(return_value={'clans':[],'unavailable':[]}),auto_post_enabled=AsyncMock(return_value=False))
        monkeypatch.setattr(fwa_war_plans,'require_manage',AsyncMock(return_value={'user_id':'123','permissions':0}))
        monkeypatch.setattr(fwa_war_plans,'WarPlanAutomationStore',lambda _:store)
        @asynccontextmanager
        async def mongo(_):yield NS()
        monkeypatch.setattr(fwa_war_plans,'mongo',mongo)
        response=await fwa_war_plans.overview(NS())
        assert json.loads(response.text)['auto_post'] is False
        store.auto_post_enabled.assert_awaited_once()
    run(scenario())


def test_fwa_family_master_read_failure_is_unavailable(monkeypatch):
    async def scenario():
        store=NS(overview=AsyncMock(return_value={'clans':[],'unavailable':[]}),auto_post_enabled=AsyncMock(side_effect=RuntimeError('fixture unavailable')))
        monkeypatch.setattr(fwa_war_plans,'require_manage',AsyncMock(return_value={'user_id':'123'}))
        monkeypatch.setattr(fwa_war_plans,'WarPlanAutomationStore',lambda _:store)
        @asynccontextmanager
        async def mongo(_):yield NS()
        monkeypatch.setattr(fwa_war_plans,'mongo',mongo)
        payload=json.loads((await fwa_war_plans.overview(NS())).text)
        assert 'auto_post' not in payload
        assert 'auto_post' in payload['unavailable']
    run(scenario())
