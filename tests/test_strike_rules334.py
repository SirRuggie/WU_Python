"""Approved strike rules over isolated in-memory ledgers and SQLite fixtures."""
import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock
import sqlite3

import pytest

from utils.constants import FWA_REP_ROLE_ID
from utils.fwa_rep_accounts import read_rep_tags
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


def test_rep_exempts_only_listed_tag_and_ignores_saved_role():
    async def run():
        db, service = setup()
        service.rep_resolver = lambda: {PLAYER}
        service.role_resolver = AsyncMock(return_value=[FWA_REP_ROLE_ID])
        service.link_resolver = AsyncMock(return_value=PlayerOwners(owners={PLAYER: 9, OTHER: 9}, unavailable=(), conflicts=()))
        db.strike_settings.rows[str(GUILD)]["exempt_role_ids"] = [FWA_REP_ROLE_ID]
        settings_before = deepcopy(db.strike_settings.rows)
        item = war(1, attacks=0)
        item["members"].append({"tag": OTHER, "attacks": 0})
        result = await service.process_war(GUILD, item)
        rows = {row["player_tag"]: row for row in db.strike_records.rows.values()}
        assert result["strikes"] == 1
        assert rows[PLAYER]["exemption"] == "fwa_rep"
        assert rows[OTHER]["kind"] == "strike"
        assert db.strike_settings.rows == settings_before
        service.role_resolver.assert_not_awaited()
    asyncio.run(run())


def test_rep_read_failure_defers_every_account_without_writes():
    async def run():
        db, service = setup()
        def fail():
            raise sqlite3.OperationalError("fixture missing")
        service.rep_resolver = fail
        item = war(1, attacks=0)
        item["members"].append({"tag": OTHER, "attacks": 2})
        result = await service.process_war(GUILD, item)
        assert result["applied"] == 0 and result["deferred_count"] == 2
        assert {row["reason"] for row in result["deferred_accounts"]} == {"FWA Rep list unavailable"}
        assert db.strike_records.rows == {} and db.strike_profiles.rows == {}
    asyncio.run(run())


def test_rep_reader_reads_once_and_sqlite_stays_readonly(tmp_path, monkeypatch):
    path = tmp_path / "reps.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE bonus_raffle_rep_accounts (tag TEXT)")
        db.execute("INSERT INTO bonus_raffle_rep_accounts VALUES (?)", (PLAYER.lower(),))
    before = path.read_bytes()
    monkeypatch.setenv("CWL_WEB_DB_PATH", str(path))
    assert read_rep_tags() == {PLAYER}
    assert path.read_bytes() == before
    async def run():
        _, service = setup()
        calls = []
        service.rep_resolver = lambda: calls.append(1) or set()
        await service.process_war(GUILD, war(1, attacks=0))
        assert calls == [1]
    asyncio.run(run())


def test_rep_reader_missing_database_never_creates_file(tmp_path, monkeypatch):
    path = tmp_path / "absent.sqlite"
    monkeypatch.setenv("CWL_WEB_DB_PATH", str(path))
    with pytest.raises(sqlite3.OperationalError):
        read_rep_tags()
    assert not path.exists()


def test_retired_role_cannot_be_added_but_existing_settings_can_be_retained():
    async def run():
        db, service = setup()
        with pytest.raises(ValueError, match="FWA Rep role"):
            await service.set_exempt_roles(GUILD, [FWA_REP_ROLE_ID], 9)
        db.strike_settings.rows[str(GUILD)]["exempt_role_ids"] = [FWA_REP_ROLE_ID]
        await service.set_exempt_roles(GUILD, [FWA_REP_ROLE_ID], 9, strike_limit=5)
        assert db.strike_settings.rows[str(GUILD)]["exempt_role_ids"] == [FWA_REP_ROLE_ID]
        assert db.strike_settings.rows[str(GUILD)]["strike_limit"] == 5
    asyncio.run(run())


def test_official_retry_freezes_only_roster_rep_tags_and_plan(monkeypatch):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = 'FWA'
        db.fwa_war_plans = Collection()
        outcome = AsyncMock(return_value=('win', 'fixture win'))
        monkeypatch.setattr(WarPlanStore, 'outcome', outcome)
        calls = []
        service.rep_resolver = lambda: calls.append(1) or {OTHER, '#P999'}
        service.link_resolver = AsyncMock(return_value=PlayerOwners(owners={}, unavailable=(), conflicts=(PLAYER,)))
        item = await capture(db, service, 1, attacks=0, apply=False)
        item['members'].append({'tag': OTHER, 'attacks': 0})
        first = await service.process_war(GUILD, item, official_capture=True)
        assert first['deferred_count'] == 1
        snapshot = next(iter(db.strike_war_snapshots.rows.values()))
        assert snapshot['strike_rule_context']['rep_tags'] == [OTHER]
        prior = deepcopy(db.strike_records.rows)
        outcome.return_value = ('lose', 'changed')
        db.clans.rows['clan']['type'] = 'CWL'
        service.rep_resolver = lambda: (_ for _ in ()).throw(AssertionError('must use frozen list'))
        service.link_resolver = AsyncMock(return_value=PlayerOwners(owners={}, unavailable=(), conflicts=()))
        second = await service.process_war(GUILD, item, official_capture=True)
        assert second['strikes'] == 1 and calls == [1]
        assert outcome.await_count == 1
        assert all(db.strike_records.rows[key] == row for key, row in prior.items())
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
        service.rep_resolver = lambda: (_ for _ in ()).throw(AssertionError('legacy uses old exemptions'))
        result = await service.process_war(GUILD, item, official_capture=True)
        assert result['strikes'] == 1
        assert all(db.strike_records.rows[key] == row for key, row in prior.items())
        assert next(iter(db.strike_war_snapshots.rows.values()))['strike_rule_context']['legacy'] is True
        assert {row['kind'] for row in db.strike_records.rows.values()} == {'strike'}
    asyncio.run(run())


def test_rep_outage_does_not_freeze_snapshot_or_persist_rows():
    async def run():
        db, service = setup()
        item = await capture(db, service, 1, attacks=0, apply=False)
        service.rep_resolver = lambda: (_ for _ in ()).throw(sqlite3.OperationalError('fixture'))
        result = await service.process_war(GUILD, item, official_capture=True)
        assert result['deferred_count'] == 1 and not db.strike_records.rows
        assert 'strike_rule_context' not in next(iter(db.strike_war_snapshots.rows.values()))
        service.rep_resolver = lambda: set()
        assert (await service.process_war(GUILD, item, official_capture=True))['strikes'] == 1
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


def test_rep_reader_malformed_row_fails_closed(tmp_path, monkeypatch):
    path = tmp_path / 'bad-reps.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE bonus_raffle_rep_accounts (tag TEXT)')
        db.execute('INSERT INTO bonus_raffle_rep_accounts VALUES (?)', ('not a tag',))
    monkeypatch.setenv('CWL_WEB_DB_PATH', str(path))
    with pytest.raises(ValueError, match='FWA Rep list unavailable'):
        read_rep_tags()


@pytest.mark.parametrize('clan_type,outcome,listed,roles,kind,exemption', [
    ('FWA', 'lose', False, [], 'plan_neutral', None),
    ('FWA', 'blacklisted', False, [], 'plan_neutral', None),
    ('FWA', None, False, [], 'plan_neutral', None),
    ('CWL', None, False, [], 'plan_neutral', None),
    ('Tactical', None, False, [FWA_REP_ROLE_ID], 'strike', None),
    ('Tactical', None, True, [], 'exempt', 'fwa_rep'),
])
def test_import_uses_new_rules_and_preview_apply_parity(monkeypatch, clan_type, outcome, listed, roles, kind, exemption):
    async def run():
        db, service = setup()
        db.clans.rows['clan']['type'] = clan_type
        db.fwa_war_plans = Collection()
        db.strike_imports = Collection()
        db.strike_settings.rows[str(GUILD)]['exempt_role_ids'] = [FWA_REP_ROLE_ID]
        service.role_resolver = AsyncMock(return_value=roles)
        service.rep_resolver = lambda: {PLAYER} if listed else set()
        monkeypatch.setattr(WarPlanStore, 'outcome', AsyncMock(return_value=(outcome, 'import fixture')))
        item = war(1, attacks=0)
        preview = await service.preview_import(GUILD, [item], 9)
        assert preview['deferred_count'] == 0 and len(preview['items']) == 1
        assert preview['items'][0]['kind'] == kind
        applied = await service.apply_import(GUILD, preview['preview_id'], 9)
        assert applied['applied'] == 1 and applied['strikes'] == preview['strikes'] == (kind == 'strike')
        row = next(iter(db.strike_records.rows.values()))
        assert row['kind'] == kind and row['exemption'] == exemption
        assert not row.get('streak_eligible') and not db.strike_profiles.rows
        before = deepcopy(db.strike_records.rows)
        await service.apply_import(GUILD, preview['preview_id'], 9)
        assert db.strike_records.rows == before
    asyncio.run(run())


@pytest.mark.parametrize('outage_phase', ['preview', 'apply'])
def test_import_rep_outage_is_visible_and_never_writes_strikes(outage_phase):
    async def run():
        db, service = setup()
        db.strike_imports = Collection()
        def fail():
            raise sqlite3.OperationalError('fixture')
        service.rep_resolver = fail if outage_phase == 'preview' else lambda: set()
        preview = await service.preview_import(GUILD, [war(1, attacks=0)], 9)
        if outage_phase == 'preview':
            assert preview['deferred_count'] == 1 and preview['summary']['strikes'] == 0
            assert preview['deferred_accounts'][0]['reason'] == 'FWA Rep list unavailable'
            service.rep_resolver = lambda: set()
        else:
            service.rep_resolver = fail
        result = await service.apply_import(GUILD, preview['preview_id'], 9)
        assert result['deferred_count'] == 1 and result['strikes'] == 0
        assert not db.strike_records.rows
    asyncio.run(run())


@pytest.mark.parametrize('drift', ['plan', 'clan', 'rep'])
def test_import_drift_cannot_promote_reviewed_neutral_or_exempt_row(monkeypatch, drift):
    async def run():
        db, service = setup()
        db.strike_imports = Collection()
        db.fwa_war_plans = Collection()
        outcome = AsyncMock(return_value=('lose', 'fixture'))
        monkeypatch.setattr(WarPlanStore, 'outcome', outcome)
        if drift == 'plan': db.clans.rows['clan']['type'] = 'FWA'
        if drift == 'clan': db.clans.rows['clan']['type'] = 'CWL'
        service.rep_resolver = lambda: {PLAYER} if drift == 'rep' else set()
        preview = await service.preview_import(GUILD, [war(1, attacks=0)], 9)
        db.clans.rows['clan']['type'] = 'Tactical'
        outcome.return_value = ('win', 'changed')
        service.rep_resolver = lambda: set()
        result = await service.apply_import(GUILD, preview['preview_id'], 9)
        assert result['strikes'] == 0
        assert not any(row['kind'] == 'strike' for row in db.strike_records.rows.values())
        assert result['deferred_count'] == (drift != 'rep')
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
        result = await service.apply_import(GUILD, preview['preview_id'], 9)
        assert result['deferred_count'] == 1 and result['applied'] == 0
        assert result['deferred_accounts'][0]['reason'] == 'War plan changed; create a new preview'
        assert not db.strike_records.rows
    asyncio.run(run())
