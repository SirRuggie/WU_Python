"""Synthetic blacklist classification and automatic delivery regressions."""

import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from extensions import fwa_war_plan_delivery as delivery
from tests.test_fwa_war_plan_automation import CLAN, fixture, seed_record
from utils.fwa_blacklist import auto_post_policy
from utils.fwa_war_plan_auto import WarPlanAutomationStore, cycle_key
from utils.fwa_war_plan_service import GUILD


MISSING = object()


@pytest.mark.parametrize('classification', [MISSING, 'FWA Blacklisted', 'Cross-League Blacklisted'])
@pytest.mark.parametrize('state', ['preparation', 'inWar'])
def test_blacklisted_mismatch_posts_once_for_eligible_current_entry(classification, state):
    async def scenario():
        f = fixture()
        await seed_record(f, opponent_blacklisted=True, opponent_active_fwa=False, our_outcome='unknown')
        f.war.state = state
        if classification is not MISSING:
            f.db.fwa_blacklist.rows['8GG8']['classification'] = classification
        f.db.fwa_points.rows[CLAN.lstrip('#')]['scraped_opponent_tag'] = 'PYY'
        lookup = AsyncMock(wraps=f.db.fwa_blacklist.find_one)
        f.db.fwa_blacklist.find_one = lookup
        before_points = deepcopy(f.db.fwa_points.rows)
        before_counts = {name: len(getattr(f.db, name).rows)
                         for name in ('fwa_war_plans', 'fwa_blacklist', 'fwa_points')}
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=state == 'inWar')
        lookup.assert_awaited_once_with({'_id': '8GG8'})
        plans = [c.kwargs for c in f.rest.create_message.call_args_list if c.kwargs['channel'] == 222]
        assert len(plans) == 1
        assert plans[0]['role_mentions'] == [111]
        assert plans[0]['user_mentions'] is False and plans[0]['mentions_everyone'] is False
        receipt = next(iter(f.db.fwa_war_plans.rows.values()))
        assert receipt['outcome'] == 'blacklisted' and receipt['automatic']
        assert before_counts == {'fwa_war_plans': 0, 'fwa_blacklist': 1, 'fwa_points': 2}
        assert {name: len(getattr(f.db, name).rows) for name in before_counts} == {
            **before_counts, 'fwa_war_plans': 1}
        assert f.db.fwa_points.rows == before_points
        assert set(f.db.fwa_blacklist.rows) == {'8GG8'}
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=state == 'inWar')
        assert len([c for c in f.rest.create_message.call_args_list if c.kwargs['channel'] == 222]) == 1
        assert len(f.db.fwa_war_plans.rows) == 1
        lookup.assert_awaited_once()
    asyncio.run(scenario())


@pytest.mark.parametrize('state', ['preparation', 'inWar'])
def test_eligible_blacklisted_mismatch_switch_off_routes_to_reps(state):
    async def scenario():
        f = fixture()
        await seed_record(f, opponent_blacklisted=True, opponent_active_fwa=False, our_outcome='unknown')
        f.war.state = state
        f.db.fwa_points.rows['config']['auto_post_enabled'] = False
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=state == 'inWar')
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert row['reason'] == 'Auto-post is off'
        assert not f.db.fwa_war_plans.rows
        assert all(c.kwargs['channel'] != 222 for c in f.rest.create_message.call_args_list)
    asyncio.run(scenario())


@pytest.mark.parametrize('active', [True, False])
@pytest.mark.parametrize('state', ['preparation', 'inWar'])
@pytest.mark.parametrize('enabled', [True, False])
@pytest.mark.parametrize('classification', [
    'OL China Blacklisted', 'GFL Blacklisted', 'Blacklisted', '1945 Blacklisted',
    'BZLM Blacklisted', 'fwa blacklisted', '', 'FWA Blacklisted ',
])
def test_reps_only_blacklist_labels_never_auto_post(classification, state, active, enabled):
    async def scenario():
        f = fixture()
        await seed_record(f, opponent_blacklisted=True, opponent_active_fwa=active)
        f.db.fwa_points.rows['config']['auto_post_enabled'] = enabled
        f.war.state = state
        f.db.fwa_blacklist.rows['8GG8']['classification'] = classification
        before = deepcopy(f.db.fwa_blacklist.rows)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=state == 'inWar')
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert row['reason'] == 'Blacklist: ' + classification
        assert row['state'] == 'open' and row['binding']['bound']
        assert f.db.fwa_blacklist.rows == before
        assert not f.db.fwa_war_plans.rows
        assert all(c.kwargs['channel'] != 222 for c in f.rest.create_message.call_args_list)
    asyncio.run(scenario())


@pytest.mark.parametrize('problem', ['read_failed', 'missing', 'null', 'malformed'])
def test_current_blacklist_policy_unavailable_fails_closed(problem):
    async def scenario():
        f = fixture()
        await seed_record(f, opponent_blacklisted=True, opponent_active_fwa=False)
        if problem == 'read_failed':
            f.db.fwa_blacklist.find_one = AsyncMock(side_effect=RuntimeError('fixture unavailable'))
        elif problem == 'missing':
            f.db.fwa_blacklist.rows.clear()
        else:
            f.db.fwa_blacklist.rows['8GG8']['classification'] = None if problem == 'null' else ['FWA Blacklisted']
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert all(c.kwargs['channel'] != 222 for c in f.rest.create_message.call_args_list)
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert row['state'] == 'open' and row['reason'] != 'Mismatch'
        assert f.db.fwa_points.rows[CLAN.lstrip('#')]['opponent_blacklisted'] is True
    asyncio.run(scenario())


def test_nonblacklisted_negative_active_fwa_remains_mismatch():
    async def scenario():
        f = fixture()
        await seed_record(f, opponent_blacklisted=False, opponent_active_fwa=False)
        lookup = AsyncMock(wraps=f.db.fwa_blacklist.find_one)
        f.db.fwa_blacklist.find_one = lookup
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert (await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN))['reason'] == 'Mismatch'
        lookup.assert_not_awaited()
    asyncio.run(scenario())


@pytest.mark.parametrize('known', [True, False, MISSING])
def test_unconfirmed_blacklisted_outcome_still_reports_mismatch(known):
    async def scenario():
        f = fixture()
        await seed_record(f, opponent_blacklisted=False, opponent_active_fwa=False,
                          our_outcome='blacklisted')
        record = f.db.fwa_points.rows[CLAN.lstrip('#')]
        if known is MISSING:
            record.pop('opponent_blacklist_known')
        else:
            record['opponent_blacklist_known'] = known
        lookup = AsyncMock(wraps=f.db.fwa_blacklist.find_one)
        f.db.fwa_blacklist.find_one = lookup
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert all(c.kwargs['channel'] != 222 for c in f.rest.create_message.call_args_list)
        assert (await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN))['reason'] == 'Mismatch'
        lookup.assert_not_awaited()
    asyncio.run(scenario())


def test_reps_label_external_text_is_escaped_by_existing_renderer():
    async def scenario():
        f = fixture()
        await seed_record(f, opponent_blacklisted=True)
        label = '**custom** <@123456789012345678> @everyone'
        f.db.fwa_blacklist.rows['8GG8']['classification'] = label
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert row['reason'] == 'Blacklist: ' + label
        summary = next(call.kwargs for call in f.rest.create_message.call_args_list if 'components' in call.kwargs)
        rendered = str([c.build() for c in summary['components']])
        assert '**custom**' not in rendered and '<@123456789012345678>' not in rendered
        assert f.rest.create_message.call_args.kwargs['user_mentions'] is False
    asyncio.run(scenario())


def test_policy_read_uses_sanitized_tag_and_preserves_data():
    async def scenario():
        f = fixture()
        f.db.fwa_blacklist.rows['8GG8'] = {'_id': '8GG8', 'classification': 'Cross-League Blacklisted'}
        before = deepcopy(f.db.fwa_blacklist.rows)
        assert await auto_post_policy(f.db, '#8gg8') == (True, None)
        assert await auto_post_policy(f.db, '#PYY') == (False, None)
        assert f.db.fwa_blacklist.rows == before
    asyncio.run(scenario())


@pytest.mark.parametrize('case', ['stale', 'failed', 'claimed', 'unknown_blacklist', 'legacy_negative', 'unconfirmed_outcome'])
def test_classification_does_not_relax_other_delivery_gates(case):
    async def scenario():
        f = fixture()
        bound = await seed_record(f, opponent_blacklisted=True, opponent_active_fwa=False, our_outcome='unknown')
        record = f.db.fwa_points.rows[CLAN.lstrip('#')]
        if case == 'stale':
            record['coc_war_key'] = 'prior-war'
        elif case == 'failed':
            record.update(status='failed', current_war_state='active')
        elif case == 'claimed':
            await WarPlanAutomationStore(f.db).claim(GUILD, bound, 'blacklisted', 99)
        else:
            record.update(opponent_blacklisted=False, opponent_active_fwa=True, our_outcome='win')
            if case == 'unknown_blacklist':
                record['opponent_blacklist_known'] = False
            elif case == 'legacy_negative':
                record.pop('opponent_blacklist_known')
            else:
                record['our_outcome'] = 'blacklisted'
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert all(c.kwargs['channel'] != 222 for c in f.rest.create_message.call_args_list)
        row = await WarPlanAutomationStore(f.db).row(GUILD, cycle_key(record, bound), CLAN)
        if case in ('stale', 'failed'):
            # Passive not-caught-up observations wait for a sync anchor. Only
            # an explicit monitor failure event opens Page not updated.
            assert row is None and not f.db.fwa_war_plan_alerts.rows
            if case == 'failed':
                store = WarPlanAutomationStore(f.db)
                await store.add_row(GUILD, '8', {**bound, 'clan_tag': '#PPY'},
                    name='Sync anchor', opponent='Enemy', reason='Unknown')
                await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
                row = await store.row(GUILD, '8', CLAN)
                assert row['state'] == 'waiting' and row['reason'] == 'Waiting for points'
                assert not f.db.fwa_war_plans.rows
                assert all(c.kwargs['channel'] != 222 for c in f.rest.create_message.call_args_list)
            return
        assert row['reason'] == ('Page not updated' if case == 'stale' else delivery.UNKNOWN if case == 'claimed' else 'Unknown')
    asyncio.run(scenario())
