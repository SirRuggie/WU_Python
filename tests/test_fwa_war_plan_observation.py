"""302 regressions: isolated current-war failures, publication and battle day."""
import asyncio
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import hikari
import pytest

from extensions import fwa_war_plan_delivery as delivery
from extensions.tasks import fwa_points_monitor as monitor
from tests.test_fwa_war_plan_automation import CLAN, binding, fixture, post, run, seed_record, clan_sends, summary_sends
from utils.fwa_war_plan_auto import WarPlanAutomationStore, binding_key, war_token
from utils.fwa_war_plan_service import GUILD


@pytest.mark.parametrize('message', sorted(delivery.OBSERVATION_APPLICATION_MESSAGES))
def test_owned_application_error_literals_keep_exact_diagnostic(message):
    assert delivery.observation_reason(ValueError(message)) == message


@pytest.mark.parametrize('message', [
    'Current war data not available. https://secret.example/?token=DO_NOT_LOG_THIS',
    'DO_NOT_LOG_THIS\n@everyone',
    'Custom provider description',
])
def test_untrusted_exception_text_uses_actionable_stable_category(message):
    assert delivery.observation_reason(ValueError(message)) == (
        'ValueError: observation failed; check upstream availability')
    assert 'DO_NOT_LOG_THIS' not in delivery.observation_reason(RuntimeError(message))


@pytest.mark.parametrize('stored_tag', [CLAN, CLAN.lstrip('#')])
@pytest.mark.parametrize('outcome', ['win', 'lose', 'blacklisted'])
def test_hash_display_name_binds_and_posts_using_authoritative_tag(stored_tag, outcome):
    async def scenario():
        f = fixture()
        b = await seed_record(f, our_outcome=outcome,
                              opponent_blacklisted=outcome == 'blacklisted')
        f.clan['tag'] = stored_tag
        f.war.opponent.name = '# Enemy @everyone'
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len(f.db.fwa_war_plans.rows) == 1
        receipt = next(iter(f.db.fwa_war_plans.rows.values()))
        assert receipt['opponent_name'] == '# Enemy @everyone'
        assert receipt['opponent_tag'] == b['opponent_tag']
        assert clan_sends(f)[0]['role_mentions'] == [111]
        assert clan_sends(f)[0]['mentions_everyone'] is False
        if outcome == 'blacklisted':
            assert len(f.db.fwa_blacklist.rows) == 1
        # A captured name still cannot bypass a changed opponent/time.
        old = receipt.copy()
        f.war.preparation_start_time.time += timedelta(hours=1)
        with pytest.raises(ValueError, match='changed'):
            await post(f, expected=old, opponent=old['opponent_name'])
        assert len(clan_sends(f)) == 1 and len(summary_sends(f)) == 1
    run(scenario())


def test_watch_only_extra_is_quiet():
    async def scenario():
        f = fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, '#PPPP')
        assert not f.rest.create_message.called and not f.coc.get_clan_war.called
        assert not f.db.fwa_war_plan_alerts.rows
    run(scenario())


def test_unbound_row_and_log_once_per_actual_war_and_reason(capsys):
    async def scenario():
        f = fixture(); b = await seed_record(f)
        f.war.end_time.time = f.war.preparation_start_time.time
        for _ in range(10):
            await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        row = await store.row(GUILD, '8', CLAN)
        assert row['reason'].startswith('Check failed: Current war data not available')
        assert row['war_key'] == binding_key(b) and not row['binding']['bound']
        payload = str([c.build() for c in delivery.alert_components(await store.cycle(GUILD, '8'))])
        assert 'fwa_plan_open:' not in payload
        assert not (await store.claim_row(GUILD, '8', CLAN, war_token(b), 12))[1]
        assert len(summary_sends(f)) == 1 and f.rest.create_message.await_count == 2
        assert f.rest.edit_message.await_count == 0
        # A recovered binding replaces the disabled row and can be handled.
        f.war.end_time.time += timedelta(days=2)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len(f.db.fwa_war_plans.rows) == 1
    run(scenario())
    log = capsys.readouterr().out
    assert log.count(CLAN) == 1 and 'War plan unclear' in log


def test_hook_logs_unreadable_war_once_across_restart(monkeypatch, capsys):
    async def scenario():
        f = fixture(); b = await seed_record(f)
        monkeypatch.setattr(monitor, 'mongo_client', f.db)
        monkeypatch.setattr(monitor, 'coc_client', f.coc)
        monkeypatch.setattr(monitor, 'bot_instance', SimpleNamespace(rest=f.rest, get_me=lambda: SimpleNamespace(id=99)))
        f.coc.get_clan_war.side_effect = TimeoutError('upstream')
        for _ in range(3):
            await monitor.deliver_war_plan_observation(CLAN, expected_key=binding_key(b))
            monkeypatch.setattr(delivery, '_publish_locks', {})
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert 'TimeoutError' in row['reason'] and not row['binding']['bound']
    run(scenario())
    log = capsys.readouterr().out
    assert log.count(CLAN) == 1 and 'TimeoutError' in log


@pytest.mark.parametrize('broken', ['mongo', 'publication'])
def test_hook_reporting_failure_never_escapes_or_changes_stored_verdict(monkeypatch, capsys, broken):
    async def scenario():
        f = fixture(); b = await seed_record(f, our_outcome='unknown')
        monkeypatch.setattr(delivery, '_unidentified_failures', {})
        original_record = deepcopy(f.db.fwa_points.rows[CLAN.lstrip('#')])
        monkeypatch.setattr(monitor, 'mongo_client', f.db)
        monkeypatch.setattr(monitor, 'coc_client', f.coc)
        monkeypatch.setattr(monitor, 'bot_instance', SimpleNamespace(rest=f.rest, get_me=lambda: SimpleNamespace(id=99)))
        secret = 'https://private.example/?token=DO_NOT_LOG_THIS'
        if broken == 'mongo':
            f.db.clans.find_one = AsyncMock(side_effect=RuntimeError(secret))
        else:
            # Both initial observation and its diagnostic publication fail.
            monkeypatch.setattr(delivery, 'publish_alert', AsyncMock(side_effect=RuntimeError(secret)))
        for _ in range(3):
            await monitor.deliver_war_plan_observation(CLAN, expected_key=binding_key(b))
        assert f.db.fwa_points.rows[CLAN.lstrip('#')] == original_record
        assert not f.db.fwa_war_plans.rows
    run(scenario())
    log = capsys.readouterr().out
    assert log.count('diagnostic unavailable') == 1
    assert 'RuntimeError' in log and 'DO_NOT_LOG_THIS' not in log and 'private.example' not in log


def test_upstream_exception_message_is_not_copied_into_diagnostics(capsys):
    async def scenario():
        f = fixture(); await seed_record(f)
        f.coc.get_clan_war.side_effect = TimeoutError('https://private.example/?secret=DO_NOT_LOG_THIS\n@everyone')
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert 'request timed out' in row['reason']
        assert 'DO_NOT_LOG_THIS' not in row['reason'] and 'private.example' not in row['reason']
    run(scenario())
    log = capsys.readouterr().out
    assert 'DO_NOT_LOG_THIS' not in log and '@everyone' not in log


@pytest.mark.parametrize('stored_state', ['active', 'notInWar', None])
def test_detector_unavailable_lookup_reports_known_active_war_without_retry(monkeypatch, stored_state):
    async def scenario():
        f = fixture(); b = await seed_record(f)
        f.coc.get_clan_war.reset_mock()
        record = f.db.fwa_points.rows[CLAN.lstrip('#')]
        record['current_war_state'] = stored_state
        before = deepcopy(record)
        monkeypatch.setattr(monitor, 'mongo_client', f.db)
        monkeypatch.setattr(monitor, 'coc_client', f.coc)
        monkeypatch.setattr(monitor, 'bot_instance', SimpleNamespace(rest=f.rest, get_me=lambda: SimpleNamespace(id=99)))
        monkeypatch.setattr(monitor, 'load_config', AsyncMock(return_value={'enabled': True}))
        monkeypatch.setattr(monitor, 'effective_watch_list', AsyncMock(return_value=[{'tag': CLAN}]))
        lookup = AsyncMock(return_value=None)
        monkeypatch.setattr(monitor, 'get_current_war_info', lookup)
        monkeypatch.setattr(monitor, 'request_points_board_publish', lambda: None)
        async def stop(_):
            raise asyncio.CancelledError()
        monkeypatch.setattr(monitor.asyncio, 'sleep', stop)
        with pytest.raises(asyncio.CancelledError):
            await monitor.detector_loop()
        lookup.assert_awaited_once()
        assert not f.coc.get_clan_war.called
        assert f.db.fwa_points.rows[CLAN.lstrip('#')] == before
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        if stored_state == 'active':
            assert row['war_key'] == binding_key(b)
            assert 'Check failed: Current war unreadable' in row['reason']
            assert not row['binding']['bound']
        else:
            assert row is None and not f.rest.create_message.called
    run(scenario())


def test_missing_any_war_identity_logs_without_inventing_row(capsys):
    async def scenario():
        f = fixture(); f.coc.get_clan_war.side_effect = TimeoutError()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plan_alerts.rows and not f.rest.create_message.called
    run(scenario())
    assert 'war unavailable' in capsys.readouterr().out


def test_ten_unchanged_passes_zero_edits_one_rendered_change_one_edit():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        for i in range(10):
            await store.add_row(GUILD, '8', {**b, 'clan_tag': f'#P{i}'}, name=f'Clan {i}', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        f.rest.edit_message.reset_mock()
        for _ in range(10):
            await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == 0
        # Hidden page changes do not alter the rendered message.
        await store.add_row(GUILD, '8', {**b, 'clan_tag': '#P9'}, name='Hidden changed', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == 0
        await store.add_row(GUILD, '8', {**b, 'clan_tag': '#P0'}, name='Visible changed', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == 1
        await store.change(GUILD, '8', lambda d: {**d, 'page': 1})
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == 2
    run(scenario())


def test_maximum_edits_refusal_releases_owner_retries_only_real_change(capsys):
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        f.rest.edit_message.reset_mock()
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Mismatch')
        f.rest.edit_message.side_effect = hikari.BadRequestError('fixture', {}, b'', 'Maximum number of edits')
        for _ in range(10):
            await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == 1
        assert not (await store.cycle(GUILD, '8')).get('publication_owner')
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Battle day started')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == 2
    run(scenario())
    assert capsys.readouterr().out.count('Maximum number of edits') == 2


@pytest.mark.parametrize('outcome', ['win', 'lose', 'blacklisted', 'unknown', 'mismatch'])
def test_battle_day_known_only_posts_and_pings_once(outcome):
    async def scenario():
        f = fixture(); await seed_record(f, our_outcome=outcome,
            opponent_active_fwa=outcome != 'mismatch',
            opponent_blacklisted=outcome == 'blacklisted')
        f.war.state = 'inWar'
        await asyncio.gather(*(delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True) for _ in range(2)))
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        calls = [c.kwargs for c in f.rest.create_message.call_args_list]
        assert sum('Post it ASAP.' in c.get('content', '') for c in calls) == 1
        assert sum(c['channel'] == 222 for c in calls) == int(outcome in ('win', 'lose', 'blacklisted'))
        if outcome in ('unknown', 'mismatch'):
            assert (await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN))['reason'] == 'Battle day started'
    run(scenario())


def test_battle_day_existing_receipt_no_ping_or_post():
    async def scenario():
        f = fixture(); await seed_record(f); await post(f)
        f.rest.create_message.reset_mock(); f.war.state = 'inWar'
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        assert len(summary_sends(f)) == 1
        assert all('content' not in call.kwargs for call in f.rest.create_message.call_args_list)
    run(scenario())


def test_six_family_clans_keep_automatic_happy_path():
    async def scenario():
        f = fixture(); wars = {}
        for i in range(6):
            tag = f'#PP{i}Y'
            clan = {**f.clan, '_id': str(i), 'tag': tag}
            f.db.clans.rows[str(i)] = clan
            war = deepcopy(f.war); war.clan.tag = tag; wars[tag] = war
            b = await binding(f)
            f.db.fwa_points.rows[tag.lstrip('#')] = {'_id': tag.lstrip('#'), 'status': 'caught_up',
                'coc_war_key': binding_key(b), 'current_war_key': binding_key(b),
                'our_outcome': 'lose', 'opponent_active_fwa': True,
                'opponent_blacklisted': False, 'opponent_blacklist_known': True}
        f.db.fwa_points.rows['config'] = {'_id': 'config', 'auto_post_enabled': True}
        f.coc.get_clan_war.side_effect = lambda tag: wars[tag]
        for tag in wars:
            await delivery.observe(f.db, f.coc, f.rest, 99, tag)
        assert len(f.db.fwa_war_plans.rows) == 6
        assert len(clan_sends(f)) == 6 and len(summary_sends(f)) == 1
        cycle = next(iter(f.db.fwa_war_plan_alerts.rows.values()))
        assert len(cycle['rows']) == 6
        assert all(row['state'] == 'handled' for row in cycle['rows'].values())
    run(scenario())


def test_retired_external_watch_clan_cannot_read_war_or_auto_post():
    async def scenario():
        f = fixture()
        f.db.clans.find_one = AsyncMock(return_value={'tag': '#P2Y', 'type': 'Tactical', 'name': 'Former extra'})
        f.coc.get_clan_war = AsyncMock()
        with pytest.raises(delivery.WatchOnlyClan):
            await delivery.current(f.db, f.coc, '#P2Y')
        f.coc.get_clan_war.assert_not_awaited()
        f.rest.create_message.assert_not_awaited()
    run(scenario())
