import asyncio
from copy import deepcopy
from types import SimpleNamespace as S

from bson.int64 import Int64
from pymongo.errors import DuplicateKeyError
import pytest

from utils import ticket_decision_content as content
from utils.mongo_routes import PARENT_ALIASES


class Collection:
    def __init__(self):
        self.docs = {}
        self.reads = 0
        self.writes = 0

    async def find_one(self, query):
        self.reads += 1
        return deepcopy(self.docs.get(query['_id']))

    async def update_one(self, query, update, upsert=False):
        self.writes += 1
        key = query['_id']
        old = self.docs.get(key)
        if old is not None and old['revision'] != query['revision']:
            if upsert:
                raise DuplicateKeyError('duplicate synthetic key')
            return S(matched_count=0, upserted_id=None)
        if old is None and not upsert:
            return S(matched_count=0, upserted_id=None)
        self.docs[key] = dict(deepcopy(update['$set']), _id=key)
        return S(matched_count=int(old is not None), upserted_id=key if old is None else None)


def test_defaults_exact_copy_and_fresh_ordered_fields():
    approval = content.defaults('approval')
    denial = content.defaults('denial')
    assert list(approval['sections']) == list(content.FIELDS['approval'])
    assert list(denial['sections']) == list(content.FIELDS['denial'])
    assert approval['sections']['application_approved']['body'] == (
        '**Congratulations!** Warriors United accepted you. A recruiter will send you your clan invite. '
        'This ticket stays open, so you can ask questions here. To find it again, use the **My ticket** button on the panel.'
    )
    assert approval['sections']['account_approved']['body'] == 'Staff approved your new account.'
    assert denial['sections']['application_opening']['body'] == 'we are sorry to tell you that we denied your application.'
    assert denial['sections']['account_opening']['body'] == 'staff denied your new account.'
    assert denial['sections']['fwa_reason']['body'] == ('We are sorry, but you do not meet the criteria for Warriors United. '
        'This link lists other FWA clans that may have a spot for you.\n\n'
        'https://band.us/@reqfwa\n\nGood luck!')
    assert denial['sections']['main_reason']['body'] == ('We are sorry, but you do not meet the criteria for Warriors United. '
        'This link lists other clans that may have a spot for you.\n\n'
        'https://discord.com/invite/clashofclans\n\nGood luck!')
    approval['sections']['account_approved']['body'] = 'changed'
    assert content.defaults('approval')['sections']['account_approved']['body'] == 'Staff approved your new account.'
    assert PARENT_ALIASES['ticket_decision_templates'] == 'ticket_setup'


@pytest.mark.parametrize('kind', ['approval', 'denial'])
def test_no_read_writes_first_save_cas_and_int64(kind):
    async def run():
        coll = Collection()
        mongo = S(ticket_decision_templates=coll)
        template = await content.load(mongo, '10', kind)
        assert coll.docs == {} and coll.writes == 0
        saved = await content.save(mongo, 10, kind, template, 20)
        assert saved['revision'] == 1 and saved['guild_id'] == 10 and saved['kind'] == kind
        assert saved['updated_by'] == 20 and saved['updated_at'].utcoffset().total_seconds() == 0
        assert set(coll.docs) == {f'10:{kind}'}
        with pytest.raises(ValueError, match='Another editor'):
            await content.save(mongo, 10, kind, template, 20)
        saved['revision'] = Int64(1)
        saved['schema_version'] = Int64(1)
        updated = await content.save(mongo, 10, kind, saved, 20)
        assert updated['revision'] == 2
        with pytest.raises(ValueError, match='Another editor'):
            await content.save(mongo, 10, kind, saved, 20)
        coll.docs[f'10:{kind}']['revision'] = Int64(2)
        loaded = await content.load(mongo, 10, kind)
        assert loaded['revision'] == Int64(2)
        loaded['sections'].clear()
        assert coll.docs[f'10:{kind}']['sections']
        assert (await content.load(mongo, 11, kind))['revision'] == 0
    asyncio.run(run())


def test_simultaneous_first_saves_have_one_winner():
    async def run():
        coll = Collection()
        mongo = S(ticket_decision_templates=coll)
        template = content.defaults('approval')
        results = await asyncio.gather(*(content.save(mongo, 10, 'approval', template, actor) for actor in [20, 21]), return_exceptions=True)
        assert sum(isinstance(result, dict) for result in results) == 1
        assert sum(isinstance(result, ValueError) and str(result) == content.CONFLICT for result in results) == 1
        assert coll.docs['10:approval']['revision'] == 1
    asyncio.run(run())


@pytest.mark.parametrize('field', list(content.LIMITS))
def test_body_boundaries_preserve_whitespace(field):
    kind = next(kind for kind, fields in content.FIELDS.items() if field in fields)
    for body in [None, 3, True, '', ' \n ', 'x' * (content.LIMITS[field] + 1)]:
        template = content.defaults(kind)
        template['sections'][field]['body'] = body
        with pytest.raises(ValueError):
            content.validate(kind, template)
    for body in ['x' * content.LIMITS[field], '  Keep\nexactly  ']:
        template = content.defaults(kind)
        template['sections'][field]['body'] = body
        content.validate(kind, template)
        assert template['sections'][field]['body'] == body


@pytest.mark.parametrize('value', [True, False, -1, 1.5, '1', None, 2**63])
def test_revision_is_strict(value):
    template = content.defaults('approval')
    template['revision'] = value
    with pytest.raises(ValueError):
        content.validate('approval', template)


@pytest.mark.parametrize('change', [
    lambda t: t.update(schema_version=True),
    lambda t: t.update(unknown=1),
    lambda t: t['sections'].pop('application_approved'),
    lambda t: t['sections'].update(custom={'title':'','body':'bad'}),
    lambda t: t['sections']['application_approved'].update(title='Changed'),
    lambda t: t['sections']['application_approved'].update(extra='bad'),
])
def test_strict_shape(change):
    template = content.defaults('approval')
    change(template)
    with pytest.raises(ValueError):
        content.validate('approval', template)


def test_invalid_load_is_rejected_without_repair_or_write():
    async def run():
        coll = Collection()
        coll.docs['10:denial'] = dict(content.defaults('denial'), _id='10:denial', guild_id=10, kind='denial')
        coll.docs['10:denial']['sections']['fwa_reason']['body'] = ''
        mongo = S(ticket_decision_templates=coll)
        with pytest.raises(ValueError):
            await content.load(mongo, 10, 'denial')
        assert coll.writes == 0
        with pytest.raises(ValueError):
            await content.load(mongo, 10, 'bad-kind')
        assert coll.reads == 1
    asyncio.run(run())


def test_longest_denial_frame_is_below_discord_limit():
    # Longest signed 64-bit applicant ID, fixed frame, opening + canned/custom reason.
    for opening in ['application_opening', 'account_opening']:
        for reason_limit in [content.LIMITS['fwa_reason'], content.LIMITS['main_reason'], 1000]:
            text = f'<@{2**63-1}>, ' + 'x' * content.LIMITS[opening] + '\n\n## **Reason:**\n' + 'x' * reason_limit
            assert len(text) < 4000


@pytest.mark.parametrize('identity', [{'guild_id':True}, {'guild_id':11}, {'kind':'approval'}, {'_id':'11:denial'}])
def test_load_rejects_wrong_record_identity(identity):
    async def run():
        coll = Collection()
        document = dict(content.defaults('denial'), _id='10:denial', guild_id=10, kind='denial')
        document.update(identity)
        coll.docs['10:denial'] = document
        with pytest.raises(ValueError):
            await content.load(S(ticket_decision_templates=coll), 10, 'denial')
        assert coll.writes == 0
    asyncio.run(run())
