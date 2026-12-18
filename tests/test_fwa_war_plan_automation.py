"""Offline FWA plan automation: durable races, private controls and payloads."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import hikari
from bson import BSON
import pytest

from extensions import fwa_war_plan_delivery as delivery
from extensions.tasks import fwa_points_monitor as monitor
from utils.fwa_war_plan_auto import WarPlanAutomationStore, binding_key, cycle_key, war_token
from utils.fwa_war_plan_service import GUILD, REP_CHANNEL, REP_ROLE, WarPlanPostingService
from utils.fwa_war_plan_store import WarPlanStore, capture_binding
from tests.test_strike_ux_backend import Collection as BaseCollection, Cursor as BaseCursor, matches

def bson_roundtrip(value):
    return BSON.encode(value).decode()


class Cursor(BaseCursor):
    def collation(self, options):
        self.numeric_ordering = options.get('numericOrdering') is True
        return self

    def sort(self, keys, direction=None):
        if keys == 'cycle' and getattr(self, 'numeric_ordering', False):
            self.rows.sort(key=lambda row: int(row['cycle']), reverse=direction < 0)
            return self
        return super().sort(keys, direction)


class Collection(BaseCollection):
    # Real Mongo's default BSON decoding returns naive UTC dates. All query and
    # document dates cross that wire boundary, including persisted button state.
    async def find_one(self, query, projection=None):
        return await super().find_one(bson_roundtrip(query), projection)

    def find(self, query, projection=None):
        query = bson_roundtrip(query)
        result = []
        for row in self.rows.values():
            flattened = dict(row)
            for key in query:
                if '.' in key:
                    value, present = row, True
                    for part in key.split('.'):
                        if not isinstance(value, dict) or part not in value:
                            present = False
                            break
                        value = value[part]
                    if present:
                        flattened[key] = value
            if matches(flattened, query):
                result.append(row)
        return Cursor(result)

    async def insert_one(self, row):
        return await super().insert_one(bson_roundtrip(row))

    async def update_one(self, query, update, upsert=False):
        query, update = bson_roundtrip(query), bson_roundtrip(update)
        result = await super().update_one(query, update, upsert=upsert)
        if result.matched_count:
            for key, amount in update.get('$inc', {}).items():
                self.rows[query['_id']][key] = self.rows[query['_id']].get(key, 0) + amount
        return result


CLAN = '#2UVGQU9'


def run(coroutine):
    return asyncio.run(coroutine)


def fixture():
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=1)
    war = SimpleNamespace(state='preparation', clan=SimpleNamespace(tag=CLAN),
        opponent=SimpleNamespace(tag='#8GG8', name='Enemy'),
        preparation_start_time=SimpleNamespace(time=start),
        end_time=SimpleNamespace(time=start + timedelta(days=2)))
    clan = {'_id': 'clan', 'tag': CLAN, 'name': 'Fixture Clan', 'type': 'FWA',
            'role_id': 111, 'announcement_id': 222, 'guild_id': GUILD}
    db = SimpleNamespace(**{name: Collection() for name in ('clans', 'bot_config',
        'fwa_war_plans', 'fwa_war_plan_auto', 'fwa_war_plan_alerts', 'fwa_points',
        'fwa_blacklist', 'component_state', 'button_store')})
    setting_collections = {}
    db.bot_config.database = SimpleNamespace(get_collection=lambda name, **kwargs:
        setting_collections.setdefault(name, Collection()))
    db.clans.rows['clan'] = clan
    db.fwa_war_plans.create_index = AsyncMock()
    coc = SimpleNamespace(get_clan_war=AsyncMock(return_value=war))
    index = iter(range(1000, 1100))
    rest = SimpleNamespace(create_message=AsyncMock(side_effect=lambda **_: SimpleNamespace(id=next(index))),
        edit_message=AsyncMock(), fetch_channel=AsyncMock(return_value=SimpleNamespace(guild_id=GUILD)))
    return SimpleNamespace(db=db, war=war, clan=clan, coc=coc, rest=rest)


async def binding(f):
    return await capture_binding(f.coc, CLAN, 'Enemy')


async def seed_record(f, **changes):
    bound = await binding(f)
    f.db.fwa_points.rows['config'] = {'_id': 'config', 'auto_post_enabled': True}
    record = {'_id': CLAN.lstrip('#'), 'coc_war_key': binding_key(bound),
              'current_war_key': binding_key(bound), 'status': 'caught_up',
              'our_outcome': 'win', 'opponent_active_fwa': True, 'sync_number': 8,
              'opponent_blacklisted': False, 'opponent_blacklist_known': True}
    record.update(changes)
    f.db.fwa_points.rows[record['_id']] = record
    if record.get('opponent_blacklisted') is True:
        f.db.fwa_blacklist.rows['8GG8'] = {'_id': '8GG8', 'name': 'Enemy', 'source': 'manual'}
    return bound


async def post(f, **overrides):
    options = dict(guild=GUILD, clan=f.clan, opponent='Enemy', outcome='win',
        actor=12, actor_name='Fixture Rep', expected=await binding(f))
    options.update(overrides)
    return await WarPlanPostingService(f.db, f.coc, f.rest.create_message, delivery.decorate).post(**options)


def summary_sends(f):
    return [call.kwargs for call in f.rest.create_message.call_args_list
            if call.kwargs['channel'] == REP_CHANNEL and 'components' in call.kwargs]


def clan_sends(f):
    return [call.kwargs for call in f.rest.create_message.call_args_list
            if call.kwargs['channel'] == 222]


@pytest.mark.parametrize('outcome', ['win', 'lose', 'blacklisted'])
def test_auto_maps_and_restart_receipt_blocks(outcome):
    async def scenario():
        f = fixture()
        await seed_record(f, our_outcome=outcome if outcome != 'blacklisted' else 'unknown',
                          opponent_blacklisted=outcome == 'blacklisted')
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len(clan_sends(f)) == 1 and len(summary_sends(f)) == 1
        receipt = next(iter(f.db.fwa_war_plans.rows.values()))
        assert receipt['outcome'] == outcome and receipt['automatic']
        assert receipt['actor_id'] == 99 and receipt['actor_name'] == 'Auto'
        sent = clan_sends(f)[0]
        assert sent['role_mentions'] == [111]
        assert sent['user_mentions'] is False and sent['mentions_everyone'] is False
        assert 'fwa_plan_missed:' in str([c.build() for c in sent['components']])
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len(clan_sends(f)) == 1 and len(summary_sends(f)) == 1
        assert len(f.db.fwa_blacklist.rows) == (1 if outcome == 'blacklisted' else 0)
    run(scenario())


@pytest.mark.parametrize('case', ['off', 'unknown', 'mismatch', 'stale', 'failed', 'claimed'])
def test_auto_never_posts_unsafe_verdict(case):
    async def scenario():
        f = fixture()
        b = await seed_record(f)
        record = f.db.fwa_points.rows[CLAN.lstrip('#')]
        if case == 'off': f.db.fwa_points.rows['config']['auto_post_enabled'] = False
        if case == 'unknown': record['our_outcome'] = 'unknown'
        if case == 'mismatch': record['opponent_active_fwa'] = False
        if case == 'stale': record['coc_war_key'] = 'old-war'
        if case == 'failed': record.update(status='failed', last_attempt_war_key=binding_key(b))
        if case == 'claimed':
            await WarPlanAutomationStore(f.db).claim(GUILD, b, 'win', 99)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, failure=case == 'failed')
        sends = [c.kwargs for c in f.rest.create_message.call_args_list]
        assert not any(s['channel'] == 222 for s in sends)
        assert not f.db.fwa_war_plans.rows
        assert len(f.db.fwa_war_plan_alerts.rows) == (0 if case == 'stale' else 1)
        if case == 'claimed':
            assert 'Status unknown' in str([c.build() for c in sends[0]['components']])
    run(scenario())


@pytest.mark.parametrize('failure', ['send', 'receipt', 'blacklist'])
def test_ambiguous_and_partial_never_retry(failure):
    async def scenario():
        f = fixture()
        if failure == 'send': f.rest.create_message.side_effect = TimeoutError('accepted then timeout')
        if failure == 'receipt': f.db.fwa_war_plans.insert_one = AsyncMock(side_effect=RuntimeError())
        if failure == 'blacklist': f.db.fwa_blacklist.update_one = AsyncMock(side_effect=RuntimeError())
        result = await post(f, outcome='blacklisted')
        assert result.state == ('partial' if failure == 'blacklist' else 'unknown')
        # New service instance models restart, no transient lock carried over.
        again = await post(f, outcome='blacklisted')
        assert again.state in ('blocked', 'existing')
        assert f.rest.create_message.await_count == 1
    run(scenario())


def test_shared_gate_two_paths_and_explicit_correction():
    async def scenario():
        f = fixture(); await seed_record(f)
        first, second = await asyncio.gather(post(f), post(f, automatic=True))
        assert sorted([first.state, second.state]) in (['blocked', 'sent'], ['existing', 'sent'])
        assert f.rest.create_message.await_count == 1
        receipt = next(iter(f.db.fwa_war_plans.rows.values()))
        result = await post(f, outcome='lose', correction=receipt['message_id'])
        assert result.state == 'sent' and len(f.db.fwa_war_plans.rows) == 2
        # Stale confirmation cannot claim a third send.
        assert (await post(f, outcome='mismatch', correction=receipt['message_id'])).state == 'existing'
        assert f.rest.create_message.await_count == 2
        b = await binding(f)
        outcome, _ = await WarPlanStore(f.db).outcome(GUILD, {'clan_tag': CLAN,
            'opponent_tag': b['opponent_tag'], 'end_time': b['war_end']})
        assert outcome == 'lose'
    run(scenario())


def test_stale_callback_never_binds_next_war():
    async def scenario():
        f = fixture(); expected = await binding(f)
        f.war.preparation_start_time.time += timedelta(days=2)
        f.war.end_time.time += timedelta(days=2)
        with pytest.raises(ValueError, match='changed'):
            await post(f, expected=expected)
        assert not f.db.fwa_war_plan_auto.rows and not f.rest.create_message.called
    run(scenario())


def test_alert_create_edit_handle_and_404_recreate():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Clan *one* @everyone', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        first = summary_sends(f)[0]
        assert first['role_mentions'] is False
        assert '\\*one\\*' in first['components'][0].components[1].components[0].content
        b2 = {**b, 'clan_tag': '#PYY'}
        await store.add_row(GUILD, '8', b2, name='Second', opponent='Enemy', reason='Mismatch')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert len(summary_sends(f)) == 1 and f.rest.create_message.await_count == 2
        assert f.rest.edit_message.call_args.kwargs['role_mentions'] is False
        for clan in (CLAN, '#PYY'):
            await store.handled(GUILD, '8', clan, 12, 'Fixture Rep', 'win', confirmed=True, expected_war=war_token(b))
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert 'All plans posted' in str([c.build() for c in f.rest.edit_message.call_args.kwargs['components']])
        f.rest.edit_message.side_effect = hikari.NotFoundError('fixture', {}, b'', 'gone')
        await store.change(GUILD, '8', lambda d: {**d, 'page': 1, 'rows': {}})
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert len(summary_sends(f)) == 2 and f.rest.create_message.await_count == 3
        assert f.rest.create_message.call_args.kwargs['role_mentions'] is False
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert len(summary_sends(f)) == 2 and f.rest.create_message.await_count == 3
    run(scenario())


def test_battle_day_ping_once_even_restart_and_no_clan_send():
    async def scenario():
        f = fixture(); await seed_record(f, our_outcome='unknown'); f.war.state = 'inWar'
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        sends = [c.kwargs for c in f.rest.create_message.call_args_list]
        assert len(sends) == 3 and all(s['channel'] == REP_CHANNEL for s in sends)
        assert 'Post it ASAP.' in sends[0]['content']
        await post(f)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        assert f.rest.create_message.await_count == 4
    run(scenario())


def context(f, *, role=True, custom_id=''):
    member = SimpleNamespace(role_ids=[REP_ROLE] if role else [], display_name='Fixture Rep')
    interaction = SimpleNamespace(guild_id=GUILD, id=123, custom_id=custom_id, member=member,
        app=SimpleNamespace(rest=f.rest), execute=AsyncMock(), message=SimpleNamespace(id=77, channel_id=REP_CHANNEL))
    return SimpleNamespace(interaction=interaction, member=member, user=SimpleNamespace(id=12),
        defer=AsyncMock(), respond=AsyncMock())


def test_picker_race_one_post_and_role_recheck():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Fixture Clan', opponent='Enemy', reason='Unknown')
        payload = f'8|{CLAN.lstrip("#")}|{war_token(b)}|win'
        no = context(f, role=False)
        await delivery.choose_plan(no, payload, mongo=f.db, coc_client=f.coc)
        assert not f.rest.create_message.called
        a, c = context(f), context(f)
        await asyncio.gather(delivery.choose_plan(a, payload, mongo=f.db, coc_client=f.coc),
                             delivery.choose_plan(c, payload, mongo=f.db, coc_client=f.coc))
        assert len(f.db.fwa_war_plans.rows) == 1
        clan_sends = [x for x in f.rest.create_message.call_args_list if x.kwargs['channel'] == 222]
        assert len(clan_sends) == 1
        assert (await store.row(GUILD, '8', CLAN))['state'] == 'handled'
        for ctx in (a, c, no):
            assert ctx.interaction.execute.call_args.kwargs['flags'] == hikari.MessageFlag.EPHEMERAL
            assert ctx.interaction.execute.call_args.kwargs['role_mentions'] is False
            assert not ctx.respond.called
    run(scenario())


def test_auto_switch_revision_conflict_and_off_default():
    async def scenario():
        f = fixture(); f.db.fwa_points.rows['config'] = {'_id': 'config', 'enabled': True}
        assert (await monitor.load_config(f.db))['auto_post_enabled'] is False
        await monitor.set_auto_post_enabled(f.db, True, expected_config={})
        with pytest.raises(ValueError, match='changed'):
            await monitor.set_auto_post_enabled(f.db, False, expected_config={})
        assert f.db.fwa_points.rows['config']['auto_post_enabled'] is True
    run(scenario())


@pytest.mark.parametrize('variant', ['win', 'lose', 'blacklisted', 'mismatch'])
def test_native_button_and_footer_and_copy_defaults(variant):
    from utils import fwa_war_content
    from hikari.impl import MediaGalleryComponentBuilder as Media, SeparatorComponentBuilder as Separator
    f = fixture(); b = run(binding(f))
    native, copy = fwa_war_content.render_template(fwa_war_content.default_template(variant),
        opponent='Enemy', author='Fixture Rep', clan_role_id=111, fwa_rep_role_id=REP_ROLE)
    rendered = delivery.decorate(native, b)
    assert rendered[0].components[-1].components[0].label == 'Missed last war'
    parts = rendered[0].components
    assert all(not isinstance(parts[i + 1], Separator) for i, part in enumerate(parts[:-1]) if isinstance(part, Media))
    if variant in ('win', 'lose'):
        assert 'Option 3' not in str([c.build() for c in rendered])
        assert 'Wait until 8 hours remain.' in copy
        assert 'Missed last war bases.' in copy


def test_old_picker_completion_cannot_handle_replacement_war():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Unknown')
        doc, won = await store.claim_row(GUILD, '8', CLAN, war_token(b), 12)
        assert won
        claim = doc['rows'][CLAN.lstrip('#')]['claim_token']
        next_war = {**b, 'preparation_start': b['preparation_start'] + timedelta(days=2),
                    'war_end': b['war_end'] + timedelta(days=2)}
        await store.add_row(GUILD, '8', next_war, name='Clan', opponent='New enemy', reason='Unknown')
        await store.handled(GUILD, '8', CLAN, 12, 'Old rep', 'win', confirmed=True,
                            expected_war=war_token(b), claim_token=claim)
        row = await store.row(GUILD, '8', CLAN)
        assert row['state'] == 'open' and row['opponent'] == 'New enemy'
    run(scenario())


def test_battle_ping_does_not_repeat_when_sync_cycle_changes():
    async def scenario():
        f = fixture(); await seed_record(f); f.war.state = 'inWar'
        f.db.fwa_points.rows[CLAN.lstrip('#')].pop('sync_number')
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        f.db.fwa_points.rows[CLAN.lstrip('#')]['sync_number'] = 12
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        pings = [c for c in f.rest.create_message.call_args_list if 'Post it ASAP.' in c.kwargs.get('content', '')]
        assert len(pings) == 1
    run(scenario())


def test_failure_and_unknown_reason_win_over_stale_mismatch():
    async def scenario():
        f = fixture(); b = await seed_record(f, opponent_active_fwa=False, status='failed')
        f.db.fwa_points.rows[CLAN.lstrip('#')]['last_attempt_war_key'] = binding_key(b)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, failure=True)
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert row['reason'] == 'Page not updated'
        await WarPlanAutomationStore(f.db).claim(GUILD, b, 'win', 99)
        f.db.fwa_points.rows[CLAN.lstrip('#')]['status'] = 'caught_up'
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert row['reason'] == delivery.UNKNOWN
    run(scenario())


def test_publication_durable_owner_blocks_second_process_and_republishes_new_rows(monkeypatch):
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='First', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        entered, release = asyncio.Event(), asyncio.Event()
        async def delayed(*args, **kwargs):
            entered.set(); await release.wait()
        f.rest.edit_message.side_effect = delayed
        await store.add_row(GUILD, '8', b, name='First changed', opponent='Enemy', reason='Unknown')
        task = asyncio.create_task(delivery.publish_alert(f.db, f.rest, GUILD, '8'))
        await entered.wait()
        # A fresh in-process lock map models another process. Durable owner wins.
        monkeypatch.setattr(delivery, '_publish_locks', {})
        await store.add_row(GUILD, '8', {**b, 'clan_tag': '#PYY'}, name='Second', opponent='Enemy', reason='Mismatch')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == 1  # one stalled edit; summary create is final
        release.set(); await task
        assert f.rest.edit_message.await_count == 2
        assert 'Second' in str([c.build() for c in f.rest.edit_message.call_args.kwargs['components']])
        assert not (await store.cycle(GUILD, '8')).get('publication_owner')
    run(scenario())


def test_uncertain_alert_edit_retains_owner_never_retries():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='First', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        f.rest.edit_message.side_effect = TimeoutError('could still land')
        await store.add_row(GUILD, '8', b, name='First changed', opponent='Enemy', reason='Unknown')
        with pytest.raises(TimeoutError):
            await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        count = f.rest.edit_message.await_count
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert f.rest.edit_message.await_count == count
        assert (await store.cycle(GUILD, '8'))['publication_owner']
    run(scenario())


def test_many_alert_rows_page_in_one_message_under_component_limit():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        for number in range(25):
            await store.add_row(GUILD, '8', {**b, 'clan_tag': f'#P{number}'}, name=f'Clan {number}', opponent='Enemy', reason='Unknown')
        def count(node):
            return 1 + sum(count(n) for n in node.get('components', [])) + (count(node['accessory']) if 'accessory' in node else 0)
        for page in range(3):
            doc, _ = await store.change(GUILD, '8', lambda d: {**d, 'page': page})
            payload = delivery.alert_components(doc)[0].build()
            if isinstance(payload, tuple): payload = payload[0]
            assert count(payload) <= 40
            assert f'Clan {page * 9}' in str(payload)
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        assert len(summary_sends(f)) == 1 and f.rest.create_message.await_count == 2
    run(scenario())


def test_partial_blacklist_explicit_post_again_is_allowed():
    async def scenario():
        f = fixture(); f.db.fwa_blacklist.update_one = AsyncMock(side_effect=RuntimeError())
        partial = await post(f, outcome='blacklisted')
        assert partial.state == 'partial'
        corrected = await post(f, outcome='win', correction=partial.message_id)
        assert corrected.state == 'sent' and f.rest.create_message.await_count == 2
    run(scenario())


def test_dispatch_private_picker_never_edits_public_message(monkeypatch):
    from dataclasses import replace
    from extensions import components
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Unknown')
        payload = f'8|{CLAN.lstrip("#")}|{war_token(b)}'
        ctx = context(f, custom_id='fwa_plan_open:' + payload)
        action = components.registered_functions['fwa_plan_open']
        original = action.fn.__wrapped__._func
        async def invoke(**kwargs):
            return await original(mongo=f.db, **kwargs)
        monkeypatch.setitem(components.registered_functions, 'fwa_plan_open', replace(action, fn=invoke))
        await components._dispatch(ctx, f.db)
        ctx.defer.assert_awaited_once_with(edit=True)
        assert not ctx.respond.called and not f.rest.edit_message.called
        assert ctx.interaction.execute.call_args.kwargs['flags'] == hikari.MessageFlag.EPHEMERAL
        assert 'Select the war outcome.' in str([c.build() for c in ctx.interaction.execute.call_args.kwargs['components']])
        # Expired acknowledgement never sends private picker data by public REST.
        ctx = context(f, custom_id='fwa_plan_open:' + payload)
        ctx.defer.side_effect = hikari.NotFoundError('fixture', {}, b'', 'expired')
        ctx.interaction.execute.side_effect = hikari.NotFoundError('fixture', {}, b'', 'expired')
        with pytest.raises(hikari.NotFoundError):
            await components._dispatch(ctx, f.db)
        assert not f.rest.edit_message.called
    run(scenario())


def test_command_repeat_cancel_again_and_war_copy_never_posts(monkeypatch):
    from extensions.commands.fwa.war_plans import WarPlans, WarCopy
    from utils.component_state import get_state
    async def scenario():
        f = fixture()
        ctx = context(f); ctx.client = SimpleNamespace(rest=f.rest)
        await post(f)
        command = WarPlans(); command.clan_name = f'Clan|{CLAN}|999999'
        command.war_result = 'lose'; command.opponent = 'Enemy'
        await command.invoke(ctx, mongo=f.db, coc_client=f.coc)
        guard = ctx.respond.call_args.kwargs['components']
        guard_text = str([c.build() for c in guard])
        assert 'Win plan already posted' in guard_text and 'Fixture Rep' in guard_text
        assert f.rest.create_message.await_count == 1
        await delivery.cancel(ctx)
        assert f.rest.create_message.await_count == 1
        token = guard[0].components[-1].components[0].custom_id.split(':')[1]
        await delivery.post_again(ctx, token, mongo=f.db, coc_client=f.coc)
        assert f.rest.create_message.await_count == 2
        assert len(f.db.fwa_war_plans.rows) == 2
        copy = WarCopy(); copy.clan_name = command.clan_name; copy.war_result = None
        await copy.invoke(ctx, mongo=f.db, coc_client=f.coc)
        assert 'LOSE war' in ctx.respond.call_args.kwargs['content']
        copy.war_result = 'win'
        await copy.invoke(ctx, mongo=f.db, coc_client=f.coc)
        assert 'WIN war' in ctx.respond.call_args.kwargs['content']
        assert f.rest.create_message.await_count == 2
        f.db.fwa_war_plans.rows.clear(); copy.war_result = None
        await copy.invoke(ctx, mongo=f.db, coc_client=f.coc)
        payload = str([c.build() for c in ctx.respond.call_args.kwargs['components']])
        assert 'No plan saved for this war yet.' in payload
        assert all(word in payload for word in ('Win', 'Lose', 'Blacklisted', 'Mismatch'))
        assert f.rest.create_message.await_count == 2
    run(scenario())


def test_missed_dispatch_private_and_long_result_chunks(monkeypatch):
    from dataclasses import replace
    from extensions import components
    from utils import fwa_missed_last_war
    async def scenario():
        f = fixture(); b = await binding(f)
        ctx = context(f, role=False, custom_id=f'fwa_plan_missed:{CLAN}|{war_token(b)}')
        monkeypatch.setattr(fwa_missed_last_war, 'missed_last_war', AsyncMock(return_value='Fixture player — #3'))
        action = components.registered_functions['fwa_plan_missed']; original = action.fn.__wrapped__._func
        async def invoke(**kwargs):
            return await original(mongo=f.db, coc_client=f.coc, **kwargs)
        monkeypatch.setitem(components.registered_functions, 'fwa_plan_missed', replace(action, fn=invoke))
        await components._dispatch(ctx, f.db)
        assert ctx.interaction.execute.call_args.kwargs['content'] == 'Fixture player — #3'
        assert ctx.interaction.execute.call_args.kwargs['flags'] == hikari.MessageFlag.EPHEMERAL
        assert not ctx.respond.called and not f.rest.edit_message.called
        # 50 long escaped names cannot overflow Discord's 2,000-character content.
        await delivery.private(ctx, content='\n'.join('X' * 100 + ' — #3' for _ in range(50)))
        args = ctx.interaction.execute.call_args.kwargs
        assert 'content' not in args
        assert all(len(p.content) <= 1900 for p in args['components'][0].components)
        for call in ctx.interaction.execute.call_args_list:
            if 'components' in call.kwargs:
                assert sum(len(p.content) for p in call.kwargs['components'][0].components) <= 4000
                assert call.kwargs['flags'] == hikari.MessageFlag.EPHEMERAL
    run(scenario())


def test_export_payloads(monkeypatch):
    """Actual code builders/fake sends provide the reviewer's isolated payloads."""
    import json
    import os
    from pathlib import Path
    from utils import fwa_war_content
    from extensions.commands import fwa_points_dashboard as panel
    from tests.test_fwa_points_dashboard import fixture as panel_fixture
    def message(parts):
        return {'components': [(lambda value: value[0] if isinstance(value, tuple) else value)(c.build()) for c in parts]}
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        template = fwa_war_content.default_template('win')
        native, copy = fwa_war_content.render_template(template, opponent='Sample enemy', author='Warriors United', clan_role_id=111, fwa_rep_role_id=222)
        win = message(delivery.decorate(native, b))
        payloads = {'auto-win': win, 'win-missed-button': deepcopy(win)}
        await store.add_row(GUILD, '8', b, name='Sample Clan', opponent='Sample Enemy', reason='Unknown')
        payloads['alert-one'] = message(delivery.alert_components(await store.cycle(GUILD, '8')))
        await store.add_row(GUILD, '8', {**b, 'clan_tag': '#PYY'}, name='Second Clan', opponent='Second Enemy', reason='Mismatch')
        await store.add_row(GUILD, '8', {**b, 'clan_tag': '#PQQ'}, name='Third Clan', opponent='Third Enemy', reason='Page not updated')
        await store.handled(GUILD, '8', CLAN, 12, 'Sample Rep', 'win', confirmed=True, expected_war=war_token(b))
        payloads['alert-mixed-three'] = message(delivery.alert_components(await store.cycle(GUILD, '8')))
        for clan in ('#PYY', '#PQQ'):
            await store.handled(GUILD, '8', clan, 12, 'Sample Rep', 'lose', confirmed=True, expected_war=war_token(b))
        payloads['alert-all-handled'] = message(delivery.alert_components(await store.cycle(GUILD, '8')))
        payloads['picker'] = message(delivery.picker(f'8|{CLAN.lstrip("#")}|{war_token(b)}'))
        payloads['repeat-guard'] = message(delivery.repeat_guard({'outcome': 'win', 'actor_name': 'Sample Rep', 'posted_at': b['preparation_start']}, 'synthetic-token'))
        payloads['war-copy-saved'] = {'content': copy, 'flags': 64}
        payloads['war-copy-picker'] = message(delivery.container(delivery.text('No plan saved for this war yet.'), delivery.buttons('fwa_plan_copy', f'{CLAN}|{war_token(b)}')))
        payloads['battle-day'] = {'content': '<@&222> No war plan posted for Sample Clan vs Sample Enemy. Post it ASAP.'}
        pf = panel_fixture(monkeypatch)
        payloads['points-panel-off'] = message(await panel._panel(pf.mongo, pf.state))
        for name, value in [('missed-three', 'Sample One — #3\nSample Two — #7\nSample Three — not in this war'),
                            ('missed-empty', 'Everyone attacked last war.'), ('missed-unavailable', 'Last war data not available.')]:
            ctx = context(f); await delivery.private(ctx, content=value)
            payloads[name] = {'content': ctx.interaction.execute.call_args.kwargs['content'], 'flags': 64}
        for variant in ('lose', 'blacklisted', 'mismatch'):
            native, _ = fwa_war_content.render_template(fwa_war_content.default_template(variant), opponent='Sample enemy', author='Sample Rep', clan_role_id=111, fwa_rep_role_id=222)
            payloads[variant] = message(delivery.decorate(native, b))
        path = os.environ.get('WU_FWA_PAYLOAD_EXPORT')
        if path:
            Path(path).write_text(json.dumps(payloads, indent=2, ensure_ascii=False) + '\n')
        assert len(payloads) == 17
    run(scenario())


@pytest.mark.parametrize('missing', ['role_id', 'announcement_id'])
def test_missing_destination_routes_alert_without_clan_send(missing):
    async def scenario():
        f = fixture(); await seed_record(f); f.clan.pop(missing)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert all(c.kwargs['channel'] == REP_CHANNEL for c in f.rest.create_message.call_args_list)
        assert 'Plan not posted' in (await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN))['reason']
    run(scenario())


def test_pending_new_war_does_not_prematurely_alert_and_old_failure_is_ignored():
    async def scenario():
        f = fixture(); b = await seed_record(f, coc_war_key='older-war')
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, reconcile=True)
        assert not f.rest.create_message.called
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, failure=True, expected_key='older-war')
        assert not f.rest.create_message.called
        # Terminal failure can alert even when persisting mark_attempt failed.
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, failure=True, expected_key=binding_key(b))
        assert 'Page not updated' in str([c.build() for c in summary_sends(f)[0]['components']])
    run(scenario())


def test_auto_off_during_preflight_and_during_final_binding_check_never_sends():
    async def scenario():
        f = fixture(); await seed_record(f)
        reads = 0
        async def change_switch(_):
            nonlocal reads
            reads += 1
            if reads == 3:
                f.db.fwa_points.rows['config']['auto_post_enabled'] = False
            return f.war
        f.coc.get_clan_war.side_effect = change_switch
        result = await post(f, automatic=True)
        assert result.state == 'blocked' and not f.rest.create_message.called
        # A known pre-send stop permits a later explicit rep action, never auto.
        manual = await post(f)
        assert manual.state == 'sent' and f.rest.create_message.await_count == 1
    run(scenario())


def test_explicit_correction_survives_bson_millisecond_precision(monkeypatch):
    from utils import fwa_war_plan_service as posting
    fixed = datetime.now(timezone.utc).replace(microsecond=0)
    class Clock:
        @staticmethod
        def now(zone):
            return fixed
    async def scenario():
        f = fixture(); monkeypatch.setattr(posting, 'datetime', Clock)
        first = await post(f)
        second = await post(f, outcome='lose', correction=first.message_id)
        assert second.state == 'sent'
        rows = list(f.db.fwa_war_plans.rows.values())
        assert rows[1]['posted_at'] - rows[0]['posted_at'] >= timedelta(milliseconds=1)
        for row in rows:
            row['posted_at'] = row['posted_at'].replace(microsecond=row['posted_at'].microsecond // 1000 * 1000)
        b = await binding(f)
        assert (await WarPlanStore(f.db).outcome(GUILD, {'clan_tag': CLAN,
            'opponent_tag': b['opponent_tag'], 'end_time': b['war_end']}))[0] == 'lose'
    run(scenario())


def test_fixture_counts_and_no_unintended_points_rewrites():
    import json
    import os
    from pathlib import Path
    async def scenario():
        evidence = []
        for outcome in ('win', 'blacklisted'):
            f = fixture(); await seed_record(f, our_outcome=outcome if outcome == 'win' else 'unknown', opponent_blacklisted=outcome == 'blacklisted')
            counts = lambda: {name: len(getattr(f.db, name).rows) for name in ('fwa_war_plans', 'fwa_blacklist', 'fwa_points')}
            before, points = counts(), deepcopy(f.db.fwa_points.rows)
            await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
            after = counts()
            assert after == {'fwa_war_plans': 1, 'fwa_blacklist': int(outcome == 'blacklisted'), 'fwa_points': 2}
            assert f.db.fwa_points.rows == points
            await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
            assert counts() == after and f.db.fwa_points.rows == points
            evidence.append({'scenario': outcome, 'before': before, 'after': after,
                'deliberate': 'One confirmed plan receipt; Blacklisted refreshes its bound opponent',
                'repeat_after': counts(), 'fwa_points_exact_unchanged': True})
        path = os.environ.get('WU_FWA_PAYLOAD_EXPORT')
        if path:
            Path(path).with_name('fixture-counts.json').write_text(json.dumps(evidence, indent=2) + '\n')
    run(scenario())


def test_fallback_alert_closes_after_numeric_sync_receipt_and_correction_updates_it():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        fallback = b['preparation_start'].date().isoformat()
        await store.add_row(GUILD, fallback, b, name='Clan', opponent='Enemy', reason='Page not updated')
        first = await post(f)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, reconcile=True)
        row = await store.row(GUILD, fallback, CLAN)
        assert row['state'] == 'handled' and row['receipt_id'] == first.message_id
        await post(f, outcome='lose', correction=first.message_id)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, reconcile=True)
        row = await store.row(GUILD, fallback, CLAN)
        assert row['outcome'] == 'lose'
    run(scenario())


def test_auto_blacklist_partial_shows_confirmed_plan_with_review_note():
    async def scenario():
        f = fixture(); await seed_record(f, opponent_blacklisted=True)
        f.db.fwa_blacklist.update_one = AsyncMock(side_effect=RuntimeError())
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        row = await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN)
        assert row['state'] == 'handled' and row['handled_name'] == 'Auto'
        assert 'Blacklist update needs review' in row['review_note']
        assert len(f.db.fwa_war_plans.rows) == 1
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len([c for c in f.rest.create_message.call_args_list if c.kwargs['channel'] == 222]) == 1
    run(scenario())


@pytest.mark.parametrize('invalid', ['false', 'true', 1, None])
def test_malformed_auto_switch_never_enables(invalid):
    async def scenario():
        f = fixture(); await seed_record(f)
        f.db.fwa_points.rows['config']['auto_post_enabled'] = invalid
        assert (await monitor.load_config(f.db))['auto_post_enabled'] is False
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert not any(c.kwargs['channel'] == 222 for c in f.rest.create_message.call_args_list)
    run(scenario())


def test_invalid_outcome_and_presend_error_do_not_consume_rep_row():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Unknown')
        ctx = context(f); payload = f'8|{CLAN}|{war_token(b)}'
        await delivery.choose_plan(ctx, payload + '|invalid', mongo=f.db, coc_client=f.coc)
        assert (await store.row(GUILD, '8', CLAN))['state'] == 'open'
        f.clan.pop('announcement_id')
        await delivery.choose_plan(ctx, payload + '|win', mongo=f.db, coc_client=f.coc)
        assert (await store.row(GUILD, '8', CLAN))['state'] == 'open'
        assert not f.db.fwa_war_plan_auto.rows and not f.rest.create_message.called
    run(scenario())


@pytest.mark.parametrize('outcome', ['win', 'lose', 'blacklisted', 'mismatch'])
def test_copy_picker_each_outcome_is_read_only(outcome):
    async def scenario():
        f = fixture(); b = await seed_record(f); before = deepcopy(f.db.fwa_points.rows)
        ctx = context(f)
        await delivery.copy_plan(ctx, f'{CLAN}|{war_token(b)}|{outcome}', mongo=f.db, coc_client=f.coc)
        assert ctx.interaction.execute.call_args.kwargs['content']
        assert ctx.interaction.execute.call_args.kwargs['flags'] == hikari.MessageFlag.EPHEMERAL
        assert not f.rest.create_message.called and not f.rest.edit_message.called
        assert not f.db.fwa_war_plans.rows and not f.db.fwa_blacklist.rows
        assert f.db.fwa_points.rows == before
    run(scenario())


def test_rep_alert_uses_only_v2_text_mentions_no_forbidden_plain_content():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Sample', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        first = summary_sends(f)[0]
        assert 'content' not in first
        assert f'<@&{REP_ROLE}>' not in first['components'][0].components[0].content
        assert first['role_mentions'] is False
        ping = f.rest.create_message.call_args.kwargs
        assert 'components' not in ping and ping['role_mentions'] == [REP_ROLE]
    run(scenario())


def test_confirmed_receipt_then_guard_update_failure_never_reports_failed_send():
    async def scenario():
        f = fixture(); f.db.fwa_war_plan_auto.update_one = AsyncMock(side_effect=RuntimeError('unavailable'))
        result = await post(f)
        assert result.state == 'partial' and 'The message was posted.' in result.copy
        assert len(f.db.fwa_war_plans.rows) == 1
        assert (await post(f)).state == 'existing'
        assert f.rest.create_message.await_count == 1
    run(scenario())


def test_cancelled_send_claim_survives_restart_without_retry():
    async def scenario():
        f = fixture(); entered = asyncio.Event()
        async def ambiguous(**kwargs):
            entered.set(); await asyncio.Event().wait()
        f.rest.create_message.side_effect = ambiguous
        task = asyncio.create_task(post(f))
        await entered.wait(); task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (await post(f)).state == 'blocked'
        assert not f.db.fwa_war_plans.rows and f.rest.create_message.await_count == 1
    run(scenario())


@pytest.mark.parametrize('automatic', [False, True])
@pytest.mark.parametrize('first', ['ping', 'plan'])
def test_battle_ping_and_plan_claim_interleave_without_losing_metadata(automatic, first):
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        if first == 'ping':
            async def overlap():
                assert (await post(f, automatic=automatic)).state == 'sent'
            f.db.fwa_war_plan_auto.before_write = overlap
            assert await store.claim_battle_ping(GUILD, b)
        else:
            async def overlap():
                assert await store.claim_battle_ping(GUILD, b)
            f.db.fwa_war_plan_auto.before_write = overlap
            assert (await post(f, automatic=automatic)).state == 'sent'
        row = await store.delivery(GUILD, b)
        assert row['state'] == 'sent' and row['battle_day_pinged'] is True
        assert len(f.db.fwa_war_plans.rows) == 1 and f.rest.create_message.await_count == 1
        assert not await store.claim_battle_ping(GUILD, b)
    run(scenario())


@pytest.mark.parametrize('stage', ['create', 'edit'])
def test_battle_ping_survives_independent_alert_publication_failure_and_restart(monkeypatch, stage):
    async def scenario():
        f = fixture(); b = await seed_record(f, our_outcome='unknown'); f.war.state = 'inWar'
        if stage == 'edit':
            await WarPlanAutomationStore(f.db).add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Unknown')
            await delivery.publish_alert(f.db, f.rest, GUILD, '8')
            f.rest.edit_message.side_effect = TimeoutError('edit status unknown')
        else:
            f.rest.create_message.side_effect = [SimpleNamespace(id=555), TimeoutError('create status unknown')]
        with pytest.raises(TimeoutError):
            await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        battle = [c for c in f.rest.create_message.call_args_list if 'Post it ASAP.' in c.kwargs.get('content', '')]
        assert len(battle) == 1
        count = f.rest.create_message.await_count
        monkeypatch.setattr(delivery, '_publish_locks', {})
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        assert f.rest.create_message.await_count == count
        assert not f.db.fwa_war_plans.rows
    run(scenario())


def test_single_very_long_private_line_is_preserved_in_bounded_ephemeral_followups():
    async def scenario():
        f = fixture(); ctx = context(f)
        value = '@everyone ' * 1000 + ' — not in this war'
        await delivery.private(ctx, content=value)
        chunks = []
        for call in ctx.interaction.execute.call_args_list:
            assert call.kwargs['flags'] == hikari.MessageFlag.EPHEMERAL
            assert call.kwargs['role_mentions'] is False and call.kwargs['user_mentions'] is False
            parts = call.kwargs['components'][0].components
            assert all(0 < len(part.content) <= 1900 for part in parts)
            assert sum(len(part.content) for part in parts) <= 3800
            chunks.extend(part.content for part in parts)
        assert ''.join(chunks) == value
        assert not ctx.respond.called and not f.rest.create_message.called and not f.rest.edit_message.called
    run(scenario())


def test_failed_blacklist_lookup_cannot_auto_post_a_negative_verdict(monkeypatch):
    async def scenario():
        f = fixture(); b = await seed_record(f)
        monkeypatch.setattr(monitor, 'mongo_client', f.db)
        monkeypatch.setattr(monitor, 'is_blacklisted', AsyncMock(side_effect=RuntimeError('offline')))
        parsed = {'clan_name': 'Fixture Clan', 'opponent_tag': '8GG8', 'opponent_name': 'Enemy',
            'war_number': 12, 'sync_number': 8, 'point_balance': 1, 'active_fwa': True,
            'last_war_state': 'inWar', 'raw_verdict': 'Fixture Clan should win',
            'predicted_winner_name': 'Fixture Clan', 'our_outcome': 'win'}
        assert await monitor.store_record(CLAN.lstrip('#'), 'Fixture Clan', parsed, '8GG8', binding_key(b), 1,
            opponent_active_fwa=True, coc_war_end_time=b['war_end'].isoformat(), coc_opponent_name='Enemy')
        record = f.db.fwa_points.rows[CLAN.lstrip('#')]
        assert record['opponent_blacklisted'] is False and record['opponent_blacklist_known'] is False
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert not any(c.kwargs['channel'] == 222 for c in f.rest.create_message.call_args_list)
        assert (await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN))['reason'] == 'Unknown'
    run(scenario())


@pytest.mark.parametrize('known', [None, False])
def test_legacy_negative_blacklist_without_provenance_routes_unknown(known):
    async def scenario():
        f = fixture(); await seed_record(f)
        record = f.db.fwa_points.rows[CLAN.lstrip('#')]
        record.pop('opponent_blacklist_known')
        if known is False: record['opponent_blacklist_known'] = False
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plans.rows
        assert (await WarPlanAutomationStore(f.db).row(GUILD, '8', CLAN))['reason'] == 'Unknown'
    run(scenario())


def test_blacklisted_exact_opponent_tag_records_and_adds_only_bound_opponent():
    async def scenario():
        f = fixture()
        result = await post(f, opponent='#8gg8', outcome='blacklisted')
        assert result.state == 'sent'
        assert next(iter(f.db.fwa_war_plans.rows.values()))['opponent_tag'] == '#8GG8'
        assert set(f.db.fwa_blacklist.rows) == {'8GG8'}
        assert f.db.fwa_blacklist.rows['8GG8']['name'] == 'Enemy'
        from utils.fwa_war_plan_service import add_war_opponent_to_blacklist
        before = deepcopy(f.db.fwa_blacklist.rows)
        note = await add_war_opponent_to_blacklist(f.coc, f.db, CLAN, 12, 'Rep', '#PYY', binding=await binding(f))
        assert note.startswith('Nothing was added') and f.db.fwa_blacklist.rows == before
    run(scenario())


def test_plan_nonces_are_bounded_and_explicit_correction_is_fresh():
    async def scenario():
        f = fixture(); first = await post(f)
        nonce = f.rest.create_message.call_args.kwargs['nonce']
        assert isinstance(nonce, str) and 1 <= len(nonce) <= 25
        await post(f, outcome='lose', correction=first.message_id)
        assert f.rest.create_message.call_args.kwargs['nonce'] != nonce
    run(scenario())


def test_alert_recreate_and_battle_ping_have_separate_bounded_nonces():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        first = f.rest.create_message.call_args.kwargs['nonce']
        f.rest.edit_message.side_effect = hikari.NotFoundError('fixture', {}, b'', 'gone')
        await store.add_row(GUILD, '8', b, name='Clan changed', opponent='Enemy', reason='Unknown')
        await delivery.publish_alert(f.db, f.rest, GUILD, '8')
        recreated = f.rest.create_message.call_args.kwargs['nonce']
        assert recreated != first
        f.rest.edit_message.side_effect = None; f.war.state = 'inWar'
        f.db.fwa_points.rows[CLAN.lstrip('#')]['our_outcome'] = 'unknown'
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        battle = f.rest.create_message.call_args.kwargs['nonce']
        assert battle not in (first, recreated)
        assert all(isinstance(nonce, str) and 1 <= len(nonce) <= 25 for nonce in (first, recreated, battle))
    run(scenario())


def test_public_hikari_create_message_serializes_nonce_enforcement_without_network():
    """Use the public serializer; replace only its HTTP transport boundary."""
    captured = []
    class OfflineREST(hikari.impl.RESTClientImpl):
        async def _request(self, route, **kwargs):
            # No session is started and no network connection can be created.
            captured.append(deepcopy(kwargs['json']))
            return {}
    async def scenario():
        rest = OfflineREST(cache=None, entity_factory=SimpleNamespace(deserialize_message=lambda body: SimpleNamespace(id=555)),
            executor=None, http_settings=hikari.impl.HTTPSettings(), proxy_settings=hikari.impl.ProxySettings(),
            token='fixture-only-not-a-token', token_type=hikari.TokenType.BOT, rest_url='http://127.0.0.1:1')
        for prefix, components in [('p', delivery.container(delivery.text('Synthetic plan'))),
                                   ('a', delivery.container(delivery.text('Synthetic rep alert'))),
                                   ('b', None)]:
            kwargs = {'channel': 222, 'nonce': prefix + '1' * 23,
                      'role_mentions': [111], 'user_mentions': False, 'mentions_everyone': False}
            if components:
                kwargs['components'] = components
            else:
                kwargs['content'] = 'Synthetic battle-day ping'
            await rest.create_message(**kwargs)
            payload = captured[-1]
            assert payload['nonce'] == kwargs['nonce'] and payload['enforce_nonce'] is True
            assert payload['allowed_mentions'] == {'parse': [], 'roles': ['111']}
            if components:
                assert payload['flags'] & hikari.MessageFlag.IS_COMPONENTS_V2
                assert 'content' not in payload
        assert len(captured) == 3
    run(scenario())


def test_persisted_bson_binding_is_same_instant_and_changed_war_still_rejected():
    from utils.fwa_war_plan_service import same_war
    async def scenario():
        f = fixture(); current = await binding(f)
        saved = bson_roundtrip(current)
        assert saved['preparation_start'].tzinfo is None
        assert current['preparation_start'].tzinfo is timezone.utc
        assert same_war(saved, current)
        changed = {**current, 'war_end': current['war_end'] + timedelta(seconds=1)}
        assert same_war(saved, changed)
        assert same_war({**saved, 'war_end': None}, current)
        assert not same_war(saved, {**current,
            'preparation_start': current['preparation_start'] + timedelta(seconds=1)})
        assert not same_war(saved, {**current, 'opponent_tag': '#PYY'})
        assert not same_war({**saved, 'preparation_start': 'malformed'}, current)
        unbound = {'clan_tag': CLAN, 'bound': False}
        assert same_war(bson_roundtrip(unbound), unbound)
    run(scenario())


def test_latest_receipt_survives_maintenance_end_shift():
    async def scenario():
        f = fixture()
        original = await seed_record(f)
        posted = await post(f)
        f.war.end_time.time += timedelta(minutes=33)
        shifted = await binding(f)
        assert shifted['war_end'] == original['war_end'] + timedelta(minutes=33)
        assert (await WarPlanStore(f.db).latest(GUILD, shifted))['message_id'] == posted.message_id
    run(scenario())


def test_receipt_survives_maintenance_end_shift_and_settles_battle_alert():
    async def scenario():
        f = fixture()
        original = await seed_record(f)
        store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', original, name='Fixture Clan',
                            opponent='Enemy', reason='Unknown')
        assert (await post(f)).state == 'sent'
        receipt_before = dict(next(iter(f.db.fwa_war_plans.rows.values())))
        f.rest.create_message.reset_mock()
        f.war.state = 'inWar'
        f.war.end_time.time += timedelta(minutes=33)
        shifted = await binding(f)
        assert shifted['war_end'] == original['war_end'] + timedelta(minutes=33)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        assert not any('No war plan posted' in call.kwargs.get('content', '')
                       for call in f.rest.create_message.call_args_list)
        assert (await store.row(GUILD, '8', CLAN))['state'] == 'handled'
        assert next(iter(f.db.fwa_war_plans.rows.values())) == receipt_before
        assert (await post(f, expected=original)).state == 'existing'
        assert not any(call.kwargs['channel'] == 222 for call in f.rest.create_message.call_args_list)
    run(scenario())


@pytest.mark.parametrize('changed', ['preparation', 'opponent'])
def test_receipt_from_different_war_does_not_suppress_battle_ping(changed):
    async def scenario():
        f = fixture()
        original = await seed_record(f)
        assert (await post(f)).state == 'sent'
        f.rest.create_message.reset_mock()
        f.war.state = 'inWar'
        f.war.end_time.time += timedelta(minutes=33)
        if changed == 'preparation':
            f.war.preparation_start_time.time += timedelta(minutes=1)
        else:
            f.war.opponent.tag = '#PYY'
        current = await seed_record(f, our_outcome='unknown')
        assert binding_key(current) != binding_key(original)
        assert await WarPlanStore(f.db).latest(GUILD, current) is None
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        pings = [call.kwargs for call in f.rest.create_message.call_args_list
                 if 'No war plan posted' in call.kwargs.get('content', '')]
        assert len(pings) == 1
        assert pings[0]['channel'] == REP_CHANNEL
        assert not any(call.kwargs['channel'] == 222 for call in f.rest.create_message.call_args_list)
    run(scenario())


def test_persisted_receipt_and_alert_dates_survive_real_bson_roundtrip():
    async def scenario():
        f = fixture(); b = await seed_record(f); store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, '8', b, name='Clan', opponent='Enemy', reason='Unknown')
        first = await post(f)
        receipt = await WarPlanStore(f.db).latest(GUILD, b)
        assert receipt['posted_at'].tzinfo is None and receipt['war_end'].tzinfo is None
        assert (await WarPlanStore(f.db).outcome(GUILD, {'clan_tag': CLAN,
            'opponent_tag': b['opponent_tag'], 'end_time': b['war_end']}))[0] == 'win'
        await delivery.settle_receipt(f.db, f.rest, GUILD, b, receipt)
        row = await store.row(GUILD, '8', CLAN)
        assert row['state'] == 'handled' and row['handled_at'].tzinfo is None
        assert f'<t:' in str([c.build() for c in delivery.alert_components(await store.cycle(GUILD, '8'))])
        assert (await post(f, outcome='lose', correction=first.message_id)).state == 'sent'
    run(scenario())


def test_d7_real_bson_snapshot_dates_match_official_aware_cutoff_without_server():
    from tests import test_fwa_missed_last_war as d7
    from utils import fwa_missed_last_war as reader
    class BsonSnapshots(d7.Snapshots):
        async def find_one(self, query, sort):
            return await super().find_one(bson_roundtrip(query), sort)
    async def scenario():
        db, coc, _, token = await d7.fixture()
        row = bson_roundtrip(d7.snapshot())
        assert row['end_time'].tzinfo is None
        db.strike_war_snapshots = BsonSnapshots([row])
        before = deepcopy(row)
        result = await reader.missed_last_war(db, coc, d7.GUILD, d7.CLAN, token)
        assert result == 'Zero — #2\nAbsent — not in this war'
        assert db.strike_war_snapshots.rows == [before]
    run(scenario())


def test_plan_type_flip_before_claim_blocks_and_active_type_resumes(monkeypatch):
    from utils.clan_directory import AWAITING
    async def scenario():
        f = fixture()
        original = WarPlanStore.latest
        async def flip_before_claim(store, *args, **kwargs):
            result = await original(store, *args, **kwargs)
            f.clan['type'] = AWAITING
            return result
        monkeypatch.setattr(WarPlanStore, 'latest', flip_before_claim)
        assert (await post(f)).state == 'blocked'
        assert not f.db.fwa_war_plan_auto.rows
        f.rest.create_message.assert_not_awaited()
        monkeypatch.setattr(WarPlanStore, 'latest', original)
        f.clan['type'] = 'FWA'
        assert (await post(f)).state == 'sent'
        f.rest.create_message.assert_awaited_once()
    run(scenario())


def test_plan_type_flip_after_claim_can_finish_without_releasing_claim(monkeypatch):
    from utils.clan_directory import AWAITING
    async def scenario():
        f = fixture()
        original = WarPlanAutomationStore.claim
        async def flip_after_claim(store, *args, **kwargs):
            token = await original(store, *args, **kwargs)
            f.clan['type'] = AWAITING
            return token
        monkeypatch.setattr(WarPlanAutomationStore, 'claim', flip_after_claim)
        assert (await post(f)).state == 'sent'
        f.rest.create_message.assert_awaited_once()
        assert len(f.db.fwa_war_plan_auto.rows) == 1
    run(scenario())


def test_battle_ping_type_flip_after_observation_blocks_new_claim_then_resumes(monkeypatch):
    from utils.clan_directory import AWAITING
    async def scenario():
        f = fixture()
        await seed_record(f)
        f.war.state = 'inWar'
        f.db.fwa_points.rows['config']['auto_post_enabled'] = False
        original = WarPlanStore.latest
        async def flip_before_claim(store, *args, **kwargs):
            result = await original(store, *args, **kwargs)
            f.clan['type'] = AWAITING
            return result
        monkeypatch.setattr(WarPlanStore, 'latest', flip_before_claim)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        assert not f.db.fwa_war_plan_auto.rows
        f.rest.create_message.assert_not_awaited()
        monkeypatch.setattr(WarPlanStore, 'latest', original)
        f.clan['type'] = 'FWA'
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN, battle=True)
        pings = [call for call in f.rest.create_message.call_args_list if 'Post it ASAP.' in call.kwargs.get('content', '')]
        assert len(pings) == 1
    run(scenario())
