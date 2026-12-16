"""Fixture-only checks for the one-time December capture operator."""

import asyncio
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

import pytest

from cwl_web.providers import ProviderUnavailable
from test_main_bonus_capture355 import detailed_war, gapped_detailed_war
from tools.capture_cwl_wars import CaptureStopped, main, run
from utils.cwl_bonus_allowance import SCHEMA, final_war
from utils.cwl_dashboard_state import encode


TAGS = ('#Y2Y', '#Y2P', '#Y2L')


def fixture_db(tmp_path):
    path = tmp_path / 'fixture.sqlite'
    with sqlite3.connect(path) as db:
        db.executescript('''
            CREATE TABLE seasons(id INTEGER PRIMARY KEY);
            CREATE TABLE clans(tag TEXT PRIMARY KEY,pool TEXT,name TEXT);
            CREATE TABLE signups(season_id INTEGER,tag TEXT,user_id TEXT,player_name TEXT,
                                 town_hall INTEGER,pool TEXT);
            CREATE TABLE roster_entries(season_id INTEGER,tag TEXT,assigned_clan_tag TEXT);
            CREATE TABLE lineup(season_id INTEGER,tag TEXT);
            CREATE TABLE lineup_rules(season_id INTEGER,tag TEXT,pool TEXT);
            CREATE TABLE participation_sync_settings(season_id INTEGER,cycle TEXT);
            CREATE TABLE participation_group_observations(
                season_id INTEGER,cycle TEXT,clan_tag TEXT,season TEXT,war_tags_json TEXT);
            CREATE TABLE preserved_results(id INTEGER PRIMARY KEY,body TEXT);
            INSERT INTO seasons VALUES(1),(2),(3);
            INSERT INTO clans VALUES('#C2Y','main','Main fixture'),('#J2Y','lazy','Lazy fixture');
            INSERT INTO lineup VALUES(1,'#C2Y'),(1,'#J2Y'),(2,'#C2Y'),(3,'#C2Y');
            INSERT INTO lineup_rules VALUES(1,'#C2Y','main'),(1,'#J2Y','lazy'),
                (2,'#C2Y','main'),(3,'#C2Y','main');
            INSERT INTO participation_sync_settings VALUES(1,'2026-12'),(2,'2027-01'),(3,'2026-12');
            INSERT INTO preserved_results VALUES(1,'snapshot'),(2,'cooldown'),(3,'receipt');
        ''')
        db.executescript(SCHEMA)
        for sid, month, host, tags in (
            (1, '2026-12', '#C2Y', TAGS),
            (1, '2026-12', '#J2Y', ('#G2Y',)),
            (2, '2027-01', '#C2Y', ('#Q2Y',)),
            (3, '2026-12', '#C2Y', (TAGS[0],)),
        ):
            db.execute('INSERT INTO participation_group_observations VALUES(?,?,?,?,?)',
                       (sid, month, host, month, json.dumps([[tag] for tag in tags])))
            for tag in tags:
                value = detailed_war()
                value['tag'] = tag
                db.execute('INSERT INTO bonus_allowance_wars VALUES(?,?,?,?)',
                           (sid, month, tag, json.dumps(final_war(value))))
    return path


def dump(path):
    with sqlite3.connect(path) as db:
        return '\n'.join(db.iterdump())


class Providers:
    def __init__(self, failures=None, action=None):
        self.calls = []
        self.failures = failures or {}
        self.action = action

    async def league_war(self, tag):
        self.calls.append(tag)
        if self.action:
            self.action(tag)
        if tag in self.failures:
            raise self.failures[tag]
        value = detailed_war()
        value['tag'] = tag
        return value


class Durability:
    def __init__(self, path, *, mismatch=False, fail_publish=False):
        with sqlite3.connect(path) as db:
            self.digest = encode(db)['sha256']
        self.mismatch = mismatch
        self.fail_publish = fail_publish
        self.poisoned = False
        self.acquires = 0
        self.publishes = 0

    def acquire(self):
        self.acquires += 1
        return {'sha256': 'wrong' if self.mismatch else self.digest}

    def publish(self, db):
        self.publishes += 1
        if self.fail_publish:
            self.poisoned = True
            raise RuntimeError('Fixture checkpoint unavailable')
        self.digest = encode(db)['sha256']


def test_dry_run_preserves_full_dump_and_fetches_each_selected_war_once(tmp_path):
    path = fixture_db(tmp_path)
    before = dump(path)
    provider = Providers()
    durability = Durability(path)
    result = asyncio.run(run(path, provider, durability=durability))
    assert result['exit_code'] == 0
    assert result['counts']['would insert'] == 4
    assert sorted(provider.calls) == sorted(TAGS)
    assert dump(path) == before
    assert durability.acquires == durability.publishes == 0
    assert not Path(str(path) + '.recovery.lock').exists()


def test_apply_inserts_only_and_second_apply_fetches_nothing(tmp_path):
    path = fixture_db(tmp_path)
    with sqlite3.connect(path) as db:
        before = db.execute('SELECT * FROM preserved_results').fetchall()
        scores = db.execute('SELECT * FROM bonus_allowance_wars').fetchall()
    provider = Providers()
    durability = Durability(path)
    result = asyncio.run(run(path, provider, apply=True, durability=durability))
    assert result['counts']['inserted'] == 4
    assert result['exit_code'] == 0
    assert durability.acquires == 1
    assert durability.publishes == 4
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT * FROM preserved_results').fetchall() == before
        assert db.execute('SELECT * FROM bonus_allowance_wars').fetchall() == scores
        assert db.execute('SELECT DISTINCT season_id,cycle FROM bonus_main_war_details').fetchall() == [
            (1, '2026-12'), (3, '2026-12')]
    after = dump(path)
    again = Providers()
    result = asyncio.run(run(path, again, apply=True, durability=durability))
    assert result['counts']['already saved'] == 4
    assert result['counts']['inserted'] == 0
    assert again.calls == []
    assert dump(path) == after


def test_gapped_thirty_player_wars_dry_run_apply_and_repeat_preserve_other_rows(tmp_path):
    path = fixture_db(tmp_path)
    with sqlite3.connect(path) as db:
        for sid, tag in db.execute(
                "SELECT season_id,war_tag FROM bonus_allowance_wars WHERE cycle='2026-12'"):
            if tag not in TAGS:
                continue
            war = gapped_detailed_war()
            db.execute('UPDATE bonus_allowance_wars SET evidence_json=? '
                       'WHERE season_id=? AND cycle=? AND war_tag=?',
                       (json.dumps(final_war(war)), sid, '2026-12', tag))
    before = dump(path)

    class GappedProviders(Providers):
        async def league_war(self, tag):
            self.calls.append(tag)
            value = gapped_detailed_war()
            value['tag'] = tag
            return value

    provider = GappedProviders()
    dry = asyncio.run(run(path, provider))
    assert dry['exit_code'] == 0
    assert dry['counts']['would insert'] == 4
    assert sorted(provider.calls) == sorted(TAGS)
    assert dump(path) == before
    provider.calls.clear()
    applied = asyncio.run(run(path, provider, apply=True))
    assert applied['exit_code'] == 0
    assert applied['counts']['inserted'] == 4
    assert sorted(provider.calls) == sorted(TAGS)
    with sqlite3.connect(path) as db:
        rows = db.execute('SELECT evidence_json FROM bonus_main_war_details').fetchall()
    assert len(rows) == 4
    for encoded, in rows:
        saved = json.loads(encoded)
        assert saved['complete'] is True
        for side in ('clan', 'opponent'):
            members = saved[side]['members']
            assert len(members) == 30
            assert [member['map_position'] for member in members] == list(range(1, 31))
            assert [member['attacks'][0]['defender_map_position'] for member in members] == list(range(1, 31))
            assert all('map_position_raw' not in member for member in members)
    after = dump(path)
    protected_after = '\n'.join(line for line in after.splitlines()
                                if not line.startswith('INSERT INTO "bonus_main_war_details"'))
    assert protected_after == before
    provider.calls.clear()
    repeated = asyncio.run(run(path, provider, apply=True))
    assert repeated['exit_code'] == 0
    assert repeated['counts']['already saved'] == 4
    assert repeated['counts']['inserted'] == 0
    assert provider.calls == []
    assert dump(path) == after


def test_not_served_and_failure_do_not_block_valid_wars_and_retry_finishes(tmp_path):
    path = fixture_db(tmp_path)
    unavailable = ProviderUnavailable('Fixture no longer served')
    unavailable.status_code = 404
    provider = Providers({TAGS[0]: unavailable, TAGS[1]: TimeoutError()})
    result = asyncio.run(run(path, provider, apply=True))
    assert result['counts']['not served'] == 2
    assert result['counts']['failed'] == 1
    assert result['counts']['inserted'] == 1
    assert result['exit_code'] == 2
    provider = Providers()
    result = asyncio.run(run(path, provider, apply=True))
    assert result['counts']['already saved'] == 1
    assert result['counts']['inserted'] == 3
    assert result['exit_code'] == 0
    assert sorted(provider.calls) == sorted(TAGS[:2])


def test_existing_malformed_row_is_never_replaced_or_fetched(tmp_path):
    path = fixture_db(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO bonus_main_war_details VALUES(1,?,?,?)',
                   ('2026-12', TAGS[1], 'invalid saved JSON'))
    provider = Providers()
    result = asyncio.run(run(path, provider, apply=True))
    assert result['counts']['already saved'] == 1
    assert TAGS[1] not in provider.calls
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT evidence_json FROM bonus_main_war_details '
                          'WHERE season_id=1 AND war_tag=?', (TAGS[1],)).fetchone()[0] == 'invalid saved JSON'


def test_changed_saved_scope_before_apply_is_rejected(tmp_path):
    path = fixture_db(tmp_path)

    def change(_):
        with sqlite3.connect(path) as db:
            db.execute("UPDATE lineup_rules SET pool='lazy' WHERE season_id=1 AND tag='#C2Y'")

    with pytest.raises(CaptureStopped) as stopped:
        asyncio.run(run(path, Providers(action=change), apply=True))
    assert stopped.value.summary['error_class'] == 'ValueError'
    assert stopped.value.summary['counts']['unconfirmed'] == 1
    assert stopped.value.summary['counts']['not attempted'] == 3
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT COUNT(*) FROM bonus_main_war_details').fetchone()[0] == 0


@pytest.mark.parametrize('mismatch,fail_publish', [(True, False), (False, True)])
def test_checkpoint_failure_rolls_back_local_insert(tmp_path, mismatch, fail_publish):
    path = fixture_db(tmp_path)
    before = dump(path)
    durability = Durability(path, mismatch=mismatch, fail_publish=fail_publish)
    with pytest.raises(CaptureStopped) as stopped:
        asyncio.run(run(path, Providers(), apply=True, durability=durability))
    assert stopped.value.summary['exit_code'] == 2
    assert stopped.value.summary['counts']['unconfirmed'] == 1
    assert stopped.value.summary['counts']['not attempted'] == 3
    assert dump(path) == before


def test_wrong_season_pool_and_missing_database_are_rejected_without_fetch(tmp_path):
    path = fixture_db(tmp_path)
    provider = Providers()
    for changes in ({'season': '2027-01'}, {'pool': 'lazy'}):
        with pytest.raises(ValueError):
            asyncio.run(run(path, provider, **changes))
    with pytest.raises(FileNotFoundError):
        asyncio.run(run(tmp_path / 'missing.sqlite', provider))
    assert provider.calls == []
    assert not (tmp_path / 'missing.sqlite').exists()


def test_bad_fetched_identity_is_failed_and_saved_data_is_untouched(tmp_path):
    path = fixture_db(tmp_path)
    before = dump(path)

    class WrongMonth(Providers):
        async def league_war(self, tag):
            value = await super().league_war(tag)
            value['season'] = '2027-01'
            return value

    result = asyncio.run(run(path, WrongMonth(), apply=True))
    assert result['counts']['failed'] == 4
    assert result['exit_code'] == 2
    assert dump(path) == before


def test_main_rejects_invalid_cli_before_constructing_provider():
    with patch('tools.capture_cwl_wars.LiveProviders') as provider:
        for arguments in (['--season', '2027-01'], ['--season', '2026-12', '--pool', 'lazy']):
            with pytest.raises(SystemExit) as result:
                main(arguments)
            assert result.value.code == 2
        provider.assert_not_called()


def test_missing_capture_schema_fails_without_initializing_or_fetching(tmp_path):
    path = fixture_db(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE bonus_main_war_details')
    before = dump(path)
    provider = Providers()
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(run(path, provider))
    assert dump(path) == before
    assert provider.calls == []


def test_fetch_concurrency_is_limited_and_unexpected_provider_failure_is_isolated(tmp_path):
    path = fixture_db(tmp_path)

    class Concurrent(Providers):
        active = 0
        maximum = 0

        async def league_war(self, tag):
            self.active += 1
            self.maximum = max(self.maximum, self.active)
            try:
                await asyncio.sleep(0)
                if tag == TAGS[1]:
                    raise RuntimeError('Private provider fixture details')
                return await super().league_war(tag)
            finally:
                self.active -= 1

    provider = Concurrent()
    result = asyncio.run(run(path, provider, apply=True))
    assert provider.maximum == 3
    assert result['counts']['inserted'] == 3
    assert result['counts']['failed'] == 1
    assert result['exit_code'] == 2
    assert 'Private provider' not in json.dumps(result)


def test_provider_initialization_failure_has_only_error_class(capsys, tmp_path):
    with patch('tools.capture_cwl_wars.LiveProviders', side_effect=ValueError('private routing detail')):
        assert main(['--season', '2026-12', '--db', str(tmp_path / 'unused')]) == 2
    assert json.loads(capsys.readouterr().out) == {'status': 'failed', 'error_class': 'ValueError'}


def test_fatal_apply_preserves_progress_and_reports_unconfirmed_then_unattempted(tmp_path):
    path = fixture_db(tmp_path)

    class Interrupted(Durability):
        def publish(self, db):
            self.publishes += 1
            if self.publishes == 2:
                self.poisoned = True
                raise RuntimeError('private connection details')
            self.digest = encode(db)['sha256']

    durability = Interrupted(path)
    with pytest.raises(CaptureStopped) as stopped:
        asyncio.run(run(path, Providers(), apply=True, durability=durability))
    summary = stopped.value.summary
    assert summary['counts']['inserted'] == 1
    assert summary['counts']['unconfirmed'] == 1
    assert summary['counts']['not attempted'] == 2
    assert summary['counts']['failed'] == 0
    assert summary['exit_code'] == 2
    assert summary['stopped'] is True
    assert 'private connection' not in json.dumps(summary)
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT COUNT(*) FROM bonus_main_war_details').fetchone()[0] == 1
    retry = asyncio.run(run(path, Providers(), apply=True))
    assert retry['counts']['already saved'] == 1
    assert retry['counts']['inserted'] == 3
    assert retry['exit_code'] == 0


def test_main_emits_structured_fatal_summary_without_retry(tmp_path, capsys):
    path = fixture_db(tmp_path)
    durability = Durability(path, fail_publish=True)
    provider = Providers()

    async def close():
        pass

    provider.close = close
    durability.close = lambda: None
    with patch('tools.capture_cwl_wars.LiveProviders', return_value=provider), patch(
        'tools.capture_cwl_wars.MongoDashboardState.open', return_value=durability,
    ):
        assert main(['--season', '2026-12', '--db', str(path), '--apply']) == 2
    result = json.loads(capsys.readouterr().out)
    assert result['counts']['unconfirmed'] == 1
    assert result['counts']['not attempted'] == 3
    assert result['error_class'] == 'RuntimeError'
    assert durability.publishes == 1


def test_fatal_summary_retains_previously_observed_saved_keys(tmp_path):
    path = fixture_db(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO bonus_main_war_details VALUES(3,?,?,?)',
                   ('2026-12', TAGS[0], 'preserved existing evidence'))
    durability = Durability(path, fail_publish=True)
    with pytest.raises(CaptureStopped) as stopped:
        asyncio.run(run(path, Providers(), apply=True, durability=durability))
    summary = stopped.value.summary
    assert summary['counts']['already saved'] == 1
    assert summary['counts']['unconfirmed'] == 1
    assert summary['counts']['not attempted'] == 2
    assert summary['wars'][-1] == {'season_id': 3, 'war_tag': TAGS[0], 'status': 'already saved'}
