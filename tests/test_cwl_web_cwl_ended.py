"""Saved group evidence controls the read-only CWL quiet-period flag."""

import asyncio
import hashlib
import json
import sqlite3
import time
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import pytest

from cwl_web import create_app
from cwl_web.app import seasons
from cwl_web.participation_display import cwl_ended_seasons


@pytest.mark.parametrize('states,expected', [
    ([], set()),
    (['ENDED'], {1}),
    (['ENDED', 'ended'], {1}),
    (['inWar', 'ENDED'], set()),
    (['ENDED', 'PREPARATION'], set()),
    (['ENDED', None], set()),
])
def test_ended_seasons_requires_nonempty_all_ended_evidence(states, expected):
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE seasons(id,signup_open)')
    db.execute('INSERT INTO seasons VALUES (1,0)')
    db.execute('CREATE TABLE participation_group_observations(season_id,cycle,state)')
    db.executemany('INSERT INTO participation_group_observations VALUES (1,?,?)',
                   [('2026-12', state) for state in states])
    before = list(db.iterdump())
    assert cwl_ended_seasons(db, {1: '2026-12'}) == expected
    assert list(db.iterdump()) == before
    db.close()


def test_ended_seasons_matches_resolved_months_and_reads_all_seasons_once():
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE seasons(id,signup_open)')
    db.executemany('INSERT INTO seasons VALUES (?,?)', [(1, 0), (2, 0), (3, 0), (4, 0), (5, 1)])
    db.execute('CREATE TABLE participation_group_observations(season_id,cycle,state)')
    db.executemany('INSERT INTO participation_group_observations VALUES (?,?,?)', [
        (1, '2026-12', 'ENDED'), (1, '2026-11', 'inWar'),
        (2, '2027-01', 'ENDED'), (2, '2027-01', 'inWar'),
        (3, '2026-12', 'ENDED'), (4, '2026-11', 'ENDED'), (5, '2027-02', 'ENDED'),
    ])
    queries = []
    db.set_trace_callback(queries.append)
    assert cwl_ended_seasons(db, {
        1: '2026-12', 2: '2027-01', 3: None, 4: '2026-12', 5: '2027-02',
    }) == {1}
    assert len(queries) == 1
    assert queries[0].startswith('SELECT ')
    queries.clear()
    assert cwl_ended_seasons(db, {}) == set()
    assert cwl_ended_seasons(db, {3: None}) == set()
    assert queries == []
    db.close()


def database_state(store):
    result = []
    for storage in (store, store.local):
        with storage.read() as db:
            tables = [row['name'] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )]
            counts = {name: db.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                      for name in tables}
            result.append((counts, list(db.iterdump())))
    return result


def add_observations(db, season_id, cycle, states):
    db.executemany(
        'INSERT INTO participation_group_observations('
        'season_id,cycle,clan_tag,season,state,war_tags_json,observed_at) '
        'VALUES (?,?,?,?,?,?,?)',
        [(season_id, cycle, f'#FIXTURE{index}', cycle, state, '[]', '2026-12-15T00:00:00Z')
         for index, state in enumerate(states)],
    )


def test_season_route_flags_member_scope_closed_state_and_preserves_all_tables(tmp_path):
    async def run():
        providers = AsyncMock()
        app = create_app(db_path=str(tmp_path / 'quiet.sqlite'), providers=providers)
        providers.reset_mock()
        store = app['store']
        tokens = {'owner': 'owner-fixture-token', 'member': 'member-fixture-token'}
        with store.tx() as db:
            db.executemany('INSERT INTO seasons(id,label,signup_open) VALUES (?,?,?)', [
                (1, 'December 2026', 0), (2, 'January 2027', 0),
                (3, 'February 2027', 1), (4, 'Unresolved', 0),
                (5, 'No observations', 0),
            ])
            db.executemany('INSERT INTO manage_campaign_bindings(season_id,cycle) VALUES (?,?)', [
                (1, '2026-12'), (2, '2027-01'), (3, '2027-02'), (5, '2027-03'),
            ])
            db.execute('UPDATE member_season SET season_id=1 WHERE id=1')
            add_observations(db, 1, '2026-12', ['ENDED', 'ended'])
            add_observations(db, 1, '2026-11', ['inWar'])
            add_observations(db, 2, '2027-01', ['ENDED', 'inWar'])
            add_observations(db, 3, '2027-02', ['ENDED'])
            add_observations(db, 4, '2027-04', ['ENDED'])
        with store.local.tx() as db:
            for role, user_id in [('owner', '505227988229554179'), ('member', '100')]:
                db.execute(
                    'INSERT INTO sessions(token_hash,user_id,username,guild_owner,csrf,expires_at) '
                    'VALUES (?,?,?,0,?,?)',
                    (hashlib.sha256(tokens[role].encode()).hexdigest(), user_id, role,
                     'fixture-csrf', int(time.time()) + 900),
                )
        before = database_state(store)
        queries = []
        original_run_read = store.run_read

        async def trace_read(operation):
            def traced(db):
                assert db.execute("PRAGMA query_only").fetchone()[0] == 1
                db.set_trace_callback(queries.append)
                try:
                    return operation(db)
                finally:
                    db.set_trace_callback(None)
            return await original_run_read(traced)

        store.run_read = trace_read
        try:
            async def listing(role):
                request = make_mocked_request('GET', '/api/cwl/seasons', app=app,
                    headers={'Cookie': f'cwl_session={tokens[role]}'})
                response = await seasons(request)
                assert response.status == 200
                return json.loads(response.text)

            owner = await listing('owner')
            assert {row['id']: row['cwl_ended'] for row in owner['seasons']} == {
                1: True, 2: False, 3: False, 4: False, 5: False,
            }
            assert owner['seasons'][0]['id'] == 5
            reads = [query for query in queries if 'FROM participation_group_observations' in query]
            assert len(reads) == 1
            assert reads[0].startswith('SELECT ')
            assert database_state(store) == before

            queries.clear()
            member = await listing('member')
            assert len(member['seasons']) == 1
            assert member['seasons'][0]['id'] == 1
            assert member['seasons'][0]['cwl_ended'] is True
            assert member['seasons'][0]['cwl_month'] == '2026-12'
            reads = [query for query in queries if 'FROM participation_group_observations' in query]
            assert len(reads) == 1
            assert 'IN (1)' in reads[0]
            assert database_state(store) == before
            assert providers.mock_calls == []

            with store.tx() as db:
                db.execute('UPDATE member_season SET season_id=3,revision=revision+1 WHERE id=1')
            switched = database_state(store)
            member = await listing('member')
            assert [(row['id'], row['cwl_ended']) for row in member['seasons']] == [(3, False)]
            assert database_state(store) == switched
        finally:
            await store.close_writer()

    asyncio.run(run())
