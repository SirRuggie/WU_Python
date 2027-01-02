"""Synthetic local hosting reads for the Lazy CWL reminder page."""

import asyncio
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cwl_web import lazy_cwl_reminders as api
from cwl_web.store import Store
from utils.cwl_dashboard_state import decode, encode, lazy_hosting_clans


def seed_hosts(store):
    with store.tx() as db:
        db.executescript("""
            INSERT INTO seasons(id,label) VALUES
                (1,'December 2026'),(2,'January 2027');
            UPDATE member_season SET season_id=2,revision=3 WHERE id=1;
            INSERT INTO clans(tag,name,archived) VALUES
                ('#P2Y','Lazy current',0),('#P2L','Main current',0),
                ('#P2G','Archived Lazy',1),('#P2Q','Previous Lazy',0);
            INSERT INTO lineup(season_id,tag) VALUES
                (2,'#P2Y'),(2,'#P2L'),(2,'#P2G'),(1,'#P2Q');
            INSERT INTO lineup_rules(season_id,tag,pool) VALUES
                (2,'#P2Y','lazy'),(2,'#P2L','main'),
                (2,'#P2G','lazy'),(1,'#P2Q','lazy');
            INSERT INTO signups(
                season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall
            ) VALUES (2,'#P2V','1','lazy',0,'Lazy account',16),
                     (2,'#P2R','2','main',0,'Main account',16);
            INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept)
                VALUES (2,'#P2V','#P2Y',1),(2,'#P2R','#P2L',1);
        """)


def image_hosts(store):
    with store.read() as db:
        image = encode(db)
    decoded = decode(image)
    try:
        return lazy_hosting_clans(decoded)
    finally:
        decoded.close()


def protected_counts(store):
    with store.read() as db:
        return [tuple(row) for row in db.execute("""
            SELECT s.pool,COUNT(*),COUNT(r.assigned_clan_tag),SUM(r.kept)
            FROM signups s JOIN roster_entries r USING(season_id,tag)
            GROUP BY s.pool ORDER BY s.pool
        """)]


@pytest.mark.parametrize('phase', ['initial', 'after_host_save', 'after_reopen'])
def test_page_load_and_refresh_use_local_read_with_image_parity(tmp_path, monkeypatch, phase):
    async def scenario():
        path = tmp_path / 'fixture.sqlite'
        store = Store(path)
        seed_hosts(store)
        if phase != 'initial':
            def save_host_rules(db):
                db.execute("UPDATE clans SET name='Lazy renamed' WHERE tag='#P2Y'")
                db.execute("UPDATE lineup_rules SET pool='lazy' WHERE season_id=2 AND tag='#P2L'")
            await store.run_tx(save_host_rules)
        if phase == 'after_reopen':
            await store.close_writer()
            store = Store(path)

        try:
            expected = image_hosts(store)
            assert expected['season_id'] == 2 and expected['cycle'] == '2027-01'
            expected_names = [('Lazy current', '#P2Y')] if phase == 'initial' else [
                ('Lazy renamed', '#P2Y'), ('Main current', '#P2L')]
            assert [(row['name'], row['tag']) for row in expected['clans']] == expected_names
            before_counts = protected_counts(store)
            with store.read() as db:
                before_dump = list(db.iterdump())

            reminders = SimpleNamespace(
                get_settings=AsyncMock(return_value=None),
                history=AsyncMock(return_value=[]),
                own_reminders_enabled=AsyncMock(return_value=set()),
                get_status=AsyncMock(return_value=None),
                latest_scheduled_delivery=AsyncMock(return_value=None),
                active_missed_delivery=AsyncMock(return_value=None),
            )
            mongo_db = object()
            @asynccontextmanager
            async def mongo(request):
                yield mongo_db
            monkeypatch.setattr(api, 'mongo', mongo)
            monkeypatch.setattr(api, 'LazyCwlReminderStore', lambda db: reminders)
            image_read = AsyncMock(return_value=expected)
            monkeypatch.setattr(api, 'read_lazy_hosting_clans', image_read, raising=False)
            monkeypatch.setattr(api, 'require_manage', AsyncMock(return_value={'user_id': '1'}))
            local_read = AsyncMock(wraps=store.run_read)
            monkeypatch.setattr(store, 'run_read', local_read)
            request = SimpleNamespace(app={
                'store': store,
                'providers': SimpleNamespace(home_roster_member_names=AsyncMock(return_value={})),
            })

            # The second GET models the page's ordinary automatic refresh.
            for _ in range(2):
                response = await api.read(request)
                result = json.loads(response.text)
                assert result['season'] == {
                    'id': expected['season_id'], 'label': expected['label'], 'cycle': expected['cycle']}
                assert [(row['name'], row['tag']) for row in result['clans']] == expected_names
                assert result['season_error'] is None
            image_read.assert_not_awaited()
            assert local_read.await_count == 2
            assert protected_counts(store) == before_counts == [
                ('lazy', 1, 1, 1), ('main', 1, 1, 1)]
            with store.read() as db:
                assert list(db.iterdump()) == before_dump
        finally:
            await store.close_writer()

    asyncio.run(scenario())
