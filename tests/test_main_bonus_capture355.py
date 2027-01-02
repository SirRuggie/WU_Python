"""Main rule evidence retained from the existing league-war fetch, using fixtures."""

import asyncio
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

import pytest

from cwl_web.providers import LiveProviders
from cwl_web.store import Store
from test_cwl_web_league_provider import Response, Session
import test_cwl_web_participation_sync as sync_fixtures
from utils.cwl_bonus_allowance import AllowanceStore, final_war_details


def detailed_war():
    alphabet = '0289PYLQGRJCUV'
    tags = [a + b for a in alphabet for b in alphabet][:30]
    result = {'tag': '#Y2Y', 'state': 'ENDED', 'season': '2026-12', 'team_size': 15}
    for side, prefix, opponent in (('clan', 'P', 'Q'), ('opponent', 'Q', 'P')):
        result[side] = {
            'tag': '#C2Y' if side == 'clan' else '#J2Y', 'name': side,
            'stars': 42, 'destruction': 99,
            'members': [
                {'tag': '#' + prefix + suffix, 'name': 'Fixture ' + str(index),
                 'map_position': index,
                 'attacks': [{'stars': 3, 'destruction_percentage': 100,
                              'defender_tag': '#' + opponent + suffix}]}
                for index, suffix in enumerate(tags[:15], 1)
            ],
        }
    return result


def gapped_detailed_war():
    """A full CWL lineup whose raw positions exceed its 30-player size."""
    alphabet = '0289PYLQGRJCUV'
    tags = [a + b for a in alphabet for b in alphabet][:30]
    clan_positions = list(range(1, 20)) + [21, 22, 23, 25, 26, 32, 33, 35, 38, 40, 41]
    opponent_positions = list(range(1, 19)) + [20, 21, 22, 24, 25, 27, 29, 31, 33, 35, 37, 39]
    result = {'tag': '#Y2Y', 'state': 'ENDED', 'season': '2026-12', 'team_size': 30}
    for side, prefix, opponent, positions in (
            ('clan', 'P', 'Q', clan_positions),
            ('opponent', 'Q', 'P', opponent_positions)):
        result[side] = {
            'tag': '#C2Y' if side == 'clan' else '#J2Y', 'name': side,
            'stars': 84, 'destruction': 99,
            'members': [
                {'tag': '#' + prefix + suffix, 'name': 'Fixture ' + str(rank),
                 'map_position_raw': raw_position, 'map_position': raw_position,
                 'attacks': [{'stars': 3, 'destruction_percentage': 100,
                              'defender_tag': '#' + opponent + suffix}]}
                for rank, (suffix, raw_position) in enumerate(zip(tags, positions), 1)
            ],
        }
    return result


def raw_war():
    result = detailed_war()
    raw = {'state': 'warEnded', 'season': '2026-12', 'teamSize': 15}
    for key in ('clan', 'opponent'):
        side = result[key]
        raw[key] = {
            'tag': side['tag'], 'name': side['name'], 'stars': side['stars'],
            'destructionPercentage': side['destruction'],
            'members': [
                {'tag': member['tag'], 'name': member['name'],
                 'mapPosition': member['map_position'],
                 'attacks': [{'stars': attack['stars'],
                              'destructionPercentage': attack['destruction_percentage'],
                              'defenderTag': attack['defender_tag']}
                             for attack in member['attacks']]}
                for member in side['members']
            ],
        }
    return raw


def test_live_adapter_retains_attack_details_and_resolves_both_lineups_without_extra_call():
    raw = raw_war()
    raw['opponent']['members'].reverse()
    original = deepcopy(raw)
    calls = []
    with patch('cwl_web.providers.aiohttp.ClientSession',
               side_effect=lambda **kw: Session([Response(raw)], calls)):
        result = asyncio.run(LiveProviders(coc_token='fixture', mongo_uri='', routes={}).league_war('#Y2Y'))
    assert len(calls) == 1
    assert raw == original
    assert final_war_details(result)['complete'] is True
    for key in ('clan', 'opponent'):
        for member in result[key]['members']:
            assert member['attacks'][0]['defender_map_position'] == member['map_position']
            assert member['attacks'][0]['destruction_percentage'] == 100


@pytest.mark.parametrize('field,bad', [
    ('destructionPercentage', None), ('destructionPercentage', True),
    ('destructionPercentage', -1), ('destructionPercentage', 101),
    ('destructionPercentage', float('nan')), ('destructionPercentage', float('inf')),
    ('destructionPercentage', '100'), ('defenderTag', None), ('defenderTag', 'invalid'),
])
def test_new_malformed_attack_fields_remain_unknown_without_losing_legacy_stars(field, bad):
    raw = raw_war()
    raw['clan']['members'][0]['attacks'][0][field] = bad
    with patch('cwl_web.providers.aiohttp.ClientSession',
               side_effect=lambda **kw: Session([Response(raw)], [])):
        result = asyncio.run(LiveProviders(coc_token='fixture', mongo_uri='', routes={}).league_war('#Y2Y'))
    attack = result['clan']['members'][0]['attacks'][0]
    assert attack['stars'] == 3
    assert attack['destruction_percentage' if field == 'destructionPercentage' else 'defender_tag'] is None
    assert final_war_details(result)['complete'] is False


@pytest.mark.parametrize('bad', [None, True, 0, -1, '1'])
def test_invalid_map_positions_stay_unknown(bad):
    raw = raw_war()
    raw['clan']['members'][0]['mapPosition'] = bad
    with patch('cwl_web.providers.aiohttp.ClientSession',
               side_effect=lambda **kw: Session([Response(raw)], [])):
        result = asyncio.run(LiveProviders(coc_token='fixture', mongo_uri='', routes={}).league_war('#Y2Y'))
    assert result['clan']['members'][0]['map_position'] is None
    assert final_war_details(result)['complete'] is False


def test_positive_raw_position_above_team_size_is_ranked():
    raw = raw_war()
    raw['clan']['members'][0]['mapPosition'] = 41
    with patch('cwl_web.providers.aiohttp.ClientSession',
               side_effect=lambda **kw: Session([Response(raw)], [])):
        result = asyncio.run(LiveProviders(coc_token='fixture', mongo_uri='', routes={}).league_war('#Y2Y'))
    assert result['clan']['members'][0]['map_position_raw'] == 41
    assert result['clan']['members'][0]['map_position'] == 15
    assert final_war_details(result)['complete'] is True


def test_resolved_defender_position_comes_from_same_war_lineup():
    war = detailed_war()
    attack = war['clan']['members'][0]['attacks'][0]
    attack['defender_map_position'] = 12
    assert final_war_details(war)['clan']['members'][0]['attacks'][0]['defender_map_position'] == 1
    attack['defender_tag'] = '#YQY'
    result = final_war_details(war)
    assert result['clan']['members'][0]['attacks'][0]['defender_map_position'] is None
    assert result['complete'] is False


def test_tied_raw_positions_use_player_tag_and_preserve_complete_lineup():
    war = detailed_war()
    war['clan']['members'][0]['map_position'] = 2
    result = final_war_details(war)
    assert result['complete'] is True
    spots = {member['tag']: member['map_position'] for member in result['clan']['members']}
    tied_tags = sorted(member['tag'] for member in war['clan']['members'][:2])
    assert [spots[tag] for tag in tied_tags] == [1, 2]
    war['clan']['members'].reverse()
    reversed_result = final_war_details(war)
    assert {member['tag']: member['map_position'] for member in reversed_result['clan']['members']} == spots


def test_partial_and_duplicate_member_lineups_fail_closed():
    war = detailed_war()
    war['clan']['members'].pop()
    result = final_war_details(war)
    assert result['complete'] is False
    assert all(member['map_position'] is None for member in result['clan']['members'])
    war['clan']['members'].append(war['clan']['members'][0])
    assert final_war_details(war) is None


def test_gapped_final_details_persist_only_ranked_positions_and_are_idempotent():
    war = gapped_detailed_war()
    result = final_war_details(war)
    assert result['complete'] is True
    for side in ('clan', 'opponent'):
        assert [member['map_position'] for member in result[side]['members']] == list(range(1, 31))
        assert all('map_position_raw' not in member for member in result[side]['members'])
        assert [member['attacks'][0]['defender_map_position']
                for member in result[side]['members']] == list(range(1, 31))
    assert final_war_details(result) == result


@pytest.mark.parametrize('bad', [None, True, 0, -1, '41'])
def test_explicit_invalid_raw_position_never_falls_back_to_valid_rank(bad):
    war = gapped_detailed_war()
    war['clan']['members'][0].update(map_position_raw=bad, map_position=1)
    result = final_war_details(war)
    assert result['complete'] is False
    assert all(member['map_position'] is None for member in result['clan']['members'])


def test_final_evidence_restart_partial_retry_and_month_isolation(tmp_path):
    path = tmp_path / 'fixture.sqlite'
    store = Store(path)
    war = detailed_war()
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES(1,'December fixture','draft')")
        db.execute("INSERT INTO clans(tag,name,pool) VALUES('#C2Y','Fixture','main')")
        db.execute("INSERT INTO lineup VALUES(1,'#C2Y')")
        owner = AllowanceStore(db, 1, '2026-12')
        owner.capture_war('#Y2Y', war)
        before = dict(db.execute('SELECT * FROM bonus_allowance_wars').fetchone())
        saved = owner.saved_war_details()
        partial = deepcopy(war)
        partial['clan']['members'][0]['attacks'][0].pop('destruction_percentage')
        owner.capture_war('#Y2Y', partial)
        assert owner.saved_war_details() == saved
        assert dict(db.execute('SELECT * FROM bonus_allowance_wars').fetchone()) == before
        assert AllowanceStore(db, 1, '2027-01').saved_war_details() == {}
        count = db.total_changes
        assert owner.saved_war_details() == saved
        assert db.total_changes == count
    with Store(path).tx() as db:
        assert AllowanceStore(db, 1, '2026-12').saved_war_details() == saved


def test_capture_never_saves_partial_in_progress_or_mismatched_tag(tmp_path):
    store = Store(tmp_path / 'fixture.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES(1,'December fixture','draft')")
        db.execute("INSERT INTO clans(tag,name,pool) VALUES('#C2Y','Fixture','main')")
        db.execute("INSERT INTO lineup VALUES(1,'#C2Y')")
        owner = AllowanceStore(db, 1, '2026-12')
        for mutate in (
                lambda war: war.update(state='WAR'),
                lambda war: war['clan']['members'][0].update(attacks=None),
                lambda war: war.update(tag='#G2Y')):
            war = detailed_war()
            mutate(war)
            owner.capture_war('#Y2Y', war)
            assert owner.saved_war_details() == {}
        db.execute('INSERT INTO bonus_main_war_details VALUES(?,?,?,?)',
                   (1, '2026-12', '#Y2Y', json.dumps({'state': 'corrupt'})))
        assert owner.saved_war_details() == {}


class CaptureSyncTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = sync_fixtures.SyncTests.asyncSetUp
    asyncTearDown = sync_fixtures.SyncTests.asyncTearDown
    auth = sync_fixtures.SyncTests.auth
    call = sync_fixtures.SyncTests.call
    revision = sync_fixtures.SyncTests.revision
    signup = sync_fixtures.SyncTests.signup
    setup_published = sync_fixtures.SyncTests.setup_published
    set_group = sync_fixtures.SyncTests.set_group
    sync = sync_fixtures.SyncTests.sync
    base = sync_fixtures.SyncTests.base

    async def test_existing_refresh_retries_main_final_war_without_complete_details(self):
        await self.setup_published()
        self.set_group([['#Y2Y']])
        self.league.wars['#Y2Y'] = {**detailed_war(), 'season': '2026-10'}
        response = await self.sync()
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(self.league.war_calls, ['#Y2Y'])
        with self.app['store'].tx() as db:
            owner = AllowanceStore(db, self.sid, '2026-10')
            self.assertIn('#Y2Y', owner.saved_war_details())
            # Legacy final scores without details need one more normal read.
            db.execute('DELETE FROM bonus_main_war_details')
        response = await self.sync()
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(self.league.war_calls, ['#Y2Y', '#Y2Y'])
        with self.app['store'].tx() as db:
            self.assertIn('#Y2Y', AllowanceStore(db, self.sid, '2026-10').saved_war_details())
        self.assertEqual((await self.sync()).status, 200)
        self.assertEqual(self.league.war_calls, ['#Y2Y', '#Y2Y'])
