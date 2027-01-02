"""Read-only bonus snapshots, selected war decoding and writer independence."""

import asyncio
import json
from copy import deepcopy
import threading
import time
import unittest
from unittest.mock import AsyncMock, patch

from cwl_web.bonus_raffle import _state
from cwl_web.store import Store
import test_cwl_bonus_allowance as allowance_fixtures
from test_main_bonus_capture355 import detailed_war
import test_cwl_bonus_raffle as fixtures
from utils.cwl_bonus_allowance import AllowanceStore
from utils.cwl_bonus_raffle_store import RaffleStore


def test_saved_details_filter_keys_in_sql_before_decode(tmp_path):
    store = Store(tmp_path / 'wars.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        owner = AllowanceStore(db, 1, '2026-12')
        owner.insert_war_details('#Y2Y', detailed_war(), expected_side_tags=('#C2Y', '#J2Y'))
        other = deepcopy(detailed_war())
        other['tag'] = '#Y2P'
        other['clan']['tag'], other['opponent']['tag'] = '#C2P', '#J2P'
        owner.insert_war_details('#Y2P', other, expected_side_tags=('#C2P', '#J2P'))
        db.execute("INSERT INTO bonus_main_war_details VALUES (1,'2026-12','#Y2L','invalid fixture')")
        for clan in ('#C2P', '#J2P'):
            db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                       (1, '2026-12', '#Y2P', clan, 'ENDED', 1, '{}', 'now'))
    for selection in ('sources', 'clans'):
        statements = []
        with store.read() as db, patch('utils.cwl_bonus_allowance.final_war_details', wraps=__import__(
                'utils.cwl_bonus_allowance', fromlist=['final_war_details']).final_war_details) as normalize:
            db.set_trace_callback(statements.append)
            owner = AllowanceStore(db, 1, '2026-12')
            result = (owner.saved_war_details({'#Y2Y': {'side_tags': ('#C2Y', '#J2Y'), 'team_size': 15}})
                      if selection == 'sources' else owner.saved_war_details(clan_tags=['#C2Y']))
            assert set(result) == {'#Y2Y'}
            assert normalize.call_count == 1
        query = next(sql for sql in statements if sql.startswith('SELECT war_tag,evidence_json'))
        assert 'war_tag IN' in query
        assert 'json_extract' not in query and 'json_valid' not in query
        assert ('#Y2P' not in query) == (selection == 'sources')



def test_legacy_details_remain_independent_of_other_saved_identity_rows(tmp_path):
    store = Store(tmp_path / 'legacy-details.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        owner = AllowanceStore(db, 1, '2026-12')
        for tag in ('#Y2Y', '#Y2P', '#Y2L', '#Y2Q'):
            raw = deepcopy(detailed_war())
            raw['tag'] = tag
            owner.insert_war_details(tag, raw, expected_side_tags=('#C2Y', '#J2Y'))
        # A scan is not evidence of either actual war side.
        db.execute('INSERT INTO participation_war_fetches VALUES (?,?,?,?,?,?)',
                   (1, '2026-12', '#Y2L', 1, '["#C2Y"]', 'now'))
        # One observed side leaves the other unknown.
        db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                   (1, '2026-12', '#Y2P', '#C2P', 'ENDED', 1, '{}', 'now'))
        # This row conflicts with the compact score below and stays a fallback.
        db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                   (1, '2026-12', '#Y2Q', '#C2Y', 'ENDED', 1, '{}', 'now'))
    with store.read() as db:
        owner = AllowanceStore(db, 1, '2026-12')
        rows = owner.saved_war_details(clan_tags=['#C2Y'])
        assert set(rows) == {'#Y2Y', '#Y2P', '#Y2L', '#Y2Q'}


def test_clan_only_fallback_decodes_once_and_normalizes_only_matching_sides(tmp_path):
    store = Store(tmp_path / 'keyed-details.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        owner = AllowanceStore(db, 1, '2026-12')
        owner.insert_war_details('#Y2Y', detailed_war(), expected_side_tags=('#C2Y', '#J2Y'))
        unrelated = deepcopy(detailed_war())
        unrelated['tag'] = '#Y2P'
        unrelated['clan']['tag'], unrelated['opponent']['tag'] = '#C2P', '#J2P'
        owner.insert_war_details('#Y2P', unrelated, expected_side_tags=('#C2P', '#J2P'))
    with store.read() as db, patch('utils.cwl_bonus_allowance.json.loads', wraps=json.loads) as decode, \
            patch('utils.cwl_bonus_allowance.final_war_details', wraps=__import__(
                'utils.cwl_bonus_allowance', fromlist=['final_war_details']).final_war_details) as normalize:
        statements = []
        db.set_trace_callback(statements.append)
        rows = AllowanceStore(db, 1, '2026-12').saved_war_details(clan_tags=['#C2Y'])
        assert set(rows) == {'#Y2Y'}
        assert decode.call_count == 2 and normalize.call_count == 1
    query = next(sql for sql in statements if sql.startswith('SELECT war_tag,evidence_json'))
    assert 'war_tag IN' in query and '#Y2P' in query
    assert 'json_' not in query



def test_unrelated_score_and_complete_observations_cannot_hide_independent_detail(tmp_path):
    store = Store(tmp_path / 'independent-detail.sqlite')
    unrelated = {'team_size': 15, 'sides': [
        {'tag': '#C2P', 'stars': 40, 'destruction': 90},
        {'tag': '#J2P', 'stars': 35, 'destruction': 85}]}
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        owner = AllowanceStore(db, 1, '2026-12')
        owner.insert_war_details('#Y2Y', detailed_war(), expected_side_tags=('#C2Y', '#J2Y'))
        db.execute('INSERT INTO bonus_allowance_wars VALUES (?,?,?,?)',
                   (1, '2026-12', '#Y2Y', json.dumps(unrelated)))
    for has_observations in (False, True):
        if has_observations:
            with store.tx() as db:
                for clan in ('#C2P', '#J2P'):
                    db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                               (1, '2026-12', '#Y2Y', clan, 'ENDED', 1, '{}', 'now'))
        with store.read() as db:
            owner = AllowanceStore(db, 1, '2026-12')
            original = {tag: detail for tag, detail in owner.saved_war_details().items()
                        if any(detail[side]['tag'] == '#C2Y' for side in ('clan', 'opponent'))}
            assert owner.saved_war_details(clan_tags=['#C2Y']) == original
            assert set(original) == {'#Y2Y'}



def test_mixed_group_keys_and_legacy_details_decode_each_relevant_row_once(tmp_path):
    store = Store(tmp_path / 'mixed-keyed-legacy.sqlite')
    encoded = {}
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        owner = AllowanceStore(db, 1, '2026-12')
        for tag, name, own, opposite in (
                ('#Y2Y', 'Selected keyed', '#C2Y', '#J2Y'),
                ('#Y2P', 'Unrelated keyed', '#C2P', '#J2P'),
                ('#Y2L', 'Independent legacy', '#C2Y', '#J2Y'),
                ('#Y2Q', 'Shared group key', '#C2Y', '#J2Y')):
            raw = deepcopy(detailed_war())
            raw['tag'], raw['clan']['name'] = tag, name
            raw['clan']['tag'], raw['opponent']['tag'] = own, opposite
            owner.insert_war_details(tag, raw, expected_side_tags=(own, opposite))
            encoded[tag] = db.execute('SELECT evidence_json FROM bonus_main_war_details '
                                      'WHERE season_id=1 AND cycle=? AND war_tag=?',
                                      ('2026-12', tag)).fetchone()[0]
        for clan, keys in (('#C2Y', ['#Y2Y', '#Y2Q']), ('#C2P', ['#Y2P', '#Y2Q'])):
            db.execute('INSERT INTO participation_group_observations VALUES (?,?,?,?,?,?,?,?)',
                       (1, '2026-12', clan, '2026-12', 'ENDED',
                        json.dumps([[key] for key in keys]), '[]', 'now'))
        db.execute('INSERT INTO bonus_allowance_wars VALUES (?,?,?,?)',
                   (1, '2026-12', '#Y2L', json.dumps({'team_size': 15, 'sides': [
                       {'tag': '#C2P', 'stars': 40, 'destruction': 90},
                       {'tag': '#J2P', 'stars': 35, 'destruction': 85}]})))
        outside = deepcopy(detailed_war())
        outside['tag'], outside['season'], outside['clan']['name'] = '#Y2G', '2026-11', 'Other month'
        AllowanceStore(db, 1, '2026-11').insert_war_details(
            '#Y2G', outside, expected_side_tags=('#C2Y', '#J2Y'))
        encoded['#Y2G'] = db.execute('SELECT evidence_json FROM bonus_main_war_details '
                                    "WHERE cycle='2026-11'").fetchone()[0]
    original_decode = json.loads
    decoded = {tag: 0 for tag in encoded}
    by_value = {value: tag for tag, value in encoded.items()}

    def count_decode(value, *args, **kwargs):
        if isinstance(value, str) and value in by_value:
            decoded[by_value[value]] += 1
        return original_decode(value, *args, **kwargs)

    with store.read() as db, patch('utils.cwl_bonus_allowance.json.loads', side_effect=count_decode):
        before = '\n'.join(db.iterdump())
        statements = []
        db.set_trace_callback(statements.append)
        rows = AllowanceStore(db, 1, '2026-12').saved_war_details(clan_tags=['#C2Y'])
        assert set(rows) == {'#Y2Y', '#Y2L', '#Y2Q'}
        assert '\n'.join(db.iterdump()) == before
    assert decoded == {'#Y2Y': 1, '#Y2P': 0, '#Y2L': 1, '#Y2Q': 1, '#Y2G': 0}
    payload_query = next(sql for sql in statements if sql.startswith('SELECT war_tag,evidence_json'))
    assert 'war_tag IN' in payload_query and '#Y2P' not in payload_query
    assert "cycle='2026-12'" in payload_query and 'season_id=1' in payload_query


def test_incomplete_ungrouped_detail_retains_its_captured_side_marker(tmp_path):
    store = Store(tmp_path / 'incomplete-detail.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        db.execute('INSERT INTO bonus_main_war_details VALUES (?,?,?,?)',
                   (1, '2026-12', '#Y2Y', json.dumps({'clan': {'tag': '#C2Y'}})))
    with store.read() as db:
        sides = set()
        rows = AllowanceStore(db, 1, '2026-12').saved_war_details(
            clan_tags=['#C2Y'], captured_clan_tags=sides)
        assert rows == {} and sides == {'#C2Y'}


def test_allowance_reads_only_referenced_score_rows(tmp_path):
    store = Store(tmp_path / 'scores.sqlite')
    fixture = allowance_fixtures.AllowanceTests()
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        owner, tags = fixture.populate(db)
        db.execute("INSERT INTO bonus_allowance_wars VALUES (1,'2026-10','#Y2U','invalid unrelated fixture')")
    with store.read() as db:
        statements = []
        db.set_trace_callback(statements.append)
        assert AllowanceStore(db, 1, '2026-10').view('#C2Y')['total'] == 11
        query = next(sql for sql in statements if sql.startswith('SELECT war_tag,evidence_json'))
        assert 'war_tag IN' in query
        assert all(tag in query for tag in tags)
        assert '#Y2U' not in query


def test_removed_group_scores_are_keyed_and_shared_without_weakening_final_proof(tmp_path):
    import test_saved_group_recovery418 as final_fixtures
    from utils.cwl_participation_status import saved_removed_group_wars
    from utils.cwl_working_roster import account_token
    store = Store(tmp_path / 'removed-group.sqlite')
    cycle = '2026-10'
    identity = {'tag': '#P2Y', 'user_id': '100000000000001',
                'pool': 'main', 'assigned_clan_tag': '#C2Y'}
    scores = final_fixtures.saved_scores()
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES (1,'Fixture','draft')")
        db.execute('INSERT INTO participation_group_observations VALUES (?,?,?,?,?,?,?,?)',
                   (1, cycle, '#C2Y', cycle, 'WAR',
                    final_fixtures.saved_group()['war_tags_json'], '[]', 'now'))
        db.execute('INSERT INTO participation_source_results('
                   'season_id,cycle,tag,status,complete,attacks,stars,warning,roster_token) '
                   "VALUES (1,?,'#P2Y','complete',1,7,21,'Final results saved',?)",
                   (cycle, account_token(identity)))
        for (tag, clan), row in final_fixtures.saved_wars().items():
            db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                       (1, cycle, tag, clan, row['state'], row['ended'], row['attacks_json'], 'now'))
        for tag, encoded in scores.items():
            db.execute('INSERT INTO bonus_allowance_wars VALUES (?,?,?,?)', (1, cycle, tag, encoded))
        db.execute('INSERT INTO bonus_allowance_wars VALUES (?,?,?,?)',
                   (1, cycle, '#Y2U', 'unrelated invalid JSON'))
    with store.read() as db, patch('utils.cwl_working_roster.working_accounts',
                                   return_value={'#P2Y': identity}):
        before = '\n'.join(db.iterdump())
        statements = []
        db.set_trace_callback(statements.append)
        expected = frozenset(final_fixtures.TAGS)
        assert saved_removed_group_wars(db, 1, cycle, '#C2Y', pool='main') == expected
        reads = [sql for sql in statements if sql.startswith('SELECT war_tag,evidence_json')]
        assert len(reads) == 1 and 'war_tag IN' in reads[0] and '#Y2U' not in reads[0]
        statements.clear()
        decoded = {tag: json.loads(encoded) for tag, encoded in scores.items()}
        assert saved_removed_group_wars(db, 1, cycle, '#C2Y', pool='main',
                                        score_evidence=decoded) == expected
        assert not any(sql.startswith('SELECT war_tag,evidence_json') for sql in statements)
        missing = dict(decoded)
        missing.pop(final_fixtures.TAGS[-1])
        assert not saved_removed_group_wars(db, 1, cycle, '#C2Y', pool='main', score_evidence=missing)
        wrong_side = deepcopy(decoded)
        wrong_side[final_fixtures.TAGS[-1]]['sides'][0]['tag'] = '#C2P'
        assert not saved_removed_group_wars(db, 1, cycle, '#C2Y', pool='main', score_evidence=wrong_side)
        assert '\n'.join(db.iterdump()) == before
    with store.tx() as db:
        db.execute("UPDATE participation_source_results SET status='no_data',complete=0,attacks=NULL,stars=NULL")
    with store.read() as db, patch('utils.cwl_working_roster.working_accounts',
                                   return_value={'#P2Y': identity}):
        assert not saved_removed_group_wars(db, 1, cycle, '#C2Y', score_evidence=scores)



class BonusReadTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.RaffleTests.asyncSetUp
    asyncTearDown = fixtures.RaffleTests.asyncTearDown
    auth = fixtures.RaffleTests.auth
    call = fixtures.RaffleTests.call
    revision = fixtures.RaffleTests.revision
    signup = fixtures.RaffleTests.signup
    setup_published = fixtures.RaffleTests.setup_published
    ready = fixtures.RaffleTests.ready

    @property
    def base(self):
        return f'/seasons/{self.sid}/bonus-raffle'

    async def test_read_routes_use_query_only_snapshots_and_preserve_rows(self):
        await self.ready()
        store = self.app['store']
        with store.read() as db:
            before = '\n'.join(db.iterdump())
        original = store.run_read
        snapshots = []

        async def checked(operation):
            def observe(db):
                assert db.execute('PRAGMA query_only').fetchone()[0] == 1
                changes = db.total_changes
                result = operation(db)
                assert db.total_changes == changes
                snapshots.append(True)
                return result
            return await original(observe)

        with patch.object(store, 'run_read', checked), patch.object(
                store, 'run_tx', AsyncMock(side_effect=AssertionError('read entered writer queue'))):
            for method, suffix, body in (
                    ('GET', '', None), ('GET', '/lazy-infractions', None),
                    ('POST', '/preview', {'pool': 'main', 'clan_tag': '#C2Y', 'slots': 2})):
                response = await self.call(method, self.base + suffix, self.owner,
                                           **({'json': body} if body is not None else {}))
                self.assertEqual(response.status, 200, await response.text())
            response = await self.call('GET', f'/seasons/{self.sid}/bonus-status', self.owner)
            self.assertEqual(response.status, 200, await response.text())
        self.assertGreaterEqual(len(snapshots), 4)
        with store.read() as db:
            self.assertEqual('\n'.join(db.iterdump()), before)

    async def test_state_reads_source_history_and_main_chances_in_bulk(self):
        await self.ready()
        for cycle in ('2026-10', '2027-01'):
            with self.app['store'].tx() as db:
                db.execute('UPDATE participation_sync_settings SET cycle=? WHERE season_id=?', (cycle, self.sid))
            with self.app['store'].read() as db:
                statements = []
                db.set_trace_callback(statements.append)
                _state(db, self.sid)
            source_reads = [sql for sql in statements if sql.startswith('SELECT * FROM participation_source_results')]
            self.assertEqual(len(source_reads), 1, source_reads)
            earlier = [sql for sql in statements if sql.startswith('SELECT tag,cycle,confirmed_at,season_id,clan_tag')]
            self.assertEqual(len(earlier), 1, earlier)
            self.assertFalse(any('WHERE a.tag=' in sql for sql in statements))

    async def test_preview_does_not_enrich_the_same_state_twice(self):
        await self.ready()
        original = RaffleStore.enrich_view
        calls = []

        def count(owner, view, **kwargs):
            calls.append(True)
            return original(owner, view, **kwargs)

        with patch.object(RaffleStore, 'enrich_view', count):
            response = await self.call('POST', self.base + '/preview', self.owner,
                                       json={'pool': 'main', 'clan_tag': '#C2Y', 'slots': 2})
            self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(len(calls), 1)

    async def test_read_finishes_during_five_second_writer_save(self):
        await self.ready()
        store = self.app['store']
        started = threading.Event()

        def save(db):
            db.execute('SELECT 1')
            started.set()
            time.sleep(5)

        writer = asyncio.create_task(store.run_tx(save))
        await asyncio.to_thread(started.wait, 2)
        self.assertTrue(started.is_set())
        try:
            started_read = time.monotonic()
            response = await asyncio.wait_for(
                self.call('GET', f'/seasons/{self.sid}/bonus-status', self.owner), timeout=0.5)
            self.assertEqual(response.status, 200, await response.text())
            self.assertLess(time.monotonic() - started_read, 0.5)
            self.assertFalse(writer.done())
        finally:
            await writer


    async def test_manual_candidate_only_clan_keeps_its_saved_allowance(self):
        from test_cwl_bonus_allowance import war
        await self.ready()
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO clans(tag,name,pool) VALUES ('#C2P','Manual host','lazy')")
            db.execute('INSERT INTO lineup(season_id,tag) VALUES (?,?)', (self.sid, '#C2P'))
            RaffleStore(db, self.sid).add_manual_candidate(
                {'tag': '#Q2Y', 'player_name': 'Manual fixture', 'town_hall': 16, 'user_id': '100000000000001'},
                '#C2P', 'Fixture', '505227988229554179')
            tags = ['#Y2Y', '#Y2P', '#Y2L', '#Y2Q', '#Y2G']
            db.execute('INSERT INTO participation_group_observations VALUES (?,?,?,?,?,?,?,?)',
                       (self.sid, '2026-10', '#C2P', '2026-10', 'ENDED',
                        json.dumps([[tag] for tag in tags]), '[]', 'now'))
            owner = AllowanceStore(db, self.sid, '2026-10')
            owner.capture_league('#C2P', 'Crystal League I', 'now')
            for tag in tags:
                saved = war()
                saved['clan']['tag'] = '#C2P'
                owner.capture_war(tag, saved)
        with self.app['store'].read() as db:
            view = _state(db, self.sid)
        self.assertEqual(view['allowances']['#C2P']['total'], 9)
        self.assertEqual(view['allowances']['#C2P']['status'], 'ready')


class JanuaryReadTests(unittest.IsolatedAsyncioTestCase):
    from test_cwl_main_bonus356 import JanuaryRouteTests as _fixture
    asyncSetUp = _fixture.asyncSetUp
    asyncTearDown = _fixture.asyncTearDown
    auth = _fixture.auth
    call = _fixture.call
    revision = _fixture.revision
    signup = _fixture.signup
    setup_published = _fixture.setup_published
    tags = _fixture.tags
    ready = _fixture.ready
    dump = _fixture.dump
    january = _fixture.january

    @property
    def base(self):
        return f'/seasons/{self.sid}/bonus-raffle'

    async def test_single_enrichment_preserves_review_and_draw_fingerprint(self):
        await self.january()
        with self.app['store'].read() as db:
            original = RaffleStore(db, self.sid).preview(_state(db, self.sid), 'main', '#C2Y', 4)
            current = RaffleStore(db, self.sid).preview(
                _state(db, self.sid, for_preview=True), 'main', '#C2Y', 4, enriched=True)
        self.assertEqual(current, original)
