import asyncio
from unittest.mock import AsyncMock

import aiohttp
import pytest

from tests.test_recruit_links import Response, setup_session
from utils import clashperk_links, recruit_links


def lookup_calls(session):
    return [call for call in session.calls if not call[1].endswith('/auth/login')]


def test_single_distinct_user_uses_get_without_body(monkeypatch):
    records = [{'tag': '#PYY', 'userId': '123', 'verified': False}]
    session = setup_session(monkeypatch, [Response(201, {'accessToken': 'token'}), Response(200, records)])
    assert asyncio.run(clashperk_links.lookup(discord_ids=['123', '123'])) == records
    assert lookup_calls(session) == [('GET', clashperk_links.BASE_URL + '/links/users/123', {
        'headers': {'Authorization': 'Bearer token'}, 'allow_redirects': False,
    })]


def test_user_path_is_escaped(monkeypatch):
    session = setup_session(monkeypatch, [Response(201, {'accessToken': 'token'}), Response(200, [])])
    assert asyncio.run(clashperk_links.lookup(discord_ids=['123/456?x=1'])) == []
    assert lookup_calls(session)[0][1] == clashperk_links.BASE_URL + '/links/users/123%2F456%3Fx%3D1'


def test_get_refreshes_token_once(monkeypatch):
    records = [{'tag': '#PYY', 'userId': '123'}]
    session = setup_session(monkeypatch, [
        Response(201, {'accessToken': 'first'}), Response(401, {}),
        Response(201, {'accessToken': 'second'}), Response(200, records),
    ])
    assert asyncio.run(clashperk_links.lookup(discord_ids=['123'])) == records
    calls = lookup_calls(session)
    assert [call[0] for call in calls] == ['GET', 'GET']
    assert [call[2]['headers']['Authorization'] for call in calls] == ['Bearer first', 'Bearer second']
    assert all('json' not in call[2] for call in calls)


@pytest.mark.parametrize('status', [301, 302, 400, 403, 404, 429, 500, 503])
def test_get_http_failure_never_falls_back_to_query(monkeypatch, status):
    session = setup_session(monkeypatch, [Response(201, {'accessToken': 'token'}), Response(status, [])])
    assert asyncio.run(clashperk_links.lookup(discord_ids=['123'])) is None
    assert [call[0] for call in lookup_calls(session)] == ['GET']


@pytest.mark.parametrize('payload', [{}, 'unexpected', [1], [None], [{'tag': '#PYY'}, 1]])
def test_get_malformed_payload_never_becomes_empty(monkeypatch, payload):
    session = setup_session(monkeypatch, [Response(201, {'accessToken': 'token'}), Response(200, payload)])
    assert asyncio.run(clashperk_links.lookup(discord_ids=['123'])) is None
    assert [call[0] for call in lookup_calls(session)] == ['GET']


@pytest.mark.parametrize('failure', [asyncio.TimeoutError(), aiohttp.ClientConnectionError()])
def test_get_transport_failure_never_falls_back(monkeypatch, failure):
    session = setup_session(monkeypatch, [Response(201, {'accessToken': 'token'}), failure])
    assert asyncio.run(clashperk_links.lookup(discord_ids=['123'])) is None
    assert [call[0] for call in lookup_calls(session)] == ['GET']


@pytest.mark.parametrize('argument,values,expected_sizes', [
    ('discord_ids', ['123', '456'], [2]),
    ('player_tags', ['#PYY'], [1]),
    ('player_tags', [f'#P{i}' for i in range(101)], [100, 1]),
])
def test_multi_user_and_tag_queries_keep_batches(monkeypatch, argument, values, expected_sizes):
    session = setup_session(monkeypatch, [Response(201, {'accessToken': 'token'})] +
                            [Response(200, []) for _ in expected_sizes])
    assert asyncio.run(clashperk_links.lookup(**{argument: values})) == []
    calls = lookup_calls(session)
    field = 'userIds' if argument == 'discord_ids' else 'playerTags'
    assert [len(call[2]['json'][field]) for call in calls] == expected_sizes
    assert all(call[:2] == ('QUERY', clashperk_links.BASE_URL + '/links/query') for call in calls)


def test_mixed_lookup_directions_still_raise():
    with pytest.raises(ValueError, match='Choose one lookup direction'):
        asyncio.run(clashperk_links.lookup(discord_ids=['123'], player_tags=['#PYY']))


def test_change_marks_expire_and_refresh_without_losing_other_users(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(clashperk_links, '_changed_users', {})
    monkeypatch.setattr(clashperk_links.time, 'monotonic', lambda: now[0])
    clashperk_links.mark_user_changed('123')
    now[0] = 130.0
    clashperk_links.mark_user_changed('456')
    clashperk_links.mark_user_changed('123')
    assert clashperk_links._changed_users == {'123': 190.0, '456': 190.0}
    now[0] = 190.0
    clashperk_links.mark_user_changed('789')
    assert clashperk_links._changed_users == {'789': 250.0}


def test_write_mark_while_lookup_waits_for_token_is_observed(monkeypatch):
    session = setup_session(monkeypatch, [Response(200, [])])

    async def run():
        waiting = asyncio.Event()
        written = asyncio.Event()

        async def token(*args, **kwargs):
            waiting.set()
            await written.wait()
            return 'token'

        monkeypatch.setattr(clashperk_links, 'get_access_token', token)
        pending = asyncio.create_task(clashperk_links.lookup(discord_ids=['123']))
        await waiting.wait()
        clashperk_links.mark_user_changed('123')
        written.set()
        return await pending

    assert asyncio.run(run()) == []
    assert [call[0] for call in lookup_calls(session)] == ['QUERY']


def test_strict_resolve_quarantines_stale_get_owner_using_tag_query(monkeypatch):
    session = setup_session(monkeypatch, [
        Response(201, {'accessToken': 'token'}),
        Response(200, [{'tag': '#PYY', 'userId': '123'}]),
        Response(200, [{'tag': '#PYY', 'userId': '456'}]),
    ])
    monkeypatch.setattr(recruit_links.clash_links, '_lookup_shared_links', AsyncMock(return_value=[]))
    result = asyncio.run(recruit_links.resolve(123))
    assert result.sources == {}
    assert result.conflicts == ('#PYY',)
    assert result.unavailable == ()
    assert [(method, url.removeprefix(clashperk_links.BASE_URL))
            for method, url, _ in lookup_calls(session)] == [
        ('GET', '/links/users/123'), ('QUERY', '/links/query'),
    ]
    assert lookup_calls(session)[1][2]['json'] == {'playerTags': ['#PYY']}
