"""Legacy status replies remain identical across the January count cutover."""
import asyncio
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

import pytest

import test_cwl_lazy_bonus_api as fixtures
from cwl_web import cwl_strike_records


@pytest.mark.parametrize('cycle,prior', [('2026-10', '2026-09'), ('2026-12', '2026-11'), ('2027-01', '2026-12')])
def test_lazy_status_cooldown_and_response_shape_follow_month_cutover(cycle, prior):
    async def check(cleanups):
        f = fixtures.PriorWinnerSettingsTests('runTest')
        # This fixture runs outside unittest's async runner. Use explicit
        # synchronous cleanups for the patches that ready_lazy registers.
        f.addCleanup = cleanups.callback
        await f.asyncSetUp()
        try:
            await f.ready_lazy(rep=False)
            with f.app['store'].tx() as db:
                db.execute('UPDATE participation_sync_settings SET cycle=? WHERE season_id=?', (cycle, f.sid))
                db.execute('UPDATE participation_source_results SET cycle=? WHERE season_id=?', (cycle, f.sid))
                db.execute("INSERT INTO bonus_imported_winners VALUES (?,?,'lazy','#P2Y','Official','#OLD','Old host','import','staff','now')", (f.sid, prior))
            before = f.app['store'].one('SELECT COUNT(*) AS n FROM bonus_confirmations')['n']
            with f.app['store'].read() as db:
                dump = '\n'.join(db.iterdump())
                expected = {
                    'season_id': f.sid, 'cycle': cycle, 'archived': False,
                    'main_minimum': 5, 'pools': {'main': [], 'lazy': [{
                        'tag': '#C2Y', 'name': 'Host #C2Y', 'active': True,
                        'candidates': 1, 'meets_rule': 0, 'results_state': 'captured',
                        'allowance_ready': False, 'draw_state': 'none',
                        'shared_post': None, 'posted_with_all': False,
                    }]},
                }
            forbidden = AsyncMock(side_effect=AssertionError('Status must not fetch war/group data'))
            with patch.object(f.providers, 'league_war', forbidden, create=True), patch.object(f.providers, 'league_group', forbidden, create=True):
                actual = await f.status()
            forbidden.assert_not_awaited()
            row = actual['pools']['lazy'][0]
            if cycle < '2027-01':
                assert actual == expected
                assert row['meets_rule'] == 0
                assert not {'eligible', 'winners', 'progress'} & row.keys()
            else:
                assert row['meets_rule'] == 1
                assert row['eligible'] == 0
                assert row['winners'] == 0 and row['progress'] is None
            with f.app['store'].read() as db:
                assert '\n'.join(db.iterdump()) == dump
            assert f.app['store'].one('SELECT COUNT(*) AS n FROM bonus_confirmations')['n'] == before
            assert f.transport.calls == []
        finally:
            await f.asyncTearDown()

    original_membership_lookup = cwl_strike_records.fwa_accounts
    with ExitStack() as cleanups:
        asyncio.run(check(cleanups))
    assert cwl_strike_records.fwa_accounts is original_membership_lookup
