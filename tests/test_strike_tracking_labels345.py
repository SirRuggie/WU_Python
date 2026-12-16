from datetime import datetime, timezone

from cwl_web.strikes import entry


def test_history_serialization_treats_legacy_conflict_as_disputed_without_an_owner():
    row = {'_id': 'synthetic-row', 'player_tag': '#P2Y', 'player_name': '<b>Player</b>',
           'member_id': 123456789123456789, 'link_status': 'unknown',
           'link_reason': 'owner_conflict', 'kind': 'strike',
           'occurred_at': datetime.now(timezone.utc)}
    result = entry(row, {})
    assert result['discord_id'] is None
    assert result['link_status'] == 'disputed'
    assert result['player_name'] == '<b>Player</b>'
    assert result['player_tag'] == '#P2Y'


def test_resolved_conflict_history_exposes_human_owner_without_audit_candidates():
    row = {'_id': 'synthetic-resolved', 'player_tag': '#P2Y', 'player_name': 'Player',
           'member_id': 123456789123456789, 'link_status': 'resolved_conflict',
           'link_reason': 'in_server', 'link_owner_name': 'Fixture owner',
           'link_candidates': {'clashking': 123456789123456789, 'clashperk': 999999999999999999},
           'kind': 'strike', 'occurred_at': datetime.now(timezone.utc)}
    result = entry(row, {})
    assert result['link_status'] == 'resolved_conflict'
    assert result['link_owner_name'] == 'Fixture owner'
    assert result['discord_id'] == '123456789123456789'
    assert 'link_candidates' not in result
    assert '999999999999999999' not in str(result)
    row['link_owner_name'] = '123456789123456789'
    assert entry(row, {})['link_owner_name'] == 'Owner unavailable'


def test_import_review_exposes_resolved_completed_rows_with_safe_owner_facts():
    import asyncio
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    from cwl_web import strikes as api
    from utils import strike_wars

    ended = datetime.now(timezone.utc)
    resolved = {
        '_id': 'completed-conflict', 'war_key': 'fixture-war', 'player_tag': '#P2Y', 'player_name': 'Completed player',
        'clan_tag': '#P2G', 'occurred_at': ended, 'missed_attacks': 0, 'kind': 'completed',
        'source': 'war', 'member_id': 123456789123456789, 'link_status': 'resolved_conflict',
        'link_reason': 'in_server', 'link_owner_name': '<b>Chosen member</b>',
        'link_candidates': {'clashking': 123456789123456789, 'clashperk': 999999999999999999},
    }
    ordinary = {**resolved, '_id': 'ordinary-completed', 'player_tag': '#P2L',
                'link_status': 'linked', 'link_reason': None}
    result = {'preview_id': 'unchanged-preview-token', 'wars': 1, 'war_list': [], 'items': [resolved, ordinary],
              'summary': {'strikes': 0, 'accounts': 0, 'history_only': 1},
              'existing': 0, 'deferred_accounts': [], 'skipped': []}
    ledger = SimpleNamespace(preview_import=AsyncMock(return_value=result))

    @asynccontextmanager
    async def mongo(_request):
        yield object()

    async def run():
        with patch.object(api.shared, 'mongo', mongo),              patch.object(api, 'service', AsyncMock(return_value=ledger)),              patch.object(api, 'clan_rows', AsyncMock(return_value=[{'tag': '#P2G', 'name': 'Fixture clan'}])),              patch.object(strike_wars, 'fetch_history_report', AsyncMock(return_value={
                 'wars': [{'end_time': ended}], 'cwl_wars': [], 'skipped': [], 'source_count': 1})):
            return await api._preview_work({}, 7, 60)

    preview = asyncio.run(run())
    assert preview['preview_id'] == 'unchanged-preview-token'
    assert preview['summary'] == {'strikes': 0, 'accounts': 0, 'history_only': 1}
    assert [row['key'] for row in preview['entries']] == ['completed-conflict']
    shown = preview['entries'][0]
    assert shown['link_owner_name'] == '<b>Chosen member</b>'
    assert shown['link_status'] == 'resolved_conflict'
    assert shown['missed_attacks'] == 0 and shown['will_strike'] is False
    assert shown['exempt'] is False and shown['duplicate'] is False
    assert 'link_candidates' not in shown and '999999999999999999' not in str(preview)
    assert set(vars(ledger)) == {'preview_import'}
