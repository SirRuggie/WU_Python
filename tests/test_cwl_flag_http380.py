"""Two-store failure and concurrent-save behavior with synthetic SQLite and ledger."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import pytest
from aiohttp import web
from cwl_web import bonus_raffle
from utils.cwl_bonus_raffle_store import RaffleStore, SCHEMA


class FixtureStore:
    def __init__(self):
        self.db=sqlite3.connect(':memory:')
        self.db.row_factory=sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute('CREATE TABLE participation_group_observations(season_id INTEGER,cycle TEXT,clan_tag TEXT,state TEXT)')
        self.db.execute("INSERT INTO participation_group_observations VALUES (1,'2027-01','#C2Y','ENDED')")
    async def run_tx(self, callback):
        return callback(self.db)


async def perform(bodies, *, member=True, fail_first=False, concurrent=False, saved_draw=False, group_state="ENDED", cutoff="2026-01-01T00:00:00+00:00", prior_flags=None, pending_clear=False, capture_http_failure=False):
    store=FixtureStore()
    if prior_flags:
        RaffleStore(store.db,1).save_account_review('#P2Y',prior_flags,'','123')
    if pending_clear:
        owner=RaffleStore(store.db,1)
        owner.save_account_review('#P2Y',['missed_sync'],'','123')
        owner.save_account_review('#P2Y',[],'','123')
    store.db.execute('UPDATE participation_group_observations SET state=?',(group_state,))
    calls=[]
    started=asyncio.Event()
    release=asyncio.Event()
    class Ledger:
        async def set_cwl_flag(self,*args,**kwargs):
            calls.append((args,kwargs))
            if len(calls)==1 and concurrent:
                started.set()
                await release.wait()
            if len(calls)==1 and fail_first:
                raise RuntimeError('fixture Mongo unavailable')
    @asynccontextmanager
    async def mongo(request):
        yield object()
    async def response(request,sid,*,strike_warning=None,strike_warning_tag=None):
        return {'flags':RaffleStore(store.db,1).account_reviews()['#P2Y']['flags'], 'warning':strike_warning}
    async def fwa(*args,**kwargs):
        return {'#P2Y': {'state':'away','away_days':None}} if member else {}
    account=dict(tag='#P2Y',pool='lazy',assigned_clan_tag='#C2Y',player_name='Player')
    draws=[dict(cycle='2027-01',pool='lazy',clan_tag='#C2Y',cancelled_at=None,approved_at=None,delivery=None)] if saved_draw else []
    app={'store':store}
    requests=[SimpleNamespace(app=app,body=body) for body in bodies]
    async def body(request):
        return {'tag':'#P2Y','revision':0,'override_reason':'', 'flags':request.body,
                'clear_flags': [flag for flag in ('missed_sync','lingering','left_family') if flag not in request.body]}
    with patch('cwl_web.app._require',return_value={'user_id':'123'}), patch('cwl_web.app._sid',return_value=1), \
         patch('cwl_web.app._json',body), patch.object(bonus_raffle,'_state',return_value={'cycle':'2027-01','accounts':[account],'draws':draws}), \
         patch.object(bonus_raffle,'_cas'), patch.object(bonus_raffle,'_bump'), patch.object(bonus_raffle,'_require_draft'), \
         patch.object(bonus_raffle,'_response',response), patch('cwl_web.cwl_strike_records.fwa_accounts',fwa), \
         patch('cwl_web.server_management.mongo',mongo), patch('cwl_web.strikes.service',AsyncMock(return_value=Ledger())), \
         patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':cutoff}):
        try:
            if concurrent:
                first=asyncio.create_task(bonus_raffle.account_review(requests[0]))
                await started.wait()
                second=asyncio.create_task(bonus_raffle.account_review(requests[1]))
                await asyncio.sleep(0)
                assert len(calls)==1
                release.set()
                results=await asyncio.gather(first,second)
            else:
                results=[await bonus_raffle.account_review(request) for request in requests]
            audits=store.db.execute('SELECT count(*) FROM bonus_raffle_review_audit').fetchone()[0]
            return results,calls,audits
        except web.HTTPException as exc:
            if not capture_http_failure:
                raise
            return exc,calls,RaffleStore(store.db,1).account_reviews()['#P2Y']['flags']
        finally:
            store.db.close()


def test_non_fwa_cannot_set_sync_or_lingering():
    for flag in ('missed_sync','lingering'):
        with pytest.raises(web.HTTPBadRequest):
            asyncio.run(perform([[flag]],member=False))
    results,calls,audits=asyncio.run(perform([['left_family']],member=False))
    assert results[0]['flags']==['left_family'] and calls==[]


def test_mongo_failure_keeps_flags_and_retry_uses_identical_set_identity():
    results,calls,audits=asyncio.run(perform([['missed_sync'],['missed_sync']],fail_first=True))
    assert results[0]=={'flags':['missed_sync'],'warning':'Strike not saved'}
    assert results[1]['warning'] is None and audits==1
    assert calls[0]==calls[1]


def test_concurrent_clear_waits_for_saved_set_and_carries_tombstone_proof():
    results,calls,audits=asyncio.run(perform([['missed_sync'],[]],concurrent=True))
    assert [args[4] for args,kwargs in calls]==[True,False]
    assert calls[1][1]['known_set_intent'] is True
    assert calls[0][1]['occurred_at']==calls[1][1]['occurred_at']
    assert results[-1]['flags']==[] and audits==2


def test_saved_draw_cannot_edit_flags():
    with pytest.raises(web.HTTPConflict):
        asyncio.run(perform([['missed_sync']],saved_draw=True))


def test_legacy_non_fwa_flags_cannot_be_explicitly_resubmitted():
    with pytest.raises(web.HTTPBadRequest):
        asyncio.run(perform([['missed_sync']],member=False,prior_flags=['missed_sync']))
    results,calls,audits=asyncio.run(perform([['left_family']],member=False,prior_flags=['missed_sync']))
    assert results[0]['flags']==['left_family','missed_sync']


@pytest.mark.parametrize('frozen_now', [
    '2026-12-30T00:00:00+00:00',
    '2027-01-02T00:00:00+00:00',
    '2028-01-02T00:00:00+00:00',
])
def test_unproven_or_historical_group_saves_flag_without_ledger_import(frozen_now):
    class HistoricalFixtureStore(FixtureStore):
        def __init__(self):
            super().__init__()
            # Historical groups use the production final-round proof column.
            self.db.execute(
                "ALTER TABLE participation_group_observations "
                "ADD COLUMN war_tags_json TEXT NOT NULL DEFAULT '[]'"
            )

    with patch(f'{__name__}.FixtureStore', HistoricalFixtureStore), \
         patch('utils.cwl_bonus_raffle_store.now', return_value=frozen_now) as clock:
        for options in ({'group_state':'WAR'}, {'cutoff':'2027-01-02T00:00:00+00:00'}):
            results,calls,audits=asyncio.run(perform([['missed_sync']],**options))
            assert results[0]['flags']==['missed_sync'] and calls==[]
            assert audits == 1
        clock.assert_called()


def test_former_fwa_account_can_submit_explicit_pending_clear_retry():
    results,calls,audits=asyncio.run(perform([[]],member=False,pending_clear=True))
    assert results[0]['flags']==[] and len(calls)==1
    assert calls[0][0][4] is False and calls[0][1]['known_set_intent'] is True


def test_same_month_intent_requires_public_verified_final_round_proof():
    intent={'missed_sync':{'enabled':True,'occurred_at':'2027-01-12T00:00:00+00:00'}}
    for proof,expected in [(True,intent),(False,{})]:
        ledger=SimpleNamespace(cwl_final_round_after_activation=AsyncMock(return_value=proof))
        with patch.object(bonus_raffle,'cwl_cycle_after_activation',return_value=False):
            actual=asyncio.run(bonus_raffle.proven_cwl_flag_intents(ledger,123,'2027-01','#C2Y',['#Y2Y'],intent))
        assert actual==expected
        ledger.cwl_final_round_after_activation.assert_awaited_once_with(123,'2027-01','#C2Y',['#Y2Y'])


def test_missing_same_month_final_proof_keeps_flag_only():
    ledger=SimpleNamespace(cwl_final_round_after_activation=AsyncMock(side_effect=RuntimeError('fixture unavailable')))
    with patch.object(bonus_raffle,'cwl_cycle_after_activation',return_value=False):
        assert asyncio.run(bonus_raffle.proven_cwl_flag_intents(ledger,123,'2027-01','#C2Y',['#Y2Y'],{'flag':True}))=={}
        ledger.cwl_final_round_after_activation.reset_mock()
        assert asyncio.run(bonus_raffle.proven_cwl_flag_intents(ledger,123,'2027-01','#C2Y',[],{'flag':True}))=={}
        ledger.cwl_final_round_after_activation.assert_not_awaited()



def test_saved_draw_pending_retry_keeps_flags_and_performs_no_ledger_write():
    failure,calls,flags=asyncio.run(perform([[]],member=False,pending_clear=True,saved_draw=True,capture_http_failure=True))
    assert isinstance(failure,web.HTTPConflict)
    assert calls==[] and flags==[]
