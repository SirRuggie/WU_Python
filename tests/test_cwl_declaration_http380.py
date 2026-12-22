import asyncio
from contextlib import contextmanager
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp import web
import pytest
from cwl_web import cwl_strike_records as api
from utils.cwl_declaration_misses import DeclarationMissStore
from test_cwl_declaration_misses380 import db, identity


async def immediate_read(fn):
    return fn()


class Store:
    def __init__(self,db):self.db=db
    async def run_tx(self,fn):return fn(self.db)
    @contextmanager
    def read(self):yield self.db


def test_roster_batch_requires_access_and_hides_removal_history(db):
    owner=DeclarationMissStore(db)
    owner.record(1,'2027-01',identity(),'now')
    owner.record(1,'2026-12',identity(),'now')
    owner.remove('2026-12','#P2Y',1,'reason','123')
    request=SimpleNamespace(app={'store':Store(db)},query={'tags':'#P2Y,#P2L','before_cycle':'2027-02'})
    with patch('cwl_web.app._require',return_value={'user_id':'123'}) as guard:
        with patch.object(api.asyncio, 'to_thread', immediate_read):
            response=asyncio.run(api.roster_summary(request))
    assert guard.call_args.args[1]=='editor'
    assert json.loads(response.text)=={'accounts':[{'tag':'#P2L','count':0,'months':[]},{'tag':'#P2Y','count':1,'months':['2027-01']}]}
    with patch('cwl_web.app._require',side_effect=web.HTTPForbidden()):
        with pytest.raises(web.HTTPForbidden):asyncio.run(api.roster_summary(request))


def test_remove_permission_precedes_any_write(db):
    DeclarationMissStore(db).record(1,'2027-01',identity(),'now')
    request=SimpleNamespace(app={'store':Store(db)})
    guard=AsyncMock(side_effect=web.HTTPForbidden())
    with patch('cwl_web.server_management.require_manage',guard):
        with pytest.raises(web.HTTPForbidden):asyncio.run(api.remove(request))
    assert guard.call_args.args[1]=='strikes_remove' and guard.call_args.kwargs['write']
    assert DeclarationMissStore(db).summaries(['#P2Y'])['#P2Y']['count']==1


def test_remove_revision_conflict_is_http409(db):
    DeclarationMissStore(db).record(1,'2027-01',identity(),'now')
    request=SimpleNamespace(app={'store':Store(db)})
    body={'tag':'#P2Y','cycle':'2027-01','revision':2,'reason':'reason'}
    with patch('cwl_web.server_management.require_manage',AsyncMock()), \
         patch('cwl_web.app._json',AsyncMock(return_value=body)), patch('cwl_web.app._session',return_value={'user_id':'123'}):
        with pytest.raises(web.HTTPConflict):asyncio.run(api.remove(request))


def test_fwa_membership_reads_month_list_and_home_check_only():
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def mongo(request):yield object()
    docs=[dict(clan_tag='#C2Y',players=[{'tag':'#P2Y'},{'tag':'#P2L'}])]
    roster=AsyncMock(return_value={'members':[{'tag':'#P2Y'}]})
    request=SimpleNamespace(app={'providers':SimpleNamespace(clan_roster=roster)})
    with patch('cwl_web.server_management.mongo',mongo), patch.object(api.lazy_cwl_store,'lists_for_cycle',AsyncMock(return_value=docs)) as lists:
        result=asyncio.run(api.fwa_accounts(request,'2027-01',locations=True))
    assert result=={'#P2Y':{'state':'home','away_days':None},'#P2L':{'state':'away','away_days':None}}
    assert lists.call_args.args[1]=='2027-01' and lists.call_args.kwargs['section']=='FWA'


def test_reopened_panel_after_draw_reports_durable_missing_strike_without_retrying(db):
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def mongo(request):yield object()
    ledger=SimpleNamespace(cwl_flag_saved=AsyncMock(return_value=False),set_cwl_flag=AsyncMock())
    state={'cycle':'2027-01','revision':7,'accounts':[{'tag':'#P2Y','pool':'lazy','assigned_clan_tag':'#C2Y'}], 'draws':[{'pool':'lazy','clan_tag':'#C2Y','cycle':'2027-01','cancelled_at':None}]}
    request=SimpleNamespace(app={'store':Store(db)},query={'tag':'#P2Y'})
    with patch('cwl_web.app._require'), patch('cwl_web.app._sid',return_value=1), \
         patch('cwl_web.bonus_raffle._state',return_value=state), \
         patch('cwl_web.bonus_raffle.cwl_cycle_after_activation',return_value=True), \
         patch('cwl_web.bonus_raffle.cwl_flag_intents',return_value={'missed_sync':{'enabled':True,'occurred_at':'2027-01-12T00:00:00+00:00'}}), \
         patch.object(api.asyncio,'to_thread',immediate_read), \
         patch.object(api,'fwa_accounts',AsyncMock(return_value={'#P2Y':{'state':'unknown','away_days':None}})), \
         patch('cwl_web.server_management.mongo',mongo), patch('cwl_web.strikes.service',AsyncMock(return_value=ledger)):
        result=json.loads(asyncio.run(api.return_status(request)).text)
    assert result['strike_warning']=='Strike not saved' and result['strike_warning_tag']=='#P2Y'
    assert result['revision']==7
    ledger.set_cwl_flag.assert_not_called()


def test_return_status_checks_only_selected_accounts_home():
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def mongo(request):yield object()
    docs=[dict(clan_tag='#C2Y',players=[{'tag':'#P2Y'}]),dict(clan_tag='#C2L',players=[{'tag':'#P2L'}])]
    roster=AsyncMock(return_value={'members':[{'tag':'#P2Y'}]})
    request=SimpleNamespace(app={'providers':SimpleNamespace(clan_roster=roster)})
    with patch('cwl_web.server_management.mongo',mongo),patch.object(api.lazy_cwl_store,'lists_for_cycle',AsyncMock(return_value=docs)):
        values=asyncio.run(api.fwa_accounts(request,'2027-01',locations=True,player_tags={'#P2Y'}))
    assert values=={'#P2Y':{'state':'home','away_days':None}}
    roster.assert_awaited_once_with('#C2Y')


@pytest.mark.parametrize('enabled,warning', [(False,True),(True,False)])
def test_former_fwa_account_can_recover_only_pending_clear(db,enabled,warning):
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def mongo(request):yield object()
    ledger=SimpleNamespace(cwl_flag_saved=AsyncMock(return_value=False),set_cwl_flag=AsyncMock())
    state={'cycle':'2027-01','revision':7,'accounts':[{'tag':'#P2Y','pool':'lazy','assigned_clan_tag':'#C2Y'}]}
    request=SimpleNamespace(app={'store':Store(db)},query={'tag':'#P2Y'})
    with patch('cwl_web.app._require'),patch('cwl_web.app._sid',return_value=1), \
         patch('cwl_web.bonus_raffle._state',return_value=state), \
         patch('cwl_web.bonus_raffle.cwl_cycle_after_activation',return_value=True), \
         patch('cwl_web.bonus_raffle.cwl_flag_intents',return_value={'missed_sync':{'enabled':enabled,'occurred_at':'2027-01-12T00:00:00+00:00'}}), \
         patch.object(api.asyncio,'to_thread',immediate_read), \
         patch.object(api,'fwa_accounts',AsyncMock(return_value={})), \
         patch('cwl_web.server_management.mongo',mongo),patch('cwl_web.strikes.service',AsyncMock(return_value=ledger)):
        result=json.loads(asyncio.run(api.return_status(request)).text)
    assert ('strike_warning' in result) is warning
    assert result['return_status']['state']=='unknown'
    assert ledger.cwl_flag_saved.await_count==(1 if warning else 0)
    ledger.set_cwl_flag.assert_not_called()



def test_unknown_fwa_membership_keeps_keyed_pending_enabled_warning(db):
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def mongo(request):yield object()
    ledger=SimpleNamespace(cwl_flag_saved=AsyncMock(return_value=False),set_cwl_flag=AsyncMock())
    state={'cycle':'2027-01','revision':7,'accounts':[{'tag':'#P2Y','pool':'lazy','assigned_clan_tag':'#C2Y'}]}
    request=SimpleNamespace(app={'store':Store(db)},query={'tag':'#P2Y'})
    with patch('cwl_web.app._require'),patch('cwl_web.app._sid',return_value=1), \
         patch('cwl_web.bonus_raffle._state',return_value=state), \
         patch('cwl_web.bonus_raffle.cwl_cycle_after_activation',return_value=True), \
         patch('cwl_web.bonus_raffle.cwl_flag_intents',return_value={'missed_sync':{'enabled':True,'occurred_at':'2027-01-12T00:00:00+00:00'}}), \
         patch.object(api.asyncio,'to_thread',immediate_read), \
         patch.object(api,'fwa_accounts',AsyncMock(side_effect=RuntimeError('fixture list unavailable'))), \
         patch('cwl_web.server_management.mongo',mongo),patch('cwl_web.strikes.service',AsyncMock(return_value=ledger)):
        result=json.loads(asyncio.run(api.return_status(request)).text)
    assert result['strike_warning']=='Strike status unavailable'
    assert result['strike_warning_tag']=='#P2Y' and result['revision']==7
    assert result['return_status']['state']=='unknown'
    ledger.cwl_flag_saved.assert_not_awaited()
    ledger.set_cwl_flag.assert_not_called()
