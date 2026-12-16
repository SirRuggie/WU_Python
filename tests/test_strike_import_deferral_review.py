"""Independent per-account import deferral and approval regressions."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from test_strike_review import Collection, Mongo
from utils.recruit_links import PlayerOwners
from utils.strike_store import StrikeService


A = '#PC9YGL0JL'
B = '#8GG82'
C = '#YLC820G'


def war():
    return {'clan_tag': '#2UVGQU9', 'opponent_tag': '#8GG8',
            'end_time': datetime.now(timezone.utc) - timedelta(hours=1),
            'type': 'regular', 'state': 'warEnded', 'attacks_per_member': 2,
            'complete': True,
            'members': [{'tag': value, 'name': value, 'attacks': 0} for value in (A, B, C)]}


def test_per_account_conflict_and_role_outage_do_not_block_genuinely_unlinked_miss():
    async def run():
        db = Mongo()
        db.strike_imports = Collection()
        status = {'disputed': True, 'roles_up': False}
        async def links(tags):
            return PlayerOwners(owners={C: '456', **({} if status['disputed'] else {A: '789'})},
                                conflicts=(A,) if status['disputed'] else (),
                                provider_owners={A: {'ClashKing': '123', 'ClashPerk': '789'}})
        async def roles(guild, member):
            return [] if status['roles_up'] or member != 456 else None
        ledger = StrikeService(db, link_resolver=links, role_resolver=roles)
        current_war = war()
        first = await ledger.preview_import(123, [current_war], actor_id=999)
        assert first['wars'] == 1 and first['strikes'] == 2
        assert first['deferred_count'] == 1
        items = {row['player_tag']: row for row in first['items']}
        assert set(items) == {A, B}
        assert items[A]['member_id'] == 789
        assert items[A]['link_status'] == 'resolved_conflict'
        assert items[A]['link_reason'] == 'clashperk_preferred'
        assert items[B]['link_status'] == 'unlinked'
        assert {row['player_tag'] for row in first['deferred_accounts']} == {C}
        approved = db.strike_imports.rows[first['preview_id']]['approved_rows']
        assert len(approved) == 2

        status.update(disputed=False, roles_up=True)
        applied = await ledger.apply_import(123, first['preview_id'], 999, war_keys=[war['war_key'] for war in first['war_list']])
        assert applied['applied'] == 2 and applied['strikes'] == 2
        assert applied['deferred_count'] == 1
        assert {row['player_tag'] for row in db.strike_records.rows.values()} == {A, B}

        second = await ledger.preview_import(123, [current_war], actor_id=999)
        assert second['strikes'] == 1 and second['existing'] == 2
        once = await ledger.apply_import(123, second['preview_id'], 999, war_keys=[war['war_key'] for war in second['war_list']])
        twice = await ledger.apply_import(123, second['preview_id'], 999, war_keys=[war['war_key'] for war in second['war_list']])
        assert once['applied'] == 1 and twice['applied'] == 0
        assert len(db.strike_records.rows) == 3
    asyncio.run(run())


def test_link_provider_outage_cannot_be_recorded_as_unlinked():
    async def run():
        db = Mongo()
        db.strike_imports = Collection()
        async def links(tags):
            return PlayerOwners(owners={}, unavailable=('ClashKing',))
        ledger = StrikeService(db, link_resolver=links, role_resolver=lambda guild, member: [])
        report = await ledger.preview_import(123, [war()], actor_id=999)
        assert report['wars'] == 0 and report['strikes'] == 0
        assert report['items'] == [] and len(report['skipped']) == 1
        with pytest.raises(RuntimeError, match='links unavailable'):
            await ledger.process_war(123, war())
        assert db.strike_records.rows == {}
    asyncio.run(run())


@pytest.mark.parametrize('attacks,kind', [(0, 'strike'), (1, 'missed'), (2, 'completed')])
def test_conflicted_import_records_chosen_owner_with_normal_kind(attacks, kind):
    from unittest.mock import AsyncMock

    async def run():
        db = Mongo()
        db.strike_imports = Collection()
        db.strike_profiles = Collection()
        ledger = StrikeService(db, link_resolver=AsyncMock(return_value=PlayerOwners(
            owners={}, conflicts=(A,), unavailable=(),
            provider_owners={A: {'ClashKing': '123', 'ClashPerk': '456'}})),
            role_resolver=AsyncMock(return_value=[]))
        ledger._exemption = AsyncMock(wraps=ledger._exemption)
        item = war()
        item['members'] = [{'tag': A, 'name': 'Disputed player', 'attacks': attacks}]
        preview = await ledger.preview_import(123, [item], actor_id=999)
        assert preview['deferred_count'] == 0 and len(preview['items']) == 1
        row = preview['items'][0]
        assert row['kind'] == kind and row['member_id'] == 456
        assert row['link_status'] == 'resolved_conflict' and row['link_reason'] == 'clashperk_preferred'
        applied = await ledger.apply_import(123, preview['preview_id'], 999, war_keys=[war['war_key'] for war in preview['war_list']])
        assert applied['deferred_count'] == 0 and applied['applied'] == 1
        stored = next(iter(db.strike_records.rows.values()))
        assert stored['kind'] == kind and stored['member_id'] == 456
        assert stored['link_status'] == 'resolved_conflict' and stored['link_reason'] == 'clashperk_preferred'
        assert not stored.get('streak_eligible') and not stored.get('streak_receipt')
        assert await db.strike_profiles.find_one({'_id': '123:' + A}) is None
        assert (await ledger.apply_import(123, preview['preview_id'], 999, war_keys=[war['war_key'] for war in preview['war_list']]))['applied'] == 0
        assert all(call.args[2] == 456 for call in ledger._exemption.await_args_list)
    asyncio.run(run())


def test_ordinary_completed_import_stays_outside_the_history_only_preview():
    from unittest.mock import AsyncMock

    async def run():
        db = Mongo()
        db.strike_imports = Collection()
        ledger = StrikeService(db, link_resolver=AsyncMock(return_value=PlayerOwners(owners={})))
        item = war()
        item['members'] = [{'tag': A, 'attacks': 2}]
        preview = await ledger.preview_import(123, [item], actor_id=999)
        assert preview['wars'] == 1 and preview['deferred_count'] == 0
        assert preview['items'] == [] and preview['summary']['history_only'] == 0
        assert (await ledger.apply_import(123, preview['preview_id'], 999, war_keys=[war['war_key'] for war in preview['war_list']]))['applied'] == 0
        assert db.strike_records.rows == {}
    asyncio.run(run())


def test_completed_conflict_history_row_respects_explicit_import_exclusion():
    from unittest.mock import AsyncMock

    async def run():
        db = Mongo()
        db.strike_imports = Collection()
        db.strike_profiles = Collection()
        ledger = StrikeService(db, link_resolver=AsyncMock(return_value=PlayerOwners(
            conflicts=(A,), provider_owners={A: {'ClashKing': '123', 'ClashPerk': '456'}})),
            role_resolver=AsyncMock(return_value=[]))
        item = war()
        item['members'] = [{'tag': A, 'name': 'Chosen conflict fixture', 'attacks': 2},
                           {'tag': B, 'name': 'Ordinary completed fixture', 'attacks': 2}]
        preview = await ledger.preview_import(123, [item], actor_id=999)
        assert len(preview['items']) == 1 and preview['items'][0]['player_tag'] == A
        row = preview['items'][0]
        assert row['kind'] == 'completed' and preview['summary']['history_only'] == 1
        assert db.strike_imports.rows[preview['preview_id']]['approved_rows'] == {row['_id']: 'completed'}
        result = await ledger.apply_import(123, preview['preview_id'], 999, excluded_keys=[row['_id']], war_keys=[war['war_key'] for war in preview['war_list']])
        assert result['applied'] == 0 and result['excluded'] == 1
        assert db.strike_records.rows == {} and db.strike_profiles.rows == {}
    asyncio.run(run())
