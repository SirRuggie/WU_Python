"""Winner summaries follow durable award ownership after roster changes."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from test_main_approval418 import fixture_case
from utils.cwl_bonus_raffle_store import RaffleStore


@pytest.mark.parametrize('moved_pool,moved_clan', [('main', '#J2Y'), ('lazy', '#C2Y')])
def test_approved_winner_stays_with_saved_pool_and_clan_after_move(moved_pool, moved_clan):
    async def check(fixture):
        draw = await fixture.saved_draw()
        response = await fixture.approval(draw)
        assert response.status == 200, await response.text()
        response = await fixture.signup('main', '#Q2Y')
        assert response.status == 200, await response.text()
        response = await fixture.call('POST', '/clans', fixture.owner, json={'tag': '#J2Y'})
        assert response.status == 201, await response.text()
        with fixture.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,'#Q2Y','#C2Y')", (fixture.sid,))
            db.execute("UPDATE signups SET pool=? WHERE season_id=? AND tag='#P2Y'", (moved_pool, fixture.sid))
            db.execute("UPDATE roster_entries SET assigned_clan_tag=? WHERE season_id=? AND tag='#P2Y'", (moved_clan, fixture.sid))
        before = fixture.dump()
        forbidden = AsyncMock(side_effect=AssertionError('Status must not fetch war/group data'))
        with patch.object(fixture.providers, 'league_war', forbidden, create=True), patch.object(fixture.providers, 'league_group', forbidden, create=True):
            response = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
            assert response.status == 200, await response.text()
            status = await response.json()
        forbidden.assert_not_awaited()
        saved_clan = next(row for row in status['pools']['main'] if row['tag'] == '#C2Y')
        moved = next(row for row in status['pools'][moved_pool] if row['tag'] == moved_clan)
        assert saved_clan['winners'] == 1
        assert moved['winners'] == 0
        assert fixture.dump() == before
        assert fixture.transport.calls == []
        with fixture.app['store'].tx() as db:
            owner = RaffleStore(db, fixture.sid)
            assert owner.winner_counts('2026-12') == {}
            assert owner.winner_counts('2027-01') == {('main', '#C2Y'): 1}
            db.execute("UPDATE bonus_confirmations SET voided_at='fixture-void' WHERE season_id=? AND tag='#P2Y'", (fixture.sid,))
            assert owner.winner_counts('2027-01') == {}
        response = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
        assert response.status == 200, await response.text()
        assert all(row['winners'] == 0 for rows in (await response.json())['pools'].values() for row in rows)
    asyncio.run(fixture_case(check))
