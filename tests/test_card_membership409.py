import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock
import pytest
from utils import card_event_access as access
from utils.card_event_settings import CardAccessError
from tests.test_card_collections409 import fixture, save, PET, PET2


def test_current_rosters_update_moved_accounts_and_remove_departed_from_all_public_paths():
    async def run():
        mongo, store = fixture()
        await save(store, missing=[PET], spare=[PET2])
        await save(store, '#GYY', '456', missing=[PET2], spare=[PET])
        await save(store, '#LYY', '789', missing=[PET2], spare=[PET])
        before = deepcopy(mongo.card_collections.rows)
        async def roster(clan):
            return {'tag':clan,'members':[{'tag':'#PYY'}] if clan=='#QYY' else [{'tag':'#GYY'}]}
        mapping=await access.current_membership({'#QYY':'Old','#RYY':'New'},roster)
        found=await store.matches('#PYY',['#QYY','#RYY'],current_membership=mapping)
        assert [r['tag'] for r in found['have']]==['#GYY']
        assert found['have'][0]['clan_tag']=='#RYY' and not found['have'][0]['same_clan']
        listing=await store.browse(['#QYY','#RYY'],current_membership=mapping)
        assert {r['tag'] for r in listing['rows']}=={'#PYY','#GYY'}
        assert (await store.public_account('#GYY',['#QYY','#RYY'],current_membership=mapping))['clan_tag']=='#RYY'
        with pytest.raises(CardAccessError):
            await store.public_account('#LYY',['#QYY','#RYY'],current_membership=mapping)
        assert mongo.card_collections.rows==before
    asyncio.run(run())


@pytest.mark.parametrize('result',[None,{}, {'tag':'#QYY','members':None},
 {'tag':'#QYY','members':[{'tag':'bad'}]}, {'tag':'#QYY','members':[{'tag':'#PYY'},{'tag':'#PYY'}]},
 {'tag':'#RYY','members':[]}])
def test_malformed_roster_is_unavailable(result):
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.current_membership({'#QYY':'Family'},AsyncMock(return_value=result)))


def test_failed_roster_never_returns_partial_membership():
    async def roster(clan):
        if clan=='#RYY': raise RuntimeError('fixture outage')
        return {'tag':clan,'members':[{'tag':'#PYY'}]}
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.current_membership({'#QYY':'One','#RYY':'Two'},roster))


def test_relinked_ask_uses_verified_owner_without_changing_saved_groups():
    async def run():
        mongo,store=fixture()
        await save(store,missing=[PET],spare=[PET2])
        await save(store,'#GYY','456',missing=[PET2],spare=[PET])
        before=await store.read('#PYY')
        result=await store.record_ask('#PYY','789','#GYY',PET,['#QYY'],
            own_account={'tag':'#PYY','player_name':'Current','clan_tag':'#QYY','discord_id':'789'},
            current_membership={'#PYY':'#QYY','#GYY':'#QYY'})
        after=await store.read('#PYY')
        assert after['discord_id']=='789' and after['groups']==before['groups']
        assert result['holder']['tag']=='#GYY'
    asyncio.run(run())


def test_independent_mutation_returns_actual_post_update_collection():
    async def run():
        mongo,store=fixture()
        await save(store)
        original=mongo.card_collections.find_one_and_update
        async def overlapping(query,update,**kwargs):
            row=mongo.card_collections.rows['2027-01:#PYY']
            row['visible']=False
            row['visibility_revision']=1
            return await original(query,update,**kwargs)
        mongo.card_collections.find_one_and_update=overlapping
        result=await save(store,rev=1,missing=[PET])
        assert result['visible'] is False and result['visibility_revision']==1
        async def different_group(query,update,**kwargs):
            row=mongo.card_collections.rows['2027-01:#PYY']
            row['groups']['heroes']={'missing':[],'spare':[],'revision':1,'saved_at':1}
            return await original(query,update,**kwargs)
        mongo.card_collections.find_one_and_update=different_group
        result=await store.set_visible('#PYY','123',1,True,player_name='Fixture',clan_tag='#QYY')
        assert result['groups']['heroes']['revision']==1
    asyncio.run(run())


def test_public_member_without_contact_stays_visible_but_cannot_receive_ask():
    from utils.card_event_settings import CardConflict
    async def run():
        mongo,store=fixture()
        await save(store,missing=[PET],spare=[PET2])
        await save(store,'#GYY','456',missing=[PET2],spare=[PET])
        mongo.card_collections.rows['2027-01:#GYY']['discord_id']=None
        listing=await store.browse(['#QYY'],current_membership={'#PYY':'#QYY','#GYY':'#QYY'})
        assert any(row['tag']=='#GYY' and row['discord_id'] is None for row in listing['rows'])
        with pytest.raises(CardConflict):
            await store.record_ask('#PYY','123','#GYY',PET,['#QYY'],
                current_membership={'#PYY':'#QYY','#GYY':'#QYY'})
    asyncio.run(run())


def test_roster_overall_deadline_cancels_incomplete_snapshot(monkeypatch):
    original=asyncio.wait_for
    timeouts=[]
    async def wait(awaitable,timeout):
        timeouts.append(timeout)
        return await original(awaitable,0.01 if timeout==20 else timeout)
    monkeypatch.setattr(access.asyncio,'wait_for',wait)
    async def roster(clan):
        await asyncio.Event().wait()
    with pytest.raises(access.CardServiceUnavailable):
        asyncio.run(access.current_membership({'#QYY':'One','#RYY':'Two'},roster))
    assert 20 in timeouts and 8 in timeouts
