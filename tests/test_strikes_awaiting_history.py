"""Exact legacy metadata stays readable without widening active choices."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from cwl_web import strikes


def test_legacy_war_name_resolves_exact_awaiting_tag_without_broadening_choices(monkeypatch):
    rows = [{'clan_tag': '#P2Y', 'opponent_tag': None}]
    find_one = AsyncMock(return_value={'name': 'Kept historical clan'})
    db = SimpleNamespace(clans=SimpleNamespace(find_one=find_one))
    @asynccontextmanager
    async def mongo(_request):
        yield db
    monkeypatch.setattr(strikes.shared, 'mongo', mongo)
    names = {'#Q2Y': 'Active clan'}
    asyncio.run(strikes._enrich_war_names(SimpleNamespace(), rows, names))
    assert rows[0]['clan_name'] == 'Kept historical clan'
    find_one.assert_awaited_once_with({'tag': '#P2Y'}, {'name': 1})
    # Enrichment only mutates this response-local name map, never clan choices.
    assert names == {'#Q2Y': 'Active clan', '#P2Y': 'Kept historical clan'}


def test_unavailable_optional_mongo_preserves_known_tag_fallback(monkeypatch):
    from aiohttp import web
    @asynccontextmanager
    async def mongo(_request):
        raise web.HTTPServiceUnavailable(text='Fixture Mongo unavailable')
        yield
    monkeypatch.setattr(strikes.shared, 'mongo', mongo)
    rows = [{'clan_tag': '#P2Y', 'opponent_tag': None}]
    asyncio.run(strikes._enrich_war_names(SimpleNamespace(), rows, {}))
    assert rows[0]['clan_name'] == '#P2Y'
