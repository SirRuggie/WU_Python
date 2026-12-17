"""Read-only last-war history and current official map-position fixtures."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from utils import fwa_missed_last_war as missed
from utils.fwa_war_plan_auto import war_token
from utils.fwa_war_plan_store import capture_binding
from utils.strike_tracking import StrikeTracking
from utils.strike_store import war_key

GUILD = 7
CLAN = '#P2Y'
PREPARATION = datetime(2030, 1, 10, tzinfo=timezone.utc)
END = PREPARATION + timedelta(days=2)


class Snapshots:
    def __init__(self, rows):
        self.rows = rows
        self.reads = []

    async def find_one(self, query, sort):
        self.reads.append((deepcopy(query), sort))
        rows = [row for row in self.rows
                if row['guild_id'] == query['guild_id']
                and row['clan_tag'] == query['clan_tag']
                and row['war'].get('type') != query['war.type']['$ne']
                and row['end_time'] <= query['end_time']['$lte']]
        return deepcopy(max(rows, key=lambda row: row['end_time'])) if rows else None


class Records:
    def __init__(self, rows):
        self.rows = rows
        self.reads = []

    def find(self, query):
        self.reads.append(deepcopy(query))
        rows = [row for row in self.rows if all(row.get(key) in value['$in'] if isinstance(value, dict) and '$in' in value else row.get(key) == value for key, value in query.items())]
        return SimpleNamespace(to_list=AsyncMock(return_value=deepcopy(rows)))


def imported_row(*, saved=None, **overrides):
    return {'guild_id': GUILD, 'clan_tag': CLAN,
            'war_key': war_key((saved or snapshot())['war']),
            'capture_source': 'clashperk_import', 'player_tag': '#P2L',
            'player_name': 'Imported Zero', 'missed_attacks': 2, 'kind': 'strike',
            **overrides}


def snapshot(*, days_ago=1, kind='regular', complete=True, attacks=(0, 1, 0)):
    end = PREPARATION - timedelta(days=days_ago)
    members = [dict(tag=player, name=name, attacks=used)
               for player, name, used in zip(('#P2L', '#P2Q', '#P2G'),
                                             ('Zero', 'Once', 'Absent'), attacks)]
    return {'guild_id': GUILD, 'clan_tag': CLAN, 'end_time': end,
            'status': 'finalized' if complete else 'incomplete',
            'war': {'type': kind, 'state': 'warEnded', 'complete': complete,
                    'clan_tag': CLAN, 'opponent_tag': '#8GG8',
                    'preparation_start_time': end - timedelta(days=2),
                    'end_time': end, 'team_size': 3,
                    'members': members}}


def client():
    war = SimpleNamespace(state='inWar', team_size=2,
        clan=SimpleNamespace(tag=CLAN, members=[
            SimpleNamespace(tag='#P2Q', map_position=1),
            SimpleNamespace(tag='#P2L', map_position=2)]),
        opponent=SimpleNamespace(tag='#8GG8', name='Opponent'),
        preparation_start_time=SimpleNamespace(time=PREPARATION),
        end_time=SimpleNamespace(time=END))
    roster = SimpleNamespace(tag=CLAN, member_count=3, members=[
        SimpleNamespace(tag=player) for player in ('#P2L', '#P2Q', '#P2G')])
    return SimpleNamespace(get_clan_war=AsyncMock(return_value=war),
                           get_clan=AsyncMock(return_value=roster)), war


async def fixture(rows=None, *, records=()):
    coc, war = client()
    binding = await capture_binding(coc, CLAN, 'Opponent')
    coc.get_clan_war.reset_mock()
    mongo = SimpleNamespace(strike_war_snapshots=Snapshots(rows if rows is not None else [snapshot()]),
                            strike_records=Records(list(records)))
    return mongo, coc, war, war_token(binding)


@pytest.fixture(autouse=True)
def clear_cache():
    missed._current_wars.clear()
    missed._locks.clear()
    yield
    missed._current_wars.clear()
    missed._locks.clear()


def test_zero_attack_only_and_current_base_or_absence():
    async def run():
        mongo, coc, _, token = await fixture()
        before = deepcopy(mongo.strike_war_snapshots.rows)
        result = await missed.missed_last_war(mongo, coc, GUILD, CLAN, token)
        assert result == 'Zero — #2\nAbsent — not in this war'
        assert 'Once' not in result
        assert mongo.strike_war_snapshots.rows == before
        assert not mongo.strike_records.reads
        coc.get_clan_war.assert_awaited_once_with(CLAN)
    asyncio.run(run())


def test_latest_regular_excludes_cwl_and_other_scopes():
    async def run():
        older = snapshot(days_ago=3, attacks=(1, 1, 1))
        latest = snapshot(days_ago=2)
        cwl = snapshot(days_ago=1, kind='cwl', attacks=(1, 1, 1))
        foreign = snapshot(days_ago=1)
        foreign['guild_id'] = 8
        mongo, coc, _, token = await fixture([older, cwl, foreign, latest])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == 'Zero — #2\nAbsent — not in this war'
        assert mongo.strike_war_snapshots.reads[0][0] == {
            'guild_id': GUILD, 'clan_tag': CLAN, 'war.type': {'$ne': 'cwl'},
            'end_time': {'$lte': PREPARATION}}
    asyncio.run(run())


@pytest.mark.parametrize('rows', [[], [snapshot(kind='cwl')],
    [snapshot(days_ago=2), snapshot(complete=False)],
    [snapshot(days_ago=2), {**snapshot(), 'war': {**snapshot()['war'], 'state': 'inWar'}}]])
def test_missing_or_newer_incomplete_is_unavailable(rows):
    async def run():
        mongo, coc, _, token = await fixture(rows)
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_everyone_attacked_exact_empty_text():
    async def run():
        mongo, coc, _, token = await fixture([snapshot(attacks=(1, 2, 1))])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.EMPTY
    asyncio.run(run())


@pytest.mark.parametrize('mutation', [
    lambda war: war['members'].pop(),
    lambda war: war['members'][0].update(attacks=None),
    lambda war: war['members'][0].update(attacks=True),
    lambda war: war['members'][0].update(attacks=3),
    lambda war: war['members'][0].update(name=None),
    lambda war: war['members'][0].update(tag=war['members'][1]['tag']),
    lambda war: war.update(clan_tag='#8GG8'),
    lambda war: war.update(preparation_start_time=None),
])
def test_unusable_saved_members_fail_as_unavailable(mutation):
    async def run():
        row = snapshot()
        mutation(row['war'])
        mongo, coc, _, token = await fixture([row])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_maintenance_shifted_nested_end_still_returns_last_war_misses():
    async def run():
        row = snapshot()
        row['war']['end_time'] += timedelta(minutes=33)
        mongo, coc, _, token = await fixture([row])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == 'Zero — #2\nAbsent — not in this war'
    asyncio.run(run())


@pytest.mark.parametrize('field', ['opponent_tag', 'preparation_start_time'])
def test_missing_last_war_identity_fails_closed(field):
    row = snapshot()
    del row['war'][field]
    with pytest.raises(ValueError, match='Last war incomplete'):
        missed._misses(row, CLAN)
    async def run():
        mongo, coc, _, token = await fixture([row])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_external_names_are_escaped_and_cannot_ping_or_add_lines():
    async def run():
        row = snapshot()
        row['war']['members'][0]['name'] = '**A** <@123>\n@everyone [x](url)'
        mongo, coc, _, token = await fixture([row])
        result = await missed.missed_last_war(mongo, coc, GUILD, CLAN, token)
        assert result == '\\*\\*A\\*\\* \\<@\u200b123\\>@\u200beveryone \\[x\\]\\(url\\) — #2\nAbsent — not in this war'
        assert len(result.splitlines()) == 2
        assert '@everyone' not in result and '<@123>' not in result
    asyncio.run(run())


def test_stale_button_and_malformed_token_do_not_read_history():
    async def run():
        mongo, coc, war, token = await fixture()
        war.preparation_start_time.time += timedelta(days=2)
        war.end_time.time += timedelta(days=2)
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        assert not mongo.strike_war_snapshots.reads
        coc.get_clan_war.reset_mock()
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, 'invalid') == missed.UNAVAILABLE
        coc.get_clan_war.assert_not_awaited()
    asyncio.run(run())


def test_concurrent_presses_share_official_read_then_cache_expires(monkeypatch):
    async def run():
        clock = [10.0]
        monkeypatch.setattr(missed.time, 'monotonic', lambda: clock[0])
        mongo, coc, _, token = await fixture()
        results = await asyncio.gather(*[
            missed.missed_last_war(mongo, coc, GUILD, CLAN, token) for _ in range(8)])
        assert len(set(results)) == 1 and results[0] != missed.UNAVAILABLE
        assert coc.get_clan_war.await_count == 1
        assert coc.get_clan.await_count == 1
        assert len(mongo.strike_war_snapshots.reads) == 8
        clock[0] += missed.CACHE_SECONDS + 1
        await missed.missed_last_war(mongo, coc, GUILD, CLAN, token)
        assert coc.get_clan_war.await_count == 2
        assert coc.get_clan.await_count == 2
    asyncio.run(run())


@pytest.mark.parametrize('mutation', [
    lambda war: setattr(war, 'state', 'warEnded'),
    lambda war: setattr(war.clan, 'tag', '#8GG8'),
    lambda war: setattr(war, 'team_size', 3),
    lambda war: setattr(war.clan.members[0], 'map_position', None),
    lambda war: setattr(war.clan.members[0], 'map_position', 2),
])
def test_unusable_current_war_has_no_guessed_positions(mutation):
    async def run():
        mongo, coc, war, token = await fixture()
        mutation(war)
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_provider_or_storage_failure_is_private_copy():
    async def run():
        mongo, coc, _, token = await fixture()
        coc.get_clan_war.side_effect = RuntimeError('secret provider detail')
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        coc.get_clan_war.side_effect = None
        mongo.strike_war_snapshots.find_one = AsyncMock(side_effect=RuntimeError('secret storage detail'))
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_owner_chooses_latest_before_completeness():
    async def run():
        newest = snapshot(complete=False)
        mongo, _, _, _ = await fixture([snapshot(days_ago=3), newest])
        result = await StrikeTracking(mongo).latest_ended_regular(GUILD, CLAN, before=PREPARATION)
        assert result == newest
    asyncio.run(run())


@pytest.mark.parametrize('kind', ['unknown', 'friendly', None])
def test_newer_unclassified_or_nonregular_war_blocks_older_regular(kind):
    async def run():
        latest = snapshot(kind=kind)
        if kind is None:
            del latest['war']['type']
        mongo, coc, _, token = await fixture([snapshot(days_ago=3), latest])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        selected = await StrikeTracking(mongo).latest_ended_regular(GUILD, CLAN, before=PREPARATION)
        assert selected == latest
    asyncio.run(run())


@pytest.mark.parametrize('outer', [
    {'status': 'incomplete'}, {'status': 'abandoned'}, {'status': 'resolved'},
    {'status': 'finalized', 'manual_review_required': True},
    {'status': 'observing', 'manual_review_required': True},
    {'status': None},
])
def test_outer_unusable_status_blocks_complete_shaped_war(outer):
    async def run():
        latest = {**snapshot(), **outer}
        assert latest['war']['complete']
        mongo, coc, _, token = await fixture([snapshot(days_ago=3), latest])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_departed_player_excluded_and_current_member_outside_lineup_retained():
    async def run():
        mongo, coc, _, token = await fixture()
        roster = coc.get_clan.return_value
        roster.members = [member for member in roster.members if member.tag != '#P2L']
        roster.member_count = len(roster.members)
        result = await missed.missed_last_war(mongo, coc, GUILD, CLAN, token)
        assert result == 'Absent — not in this war'
        assert 'Zero' not in result
        coc.get_clan.assert_awaited_once_with(CLAN)
    asyncio.run(run())


def test_roster_read_failure_is_unavailable_and_no_local_fallback():
    async def run():
        mongo, coc, _, token = await fixture()
        coc.get_clan.side_effect = RuntimeError('private upstream details')
        result = await missed.missed_last_war(mongo, coc, GUILD, CLAN, token)
        assert result == missed.UNAVAILABLE
        assert not mongo.strike_war_snapshots.reads
    asyncio.run(run())


@pytest.mark.parametrize('mutation', [
    lambda roster: setattr(roster, 'tag', '#8GG8'),
    lambda roster: setattr(roster, 'member_count', 4),
    lambda roster: setattr(roster, 'member_count', True),
    lambda roster: setattr(roster.members[0], 'tag', roster.members[1].tag),
    lambda roster: setattr(roster, 'members', None),
])
def test_incomplete_or_wrong_clan_roster_is_unavailable(mutation):
    async def run():
        mongo, coc, _, token = await fixture()
        mutation(coc.get_clan.return_value)
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_failed_refresh_does_not_reuse_prior_membership(monkeypatch):
    async def run():
        clock = [10.0]
        monkeypatch.setattr(missed.time, 'monotonic', lambda: clock[0])
        mongo, coc, _, token = await fixture()
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) != missed.UNAVAILABLE
        clock[0] += missed.CACHE_SECONDS + 1
        coc.get_clan.side_effect = RuntimeError('unavailable')
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        assert coc.get_clan.await_count == 2
    asyncio.run(run())


def test_full_roster_text_preserves_all_lines_for_private_chunk_renderer():
    async def run():
        mongo, coc, _, token = await fixture()
        alphabet = '0289PYLQGRJCUV'
        tags = ['#QQ' + alphabet[index // len(alphabet)] + alphabet[index % len(alphabet)]
                for index in range(50)]
        row = snapshot()
        row['war'].update(team_size=50, members=[
            {'tag': player, 'name': '**[Safe](@all)**', 'attacks': 0} for player in tags])
        mongo.strike_war_snapshots.rows = [row]
        coc.get_clan.return_value = SimpleNamespace(tag=CLAN, member_count=50,
            members=[SimpleNamespace(tag=player) for player in tags])
        result = await missed.missed_last_war(mongo, coc, GUILD, CLAN, token)
        assert len(result.splitlines()) == 50
        assert len(result) > 2000
        assert all('\\[Safe\\]' in line and '@\u200ball' in line
                   and line.endswith('not in this war') for line in result.splitlines())
    asyncio.run(run())


@pytest.mark.parametrize('capture_source', ['clashking_import', 'clashperk_import'])
@pytest.mark.parametrize('status', ['incomplete', 'abandoned'])
@pytest.mark.parametrize('kind', ['strike', 'exempt', 'plan_neutral', 'mismatch', 'missed'])
def test_imported_two_misses_any_kind_positions_membership_and_exact_read(status, kind, capture_source):
    async def run():
        saved = {**snapshot(complete=False), 'status': status}
        rows = [imported_row(kind=kind, capture_source=capture_source),
                imported_row(player_tag='#P2G', player_name='Imported Absent', kind=kind),
                imported_row(player_tag='#P2Q', player_name='Once', missed_attacks=1)]
        mongo, coc, _, token = await fixture([snapshot(days_ago=3), saved], records=rows)
        before = deepcopy((mongo.strike_war_snapshots.rows, mongo.strike_records.rows))
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == (
            'Imported Zero — #2\nImported Absent — not in this war\n-# From imported records.')
        assert mongo.strike_records.reads == [{
            'guild_id': GUILD, 'clan_tag': CLAN, 'war_key': war_key(saved['war']),
            'capture_source': {'$in': ['clashking_import', 'clashperk_import']}}]
        assert len(mongo.strike_war_snapshots.reads) == 1
        assert (mongo.strike_war_snapshots.rows, mongo.strike_records.rows) == before
        coc.get_clan_war.assert_awaited_once_with(CLAN)
        coc.get_clan.assert_awaited_once_with(CLAN)
    asyncio.run(run())


@pytest.mark.parametrize('misses,kind', [(1, 'strike'), (0, 'plan_neutral')])
def test_imported_war_without_two_misses_is_known_empty(misses, kind):
    async def run():
        mongo, coc, _, token = await fixture([snapshot(complete=False)], records=[
            imported_row(missed_attacks=misses, kind=kind)])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == (
            'No missed attacks in the imported records.')
        assert len(mongo.strike_records.reads) == 1
    asyncio.run(run())


@pytest.mark.parametrize('records', [[],
    [imported_row(saved=snapshot(days_ago=3))],
    [imported_row(guild_id=8)], [imported_row(clan_tag='#8GG8')],
    [imported_row(capture_source='clash_api')], [imported_row(capture_source='clashking')],
    [imported_row(capture_source=None)]])
def test_missing_exact_import_never_uses_older_or_foreign_rows(records):
    async def run():
        mongo, coc, _, token = await fixture(
            [snapshot(days_ago=3), snapshot(complete=False)], records=records)
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        assert len(mongo.strike_war_snapshots.reads) == 1
        assert len(mongo.strike_records.reads) == 1
    asyncio.run(run())


@pytest.mark.parametrize('status', ['finalized', 'observing'])
def test_usable_snapshot_ignores_contradictory_import(status):
    async def run():
        saved = {**snapshot(attacks=(1, 2, 1)), 'status': status}
        mongo, coc, _, token = await fixture([saved], records=[imported_row()])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.EMPTY
        assert not mongo.strike_records.reads
    asyncio.run(run())


def test_import_filters_departed_member_and_escapes_external_name():
    async def run():
        mongo, coc, _, token = await fixture([snapshot(complete=False)], records=[
            imported_row(), imported_row(player_tag='#P2G', player_name='**A** <@123>\n@everyone')])
        roster = coc.get_clan.return_value
        roster.members = [member for member in roster.members if member.tag != '#P2L']
        roster.member_count = len(roster.members)
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == (
            '\\*\\*A\\*\\* \\<@\u200b123\\>@\u200beveryone — not in this war\n-# From imported records.')
    asyncio.run(run())


@pytest.mark.parametrize('mutation', [
    lambda war: war.update(type='unknown'), lambda war: war.pop('type'),
    lambda war: war.update(type='friendly'), lambda war: war.update(clan_tag='#8GG8'),
    lambda war: war.pop('opponent_tag'), lambda war: war.update(opponent_tag='invalid'),
    lambda war: war.pop('end_time'), lambda war: war.update(end_time='invalid'),
    lambda war: war.update(end_time=END),
])
def test_import_does_not_repair_unknown_or_malformed_war_identity(mutation):
    async def run():
        saved = snapshot(complete=False)
        mutation(saved['war'])
        mongo, coc, _, token = await fixture([snapshot(days_ago=3), saved], records=[imported_row()])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        assert not mongo.strike_records.reads
    asyncio.run(run())


def test_import_uses_identity_without_snapshot_completion_evidence_or_preview():
    async def run():
        saved = snapshot(complete=False)
        saved['manual_review_required'] = True
        saved['war'] = {key: saved['war'][key]
                        for key in ('type', 'clan_tag', 'opponent_tag', 'end_time')}
        # A stale stored key cannot substitute for the selected war's identity.
        saved['war_key'] = war_key(snapshot(days_ago=3)['war'])
        mongo, coc, _, token = await fixture([saved], records=[imported_row()])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == (
            'Imported Zero — #2\n-# From imported records.')
    asyncio.run(run())


def test_import_storage_failure_does_not_reveal_details_or_use_older_war():
    async def run():
        mongo, coc, _, token = await fixture([snapshot(days_ago=3), snapshot(complete=False)])
        mongo.strike_records.find = Mock(side_effect=RuntimeError('private storage detail'))
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        assert len(mongo.strike_war_snapshots.reads) == 1
    asyncio.run(run())


@pytest.mark.parametrize('overrides', [
    {'missed_attacks': True}, {'missed_attacks': None}, {'missed_attacks': 3},
    {'player_name': None}, {'player_name': ' '}, {'player_tag': 'invalid'},
])
def test_malformed_import_fails_closed(overrides):
    async def run():
        mongo, coc, _, token = await fixture([snapshot(complete=False)], records=[imported_row(**overrides)])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
    asyncio.run(run())


def test_import_accepts_bson_integer_misses():
    from bson.int64 import Int64

    async def run():
        mongo, coc, _, token = await fixture([snapshot(complete=False)], records=[
            imported_row(missed_attacks=Int64(2))])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == (
            'Imported Zero — #2\n-# From imported records.')
    asyncio.run(run())


@pytest.mark.parametrize('status', ['resolved', 'unknown', None])
def test_other_snapshot_status_never_uses_imported_rows(status):
    async def run():
        saved = {**snapshot(), 'status': status}
        mongo, coc, _, token = await fixture([saved], records=[imported_row()])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        assert not mongo.strike_records.reads
    asyncio.run(run())


def test_imported_rows_cannot_select_a_war_without_snapshot():
    async def run():
        mongo, coc, _, token = await fixture([], records=[imported_row()])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == missed.UNAVAILABLE
        assert not mongo.strike_records.reads
    asyncio.run(run())


def test_imported_war_ending_at_preparation_preserves_selection_cutoff():
    async def run():
        saved = snapshot(days_ago=0, complete=False)
        mongo, coc, _, token = await fixture([saved], records=[imported_row(saved=saved)])
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == (
            'Imported Zero — #2\n-# From imported records.')
    asyncio.run(run())


def test_partial_import_ledger_never_claims_whole_war_attacked():
    async def run():
        # An accepted source war can have a partial saved ledger after exclusions
        # or interrupted insertion. A saved one-miss row proves no more than itself.
        saved = snapshot(complete=False)
        assert [member['attacks'] for member in saved['war']['members']] == [0, 1, 0]
        mongo, coc, _, token = await fixture([saved], records=[
            imported_row(player_tag='#P2Q', player_name='Once', missed_attacks=1)])
        result = await missed.missed_last_war(mongo, coc, GUILD, CLAN, token)
        assert result == 'No missed attacks in the imported records.'
        assert 'Everyone attacked' not in result
        assert len(mongo.strike_records.reads) == 1
    asyncio.run(run())


def test_all_imported_two_miss_accounts_departed_uses_current_members_scoped_empty():
    async def run():
        mongo, coc, _, token = await fixture([snapshot(complete=False)], records=[imported_row()])
        roster = coc.get_clan.return_value
        roster.members = [member for member in roster.members if member.tag != '#P2L']
        roster.member_count = len(roster.members)
        assert await missed.missed_last_war(mongo, coc, GUILD, CLAN, token) == (
            'No missed attacks for current clan members in the imported records.')
    asyncio.run(run())
