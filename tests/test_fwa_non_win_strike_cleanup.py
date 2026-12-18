"""Fixture-only cleanup regressions. No Mongo or Discord connections."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from bson import json_util
import pytest
from tests.test_strike_streaks import Collection, Mongo, matches, CLAN, PLAYER
from utils.strike_store import StrikeService, war_key
from utils.strike_fwa_cleanup import CUTOFF, REASON, CLEANUP

NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)
TARGET = {'fixture': 'isolated'}

class ExactCollection(Collection):
    async def update_one(self, query, update, upsert=False):
        expr = query.get('$expr')
        ordinary = {key: val for key, val in query.items() if key != '$expr'}
        row = next((row for row in self.rows.values() if matches(row, ordinary)), None)
        if expr and (row is None or list(row.items()) != list(expr['$eq'][1]['$literal'].items())):
            return SimpleNamespace(matched_count=0)
        # Simulate Mongo processing update field names lexicographically.
        update = {**update, '$set': dict(sorted(update.get('$set', {}).items()))}
        return await super().update_one(ordinary, update, upsert)

def fixture(outcomes=('win', 'lose', None, 'blacklisted', 'mismatch')):
    db = Mongo()
    db.strike_records = ExactCollection()
    db.fwa_war_plans = Collection()
    db.clans.rows['clan']['type'] = 'FWA'
    for index, outcome in enumerate(outcomes):
        ended = CUTOFF - timedelta(days=index + 1)
        war = {'clan_tag': CLAN, 'opponent_tag': '#8GG8', 'end_time': ended,
               'preparation_start_time': ended - timedelta(days=2)}
        key = war_key(war)
        db.strike_records.rows[str(index)] = {'_id': str(index), 'guild_id': 123, 'player_tag': PLAYER,
            'player_name': 'PRIVATE DISPLAY NAME', 'kind': 'strike', 'source': 'war',
            'capture_source': ('clash_api', 'clashking_import', 'clashperk_import')[index % 3],
            'clan_tag': CLAN, 'opponent_tag': '#8GG8', 'war_key': key,
            'occurred_at': ended, 'expires_at': NOW + timedelta(days=20)}
        db.strike_war_snapshots.rows[str(index)] = {'_id': str(index), 'guild_id': 123, 'war_key': key, 'war': war}
        if outcome is not None:
            db.fwa_war_plans.rows[str(index)] = {'_id': str(index), 'guild_id': 123,
                'clan_tag': CLAN, 'opponent_tag': '#8GG8', 'war_end': ended,
                'preparation_start': ended - timedelta(days=2), 'bound': True,
                'posted_at': ended - timedelta(days=1), 'outcome': outcome}
    return db, StrikeService(db)

def test_plan_roundtrip_apply_idempotence_exact_undo_no_other_writes():
    async def run():
        db, service = fixture()
        db.strike_records.rows['1'].update(revoke_reason=None, revocation_version=7)
        original = deepcopy(db.strike_records.rows)
        others = {name: deepcopy(getattr(db, name).rows) for name in vars(db) if name != 'strike_records'}
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert plan['row_ids'] == ['1', '2', '3', '4']
        assert plan['below_limit'][0]['before'] == 5 and plan['below_limit'][0]['after'] == 1
        assert 'PRIVATE DISPLAY NAME' not in json_util.dumps(plan)
        plan = json_util.loads(json_util.dumps(plan, sort_keys=True))
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'applied', result
        assert result['changed_ids'] == ['1', '2', '3', '4']
        for key, outcome in zip(result['changed_ids'], ['lose', 'no_plan', 'blacklisted', 'mismatch']):
            row = db.strike_records.rows[key]
            assert row['revoke_reason'] == REASON and row['rule_cleanup'] == CLEANUP
            assert row['war_plan_outcome'] == outcome
        assert not (await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW))['row_ids']
        assert (await service.fwa_non_win_cleanup_undo(plan, target=TARGET))['status'] == 'undone'
        assert db.strike_records.rows == original
        for name, rows in others.items():
            assert getattr(db, name).rows == rows
    asyncio.run(run())

@pytest.mark.parametrize('patch', [{'kind': 'cwl'}, {'source': 'manual'}, {'revoked_at': NOW},
    {'expires_at': NOW}, {'clan_type': 'Main'}, {'occurred_at': CUTOFF + timedelta(seconds=1)}])
def test_exclusions(patch):
    async def run():
        db, service = fixture(('lose',))
        db.strike_records.rows['0'].update(patch)
        before = deepcopy(db.strike_records.rows)
        assert not (await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW))['row_ids']
        assert db.strike_records.rows == before
    asyncio.run(run())

def test_cutoff_late_creation_list_and_undated_old_row():
    async def run():
        db, service = fixture(('lose', 'lose'))
        db.strike_records.rows['1']['recording_started_at'] = CUTOFF + timedelta(seconds=1)
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert plan['row_ids'] == ['0']
        assert plan['created_after_rule_change']['count'] == 1
        assert plan['created_after_rule_change']['rows'][0]['row_id'] == '1'
    asyncio.run(run())

def test_captured_type_overrides_current_both_directions():
    async def run():
        db, service = fixture(('lose',))
        db.clans.rows['clan']['type'] = 'Main'
        snapshot = db.strike_war_snapshots.rows['0']
        snapshot['strike_rule_context'] = {'clan_type': 'FWA'}
        assert (await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW))['row_ids'] == ['0']
        db.clans.rows['clan']['type'] = 'FWA'
        snapshot['strike_rule_context']['clan_type'] = 'Main'
        assert not (await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW))['row_ids']
    asyncio.run(run())

def test_lookup_failure_skipped_late_receipt_maps_to_no_plan():
    async def run():
        db, service = fixture(('win',))
        db.fwa_war_plans.rows['0']['posted_at'] = CUTOFF
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert plan['selected'][0]['outcome'] == 'no_plan'
        assert plan['selected'][0]['plan_reason'] == 'War plan not found'
        def broken(*args):
            raise RuntimeError('fixture unavailable')
        db.fwa_war_plans.find = broken
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert not plan['row_ids'] and plan['skipped_wars'][0]['reason'] == 'War plan check failed'
    asyncio.run(run())

def test_stale_plan_zero_writes_undo_rejects_non_tool_edit():
    async def run():
        db, service = fixture(('lose',))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        db.strike_records.rows['0']['staff_note'] = 'later'
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'blocked' and not result['changed_ids']
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert (await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW))['status'] == 'applied'
        db.strike_records.rows['0']['extra'] = True
        assert (await service.fwa_non_win_cleanup_undo(plan, target=TARGET))['status'] == 'blocked'
    asyncio.run(run())

def test_partial_race_report_and_undo_restores_committed_only():
    async def run():
        db, service = fixture(('lose', 'lose'))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        original = deepcopy(db.strike_records.rows)
        update = db.strike_records.update_one
        async def race(query, values, **kwargs):
            if query['_id'] == '1':
                db.strike_records.rows['1']['revoked_at'] = NOW
            return await update(query, values, **kwargs)
        db.strike_records.update_one = race
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'blocked' and result['changed_ids'] == ['0']
        assert result['remaining_ids'] == ['1']
        undo = await service.fwa_non_win_cleanup_undo(plan, target=TARGET)
        assert undo['status'] == 'blocked' and undo['changed_ids'] == ['0']
        assert db.strike_records.rows['0'] == original['0']
        assert db.strike_records.rows['1']['revoked_at'] == NOW
    asyncio.run(run())


def test_on_time_win_survives_late_receipt_and_on_time_conflicts_skip():
    async def run():
        db, service = fixture(('win',))
        receipt = db.fwa_war_plans.rows['0']
        late = {**deepcopy(receipt), '_id': 'late', 'outcome': 'lose', 'posted_at': CUTOFF}
        db.fwa_war_plans.rows['late'] = late
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert not plan['row_ids'] and not plan['skipped_wars']
        late['posted_at'] = receipt['posted_at']
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert not plan['row_ids'] and plan['skipped_wars'][0]['reason'] == 'War plan unclear'
        late['posted_at'] = 'malformed'
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert not plan['row_ids'] and plan['skipped_wars'][0]['reason'] == 'War plan check failed'
    asyncio.run(run())


def test_each_cached_war_row_identity_is_verified():
    async def run():
        db, service = fixture(('lose',))
        db.strike_records.rows['bad'] = {**deepcopy(db.strike_records.rows['0']),
                                        '_id': 'bad', 'opponent_tag': '#P2Y'}
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert plan['row_ids'] == ['0']
        assert plan['skipped_wars'][0]['row_id'] == 'bad'
        assert plan['skipped_wars'][0]['reason'] == 'Inconsistent war identity'
    asyncio.run(run())


def test_configured_limit_and_unrelated_guard():
    async def run():
        db, service = fixture(('win', 'lose', None))
        db.strike_settings.rows['123'] = {'_id': '123', 'strike_limit': 2}
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert plan['below_limit'][0]['limit'] == 2
        update = db.strike_records.update_one
        async def change_unrelated(query, values, **kwargs):
            result = await update(query, values, **kwargs)
            db.strike_records.rows['0']['staff_note'] = 'concurrent'
            return result
        db.strike_records.update_one = change_unrelated
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'blocked' and result['changed_ids'] == ['1', '2']
        assert result['reason'] == 'Unrelated records changed; review'
    asyncio.run(run())


def test_unconfirmed_revocation_can_be_undone_without_repeating_apply():
    async def run():
        db, service = fixture(('lose',))
        original = deepcopy(db.strike_records.rows)
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        update = db.strike_records.update_one
        async def fail_confirmation(query, values, **kwargs):
            if 'revoked_at' not in values['$set']:
                raise TimeoutError('fixture confirmation timeout')
            return await update(query, values, **kwargs)
        db.strike_records.update_one = fail_confirmation
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'blocked' and result['changed_ids'] == ['0']
        assert db.strike_records.rows['0']['revocation_recorded_at'] is None
        db.strike_records.update_one = update
        assert (await service.fwa_non_win_cleanup_undo(plan, target=TARGET))['status'] == 'undone'
        assert db.strike_records.rows == original
    asyncio.run(run())


def test_cli_default_gate_output_permissions_and_backup_binding(tmp_path, monkeypatch):
    import gzip
    from bson import encode
    from tools.maintenance import fwa_non_win_strike_cleanup as cli
    from utils.strike_fwa_cleanup import digest
    async def run():
        db, service = fixture(('lose',))
        target = {'namespaces': {'strike_records': {'database': 'fixture', 'collection': 'strike_records'}}}
        plan = await service.fwa_non_win_cleanup_plan(target=target, now=NOW)
        reports = tmp_path / 'reports'
        reports.mkdir()
        monkeypatch.setattr(cli, 'REPORTS', reports)
        report = reports / 'plan.json'
        streams = cli.reserve_report(report)
        cli.save_report(streams, plan)
        for stream in streams:
            stream.close()
        assert report.stat().st_mode & 0o777 == 0o600
        assert report.with_suffix('.md').stat().st_mode & 0o777 == 0o600
        assert cli.options(['--output', str(reports / 'new.json')]).apply is False
        with pytest.raises(SystemExit):
            cli.options(['--apply', '--plan', plan['plan_hash'], '--report', str(report)])
        dump = tmp_path / 'fixture'
        dump.mkdir()
        backup = dump / 'strike_records.bson.gz'
        with gzip.open(backup, 'wb') as stream:
            for row in db.strike_records.rows.values():
                stream.write(encode(row))
        metadata = dump / 'strike_records.metadata.json.gz'
        metadata.write_bytes(b'fixture metadata')
        manifest = tmp_path / 'manifest.json'
        manifest.write_text(json_util.dumps({'databases': ['fixture'], 'created_at': NOW}))
        verification = tmp_path / 'verification.log'
        verification.write_text('Mongo restore verified: 1 collections, 1 documents')
        evidence = {'verified': True, 'target': target, 'plan_hash': plan['plan_hash'],
                    'report_sha256': cli.file_hash(report), 'verified_at': datetime.now(timezone.utc),
                    'snapshot_id': 'a' * 64}
        for prefix, path in [('backup', backup), ('metadata', metadata), ('manifest', manifest), ('verification', verification)]:
            evidence[prefix + '_path'] = str(path)
            evidence[prefix + '_sha256'] = cli.file_hash(path)
        evidence['restore_verification'] = {key: evidence[key] for key in ('snapshot_id', 'target',
            'backup_sha256', 'metadata_sha256', 'manifest_sha256', 'verification_sha256', 'verified_at')}
        evidence_path = tmp_path / 'evidence.json'
        evidence_path.write_text(json_util.dumps(evidence))
        assert cli.backup_gate(evidence_path, plan, report)['verified']
        evidence['target'] = {'wrong': 'database'}
        evidence_path.write_text(json_util.dumps(evidence))
        with pytest.raises(ValueError, match='bind verified target'):
            cli.backup_gate(evidence_path, plan, report)
        evidence['target'] = target
        evidence_path.write_text(json_util.dumps(evidence))
        backup.write_bytes(b'tampered')
        with pytest.raises(ValueError, match='file hash mismatch'):
            cli.backup_gate(evidence_path, plan, report)
    asyncio.run(run())


def test_cli_fixture_dryrun_saved_plan_apply_undo_roundtrip(tmp_path, monkeypatch, capsys):
    from tools.maintenance import fwa_non_win_strike_cleanup as cli
    async def run():
        db, _ = fixture(('lose',))
        original = deepcopy(db.strike_records.rows)
        async def command(*args):
            return {'ok': 1}
        async def close():
            pass
        db.admin = SimpleNamespace(command=command)
        db.nodes = {('fixture.invalid', 12345)}
        db.close = close
        monkeypatch.setattr(cli, 'MongoClient', lambda *args, **kwargs: db)
        monkeypatch.setenv('MONGODB_URI', 'mongodb://fixture.invalid:12345')
        monkeypatch.setattr(cli, 'backup_gate', lambda *args: {'verified': True})
        report = tmp_path / 'plan.json'
        assert await cli.run(cli.options(['--output', str(report)])) == 0
        assert db.strike_records.rows == original
        plan = json_util.loads(report.read_text())
        assert plan['row_ids'] == ['0']
        assert await cli.run(cli.options(['--apply', '--plan', plan['plan_hash'], '--report', str(report),
            '--backup-evidence', str(tmp_path / 'external-evidence'), '--output', str(tmp_path / 'apply.json')])) == 0
        assert db.strike_records.rows['0']['rule_cleanup'] == CLEANUP
        assert await cli.run(cli.options(['--undo', '--plan', plan['plan_hash'], '--report', str(report),
            '--output', str(tmp_path / 'undo.json')])) == 0
        assert db.strike_records.rows == original
    asyncio.run(run())


def test_read_failure_after_one_committed_row_reports_partial_progress():
    async def run():
        db, service = fixture(('lose', 'lose'))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        read = db.strike_records.find_one
        async def unavailable(query, *args):
            if query['_id'] == '1':
                raise TimeoutError('fixture read timeout')
            return await read(query, *args)
        db.strike_records.find_one = unavailable
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'blocked' and result['changed_ids'] == ['0']
        assert result['remaining_ids'] == ['1'] and result['uncertain_id'] == '1'
    asyncio.run(run())



@pytest.mark.parametrize('current_state,expected', [
    ({'type': 'Awaiting'}, []), ({'archived': True}, ['0']), ({'removed': True}, ['0']),
])
def test_cleanup_exact_current_type_fallback_preserves_archived_identity(current_state, expected):
    async def run():
        db, service = fixture(('lose',))
        db.clans.rows['clan'].update(current_state)
        assert (await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW))['row_ids'] == expected
        db.strike_war_snapshots.rows['0']['strike_rule_context'] = {'clan_type': 'FWA'}
        assert (await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW))['row_ids'] == ['0']
    asyncio.run(run())


def test_missing_current_clan_type_does_not_make_old_war_eligible():
    async def run():
        db, service = fixture(('lose',))
        db.clans.rows.clear()
        assert not (await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW))['row_ids']
    asyncio.run(run())
