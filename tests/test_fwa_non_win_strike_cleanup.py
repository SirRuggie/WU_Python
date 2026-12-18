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
    server_now = None

    def evaluate(self, expression, row):
        from utils.strike_store import stamp
        if expression == '$$ROOT':
            return row
        if expression == '$$NOW':
            return self.server_now or datetime.now(timezone.utc)
        if expression == '$expires_at':
            return row.get('expires_at')
        if not isinstance(expression, dict):
            return expression
        if '$literal' in expression:
            return expression['$literal']
        if '$convert' in expression:
            try:
                return stamp(self.evaluate(expression['$convert']['input'], row))
            except (KeyError, ValueError, TypeError):
                return None
        if '$and' in expression:
            return all(self.evaluate(part, row) for part in expression['$and'])
        operator, operands = next(iter(expression.items()))
        left, right = [self.evaluate(part, row) for part in operands]
        if operator == '$eq':
            return list(left.items()) == list(right.items()) if isinstance(left, dict) else left == right
        if left is None or right is None:
            return False
        return left > right if operator == '$gt' else left <= right

    def matched(self, row, query):
        ordinary = {key: val for key, val in query.items() if key != '$expr'}
        return matches(row, ordinary) and ('$expr' not in query or self.evaluate(query['$expr'], row))

    async def find_one(self, query, projection=None):
        return next((deepcopy(row) for row in self.rows.values() if self.matched(row, query)), None)

    async def update_one(self, query, update, upsert=False):
        row = next((row for row in self.rows.values() if self.matched(row, query)), None)
        if row is None:
            return SimpleNamespace(matched_count=0)
        # Simulate Mongo processing update field names lexicographically.
        update = {**update, '$set': dict(sorted(update.get('$set', {}).items()))}
        ordinary = {key: val for key, val in query.items() if key != '$expr'}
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


def test_configured_limit_and_normal_unrelated_changes_are_allowed():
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
        assert result['status'] == 'applied' and result['changed_ids'] == ['1', '2']
        assert result['reason'] == 'Only reviewed cleanup rows touched'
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
        monkeypatch.setattr(cli, 'backup_gate', lambda *args, **kwargs: {'verified': True})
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
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        assert not plan['row_ids'] and plan['skipped_wars'][0]['reason'] == 'Clan type unknown'
    asyncio.run(run())


def staff_revoke(row):
    row.update(revoked_at=NOW, revoked_by=42, revoke_reason='Staff removal',
               revocation_version=1, revocation_started_at=NOW, revocation_recorded_at=NOW)


def test_write_hash_ignores_information_but_binds_selected_and_target():
    from utils.strike_fwa_cleanup import validate_plan, write_hash
    async def run():
        db, service = fixture(('lose',))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        changed = deepcopy(plan)
        for key in ('below_limit', 'to_zero', 'top_20_before', 'top_20_after', 'groups', 'skipped_wars'):
            changed[key] = ['informational']
        changed['unrelated_hash'] = 'changed ledger'
        changed['created_after_rule_change'] = {'count': 99}
        validate_plan(changed)
        assert write_hash(changed) == plan['plan_hash']
        changed['selected'][0]['outcome'] = 'mismatch'
        with pytest.raises(ValueError, match='Invalid dry-run'):
            validate_plan(changed)
    asyncio.run(run())


def test_live_intake_before_apply_does_not_invalidate_writes():
    async def run():
        db, service = fixture(('lose',))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        live = {**deepcopy(db.strike_records.rows['0']), '_id': 'live', 'occurred_at': NOW,
                'recording_started_at': NOW}
        db.strike_records.rows['live'] = live
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'applied' and result['changed_ids'] == ['0']
        assert db.strike_records.rows['live'] == live
    asyncio.run(run())


@pytest.mark.parametrize('drift', ['expired', 'revoked'])
def test_only_natural_expiry_or_staff_revocation_shrinks_plan_and_undo_leaves_it(drift):
    async def run():
        db, service = fixture(('lose', 'lose'))
        db.strike_records.rows['0']['expires_at'] = NOW + timedelta(seconds=1)
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        if drift == 'revoked':
            staff_revoke(db.strike_records.rows['0'])
            later = NOW
        else:
            later = NOW + timedelta(seconds=2)
        skipped = deepcopy(db.strike_records.rows['0'])
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=later)
        assert result['status'] == 'applied' and result['changed_ids'] == ['1']
        assert result[drift + '_since_plan'] == ['0']
        assert db.strike_records.rows['0'] == skipped
        undone = await service.fwa_non_win_cleanup_undo(plan, target=TARGET)
        assert undone['status'] == 'undone' and undone['changed_ids'] == ['1']
        assert db.strike_records.rows['0'] == skipped
    asyncio.run(run())


@pytest.mark.parametrize('drift', ['new_candidate', 'outcome', 'expired_edit', 'revoked_edit', 'bad_revoke'])
def test_unsafe_plan_differences_stop_before_any_write(drift):
    async def run():
        db, service = fixture(('lose', 'lose'))
        db.strike_records.rows['0']['expires_at'] = NOW + timedelta(seconds=1)
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        later = NOW
        if drift == 'new_candidate':
            db.strike_records.rows['new'] = {**deepcopy(db.strike_records.rows['0']), '_id': 'new'}
        elif drift == 'outcome':
            db.fwa_war_plans.rows['0']['outcome'] = 'blacklisted'
        elif drift == 'expired_edit':
            later = NOW + timedelta(seconds=2)
            db.strike_records.rows['0']['staff_note'] = 'changed while expiring'
        elif drift == 'revoked_edit':
            staff_revoke(db.strike_records.rows['0'])
            db.strike_records.rows['0']['staff_note'] = 'separate edit'
        else:
            db.strike_records.rows['0']['revoked_at'] = True
        before = deepcopy(db.strike_records.rows)
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=later)
        assert result['status'] == 'blocked' and not result['changed_ids']
        assert db.strike_records.rows == before
    asyncio.run(run())


def test_reactivated_row_after_backup_gate_cannot_expand_checked_subset():
    async def run():
        db, service = fixture(('lose', 'lose'))
        original = deepcopy(db.strike_records.rows['0'])
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        staff_revoke(db.strike_records.rows['0'])
        review = await service.fwa_non_win_cleanup_prepare(plan, target=TARGET, now=NOW)
        assert [item['row_id'] for item in review['applicable']] == ['1']
        db.strike_records.rows['0'] = original
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW,
            backed_applicable_ids=[item['row_id'] for item in review['applicable']])
        assert result['status'] == 'blocked' and not result['changed_ids']
    asyncio.run(run())


@pytest.mark.parametrize('same_hash', [True, False])
@pytest.mark.parametrize('marker', [CLEANUP, 'different-cleanup', None])
def test_receipt_audit_detects_outside_plan_markers_without_claiming_other_plan_writes(same_hash, marker):
    async def run():
        db, service = fixture(('lose',))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        update = db.strike_records.update_one
        async def outside_marker(query, values, **kwargs):
            result = await update(query, values, **kwargs)
            db.strike_records.rows['outside'] = {'_id': 'outside', 'rule_cleanup': marker,
                'rule_cleanup_plan': plan['plan_hash'] if same_hash else 'different-plan'}
            return result
        db.strike_records.update_one = outside_marker
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'blocked' and result['changed_ids'] == ['0']
        assert result['outside_plan_cleanup_ids'] == ['outside']
        assert ('outside' in result['same_plan_receipt_ids']) is same_hash
    asyncio.run(run())


def backup_evidence_fixture(tmp_path, plan, rows, cli):
    import gzip
    from bson import encode
    directory = tmp_path / 'fixture'
    directory.mkdir()
    backup = directory / 'strike_records.bson.gz'
    with gzip.open(backup, 'wb') as stream:
        for row in rows:
            stream.write(encode(row))
    metadata = directory / 'strike_records.metadata.json.gz'
    metadata.write_bytes(b'isolated metadata')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json_util.dumps({'databases': ['fixture'], 'created_at': NOW}))
    verification = tmp_path / 'verify.log'
    verification.write_text('Mongo restore verified: fixture')
    report = tmp_path / 'report.json'
    report.write_text(json_util.dumps(plan))
    evidence = {'verified': True, 'target': plan['target'], 'plan_hash': plan['plan_hash'],
                'report_sha256': cli.file_hash(report), 'verified_at': datetime.now(timezone.utc),
                'snapshot_id': 'b' * 64}
    for prefix, path in [('backup', backup), ('metadata', metadata), ('manifest', manifest), ('verification', verification)]:
        evidence[prefix + '_path'] = str(path)
        evidence[prefix + '_sha256'] = cli.file_hash(path)
    evidence['restore_verification'] = {key: evidence[key] for key in ('snapshot_id', 'target',
        'backup_sha256', 'metadata_sha256', 'manifest_sha256', 'verification_sha256', 'verified_at')}
    path = tmp_path / 'evidence.json'
    path.write_text(json_util.dumps(evidence))
    return path, report


@pytest.mark.parametrize('missing_applicable', [False, True])
def test_backup_checks_only_reconciled_applicable_rows_but_never_missing_writes(tmp_path, monkeypatch, missing_applicable):
    from tools.maintenance import fwa_non_win_strike_cleanup as cli
    async def run():
        db, service = fixture(('lose', 'lose'))
        target = {'namespaces': {'strike_records': {'database': 'fixture', 'collection': 'strike_records'}}}
        plan = await service.fwa_non_win_cleanup_plan(target=target, now=NOW)
        staff_revoke(db.strike_records.rows['0'])
        review = await service.fwa_non_win_cleanup_prepare(plan, target=target, now=NOW)
        # Backup omits the skipped row and contains arbitrary live/unrelated rows.
        rows = [] if missing_applicable else [db.strike_records.rows['1']]
        rows.append({'_id': 'live', 'kind': 'strike', 'reason': 'new normal intake'})
        evidence, report = backup_evidence_fixture(tmp_path, plan, rows, cli)
        monkeypatch.setattr(cli, 'REPORTS', tmp_path.parent)
        if missing_applicable:
            with pytest.raises(ValueError, match='Backup selected rows differ'):
                cli.backup_gate(evidence, plan, report, review=review)
        else:
            assert cli.backup_gate(evidence, plan, report, review=review)['verified']
        # Shrinking selection can never bypass retained manifest integrity checks.
        raw = json_util.loads(evidence.read_text())
        Path = __import__('pathlib').Path
        Path(raw['manifest_path']).write_text('{}')
        with pytest.raises(ValueError, match='file hash mismatch'):
            cli.backup_gate(evidence, plan, report, review=review)
    asyncio.run(run())


def test_zero_applicable_plan_is_noop_even_with_historical_cleanup_markers():
    async def run():
        db, service = fixture(('win',))
        db.strike_records.rows['prior'] = {'_id': 'prior', 'rule_cleanup': CLEANUP,
                                          'rule_cleanup_plan': 'prior-plan'}
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        before = deepcopy(db.strike_records.rows)
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'noop' and not result['changed_ids']
        assert db.strike_records.rows == before
    asyncio.run(run())


def test_preexisting_outside_cleanup_marker_stops_nonempty_apply_before_writes():
    async def run():
        db, service = fixture(('lose',))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        db.strike_records.rows['prior'] = {'_id': 'prior', 'rule_cleanup': None}
        before = deepcopy(db.strike_records.rows)
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET, now=NOW)
        assert result['status'] == 'blocked' and not result['changed_ids']
        assert result['outside_plan_cleanup_ids'] == ['prior']
        assert db.strike_records.rows == before
    asyncio.run(run())


def test_cli_reconciles_staff_skip_before_gate_then_preserves_undo(tmp_path, monkeypatch):
    from tools.maintenance import fwa_non_win_strike_cleanup as cli
    async def run():
        db, _ = fixture(('lose', 'lose'))
        original = deepcopy(db.strike_records.rows)
        async def command(*args):
            return {'ok': 1}
        async def close():
            pass
        db.admin, db.nodes, db.close = SimpleNamespace(command=command), {('fixture.invalid', 12345)}, close
        monkeypatch.setattr(cli, 'MongoClient', lambda *args, **kwargs: db)
        monkeypatch.setenv('MONGODB_URI', 'mongodb://fixture.invalid:12345')
        report = tmp_path / 'plan.json'
        assert await cli.run(cli.options(['--output', str(report)])) == 0
        plan = json_util.loads(report.read_text())
        # Use the real runtime clock for a valid post-plan staff revocation.
        instant = datetime.now(timezone.utc)
        staff_revoke(db.strike_records.rows['0'])
        for key in ('revoked_at', 'revocation_started_at', 'revocation_recorded_at'):
            db.strike_records.rows['0'][key] = instant
        revoked = deepcopy(db.strike_records.rows['0'])
        checked = []
        def gate(path, received, saved, *, review):
            assert saved == report and received['plan_hash'] == plan['plan_hash']
            checked.extend(item['row_id'] for item in review['applicable'])
            assert review['revoked_since_plan'] == ['0']
        monkeypatch.setattr(cli, 'backup_gate', gate)
        assert await cli.run(cli.options(['--apply', '--plan', plan['plan_hash'], '--report', str(report),
            '--backup-evidence', str(tmp_path / 'external'), '--output', str(tmp_path / 'apply.json')])) == 0
        assert checked == ['1']
        assert await cli.run(cli.options(['--undo', '--plan', plan['plan_hash'], '--report', str(report),
            '--output', str(tmp_path / 'undo.json')])) == 0
        assert db.strike_records.rows['0'] == revoked and db.strike_records.rows['1'] == original['1']
    asyncio.run(run())


@pytest.mark.parametrize('broken', ['duplicate_ids', 'selected_shape', 'cutoff'])
def test_malformed_safety_receipt_is_rejected_before_reconciliation(broken):
    async def run():
        db, service = fixture(('lose',))
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET, now=NOW)
        if broken == 'duplicate_ids':
            plan['row_ids'].append('0')
        elif broken == 'selected_shape':
            plan['selected'][0]['unexpected'] = 'unsafe'
        else:
            plan['cutoff'] = NOW
        before = deepcopy(db.strike_records.rows)
        with pytest.raises(ValueError, match='Invalid dry-run'):
            await service.fwa_non_win_cleanup_prepare(plan, target=TARGET, now=NOW)
        assert db.strike_records.rows == before
    asyncio.run(run())


@pytest.mark.parametrize('fail_later_read', [False, True])
def test_natural_expiry_between_rows_is_skipped_before_cas(monkeypatch, fail_later_read):
    import utils.strike_store as store
    async def run():
        db, service = fixture(('lose', 'lose', 'lose') if fail_later_read else ('lose', 'lose'))
        clock = {'now': NOW}
        class ClockMeta(type):
            def __instancecheck__(cls, instance):
                return isinstance(instance, datetime)
        class Clock(datetime, metaclass=ClockMeta):
            @classmethod
            def now(cls, tz=None):
                return clock['now']
        monkeypatch.setattr(store, 'datetime', Clock)
        db.strike_records.rows['1']['expires_at'] = NOW + timedelta(seconds=1)
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET)
        expiring = deepcopy(db.strike_records.rows['1'])
        update = db.strike_records.update_one
        writes = []
        async def advance_after_first_row(query, values, **kwargs):
            writes.append(query['_id'])
            result = await update(query, values, **kwargs)
            clock['now'] = NOW + timedelta(seconds=2)
            return result
        db.strike_records.update_one = advance_after_first_row
        if fail_later_read:
            read = db.strike_records.find_one
            async def unavailable(query, *args):
                if query['_id'] == '2':
                    raise TimeoutError('fixture later read unavailable')
                return await read(query, *args)
            db.strike_records.find_one = unavailable
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET,
            backed_applicable_ids=plan['row_ids'])
        assert result['changed_ids'] == ['0'] and result['expired_since_plan'] == ['1']
        assert writes == ['0', '0']
        assert db.strike_records.rows['1'] == expiring
        if fail_later_read:
            assert result['status'] == 'blocked' and result['remaining_ids'] == ['2']
            assert result['uncertain_id'] == '2'
        else:
            assert result['status'] == 'applied' and result['remaining_ids'] == []
    asyncio.run(run())


@pytest.mark.parametrize('iso_expiry', [False, True])
@pytest.mark.parametrize('delay_result', ['expired', 'concurrent_edit', 'classification_unavailable'])
def test_server_predicate_handles_expiry_during_submission_without_retry(iso_expiry, delay_result):
    async def run():
        db, service = fixture(('lose', 'lose'))
        base = datetime.now(timezone.utc)
        expiry = base + timedelta(minutes=1)
        db.strike_records.rows['0']['expires_at'] = expiry.isoformat() if iso_expiry else expiry
        db.strike_records.server_now = base
        plan = await service.fwa_non_win_cleanup_plan(target=TARGET)
        original = deepcopy(db.strike_records.rows['0'])
        update, read = db.strike_records.update_one, db.strike_records.find_one
        attempts = []
        async def transport_delay(query, values, **kwargs):
            attempts.append(query['_id'])
            if query['_id'] == '0':
                assert query['$expr']['$and'][1]['$gt'][1] == '$$NOW'
                # Clock crosses after submission but before the server matcher;
                # the stored row itself has no expiry-field modification.
                db.strike_records.server_now = base + timedelta(minutes=2)
                if delay_result == 'concurrent_edit':
                    db.strike_records.rows['0']['staff_note'] = 'new staff edit'
            return await update(query, values, **kwargs)
        async def classification(query, *args):
            if (delay_result == 'classification_unavailable' and '$expr' in query
                    and '$and' in query['$expr'] and '$lte' in query['$expr']['$and'][1]):
                raise TimeoutError('fixture server-time classification unavailable')
            return await read(query, *args)
        db.strike_records.update_one = transport_delay
        db.strike_records.find_one = classification
        result = await service.fwa_non_win_cleanup_apply(plan, target=TARGET)
        assert attempts.count('0') == 1
        assert 'rule_cleanup' not in db.strike_records.rows['0']
        if delay_result == 'expired':
            assert result['status'] == 'applied' and result['changed_ids'] == ['1']
            assert result['expired_since_plan'] == ['0'] and result['remaining_ids'] == []
            assert db.strike_records.rows['0'] == original
            assert attempts == ['0', '1', '1']
        else:
            assert result['status'] == 'blocked' and result['changed_ids'] == []
            assert result['remaining_ids'] == ['0', '1']
            assert attempts == ['0']
    asyncio.run(run())
