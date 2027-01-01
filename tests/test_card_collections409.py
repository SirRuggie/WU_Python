"""Fixture-only shared card catalog, CAS and durable Ask behavior."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

from bson import Int64
from pymongo.errors import DuplicateKeyError
import pytest

from utils import card_season
from utils.card_collections import CardCollections
from utils.card_event_settings import CardAccessError, CardConflict, CardEventSettings, require_access
from utils.clan_directory import active_clan_query
from utils.mongo_routes import DEFAULT_ROUTES


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, keys):
        for key, direction in reversed(keys):
            self.rows.sort(key=lambda row: row.get(key) or 0, reverse=direction < 0)
        return self

    async def to_list(self, length):
        return deepcopy(self.rows[:length])


class Collection:
    def __init__(self):
        self.rows = {}
        self.index_calls = []
        self.updates = []

    def with_options(self, **kwargs):
        return self

    @staticmethod
    def match(row, query):
        sentinel = object()
        for key, value in query.items():
            if key == '$or':
                if not any(Collection.match(row, clause) for clause in value):
                    return False
                continue
            actual = row
            for part in key.split('.'):
                actual = actual.get(part, sentinel) if isinstance(actual, dict) else sentinel
            if isinstance(value, dict) and '$exists' in value:
                if (actual is not sentinel) != value['$exists']:
                    return False
            elif isinstance(value, dict) and '$gte' in value:
                if actual is sentinel or not value['$gte'] <= actual < value['$lt']:
                    return False
            elif isinstance(value, dict) and '$in' in value:
                if actual not in value['$in']:
                    return False
            elif actual != value:
                return False
        return True

    async def find_one(self, query):
        return next((deepcopy(row) for row in self.rows.values() if self.match(row, query)), None)

    async def find_one_and_update(self, query, update, **kwargs):
        row = await self.find_one(query)
        if row is None:
            return None
        result = await self.update_one(query, update)
        return await self.find_one({'_id': row['_id']}) if result.matched_count else None

    async def insert_one(self, row):
        if row['_id'] in self.rows:
            raise DuplicateKeyError('fixture duplicate')
        self.rows[row['_id']] = deepcopy(row)
        return SimpleNamespace(inserted_id=row['_id'])

    async def update_one(self, query, update):
        self.updates.append((deepcopy(query), deepcopy(update)))
        for row in self.rows.values():
            if self.match(row, query):
                for path, value in update.get('$set', {}).items():
                    target = row
                    parts = path.split('.')
                    for part in parts[:-1]:
                        target = target.setdefault(part, {})
                    target[parts[-1]] = deepcopy(value)
                for key, count in update.get('$inc', {}).items():
                    row[key] = row.get(key, 0) + count
                for key, condition in update.get('$pull', {}).items():
                    row[key] = [item for item in row.get(key, []) if not self.match(item, condition)]
                return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)

    def find(self, query, projection=None):
        return Cursor([deepcopy(row) for row in self.rows.values() if self.match(row, query)])

    async def create_index(self, keys, **kwargs):
        self.index_calls.append((keys, kwargs))
        return kwargs['name']


def fixture():
    mongo = SimpleNamespace(card_collections=Collection(), bot_config=Collection())
    return mongo, CardCollections(mongo)


def save(store, tag='#PYY', uid='123', rev=0, missing=(), spare=(), group='pets', **kwargs):
    return store.save_group(tag, uid, rev, group, list(missing), list(spare), player_name='Fixture player', clan_tag='#QYY', **kwargs)


PET = card_season.card_ids('pets')[0]
PET2 = card_season.card_ids('pets')[1]
HERO = card_season.card_ids('heroes')[0]


def test_catalog_and_new_routes_are_isolated():
    assert [len(group['cards']) for group in card_season.GROUPS] == [24, 19, 12, 6]
    assert len(card_season.CARDS_BY_ID) == 61
    assert len({card['id'] for group in card_season.GROUPS for card in group['cards']}) == 61
    assert card_season.CARDS_BY_ID['lassi']['name'] == 'L.A.S.S.I'
    assert DEFAULT_ROUTES['card_collections'].collection == 'card_collections'
    assert active_clan_query()['type'] == {'$ne': 'Awaiting'}


def test_read_has_no_creation_or_index_side_effect():
    async def run():
        mongo, store = fixture()
        row = await store.read('#pyy')
        assert row['groups'] == {} and row['visibility_revision'] == 0
        assert mongo.card_collections.rows == {} and mongo.card_collections.index_calls == []
        assert not hasattr(store, 'ensure_indexes')
    asyncio.run(run())


def test_independent_group_saves_and_visibility_preserve_revisions():
    async def run():
        _, store = fixture()
        row = await save(store, missing=[PET], spare=[PET2])
        row = await save(store, rev=Int64(0), missing=[HERO], group='heroes')
        assert row['groups']['pets']['revision'] == 1
        assert row['groups']['heroes']['revision'] == 1
        row = await store.set_visible('#PYY','123',0,False,player_name='Fixture',clan_tag='#QYY')
        assert row['groups']['pets']['revision'] == 1
        row = await save(store,rev=1,missing=[],spare=[PET])
        assert row['groups']['pets']['missing'] == [] and row['groups']['pets']['spare'] == [PET]
        assert row['groups']['heroes']['missing'] == [HERO]
        assert row['visible'] is False
    asyncio.run(run())


def test_unsaved_group_is_unknown_and_empty_saved_group_has_every_card():
    async def run():
        _, store = fixture()
        row = await store.read('#PYY')
        assert card_season.group_summary(row,'pets')['collected'] is None
        row = await save(store,missing=[],spare=[])
        assert card_season.group_summary(row,'pets')['collected'] == 12
        assert card_season.group_summary(row,'heroes')['collected'] is None
    asyncio.run(run())


def test_simultaneous_initial_and_existing_saves_refuse_stale_revision():
    async def run():
        _, store = fixture()
        outputs = await asyncio.gather(save(store),save(store),return_exceptions=True)
        assert sum(isinstance(value,CardConflict) for value in outputs) == 1
        outputs = await asyncio.gather(save(store,rev=1,missing=[PET]),save(store,rev=1,spare=[PET2]),return_exceptions=True)
        assert sum(isinstance(value,CardConflict) for value in outputs) == 1
        assert (await store.read('#PYY'))['groups']['pets']['revision'] == 2
    asyncio.run(run())


@pytest.mark.parametrize('revision_value', [True,-1,'1',1.5])
def test_invalid_revision_cannot_write(revision_value):
    async def run():
        mongo, store = fixture()
        with pytest.raises(ValueError):
            await save(store,rev=revision_value)
        assert mongo.card_collections.rows == {}
    asyncio.run(run())


@pytest.mark.parametrize('missing,spare', [([PET],[PET]),(['bad'],[]),([HERO],[])])
def test_bad_card_lists_fail_without_write(missing,spare):
    async def run():
        mongo,store=fixture()
        with pytest.raises(ValueError):
            await save(store,missing=missing,spare=spare)
        assert mongo.card_collections.rows == {}
    asyncio.run(run())


def test_matches_have_both_directions_and_exclude_hidden_own_and_unknown():
    async def run():
        _,store=fixture()
        await save(store,missing=[PET],spare=[PET2])
        await save(store,'#QYY','456',missing=[PET2],spare=[PET])
        await store.set_visible('#GYY','789',0,True,player_name='Fixture',clan_tag='#QYY')
        await save(store,'#LYY','123',spare=[PET])
        result=await store.matches('#PYY',iter(['#QYY']))
        assert [row['tag'] for row in result['have']] == ['#QYY']
        assert result['have'][0]['two_way'] and result['have'][0]['return_cards'] == [PET2]
        await store.set_visible('#QYY','456',0,False,player_name='Fixture',clan_tag='#QYY')
        assert (await store.matches('#PYY',['#QYY']))['have'] == []
        assert (await store.matches('#PYY',['#GYY']))['have'] == []
    asyncio.run(run())


def test_within_group_default_and_sort_order():
    own={'tag':'#PYY','clan_tag':'#QYY','discord_id':'123','groups':{'pets':{'missing':[PET],'spare':[]},'heroes':{'missing':[],'spare':[HERO]}}}
    holder={'tag':'#GYY','clan_tag':'#QYY','discord_id':'456','visible':True,'groups':{'pets':{'missing':[],'spare':[PET]},'heroes':{'missing':[HERO],'spare':[]}},'updated_at':1}
    result=card_season.find_matches(own,[holder],['#QYY'])
    assert result['have'][0]['return_cards'] == [] and not result['have'][0]['two_way']
    holder['groups']={'pets':{'missing':[PET2],'spare':[PET]}}
    own['groups']={'pets':{'missing':[PET],'spare':[PET2]}}
    second={**holder,'tag':'#LYY','clan_tag':'#RYY','updated_at':2}
    result=card_season.find_matches(own,[second,holder],['#QYY','#RYY'])
    assert [row['tag'] for row in result['have']] == ['#GYY','#LYY']


def test_ask_record_survives_unknown_send_and_exact_refusal_clears():
    async def run():
        _,store=fixture()
        await save(store,missing=[PET])
        await save(store,'#QYY','456',spare=[PET])
        outcomes=await asyncio.gather(
            store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=100000),
            store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=100000),return_exceptions=True)
        assert sum(isinstance(value,CardConflict) for value in outcomes) == 1
        sent=next(value for value in outcomes if isinstance(value,dict))
        with pytest.raises(CardConflict,match='24 hours'):
            await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=100001)
        restarted=CardCollections(SimpleNamespace(card_collections=store.collection))
        assert len((await restarted.read('#PYY'))['asks']) == 1
        await restarted.clear_refused_ask('#PYY','123',sent['ask']['token'])
        assert (await store.read('#PYY'))['asks'] == []
        await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=100002)
        assert len((await store.read('#PYY'))['asks']) == 1
    asyncio.run(run())


def test_ask_expiry_and_holder_revalidation():
    async def run():
        _,store=fixture()
        await save(store,missing=[PET])
        await save(store,'#QYY','456',spare=[PET])
        await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=100000)
        row=await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=186400)
        assert len((await store.read('#PYY'))['asks']) == 1
        await store.set_visible('#QYY','456',0,False,player_name='Fixture',clan_tag='#QYY')
        with pytest.raises(CardAccessError):
            await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=280000)
    asyncio.run(run())


def test_browse_search_only_visible_entered_family_accounts_and_no_asks():
    async def run():
        _,store=fixture()
        await save(store,missing=[PET])
        await store.set_visible('#QYY','456',0,True,player_name='Fixture',clan_tag='#QYY')
        found=await store.browse(['#QYY'],search='L.A.S.S.I')
        assert found['total'] == 1 and found['rows'][0]['tag'] == '#PYY'
        assert found['card_results'][0]['card']['id'] == PET
        assert found['card_results'][0]['need'] == 1 and found['card_results'][0]['have_spare'] == 0
        assert 'asks' not in found['rows'][0]
        assert (await store.browse(['#QYY'],card_id=HERO))['total'] == 0
        with pytest.raises(ValueError):
            await store.browse(['#QYY'],card_id='bad')
    asyncio.run(run())


def test_settings_off_role_required_cas_and_owner_access():
    async def run():
        mongo,_=fixture();settings=CardEventSettings(mongo)
        assert (await settings.read())['enabled'] is False and mongo.bot_config.rows == {}
        with pytest.raises(ValueError):
            await settings.configure(0,True,None,'123')
        row=await settings.configure(Int64(0),True,'999','123')
        require_access(row,'123',owner_ids=['123'])
        require_access(row,'456',role_ids=['999'])
        with pytest.raises(CardAccessError):
            require_access(row,'456',role_ids=[])
        with pytest.raises(CardConflict):
            await settings.configure(0,False,None,'123')
        row=await settings.configure(1,False,'999','123')
        with pytest.raises(CardAccessError,match='ended'):
            require_access(row,'123',owner_ids=['123'])
        row=await settings.configure(2,True,'999','123')
        assert row['revision'] == 3
    asyncio.run(run())


def test_asks_do_not_conflict_with_group_saves_or_visibility():
    async def run():
        _,store=fixture()
        await save(store,missing=[PET])
        await save(store,'#QYY','456',spare=[PET])
        await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=100000)
        row=await save(store,rev=1,missing=[PET],spare=[PET2])
        assert row['groups']['pets']['revision'] == 2 and len(row['asks']) == 1
        row=await store.set_visible('#PYY','123',0,False,player_name='Fixture',clan_tag='#QYY')
        assert row['groups']['pets']['revision'] == 2 and len(row['asks']) == 1
    asyncio.run(run())


def test_two_existing_different_groups_save_independently():
    async def run():
        _,store=fixture()
        await save(store,missing=[PET])
        rows=await asyncio.gather(save(store,rev=1,spare=[PET]),save(store,rev=0,group='heroes',missing=[HERO]))
        assert all(isinstance(row,dict) for row in rows)
        final=await store.read('#PYY')
        assert final['groups']['pets']['spare'] == [PET]
        assert final['groups']['heroes']['missing'] == [HERO]
    asyncio.run(run())


def test_ten_ask_limit_expiry_and_current_holder_checks():
    async def run():
        mongo,store=fixture()
        await save(store,missing=[PET])
        await save(store,'#QYY','456',spare=[PET])
        own=mongo.card_collections.rows['2027-01:#PYY']
        own['asks']=[{'token':f'{i:032x}','holder_tag':'#GYY','card_id':PET2,'at':100000} for i in range(10)]
        with pytest.raises(CardConflict,match='at most 10'):
            await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=100001)
        await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=186400)
        assert len(own['asks']) == 1
        await save(store,'#QYY','456',rev=1,spare=[])
        with pytest.raises(CardConflict,match='cards changed'):
            await store.record_ask('#PYY','123','#QYY',PET,['#QYY'],now=280000)
    asyncio.run(run())


def test_500_member_order_and_pagination_without_large_response():
    async def run():
        mongo,store=fixture()
        await save(store,missing=[PET],spare=[PET2])
        alphabet='0289PYLQGRJCUV'
        for n in range(500):
            tag='#G'+alphabet[n//196]+alphabet[(n//14)%14]+alphabet[n%14]
            row=store.empty(tag)
            row.update(discord_id=str(n+1000),player_name=f'Member {n:03}',clan_tag='#QYY',updated_at=n,
                       groups={'pets':{'missing':[PET2],'spare':[PET],'revision':1,'saved_at':n}})
            mongo.card_collections.rows[row['_id']]=row
        found=await store.matches('#PYY',['#QYY'],offset=450,limit=50)
        assert found['have_total'] == 500 and len(found['have']) == 50
        assert found['have'][0]['updated_at'] == 49 and found['have'][-1]['updated_at'] == 0
        visible=await store.browse(['#QYY'],search='Discord nickname',member_ids=['1450'])
        assert visible['total'] == 1 and visible['rows'][0]['player_name'] == 'Member 450'
        assert all('asks' not in row for row in visible['rows'])
    asyncio.run(run())
