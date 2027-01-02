"""Saved Main approvals retain winners while only rule inputs gate approval."""

import asyncio
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import pytest

import test_cwl_main_bonus356 as january_fixtures
from test_cwl_web_announcements import MAIN_CHANNEL
from utils.cwl_bonus_raffle_store import RaffleStore, fingerprint, main_approval_change
from utils.cwl_working_roster import account_token, working_accounts
from datetime import datetime, timedelta, timezone


class ApprovalFixture(unittest.IsolatedAsyncioTestCase):
    """Reuse the actual January HTTP fixture without inheriting its test cases."""

    asyncSetUp = january_fixtures.JanuaryRouteTests.asyncSetUp
    asyncTearDown = january_fixtures.JanuaryRouteTests.asyncTearDown
    auth = january_fixtures.JanuaryRouteTests.auth
    call = january_fixtures.JanuaryRouteTests.call
    revision = january_fixtures.JanuaryRouteTests.revision
    signup = january_fixtures.JanuaryRouteTests.signup
    setup_published = january_fixtures.JanuaryRouteTests.setup_published
    tags = january_fixtures.JanuaryRouteTests.tags
    ready = january_fixtures.JanuaryRouteTests.ready
    dump = january_fixtures.JanuaryRouteTests.dump
    january = january_fixtures.JanuaryRouteTests.january
    state = january_fixtures.JanuaryRouteTests.state
    preview = january_fixtures.JanuaryRouteTests.preview
    base = january_fixtures.JanuaryRouteTests.base

    async def saved_draw(self):
        preview = await self.preview()
        self.assertEqual(preview['rules_version'], 5)
        self.assertEqual(preview['blocking_reasons'], [])
        response = await self.call(
            'POST', self.base + '/draw', self.owner,
            json={'pool': 'main', 'clan_tag': '#C2Y', 'slots': 4,
                  'fingerprint': preview['fingerprint']},
        )
        self.assertEqual(response.status, 200, await response.text())
        draw = (await response.json())['draws'][0]
        self.assertEqual(draw['snapshot']['channel_id'], '')
        return draw

    async def approval(self, draw):
        return await self.call('POST', self.base + f"/{draw['id']}/approve", self.owner, json={})

    def stored_draw(self, draw):
        with self.app['store'].read() as db:
            return db.execute('SELECT snapshot_json FROM bonus_raffle_draws WHERE id=?',
                              (draw['id'],)).fetchone()[0]

    def decision_counts(self):
        with self.app['store'].read() as db:
            return tuple(db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                         for table in ('bonus_batches', 'bonus_confirmations', 'bonus_main_draw_awards'))


async def fixture_case(check):
    fixture = ApprovalFixture('runTest')
    await fixture.asyncSetUp()
    try:
        await fixture.january()
        with fixture.app['store'].tx() as db:
            db.execute('UPDATE participation_source_results SET checked_at=? WHERE season_id=?',
                       (datetime.now(timezone.utc).isoformat(), fixture.sid))
        await check(fixture)
    finally:
        await fixture.asyncTearDown()
        fixture.doCleanups()


def saved_evidence(value):
    """The response decorates saved accounts with current read-only status."""
    if isinstance(value, dict):
        return {key: saved_evidence(item) for key, item in value.items()
                if key not in ('display_status', 'did_not_join', '_participation_display_source')}
    if isinstance(value, list):
        return [saved_evidence(item) for item in value]
    return value


METADATA = ('channel', 'publication', 'player_name', 'town_hall', 'clan_name',
            'source_status', 'source_warning', 'check_time')


@pytest.mark.parametrize('change', METADATA)
def test_approval_ignores_non_rule_metadata_and_keeps_saved_winners(change):
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        with fixture.app['store'].tx() as db:
            if change == 'channel':
                RaffleStore(db, fixture.sid).save_main_settings('#C2Y', 2, MAIN_CHANNEL, 'fixture')
            elif change == 'publication':
                db.execute('UPDATE roster_publications SET version=version+1 WHERE season_id=?',
                           (fixture.sid,))
            elif change == 'player_name':
                db.execute("UPDATE signups SET player_name='Renamed fixture' WHERE season_id=?",
                           (fixture.sid,))
            elif change == 'town_hall':
                db.execute('UPDATE signups SET town_hall=town_hall+1 WHERE season_id=?',
                           (fixture.sid,))
            elif change == 'clan_name':
                db.execute("UPDATE clans SET name='Renamed host' WHERE tag='#C2Y'")
            elif change == 'source_status':
                db.execute("UPDATE participation_source_results SET status='stale' WHERE season_id=?",
                           (fixture.sid,))
            elif change == 'source_warning':
                db.execute("UPDATE participation_source_results SET warning='Final results saved' WHERE season_id=?",
                           (fixture.sid,))
            else:
                db.execute("UPDATE participation_source_results SET checked_at='2027-01-09T20:00:00Z' WHERE season_id=?",
                           (fixture.sid,))
        response = await fixture.approval(draw)
        assert response.status == 200, await response.text()
        result = (await response.json())['draws'][0]
        assert result['approved_at']
        assert saved_evidence(result['snapshot']) == saved_evidence(draw['snapshot'])
        assert saved_evidence(result['snapshot']['winners']) == saved_evidence(draw['snapshot']['winners'])
        assert fixture.stored_draw(draw) == saved
        assert fixture.decision_counts() == (1, len(draw['snapshot']['winners']), len(draw['snapshot']['winners']))
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


def test_march_approval_projection_ignores_prior_win_month_when_tickets_match():
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = deepcopy(draw['snapshot'])
        saved['cycle'] = '2027-03'
        current = deepcopy(saved)
        for group in ('eligible', 'excluded'):
            for old, fresh in zip(saved[group], current[group]):
                old['main_draw_chance'] = {'tickets': 1, 'prior_winner_cycle': '2027-01'}
                fresh['main_draw_chance'] = {'tickets': 1, 'prior_winner_cycle': '2027-02'}
                old['multiplier'] = fresh['multiplier'] = 1
        immutable = deepcopy(saved)
        assert main_approval_change(saved, current) is None
        assert saved == immutable
        current['eligible'][0]['main_draw_chance']['tickets'] = 5
        assert 'Draw chance changed' in main_approval_change(saved, current)
        current['eligible'][0]['main_draw_chance']['tickets'] = 1
        current['eligible'][0]['multiplier'] = 5
        assert 'Multiplier changed' in main_approval_change(saved, current)
    asyncio.run(fixture_case(check))


def test_legacy_approval_projection_compares_cooldown_eligibility_and_rule_months():
    async def check(fixture):
        from utils.cwl_main_bonuses import selection

        saved = deepcopy((await fixture.saved_draw())['snapshot'])
        saved['rules_version'] = 2
        saved.pop('selection_rule', None)
        saved['sit_out_months'] = 2
        for group in ('eligible', 'excluded'):
            for account in saved[group]:
                account.pop('main_draw_chance', None)
                account.pop('multiplier', None)
                account['main_cooldown'] = {
                    'prior_winner_cycle': '2026-09', 'eligible_again': '2026-12',
                    'sit_out_months': 2, 'three_cycle_cooldown': False,
                }
        current = deepcopy(saved)
        current['top_three'], current['top_ties'], current['draw_pool'] = selection(
            current['eligible'], current['available'], legacy=True,
        )
        for group in ('eligible', 'excluded'):
            for account in current[group]:
                account['main_cooldown'].update(prior_winner_cycle='2026-08',
                                                eligible_again='2026-11')
        immutable = deepcopy(saved)
        assert main_approval_change(saved, current) is None
        assert saved == immutable
        current['eligible'][0]['main_cooldown']['three_cycle_cooldown'] = True
        assert 'Cooldown changed' in main_approval_change(saved, current)
        current['eligible'][0]['main_cooldown']['three_cycle_cooldown'] = False
        current['sit_out_months'] = 3
        assert 'Sit out months changed' in main_approval_change(saved, current)
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('changed', ('base', 'wins', 'completed_wars', 'rounds',
                                    'league', 'team_size', 'rules_version'))
def test_automatic_approval_ignores_derivation_details_with_same_count_and_source(changed):
    async def check(fixture):
        original_preview = RaffleStore.main_preview
        allowance = {'status': 'ready', 'total': 4, 'base': 2, 'wins': 2,
                     'completed_wars': 7, 'rounds': 7, 'league': 'Master League I',
                     'team_size': 30, 'rules_version': 1}
        def calculated_preview(owner, view, clan_tag, slots, **kwargs):
            preview = original_preview(owner, view, clan_tag, 4, **kwargs)
            preview['allowance_source'] = 'automatic'
            preview['allowance'] = deepcopy(allowance)
            preview['fingerprint'] = fingerprint({
                key: value for key, value in preview.items() if key != 'fingerprint'
            })
            return preview
        with patch.object(RaffleStore, 'main_preview', calculated_preview):
            response = await fixture.call(
                'POST', fixture.base + '/preview', fixture.owner,
                json={'pool': 'main', 'clan_tag': '#C2Y', 'slots': None},
            )
            assert response.status == 200, await response.text()
            preview = await response.json()
            response = await fixture.call(
                'POST', fixture.base + '/draw', fixture.owner,
                json={'pool': 'main', 'clan_tag': '#C2Y', 'slots': None,
                      'fingerprint': preview['fingerprint']},
            )
            assert response.status == 200, await response.text()
            draw = (await response.json())['draws'][0]
            saved = fixture.stored_draw(draw)
            allowance[changed] = 'Crystal League I' if changed == 'league' else allowance[changed] + 1
            response = await fixture.approval(draw)
        assert response.status == 200, await response.text()
        assert fixture.stored_draw(draw) == saved
        approved = (await response.json())['draws'][0]
        assert saved_evidence(approved['snapshot']) == saved_evidence(draw['snapshot'])
        assert fixture.decision_counts() == (1, len(draw['snapshot']['winners']),
                                             len(draw['snapshot']['winners']))
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('changed', ('total', 'source', 'slots'))
def test_automatic_approval_projection_still_compares_count_and_source(changed):
    async def check(fixture):
        saved = deepcopy((await fixture.saved_draw())['snapshot'])
        saved['allowance_source'] = 'automatic'
        saved['allowance'] = {'status': 'ready', 'total': 4}
        current = deepcopy(saved)
        if changed == 'source':
            current['allowance_source'] = 'staff'
        elif changed == 'slots':
            current['slots'] += 1
        else:
            current['allowance']['total'] += 1
        immutable = deepcopy(saved)
        assert main_approval_change(saved, current) is not None
        assert saved == immutable
    asyncio.run(fixture_case(check))


def mutate_rule(current, field):
    """Mutate the already-built preview to verify every comparator input."""
    account = current['eligible'][0]
    if field in ('season_id', 'rules_version', 'minimum', 'slots', 'confirmed'):
        current[field] += 1
    elif field in ('cycle', 'clan_tag', 'allowance_source'):
        current[field] = {'cycle': '2027-02', 'clan_tag': '#J2Y',
                          'allowance_source': 'automatic'}[field]
    elif field == 'tag':
        account['tag'] = '#R2Y'
    elif field == 'assignment':
        account['assigned_clan_tag'] = '#J2Y'
    elif field == 'eligibility':
        account['main_rules']['eligible'] = False
    elif field == 'reasons':
        account['main_rules']['reasons'].append({'code': 'changed', 'message': 'Changed rule evidence'})
    elif field in ('attacks', 'stars', 'destruction'):
        account[field] += 1
        account['main_rules'][field] += 1
    elif field == 'draw_chance':
        account['main_draw_chance']['tickets'] += 1
        account['multiplier'] += 1
    elif field == 'staff_exclusion':
        account['main_exclusion'] = {'reason': 'Rule fixture exclusion', 'updated_by': 'fixture', 'updated_at': 'now'}
    elif field == 'top_three':
        current['top_three'] = []
    elif field == 'top_ties':
        current['top_ties'] = [{'accounts': [deepcopy(account)], 'slots': 1}]
    elif field == 'draw_pool':
        current['draw_pool'] = [deepcopy(account)]
    else:
        raise AssertionError(field)
    current['fingerprint'] = fingerprint({key: value for key, value in current.items() if key != 'fingerprint'})


RULE_FIELDS = ('season_id', 'cycle', 'clan_tag', 'rules_version', 'minimum', 'slots',
               'allowance_source', 'confirmed', 'tag', 'assignment', 'eligibility',
               'reasons', 'attacks', 'stars', 'destruction', 'draw_chance', 'staff_exclusion',
               'top_three', 'top_ties', 'draw_pool')


@pytest.mark.parametrize('field', RULE_FIELDS)
def test_each_approval_rule_input_blocks_without_changing_the_saved_draw(field):
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        original_preview = RaffleStore.main_preview
        def changed_preview(owner, *args, **kwargs):
            current = deepcopy(original_preview(owner, *args, **kwargs))
            mutate_rule(current, field)
            return current
        with patch.object(RaffleStore, 'main_preview', changed_preview):
            response = await fixture.approval(draw)
        assert response.status == 409, await response.text()
        assert fixture.stored_draw(draw) == saved
        assert fixture.decision_counts() == (0, 0, 0)
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


def test_persisted_attack_change_names_the_reason_and_keeps_draw():
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        with fixture.app['store'].tx() as db:
            db.execute('UPDATE participation_source_results SET attacks=6 WHERE season_id=?',
                       (fixture.sid,))
        response = await fixture.approval(draw)
        assert response.status == 409, await response.text()
        assert 'attack' in (await response.text()).lower()
        assert fixture.stored_draw(draw) == saved
        assert fixture.decision_counts() == (0, 0, 0)
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


def test_legacy_full_preview_snapshot_still_approves_after_metadata_changes():
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        # This current source creates the pre-418B full-preview fingerprint.
        # Keep those exact bytes while the live presentation metadata changes.
        with fixture.app['store'].tx() as db:
            db.execute("UPDATE participation_source_results SET warning='Final results saved',status='stale' WHERE season_id=?",
                       (fixture.sid,))
            RaffleStore(db, fixture.sid).save_main_settings('#C2Y', 2, MAIN_CHANNEL, 'fixture')
        response = await fixture.approval(draw)
        assert response.status == 200, await response.text()
        assert fixture.stored_draw(draw) == saved
        assert saved_evidence((await response.json())['draws'][0]['snapshot']['winners']) == saved_evidence(draw['snapshot']['winners'])
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


def test_two_approval_requests_create_one_batch_without_announcing():
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        responses = await asyncio.gather(fixture.approval(draw), fixture.approval(draw))
        assert [response.status for response in responses] == [200, 200]
        snapshots = [(await response.json())['draws'][0]['snapshot'] for response in responses]
        assert snapshots == [draw['snapshot'], draw['snapshot']]
        assert fixture.stored_draw(draw) == saved
        count = len(draw['snapshot']['winners'])
        assert fixture.decision_counts() == (1, count, count)
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


def test_announcement_uses_current_channel_when_snapshot_channel_was_empty():
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        response = await fixture.approval(draw)
        assert response.status == 200, await response.text()
        with fixture.app['store'].tx() as db:
            RaffleStore(db, fixture.sid).save_main_settings('#C2Y', 2, MAIN_CHANNEL, 'fixture')
        response = await fixture.call('POST', fixture.base + f"/{draw['id']}/send", fixture.owner,
                                      json={'channel_id': MAIN_CHANNEL})
        assert response.status == 200, await response.text()
        assert fixture.stored_draw(draw) == saved
        assert len(fixture.transport.calls) == 1
        assert fixture.transport.calls[0][0] == MAIN_CHANNEL
        assert (await response.json())['draws'][0]['snapshot']['channel_id'] == ''
    asyncio.run(fixture_case(check))


def test_no_show_exclusion_survives_source_status_becoming_stale():
    async def check(fixture):
        await fixture.signup('main', '#Q2Y')
        with fixture.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,'#Q2Y','#C2Y')",
                       (fixture.sid,))
            token = account_token(working_accounts(db, fixture.sid)['#Q2Y'])
            db.execute("INSERT INTO participation_source_results(season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) VALUES (?,'2027-01','#Q2Y',NULL,NULL,'no_data',0,?,NULL,?)",
                       (fixture.sid, datetime.now(timezone.utc).isoformat(), token))
        state = await fixture.state()
        no_show = next(account for account in state['accounts'] if account['tag'] == '#Q2Y')
        assert no_show['source_no_show'] and no_show['source_status'] == 'no_data'
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        with fixture.app['store'].tx() as db:
            db.execute("UPDATE participation_source_results SET checked_at=? WHERE season_id=? AND tag='#Q2Y'",
                       ((datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), fixture.sid))
        state = await fixture.state()
        no_show = next(account for account in state['accounts'] if account['tag'] == '#Q2Y')
        assert no_show['source_no_show'] and no_show['source_status'] == 'stale'
        response = await fixture.approval(draw)
        assert response.status == 200, await response.text()
        assert fixture.stored_draw(draw) == saved
        assert saved_evidence((await response.json())['draws'][0]['snapshot']['winners']) == saved_evidence(draw['snapshot']['winners'])
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('change', ('attacks', 'stars', 'destruction', 'assignment', 'staff_exclusion'))
def test_persisted_rule_changes_keep_draw_and_create_no_confirmation(change):
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        with fixture.app['store'].tx() as db:
            if change == 'attacks':
                db.execute('UPDATE participation_source_results SET attacks=attacks-1,'
                           'stars=MIN(stars,(attacks-1)*3) WHERE season_id=?', (fixture.sid,))
            elif change == 'stars':
                db.execute('UPDATE participation_source_results SET stars=stars-1 WHERE season_id=?',
                           (fixture.sid,))
            elif change == 'destruction':
                row = db.execute('SELECT evidence_json FROM bonus_main_war_details WHERE season_id=? AND war_tag=?',
                                 (fixture.sid, fixture.tags[0])).fetchone()
                details = json.loads(row[0])
                details['clan']['members'][0]['attacks'][0]['destruction_percentage'] = 99
                db.execute('UPDATE bonus_main_war_details SET evidence_json=? WHERE season_id=? AND war_tag=?',
                           (json.dumps(details), fixture.sid, fixture.tags[0]))
            elif change == 'assignment':
                db.execute("UPDATE roster_entries SET assigned_clan_tag=NULL WHERE season_id=? AND tag='#P2Y'",
                           (fixture.sid,))
            else:
                db.execute("INSERT INTO bonus_main_exclusions VALUES(?,'#P2Y','Fixture rule change','fixture','now')",
                           (fixture.sid,))
        response = await fixture.approval(draw)
        assert response.status == 409, await response.text()
        expected = {'staff_exclusion': 'Staff exclusion', 'assignment': 'Assignment',
                    'attacks': 'Attacks', 'stars': 'Stars', 'destruction': 'Destruction'}[change]
        player = draw['snapshot']['eligible'][0]['player_name']
        assert (await response.json())['error'] == (
            f'{expected} changed for {player}. Load latest and review the saved draw'
        )
        assert fixture.stored_draw(draw) == saved
        assert json.loads(fixture.stored_draw(draw))['winners'] == json.loads(saved)['winners']
        assert fixture.decision_counts() == (0, 0, 0)
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


def test_approval_projection_treats_account_and_tie_order_as_sets():
    accounts = [
        {'tag': tag, 'player_name': tag, 'pool': 'main', 'assigned_clan_tag': '#C2Y',
         'attacks': 5, 'stars': 15, 'destruction': 500, 'multiplier': 5,
         'main_rules': {'eligible': True, 'attacks': 5, 'stars': 15, 'destruction': 500,
                        'reasons': [], 'failures': []},
         'main_draw_chance': {'tickets': 5, 'prior_winner_cycle': None}}
        for tag in ('#P2Y', '#Q2Y')
    ]
    preview = {'season_id': 1, 'cycle': '2027-01', 'clan_tag': '#C2Y',
               'rules_version': 5, 'selection_rule': 'main_draw_chance_v1',
               'minimum': 5, 'slots': 1, 'available': 1, 'confirmed': 0,
               'allowance_source': 'staff', 'eligible': accounts, 'excluded': [],
               'top_three': [], 'top_ties': [{'spots': 1, 'first_rank': 1, 'accounts': accounts}],
               'draw_pool': []}
    saved = deepcopy(preview)
    saved['top_three'] = [{**accounts[0], 'award_type': 'top', 'rank': 1}]
    saved['winners'] = deepcopy(saved['top_three'])
    saved['tie_draws'] = [{**preview['top_ties'][0], 'winners': ['#P2Y']}]
    reordered = deepcopy(preview)
    reordered['eligible'] = list(reversed(reordered['eligible']))
    reordered['top_ties'][0]['accounts'] = list(reversed(reordered['top_ties'][0]['accounts']))
    original = deepcopy(saved)
    assert main_approval_change(saved, reordered) is None
    assert saved == original
    reordered['top_ties'][0]['spots'] = 2
    assert 'Top ties changed' in main_approval_change(saved, reordered)


@pytest.mark.parametrize('proof', ('valid', 'no_marker', 'incomplete_source', 'changed_identity',
                                  'missing_round', 'incomplete_war', 'different_month'))
def test_removed_group_main_preview_requires_current_identity_and_complete_war_proof(proof):
    async def check(fixture):
        from test_cwl_main_bonus_preview import detailed_fixture
        from utils.cwl_bonus_allowance import AllowanceStore
        tags = [*fixture.tags, '#Y2R', '#Y2J']
        with fixture.app['store'].tx() as db:
            owner = AllowanceStore(db, fixture.sid, '2027-01')
            for tag in tags[5:]:
                war = detailed_fixture(tag)
                war['season'] = '2027-01'
                owner.capture_war(tag, war)
                db.execute('INSERT INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                           (fixture.sid, '2027-01', tag, '#C2Y', 'ENDED', 1,
                            json.dumps({'#P2Y': {'attacks': 1, 'stars': 3}}), 'now'))
            for tag in tags:
                side = detailed_fixture(tag)['clan']['members']
                members = {row['tag']: {'attacks': len(row['attacks']),
                                       'stars': sum(attack['stars'] for attack in row['attacks'])}
                           for row in side}
                db.execute('UPDATE participation_war_observations SET attacks_json=? '
                           'WHERE season_id=? AND war_tag=?',
                           (json.dumps(members), fixture.sid, tag))
            rounds = [[tag] for tag in tags]
            if proof == 'missing_round':
                rounds[-1] = []
            db.execute("UPDATE participation_group_observations SET state='WAR',war_tags_json=?,season=? WHERE season_id=?",
                       (json.dumps(rounds), '2026-12' if proof == 'different_month' else '2027-01', fixture.sid))
            db.execute("UPDATE participation_source_results SET attacks=7,stars=21,complete=?,warning=? WHERE season_id=?",
                       (int(proof != 'incomplete_source'),
                        None if proof == 'no_marker' else 'Final results saved', fixture.sid))
            if proof == 'changed_identity':
                db.execute("UPDATE participation_source_results SET roster_token='other-assignment' WHERE season_id=?", (fixture.sid,))
            if proof == 'incomplete_war':
                db.execute("UPDATE participation_war_observations SET attacks_json=? WHERE season_id=? AND war_tag=?",
                           (json.dumps({'#P2Y': {'attacks': None, 'stars': None}}), fixture.sid, tags[-1]))
        before = fixture.dump()
        preview = await fixture.preview()
        assert (not preview['blocking_reasons']) == (proof == 'valid'), preview
        assert fixture.dump() == before
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


def test_changed_saved_minimum_blocks_approval_without_resaving_snapshot():
    async def check(fixture):
        draw = await fixture.saved_draw()
        saved = fixture.stored_draw(draw)
        state = await fixture.state()
        response = await fixture.call('PATCH', fixture.base + '/policy', fixture.owner,
                                      json={'pool': 'main', 'minimum': 6, 'revision': state['revision']})
        assert response.status == 200, await response.text()
        response = await fixture.approval(draw)
        assert response.status == 409, await response.text()
        assert 'minimum' in (await response.text()).lower()
        assert fixture.stored_draw(draw) == saved
        assert fixture.decision_counts() == (0, 0, 0)
        assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))


@pytest.mark.parametrize('proof', ('valid', 'no_marker', 'changed_reporter', 'wrong_month', 'changed_no_show'))
def test_removed_main_group_recognizes_current_no_show_when_its_display_becomes_stale(proof):
    async def check(fixture):
        from test_cwl_main_bonus_preview import detailed_fixture
        from utils.cwl_bonus_allowance import AllowanceStore
        await fixture.signup('main', '#Q2Y')
        tags = [*fixture.tags, '#Y2R', '#Y2J']
        with fixture.app['store'].tx() as db:
            db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES (?,'#Q2Y','#C2Y')", (fixture.sid,))
            identities = working_accounts(db, fixture.sid)
            token = account_token(identities['#Q2Y'])
            db.execute("INSERT INTO participation_source_results(season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) VALUES (?,'2027-01','#Q2Y',NULL,NULL,'no_data',0,?,NULL,?)",
                       (fixture.sid, datetime.now(timezone.utc).isoformat(), token))
            owner = AllowanceStore(db, fixture.sid, '2027-01')
            for tag in tags:
                war = detailed_fixture(tag)
                war['season'] = '2027-01'
                owner.capture_war(tag, war)
                members = {row['tag']: {'attacks': len(row['attacks']),
                                       'stars': sum(attack['stars'] for attack in row['attacks'])}
                           for row in war['clan']['members']}
                db.execute('INSERT OR REPLACE INTO participation_war_observations VALUES (?,?,?,?,?,?,?,?)',
                           (fixture.sid, '2027-01', tag, '#C2Y', 'ENDED', 1, json.dumps(members), 'now'))
            db.execute("UPDATE participation_group_observations SET state='WAR',war_tags_json=?,season=? WHERE season_id=?",
                       (json.dumps([[tag] for tag in tags]), '2026-12' if proof == 'wrong_month' else '2027-01', fixture.sid))
            db.execute("UPDATE participation_source_results SET attacks=7,stars=21,warning=? WHERE season_id=? AND tag='#P2Y'",
                       (None if proof == 'no_marker' else 'Final results saved', fixture.sid))
            if proof == 'changed_reporter':
                db.execute("UPDATE participation_source_results SET roster_token='old' WHERE season_id=? AND tag='#P2Y'", (fixture.sid,))
            if proof == 'changed_no_show':
                db.execute("UPDATE participation_source_results SET roster_token='old' WHERE season_id=? AND tag='#Q2Y'", (fixture.sid,))
        for stale in (False, True):
            if stale:
                with fixture.app['store'].tx() as db:
                    db.execute("UPDATE participation_source_results SET checked_at=? WHERE season_id=? AND tag='#Q2Y'",
                               ((datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), fixture.sid))
            before = fixture.dump()
            state = await fixture.state()
            no_show = next(row for row in state['accounts'] if row['tag'] == '#Q2Y')
            assert no_show['source_no_show'] == (proof == 'valid'), state
            assert no_show['source_status'] == ('stale' if stale else 'no_data') or proof == 'changed_no_show'
            preview = await fixture.preview()
            assert (not preview['blocking_reasons']) == (proof == 'valid'), preview
            response = await fixture.call('GET', f'/seasons/{fixture.sid}/bonus-status', fixture.owner)
            assert response.status == 200, await response.text()
            result = (await response.json())['pools']['main'][0]
            assert (result['results_state'] == 'captured') == (proof == 'valid'), result
            assert fixture.dump() == before
            assert fixture.transport.calls == []
    asyncio.run(fixture_case(check))
