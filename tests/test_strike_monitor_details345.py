"""Synthetic monitor deferrals travel through the normal scan without provider calls."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from extensions.commands import strikes
from test_strike_cwl_monitor import war


def test_scan_names_safe_reason_counts_and_passes_details_to_tracking(monkeypatch, capsys):
    ended = datetime.now(timezone.utc)
    details = [
        {'player_tag': '#P2Y', 'player_name': '<bad-name>', 'war_end': ended,
         'reason': 'Discord roles unavailable', 'member_id': 123456789123456789},
        {'player_tag': '#P2L', 'player_name': 'Earlier player', 'war_end': ended,
         'reason': 'Earlier captured war pending'},
    ]
    resolved = [{'player_tag': '#P2G', 'player_name': 'Resolved player',
                 'link_owner_name': 'Chosen member', 'link_reason': 'in_server', 'war_end': ended}]
    ledger = SimpleNamespace(
        ensure_indexes=AsyncMock(), sync_roster=AsyncMock(),
        process_war=AsyncMock(return_value={'deferred_count': 2, 'deferred_accounts': details,
                                           'resolved_conflicts': resolved}),
    )
    owner = SimpleNamespace(
        due_selection=AsyncMock(return_value={}),
        newest_ended=AsyncMock(return_value=None), catching_up=AsyncMock(return_value=0),

        ensure_indexes=AsyncMock(), begin=AsyncMock(return_value='token'),
        snapshot_key=lambda *_: 'key', snapshot=AsyncMock(side_effect=lambda guild, observed: {'seen_active': True, 'end_time': observed['end_time']}),
        observe=AsyncMock(side_effect=lambda guild, observed: {'status': 'observing', 'seen_active': True, 'end_time': observed['end_time']}),
        finalized=AsyncMock(), abandon_older=AsyncMock(return_value=0),
        abandon_untracked=AsyncMock(return_value=set()), pending_finals=AsyncMock(return_value=[]),
        defer_due=AsyncMock(), finish=AsyncMock(), rows=AsyncMock(return_value=[{'status': 'behind'}]),
    )
    mongo = SimpleNamespace(clans=SimpleNamespace(
        find=lambda *_: SimpleNamespace(to_list=AsyncMock(return_value=[{'tag': '#P2Y'}]))))
    client = SimpleNamespace(
        get_clan=AsyncMock(return_value=SimpleNamespace(members=[])),
        get_clan_war=AsyncMock(return_value=war('random')),
        get_league_group=AsyncMock(return_value=SimpleNamespace(rounds=[])),
    )
    monkeypatch.setattr(strikes, 'service', lambda *_: ledger)
    monkeypatch.setattr(strikes, 'StrikeTracking', lambda *_: owner)
    monkeypatch.setattr(strikes, '_warm_weight_cache', AsyncMock())
    asyncio.run(strikes.scan_once(mongo, object(), client))
    kwargs = owner.finish.await_args.kwargs
    assert kwargs['deferred_accounts'] == 2
    assert kwargs['deferred_details'] == details
    assert kwargs['resolved_conflicts'] == resolved
    assert owner.finalized.await_count == 0
    output = capsys.readouterr().out
    assert 'deferred: earlier_war=1 roles_unavailable=1' in output
    assert '<bad-name>' not in output and '123456789123456789' not in output


def test_bot_roles_keep_membership_and_human_name_while_iterating_like_roles():
    import hikari
    from utils.strike_links import StrikeMemberRoles
    bot = SimpleNamespace(rest=SimpleNamespace(fetch_member=AsyncMock(
        return_value=SimpleNamespace(role_ids=[111, 222], display_name='Fixture owner'))))
    result = asyncio.run(strikes.roles(123, 456, bot))
    assert isinstance(result, StrikeMemberRoles) and list(result) == [111, 222]
    assert result.in_server and result.display_name == 'Fixture owner'
    bot.rest.fetch_member = AsyncMock(side_effect=hikari.NotFoundError('fixture', {}, {}, 'missing'))
    result = asyncio.run(strikes.roles(123, 456, bot))
    assert result == [] and result.in_server is False
    bot.rest.fetch_member = AsyncMock(side_effect=hikari.ForbiddenError('fixture', {}, {}, 'unknown'))
    assert asyncio.run(strikes.roles(123, 456, bot)) is None


def test_dashboard_roles_preserve_membership_and_cache_the_confirmed_result(monkeypatch):
    from aiohttp import web
    from cwl_web import strikes as api
    async def run():
        request = SimpleNamespace(app={})
        lookup = AsyncMock(return_value={'roles': ['111'], 'nick': 'Fixture nickname',
                                        'user': {'id': '456', 'username': 'fallback'}})
        monkeypatch.setattr(api.shared, 'discord', lookup)
        ledger = await api.service(request, object())
        roles = await ledger.role_resolver(123, 456)
        assert roles == ['111'] and roles.in_server and roles.display_name == 'Fixture nickname'
        assert await ledger.role_resolver(123, 456) is roles
        lookup.assert_awaited_once()
        lookup.side_effect = web.HTTPNotFound()
        absent = await ledger.role_resolver(123, 789)
        assert absent == [] and not absent.in_server
        lookup.side_effect = web.HTTPServiceUnavailable()
        assert await ledger.role_resolver(123, 987) is None
    asyncio.run(run())
