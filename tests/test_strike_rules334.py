"""Approved strike rules over isolated in-memory ledgers and Discord role fixtures."""
import asyncio
from copy import deepcopy
from pathlib import Path
import ast
from unittest.mock import AsyncMock
import sqlite3

import pytest

from utils.constants import FWA_REP_ROLE_ID
from utils.fwa_war_plan_store import WarPlanStore
from utils.recruit_links import PlayerOwners
from utils.strike_store import status_of, war_key
from tests.test_strike_streaks import Collection, setup, war, capture, GUILD, CLAN, PLAYER

OTHER = "#PC9YGL0JQ"


@pytest.mark.parametrize("outcome,reason", [
    ("win", None), ("mismatch", None), ("lose", "lose"),
    ("blacklisted", "blacklisted"), (None, "no_plan"),
])
def test_fwa_plan_outcomes(monkeypatch, outcome, reason):
    async def run():
        db, service = setup()
        db.clans.rows["clan"]["type"] = "FWA"
        db.fwa_war_plans = Collection()
        monkeypatch.setattr(WarPlanStore, "outcome", AsyncMock(return_value=(outcome, "Plan fixture")))
        result = await service.process_war(GUILD, war(1, attacks=0))
        row = next(iter(db.strike_records.rows.values()))
        assert result["strikes"] == (outcome == "win")
        assert row["kind"] == ("strike" if outcome == "win" else "mismatch" if outcome == "mismatch" else "plan_neutral")
        assert row["neutral_reason"] == reason
        assert row["war_plan_reason"] == "Plan fixture"
        if reason:
            assert status_of(row) == "plan_neutral"
    asyncio.run(run())


def test_failed_plan_is_neutral(monkeypatch):
    async def run():
        db, service = setup()
        db.clans.rows["clan"]["type"] = "FWA"
        db.fwa_war_plans = Collection()
        monkeypatch.setattr(WarPlanStore, "outcome", AsyncMock(side_effect=RuntimeError("fixture failure")))
        assert (await service.process_war(GUILD, war(1, attacks=0)))["strikes"] == 0
        row = next(iter(db.strike_records.rows.values()))
        assert row["neutral_reason"] == "no_plan"
        assert row["war_plan_reason"] == "War plan check failed"
    asyncio.run(run())


def test_lazy_neutral_preserves_streak_and_does_not_block_next():
    async def run():
        db, service = setup()
        await capture(db, service, 0)
        before = deepcopy(db.strike_profiles.rows)
        db.clans.rows["clan"]["type"] = "CWL"
        item = await capture(db, service, 1, attacks=0, apply=False)
        result = await service.process_war(GUILD, item, official_capture=True)
        assert result["strikes"] == 0 and result["deferred_count"] == 0
        saved = db.strike_records.rows[f"war:{GUILD}:{war_key(item)}:{PLAYER}"]
        assert saved["kind"] == "plan_neutral" and saved["neutral_reason"] == "lazy_clan"
        assert not saved.get("streak_eligible")
        assert db.strike_profiles.rows == before
        db.clans.rows["clan"]["type"] = "Tactical"
        assert (await capture(db, service, 2))["deferred_count"] == 0
        assert db.strike_profiles.rows[f"{GUILD}:{PLAYER}"]["streak_count"] == 2
    asyncio.run(run())


@pytest.mark.parametrize('saved', [False, True])
def test_rep_role_exempts_fwa_account_but_same_member_main_account_is_struck(monkeypatch, saved):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = 'FWA'
        db.clans.rows['main'] = {'_id': 'main', 'tag': '#2UVGQUJ', 'type': 'Tactical'}
        db.fwa_war_plans = Collection()
        monkeypatch.setattr(WarPlanStore, 'outcome', AsyncMock(return_value=('win', 'fixture')))
        if saved:
            db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
        else:
            db.strike_settings.rows.clear()
        before = deepcopy(db.strike_settings.rows)
        service.role_resolver = AsyncMock(return_value=[FWA_REP_ROLE_ID])
        service.link_resolver = AsyncMock(return_value=PlayerOwners(
            owners={PLAYER: 9, OTHER: 9}, unavailable=(), conflicts=()))
        first = await service.process_war(GUILD, war(1, attacks=0))
        item = war(2, attacks=0)
        item['clan_tag'] = '#2UVGQUJ'
        item['members'] = [{'tag': OTHER, 'attacks': 0}]
        second = await service.process_war(GUILD, item)
        rows = {row['player_tag']: row for row in db.strike_records.rows.values()}
        assert first['strikes'] == 0 and rows[PLAYER]['kind'] == 'exempt'
        assert rows[PLAYER]['exemption'] == 'role'
        assert second['strikes'] == 1 and rows[OTHER]['kind'] == 'strike'
        assert db.strike_settings.rows == before
    asyncio.run(run())


@pytest.mark.parametrize('clan_type', ['FWA', 'Tactical', 'Flexible Fun'])
def test_other_exempt_roles_keep_working_in_every_striking_clan(monkeypatch, clan_type):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = clan_type
        db.fwa_war_plans = Collection()
        monkeypatch.setattr(WarPlanStore, 'outcome', AsyncMock(return_value=('win', 'fixture')))
        db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID, 778899]
        service.role_resolver = AsyncMock(return_value=[778899])
        result = await service.process_war(GUILD, war(1, attacks=0))
        row = next(iter(db.strike_records.rows.values()))
        assert result['strikes'] == 0 and row['kind'] == 'exempt' and row['exemption'] == 'role'
    asyncio.run(run())


@pytest.mark.parametrize('clan_type', ['FWA', 'Tactical'])
@pytest.mark.parametrize('failure', ['unknown', 'unavailable'])
def test_unknown_roles_defer_without_a_strike(monkeypatch, clan_type, failure):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = clan_type
        db.fwa_war_plans = Collection()
        monkeypatch.setattr(WarPlanStore, 'outcome', AsyncMock(return_value=('win', 'fixture')))
        db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
        service.role_resolver = AsyncMock(return_value=None) if failure == 'unknown' else AsyncMock(side_effect=RuntimeError('fixture'))
        result = await service.process_war(GUILD, war(1, attacks=0))
        assert result['applied'] == 0 and result['deferred_count'] == 1
        assert result['deferred_accounts'][0]['reason'] == 'Discord roles unavailable'
        assert not db.strike_records.rows and not db.strike_profiles.rows
    asyncio.run(run())


def test_rep_role_stays_default_and_can_be_removed_and_added():
    async def run():
        db, service = setup()
        db.strike_settings.rows.clear()
        assert (await service.settings(GUILD))['exempt_role_ids'] == [FWA_REP_ROLE_ID]
        await service.set_exempt_roles(GUILD, [], 9)
        assert db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] == []
        await service.set_exempt_roles(GUILD, [FWA_REP_ROLE_ID], 9, strike_limit=5)
        assert db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] == [FWA_REP_ROLE_ID]
        assert db.strike_settings.rows[str(GUILD)]['strike_limit'] == 5
    asyncio.run(run())


def test_strike_capture_and_import_do_not_read_sqlite_or_import_rep_list(monkeypatch):
    import utils.strike_store as strike_store
    source = Path(strike_store.__file__)
    assert not source.with_name('fwa_rep_accounts.py').exists()
    imports = [node.module for node in ast.walk(ast.parse(source.read_text())) if isinstance(node, ast.ImportFrom)]
    assert 'utils.fwa_rep_accounts' not in imports
    monkeypatch.setenv('CWL_WEB_DB_PATH', '/unavailable/bonuses-only.sqlite')
    monkeypatch.setattr(sqlite3, 'connect', lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('strike processing must not read SQLite')))
    async def run():
        db, service = setup()
        db.strike_imports = Collection()
        assert (await capture(db, service, 1, attacks=0))['strikes'] == 1
        preview = await service.preview_import(GUILD, [war(2, attacks=0)], 9)
        assert preview['strikes'] == 1
        assert (await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']]))['strikes'] == 1
        context = next(iter(db.strike_war_snapshots.rows.values()))['strike_rule_context']
        assert set(context) == {'clan_type', 'outcome', 'plan_reason', 'legacy'}
    asyncio.run(run())


def test_official_retry_freezes_clan_type_and_plan(monkeypatch):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = 'FWA'
        db.fwa_war_plans = Collection()
        db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
        service.role_resolver = AsyncMock(side_effect=lambda guild, member: [FWA_REP_ROLE_ID] if member == 9 else [])
        outcome = AsyncMock(return_value=('win', 'fixture win'))
        monkeypatch.setattr(WarPlanStore, 'outcome', outcome)
        service.link_resolver = AsyncMock(return_value=PlayerOwners(owners={OTHER: 9}, unavailable=(), conflicts=(PLAYER,),
            provider_owners={PLAYER: {'ClashKing': '10', 'ClashPerk': '11'}}))
        item = await capture(db, service, 1, attacks=0, apply=False)
        item['members'].append({'tag': OTHER, 'attacks': 0})
        first = await service.process_war(GUILD, item, official_capture=True)
        assert first['deferred_count'] == 0 and first['strikes'] == 1
        snapshot = next(iter(db.strike_war_snapshots.rows.values()))
        assert set(snapshot['strike_rule_context']) == {'clan_type', 'outcome', 'plan_reason', 'legacy'}
        prior = deepcopy(db.strike_records.rows)
        outcome.return_value = ('lose', 'changed')
        db.clans.rows['clan']['type'] = 'CWL'
        service.link_resolver = AsyncMock(return_value=PlayerOwners(owners={}, unavailable=(), conflicts=()))
        second = await service.process_war(GUILD, item, official_capture=True)
        assert second['strikes'] == 0 and second['existing'] == 2 and outcome.await_count == 1
        metadata = {'member_id', 'link_status', 'link_reason', 'link_candidates', 'link_owner_name', 'link_conflict_audit'}
        assert all({key: value for key, value in db.strike_records.rows[row_id].items() if key not in metadata}
                   == {key: value for key, value in row.items() if key not in metadata}
                   for row_id, row in prior.items())
        current = db.strike_records.rows[f'war:{GUILD}:{war_key(item)}:{PLAYER}']
        assert current['member_id'] is None and current['link_status'] == 'unlinked'
        assert current['link_conflict_audit'][0]['link_candidates'] == {'clashking': 10, 'clashperk': 11}
        assert db.strike_records.rows[f'war:{GUILD}:{war_key(item)}:{PLAYER}']['kind'] == 'strike'
    asyncio.run(run())


def test_legacy_partial_capture_preserves_previous_classification(monkeypatch):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = 'FWA'
        db.fwa_war_plans = Collection()
        monkeypatch.setattr(WarPlanStore, 'outcome', AsyncMock(return_value=('lose', 'old loss')))
        item = await capture(db, service, 1, attacks=0, apply=False)
        item['members'].append({'tag': OTHER, 'attacks': 0})
        rows = await service._war_rows(GUILD, item, rules334=False)
        await db.strike_records.insert_one(rows[0])
        prior = deepcopy(db.strike_records.rows)
        result = await service.process_war(GUILD, item, official_capture=True)
        assert result['strikes'] == 1
        assert all(db.strike_records.rows[key] == row for key, row in prior.items())
        assert next(iter(db.strike_war_snapshots.rows.values()))['strike_rule_context']['legacy'] is True
        assert {row['kind'] for row in db.strike_records.rows.values()} == {'strike'}
    asyncio.run(run())


def test_war_lookup_neutral_reasons_are_exact_or_mixed():
    from tests.test_strike_ux_backend import setup as lookup_setup, record
    async def run():
        db, service = lookup_setup()
        for identity, reason in [('a', 'lose'), ('b', 'lose')]:
            await db.strike_records.insert_one(record(identity, source='war', war_key='fixture-war',
                kind='plan_neutral', neutral_reason=reason))
        entry = (await service.war_page(1))['items'][0]
        assert entry['plan_neutral'] == 1 and entry['neutral_reasons'] == ['lose']
        assert entry['neutral_reason'] == 'lose'
        await db.strike_records.insert_one(record('c', source='war', war_key='fixture-war',
            kind='plan_neutral', neutral_reason='no_plan'))
        entry = (await service.war_page(1))['items'][0]
        assert set(entry['neutral_reasons']) == {'lose', 'no_plan'}
        assert entry['neutral_reason'] is None
    asyncio.run(run())


@pytest.mark.parametrize('clan_type,outcome,roles,kind,exemption', [
    ('FWA', 'lose', [FWA_REP_ROLE_ID], 'plan_neutral', None),
    ('FWA', 'blacklisted', [], 'plan_neutral', None),
    ('FWA', None, [], 'plan_neutral', None),
    ('FWA', 'win', [FWA_REP_ROLE_ID], 'exempt', 'role'),
    ('FWA', 'win', [], 'strike', None),
    ('CWL', None, [FWA_REP_ROLE_ID], 'plan_neutral', None),
    ('Tactical', None, [FWA_REP_ROLE_ID], 'strike', None),
    ('Flexible Fun', None, [FWA_REP_ROLE_ID], 'strike', None),
])
def test_import_uses_new_rules_and_preview_apply_parity(monkeypatch, clan_type, outcome, roles, kind, exemption):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = clan_type
        db.fwa_war_plans = Collection()
        db.strike_imports = Collection()
        db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
        service.role_resolver = AsyncMock(return_value=roles)
        monkeypatch.setattr(WarPlanStore, 'outcome', AsyncMock(return_value=(outcome, 'import fixture')))
        preview = await service.preview_import(GUILD, [war(1, attacks=0)], 9)
        assert preview['deferred_count'] == 0 and len(preview['items']) == 1
        assert preview['items'][0]['kind'] == kind
        applied = await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']])
        assert applied['applied'] == 1 and applied['strikes'] == preview['strikes'] == (kind == 'strike')
        row = next(iter(db.strike_records.rows.values()))
        assert row['kind'] == kind and row['exemption'] == exemption
        assert not row.get('streak_eligible') and not db.strike_profiles.rows
        before = deepcopy(db.strike_records.rows)
        await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']])
        assert db.strike_records.rows == before
    asyncio.run(run())


@pytest.mark.parametrize('outage_phase', ['preview', 'apply'])
def test_import_unknown_roles_are_visible_and_never_write_strikes(outage_phase):
    async def run():
        db, service = setup()
        db.strike_imports = Collection()
        db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
        service.role_resolver = AsyncMock(return_value=None if outage_phase == 'preview' else [])
        preview = await service.preview_import(GUILD, [war(1, attacks=0)], 9)
        if outage_phase == 'preview':
            assert preview['deferred_count'] == 1 and preview['summary']['strikes'] == 0
            assert preview['deferred_accounts'][0]['reason'] == 'Discord roles unavailable'
            service.role_resolver = AsyncMock(return_value=[])
        else:
            service.role_resolver = AsyncMock(return_value=None)
        result = await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']])
        assert result['deferred_count'] == 1 and result['strikes'] == 0
        assert not db.strike_records.rows
    asyncio.run(run())


@pytest.mark.parametrize('drift', ['plan', 'clan', 'role'])
def test_import_drift_cannot_promote_reviewed_neutral_or_exempt_row(monkeypatch, drift):
    async def run():
        db, service = setup()
        db.strike_imports = Collection()
        db.fwa_war_plans = Collection()
        outcome = AsyncMock(return_value=('lose', 'fixture'))
        monkeypatch.setattr(WarPlanStore, 'outcome', outcome)
        if drift == 'plan': db.clans.rows['clan']['type'] = 'FWA'
        if drift == 'clan': db.clans.rows['clan']['type'] = 'CWL'
        if drift == 'role':
            db.clans.rows['clan']['type'] = 'FWA'
            db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
            service.role_resolver = AsyncMock(return_value=[FWA_REP_ROLE_ID])
            outcome.return_value = ('win', 'fixture')
        preview = await service.preview_import(GUILD, [war(1, attacks=0)], 9)
        db.clans.rows['clan']['type'] = 'Tactical'
        outcome.return_value = ('win', 'changed')
        service.role_resolver = AsyncMock(return_value=[])
        result = await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']])
        assert result['strikes'] == 0
        assert not any(row['kind'] == 'strike' for row in db.strike_records.rows.values())
        assert result['deferred_count'] == (drift != 'role')
    asyncio.run(run())


@pytest.mark.parametrize('before,after', [('lose', 'blacklisted'), ('lose', None), ('win', 'lose')])
def test_import_neutral_reason_or_disposition_drift_requires_fresh_preview(monkeypatch, before, after):
    async def run():
        db, service = setup()
        db.strike_imports = Collection()
        db.fwa_war_plans = Collection()
        db.clans.rows['clan']['type'] = 'FWA'
        outcome = AsyncMock(return_value=(before, 'before'))
        monkeypatch.setattr(WarPlanStore, 'outcome', outcome)
        preview = await service.preview_import(GUILD, [war(1, attacks=0)], 9)
        outcome.return_value = (after, 'after')
        result = await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']])
        assert result['deferred_count'] == 1 and result['applied'] == 0
        assert result['deferred_accounts'][0]['reason'] == 'War plan changed; create a new preview'
        assert not db.strike_records.rows
    asyncio.run(run())
