"""Synthetic-only /members transport, ownership and failure regressions."""

import asyncio
import sqlite3
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import coc
import hikari
import pytest

from extensions.commands import members
from utils.constants import WARRIORS_UNITED_GUILD_ID as GUILD


class Rest:
    def __init__(self):
        self.messages = {}
        self.events = []
        self.next_id = 100
        self.fail = None
        self.fail_exc = None

    def event(self, action, mid):
        self.events.append((action, mid))
        if self.fail == (action, mid) or self.fail == action:
            raise self.fail_exc or hikari.ForbiddenError('fixture', {}, b'', 'fixture failure')

    async def edit_message(self, channel, mid, **kwargs):
        self.event('edit', int(mid))
        assert channel == 20
        assert all(kwargs.get(key) is False for key in members.NO_MENTIONS)
        self.messages[int(mid)] = NS(id=int(mid), author=NS(id=99), components=kwargs['components'])
        return self.messages[int(mid)]

    async def create_message(self, channel, **kwargs):
        self.event('create', self.next_id)
        assert channel == 20
        assert kwargs['flags'] & hikari.MessageFlag.IS_COMPONENTS_V2
        assert all(kwargs.get(key) is False for key in members.NO_MENTIONS)
        mid = self.next_id
        self.next_id += 1
        self.messages[mid] = NS(id=mid, author=NS(id=99), components=kwargs['components'])
        return self.messages[mid]

    async def fetch_message(self, channel, mid):
        self.event('fetch', int(mid))
        return self.messages[int(mid)]

    async def delete_message(self, channel, mid):
        self.event('delete', int(mid))
        del self.messages[int(mid)]


class Context:
    def __init__(self, rest, message=None):
        self.rest = rest
        self.responses = []
        self.defers = []
        self.initial_edits = []
        initial_id = None
        async def initial_edit(**kwargs):
            nonlocal initial_id
            self.initial_edits.append(kwargs)
            if message is not None or initial_id is not None:
                return await rest.edit_message(20, message.id if message is not None else initial_id, **kwargs)
            mid = rest.next_id
            rest.next_id += 1
            rest.messages[mid] = NS(id=mid, author=NS(id=99), components=kwargs['components'])
            initial_id = mid
            return rest.messages[mid]
        self.interaction = NS(guild_id=GUILD, channel_id=20, message=message,
                              delete_initial_response=AsyncMock(), edit_initial_response=initial_edit)

    async def defer(self, **kwargs):
        self.defers.append(kwargs)

    async def respond(self, content=None, **kwargs):
        self.responses.append((content, kwargs))
        assert all(kwargs.get(key) is False for key in members.NO_MENTIONS)
        if 'components' in kwargs and not kwargs.get('ephemeral'):
            mid = self.rest.next_id
            self.rest.next_id += 1
            self.rest.messages[mid] = NS(id=mid, author=NS(id=99), components=kwargs['components'])
            return mid
        return 0


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    members._panels.clear()
    monkeypatch.setenv('CWL_WEB_DB_PATH', '/synthetic/weights.sqlite3')
    monkeypatch.setattr(members, 'authorized', AsyncMock(return_value=True))
    yield
    members._panels.clear()


def run(coro):
    return asyncio.run(coro)


def button_ids(message):
    return [button.custom_id for button in message.components[0].components[-1].components]


async def publish(monkeypatch, parts=('first', 'second'), sort='th', start_id=100):
    rest = Rest()
    rest.next_id = start_id
    bot = NS(rest=rest)
    ctx = Context(rest)
    loader = AsyncMock(return_value=list(parts))
    monkeypatch.setattr(members, 'load_parts', loader)
    await members.show_members(ctx, object(), bot, object(), 'Clan | #PY0', sort)
    panel = next(iter(members._panels.values()))
    source = rest.messages[panel.message_ids[0]]
    rest.events.clear()
    return rest, bot, ctx, panel, source, loader


def test_public_initial_parts_buttons_only_first_and_manifest(monkeypatch):
    async def scenario():
        rest, _, ctx, panel, first, _ = await publish(monkeypatch)
        assert ctx.defers == [{}]
        assert not ctx.responses
        assert len(ctx.initial_edits) == 2
        assert all(ctx.initial_edits[0][key] is False for key in members.NO_MENTIONS)
        assert len(first.components[0].components) == 2
        assert len(rest.messages[101].components[0].components) == 1
        buttons = first.components[0].components[-1].components
        assert [button.label for button in buttons] == ['Town Hall', 'Weight', 'Role']
        assert [button.is_disabled for button in buttons] == [True, False, False]
        metadata = ''.join(cid.split(':', 3)[3] for cid in button_ids(first))
        assert metadata == '#PY0|2s.2t'
        assert list(panel.message_ids) == [100, 101]
        assert all(len(cid) <= 100 for cid in button_ids(first))
    run(scenario())


@pytest.mark.parametrize('sort', ['th', 'weight', 'role'])
def test_press_refreshes_data_and_updates_owned_parts(monkeypatch, sort):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch)
        loader.return_value = ['updated', 'updated second', 'new third']
        ctx = Context(rest, first)
        await members.sort_members(ctx, panel.controls[sort].split(':', 1)[1], object(), bot, object())
        assert loader.await_count == 2
        assert loader.await_args.args[2:] == ('#PY0', sort)
        assert rest.events == [('fetch', 100), ('fetch', 101), ('edit', 101), ('create', 102), ('edit', 100)]
        assert panel.message_ids == [100, 101, 102]
        assert not ctx.responses
        buttons = rest.messages[100].components[0].components[-1].components
        assert [button.is_disabled for button in buttons] == [key == sort for key in members.clan_members.SORT_LABELS]
        assert len(rest.messages[102].components[0].components) == 1
    run(scenario())


def test_shrink_deletes_only_own_trailing_parts(monkeypatch):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch, ('a', 'b', 'c'))
        rest.messages[999] = NS(id=999, author=NS(id=99))
        loader.return_value = ['just one']
        ctx = Context(rest, first)
        await members.sort_members(ctx, panel.controls['weight'].split(':', 1)[1], object(), bot, object())
        assert rest.events == [('fetch', 100), ('fetch', 101), ('fetch', 102),
                               ('delete', 101), ('delete', 102), ('edit', 100)]
        assert panel.message_ids == [100] and 999 in rest.messages
    run(scenario())


def test_initial_staff_denial_is_private_and_never_reads(monkeypatch):
    async def scenario():
        rest = Rest()
        ctx = Context(rest)
        monkeypatch.setattr(members, 'authorized', AsyncMock(return_value=False))
        loader = AsyncMock()
        monkeypatch.setattr(members, 'load_parts', loader)
        await members.show_members(ctx, object(), NS(rest=rest), object(), '#PY0')
        assert ctx.responses == [(members.STAFF_ONLY, {'ephemeral': True, **members.NO_MENTIONS})]
        ctx.interaction.delete_initial_response.assert_awaited_once()
        loader.assert_not_awaited()
        assert not rest.messages
    run(scenario())


def test_every_press_rechecks_staff_including_revocation(monkeypatch):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch)
        check = AsyncMock(side_effect=[True, False])
        monkeypatch.setattr(members, 'authorized', check)
        ctx = Context(rest, first)
        action = panel.controls['weight'].split(':', 1)[1]
        await members.sort_members(ctx, action, object(), bot, object())
        event_count = len(rest.events)
        await members.sort_members(ctx, action, object(), bot, object())
        assert check.await_count == 2 and loader.await_count == 2
        assert len(rest.events) == event_count
        assert ctx.responses[-1] == (members.STAFF_ONLY, {'ephemeral': True, **members.NO_MENTIONS})
    run(scenario())


@pytest.mark.parametrize('failure', [TimeoutError(), RuntimeError('official down')])
def test_initial_official_failure_only_error_text(monkeypatch, failure):
    async def scenario():
        ctx = Context(Rest())
        client = NS(get_clan=AsyncMock(side_effect=failure))
        links = AsyncMock()
        monkeypatch.setattr(members.war_lineup, 'owners_for', links)
        await members.show_members(ctx, object(), NS(), client, '#PY0')
        assert ctx.responses == [(members.UNAVAILABLE, members.NO_MENTIONS)]
        links.assert_not_awaited()
    run(scenario())


def test_official_timeout_is_bounded(monkeypatch):
    async def scenario():
        monkeypatch.setattr(members, 'READ_TIMEOUT', .005)
        async def forever(_):
            await asyncio.Event().wait()
        with pytest.raises(TimeoutError):
            await members.load_parts(NS(get_clan=forever), NS(), '#PY0', 'th')
    run(scenario())


def test_press_api_failure_changes_no_messages(monkeypatch):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch)
        loader.side_effect = TimeoutError()
        ctx = Context(rest, first)
        await members.sort_members(ctx, panel.controls['weight'].split(':', 1)[1], object(), bot, object())
        assert not rest.events
        assert ctx.responses == [(members.UNAVAILABLE, {'ephemeral': True, **members.NO_MENTIONS})]
        assert panel.valid
    run(scenario())


@pytest.mark.parametrize('mutation', ['restart', 'guild', 'channel', 'message', 'expired', 'tampered'])
def test_old_or_unbound_buttons_fail_closed(monkeypatch, mutation):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch)
        ctx = Context(rest, first)
        action = panel.controls['weight'].split(':', 1)[1]
        if mutation == 'restart':
            members._panels.clear()
        elif mutation == 'guild':
            ctx.interaction.guild_id += 1
        elif mutation == 'channel':
            ctx.interaction.channel_id += 1
        elif mutation == 'message':
            ctx.interaction.message = NS(id=999)
        elif mutation == 'expired':
            panel.updated_at -= members.PANEL_SECONDS + 1
        else:
            action += '.forged'
        await members.sort_members(ctx, action, object(), bot, object())
        assert ctx.responses == [(members.RERUN, {'ephemeral': True, **members.NO_MENTIONS})]
        assert not rest.events and loader.await_count == 1
    run(scenario())


@pytest.mark.parametrize('failure,parts', [(('edit', 101), ['new', 'new2']),
                                         ('create', ['new', 'new2', 'new3']),
                                         (('delete', 101), ['new']),
                                         (('edit', 100), ['new', 'new2', 'new3'])])
def test_partial_discord_failure_invalidates_but_retains_ownership(monkeypatch, failure, parts):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch)
        loader.return_value = parts
        rest.fail = failure
        ctx = Context(rest, first)
        action = panel.controls['weight'].split(':', 1)[1]
        await members.sort_members(ctx, action, object(), bot, object())
        assert ctx.responses[-1][0] == members.RERUN
        assert not panel.valid and members._panels[100] is panel
        previous_events = list(rest.events)
        await members.sort_members(ctx, action, object(), bot, object())
        assert rest.events == previous_events  # No automatic retry after uncertain delivery.
        if failure == ('edit', 100):
            assert panel.message_ids == [100, 101, 102]
    run(scenario())


def test_preflight_rejects_wrong_author_before_any_mutation(monkeypatch):
    async def scenario():
        rest, bot, _, panel, first, _ = await publish(monkeypatch)
        rest.messages[101].author.id = 333
        ctx = Context(rest, first)
        await members.sort_members(ctx, panel.controls['role'].split(':', 1)[1], object(), bot, object())
        assert rest.events == [('fetch', 100), ('fetch', 101)]
        assert ctx.responses[-1][0] == members.RERUN
    run(scenario())


def test_manifest_handles_twelve_snowflakes_without_visible_ids():
    panel = members.Panel(GUILD, 20, '#PY0PY0PY0PY0PY0', [2**63 + n for n in range(12)])
    cards = members.components('roster', panel=panel)
    assert all(len(cid) <= 100 for cid in panel.controls.values())
    assert cards[0].components[0].content == 'roster'
    overflow = members.Panel(GUILD, 20, '#PY0', [2**63 + n for n in range(20)])
    payload = members._first_payload('roster', overflow, 'th')
    assert overflow.attachment_manifest
    assert all(len(cid) <= 100 for cid in overflow.controls.values())
    assert len(payload['attachments']) == 1
    assert payload['attachments'][0].data == __import__('json').dumps(overflow.message_ids).encode('ascii')
    assert len(payload['components'][0].components) == 2


@pytest.mark.parametrize('saved_error', [sqlite3.OperationalError('locked'), sqlite3.DatabaseError('corrupt')])
def test_weight_store_failure_keeps_feed_and_warns(monkeypatch, saved_error):
    def failed(*_):
        raise saved_error
    monkeypatch.setattr(members, 'replacement_saved_weights', failed)
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(return_value={'#PY0': 145000}))
    weights, unavailable = run(members._weights(['#PY0']))
    assert weights == {'#PY0': 145000} and unavailable


def test_saved_weights_win_and_successful_missing_feed_values_are_not_outage(monkeypatch):
    monkeypatch.setattr(members, 'replacement_saved_weights', lambda *_: {'#PY0': {'saved_weight': 140000}})
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(return_value={'#PY0': 145000}))
    assert run(members._weights(['#PY0'])) == ({'#PY0': 140000}, False)
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(return_value={}))
    assert run(members._weights(['#PY0', '#PY2'])) == ({'#PY0': 140000, '#PY2': None}, False)


def test_actual_load_links_warning_roles_weights_and_fifty_members(monkeypatch):
    async def scenario():
        tags = ['#PY' + format(n, 'b').replace('1', '2') for n in range(50)]
        clan = NS(name='Fixture', members=[NS(tag=t, name='Player ' + str(i), town_hall=17,
                                             role=coc.Role.co_leader if i == 0 else coc.Role.member)
                                         for i, t in enumerate(tags)])
        client = NS(get_clan=AsyncMock(return_value=clan))
        monkeypatch.setattr(members.war_lineup, 'owners_for', AsyncMock(return_value=({tags[0]: {'111'}}, False)))
        monkeypatch.setattr(members, 'discord_names', AsyncMock(return_value={'111': 'Left (not in server)'}))
        monkeypatch.setattr(members, '_weights', AsyncMock(return_value=({t: 145000 for t in tags}, False)))
        parts = await members.load_parts(client, NS(), '#PY0', 'th')
        body = '\n'.join(parts)
        assert members.LINK_WARNING in parts[0]
        assert '50 of 50 members' in body
        assert 'Co-leader' in body and '145k' in body and 'Left' in body and 'not in server' in body
        assert 'Not linked' in body and not any(t in body for t in tags)
        assert all(len(p) <= 3800 for p in parts)
        client.get_clan.assert_awaited_once_with('#PY0')
    run(scenario())


def test_header_then_controls_then_player_rows_preserves_text():
    panel = members.Panel(GUILD, 20, '#PY0', [100])
    head = '## Fixture\n50 of 50 members · Sorted by Town Hall\nTH17 ×50\n' + members.LINK_WARNING
    body = '**Leaders**\nTH17 **Player** · Leader · No weight · Not linked'
    children = members.components(head + '\n' + body, panel=panel)[0].components
    assert children[0].content == head
    assert len(children[1].components) == 3
    assert children[2].content == body
    assert children[0].content + '\n' + children[2].content == head + '\n' + body


def test_concurrent_presses_serialize_fresh_reads(monkeypatch):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch)
        entered, release = asyncio.Event(), asyncio.Event()
        active = peak = calls = 0
        async def fresh(*_):
            nonlocal active, peak, calls
            active += 1
            peak = max(peak, active)
            calls += 1
            entered.set()
            await release.wait()
            active -= 1
            return ['fresh', 'second']
        loader.side_effect = fresh
        action = panel.controls['weight'].split(':', 1)[1]
        one, two = Context(rest, first), Context(rest, first)
        task = asyncio.create_task(members.sort_members(one, action, object(), bot, object()))
        await entered.wait()
        other = asyncio.create_task(members.sort_members(two, action, object(), bot, object()))
        await asyncio.sleep(0)
        assert calls == 1
        release.set()
        await asyncio.gather(task, other)
        assert peak == 1 and calls == 2
        assert not one.responses and not two.responses
    run(scenario())


def test_expired_component_token_uses_only_owned_first_message_fallback(monkeypatch):
    async def scenario():
        rest, bot, _, panel, first, _ = await publish(monkeypatch)
        ctx = Context(rest, first)
        ctx.interaction.edit_initial_response = AsyncMock(side_effect=hikari.NotFoundError(
            'fixture', {}, b'', 'Unknown interaction', 10062,
        ))
        await members.sort_members(ctx, panel.controls['role'].split(':', 1)[1], object(), bot, object())
        assert rest.events[-1] == ('edit', 100)
        assert panel.valid and not ctx.responses
    run(scenario())


def test_dispatcher_acknowledges_before_staff_or_roster_reads(monkeypatch):
    from dataclasses import replace
    from extensions import components as dispatcher
    async def scenario():
        rest, bot, _, panel, first, _ = await publish(monkeypatch)
        ctx = Context(rest, first)
        ctx.user = NS(id=10)
        ctx.interaction.custom_id = panel.controls['role']
        async def staff(*_):
            assert ctx.defers == [{'edit': True}]
            return False
        async def injected(ctx, action_id, **_):
            await members.sort_members(ctx, action_id, object(), bot, object())
        monkeypatch.setattr(members, 'authorized', staff)
        registered = dispatcher._resolve('members_sort')
        assert registered.no_return and not registered.preload_state and not registered.opens_modal
        monkeypatch.setitem(dispatcher.registered_functions, 'members_sort', replace(registered, fn=injected))
        await dispatcher._dispatch(ctx, object())
        assert ctx.responses[-1][0] == members.STAFF_ONLY
        assert not rest.events
    run(scenario())


def test_saved_readonly_database_bytes_and_rows_unchanged(tmp_path, monkeypatch):
    path = tmp_path / 'weights.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE player_weights (tag TEXT, weight INTEGER)')
        db.execute('INSERT INTO player_weights VALUES (?, ?)', ('#PY0', 140000))
    before = path.read_bytes()
    monkeypatch.setenv('CWL_WEB_DB_PATH', str(path))
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(return_value={'#PY0': 145000, '#PY2': 150000}))
    assert run(members._weights(['#PY0', '#PY2'])) == ({'#PY0': 140000, '#PY2': 150000}, False)
    assert path.read_bytes() == before
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT * FROM player_weights').fetchall() == [('#PY0', 140000)]


def test_missing_saved_database_warns_without_creating_file(tmp_path, monkeypatch):
    path = tmp_path / 'missing.sqlite3'
    monkeypatch.setenv('CWL_WEB_DB_PATH', str(path))
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(return_value={}))
    assert run(members._weights(['#PY0'])) == ({'#PY0': None}, True)
    assert not path.exists()


def test_initial_partial_send_failure_retains_invalid_receipt_without_controls(monkeypatch):
    async def scenario():
        rest = Rest()
        rest.fail = 'create'
        ctx = Context(rest)
        monkeypatch.setattr(members, 'load_parts', AsyncMock(return_value=['a', 'b']))
        await members.show_members(ctx, object(), NS(rest=rest), object(), '#PY0')
        assert list(rest.messages) == [100]
        assert not members._panels[100].valid
        assert len(rest.messages[100].components[0].components) == 1
        assert ctx.responses[-1] == (members.RERUN, {'ephemeral': True, **members.NO_MENTIONS})
    run(scenario())


def test_partial_feed_does_not_claim_other_missing_weights_are_an_outage(monkeypatch):
    monkeypatch.setattr(members, 'replacement_saved_weights', lambda *_: {})
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(return_value={'#PY0': 145000}))
    assert run(members._weights(['#PY0', '#PY2'])) == ({'#PY0': 145000, '#PY2': None}, False)


def test_unrelated_strikes_cache_cannot_hide_requested_feed_weights(monkeypatch):
    from extensions.commands import strikes
    provider = AsyncMock(return_value={'#PY0': {'weight': 147000}})
    monkeypatch.setattr(strikes, '_weight_provider', NS(weights=provider))
    monkeypatch.setattr(strikes, '_weight_cache', {'#QQQ': 111000})
    monkeypatch.setattr(members, 'replacement_saved_weights', lambda *_: {})
    assert run(members._weights(['#PY0'])) == ({'#PY0': 147000}, False)
    provider.assert_awaited_once_with(['#PY0'])
    assert strikes._weight_cache == {'#QQQ': 111000}


def test_saved_blank_is_preserved_and_only_unsaved_players_query_feed(monkeypatch):
    monkeypatch.setattr(members, 'replacement_saved_weights', lambda *_: {
        '#PY0': {'saved_weight': None}, '#PY2': {'saved_weight': 140000},
    })
    feed = AsyncMock(return_value={'#PY8': 145000})
    monkeypatch.setattr(members, 'feed_weights', feed)
    assert run(members._weights(['#PY0', '#PY2', '#PY8'])) == (
        {'#PY0': None, '#PY2': 140000, '#PY8': 145000}, False,
    )
    feed.assert_awaited_once_with(['#PY8'])
    feed.reset_mock()
    assert run(members._weights(['#PY0'])) == ({'#PY0': None}, False)
    feed.assert_not_awaited()


def test_provider_failure_keeps_saved_values_and_reports_unavailable(monkeypatch):
    monkeypatch.setattr(members, 'replacement_saved_weights', lambda *_: {'#PY0': {'saved_weight': 140000}})
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(side_effect=RuntimeError('feed unavailable')))
    assert run(members._weights(['#PY0', '#PY2'])) == ({'#PY0': 140000, '#PY2': None}, True)


def test_provider_timeout_is_bounded_and_disclosed(monkeypatch):
    monkeypatch.setattr(members, 'READ_TIMEOUT', .005)
    monkeypatch.setattr(members, 'replacement_saved_weights', lambda *_: {})
    async def never(_):
        await asyncio.Event().wait()
    monkeypatch.setattr(members, 'feed_weights', never)
    assert run(members._weights(['#PY0'])) == ({'#PY0': None}, True)


def test_provider_outage_posts_roster_and_weight_warning(monkeypatch):
    player = NS(tag='#PY0', name='Player', town_hall=17, role=coc.Role.member)
    clan = NS(name='Fixture', members=[player])
    client = NS(get_clan=AsyncMock(return_value=clan))
    monkeypatch.setattr(members, 'replacement_saved_weights', lambda *_: {})
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(side_effect=RuntimeError('feed unavailable')))
    monkeypatch.setattr(members.war_lineup, 'owners_for', AsyncMock(return_value=({}, True)))
    monkeypatch.setattr(members, 'discord_names', AsyncMock(return_value={}))
    parts = run(members.load_parts(client, NS(), '#PY0', 'weight'))
    assert 'Player' in parts[0] and 'No weight' in parts[0]
    assert members.WEIGHT_WARNING in parts[0] and members.UNAVAILABLE not in parts[0]


@pytest.mark.parametrize('failure,failed_event,new_parts', [
    (TimeoutError(), ('delete', 102), ['new0', 'new1']),
    (OSError('connection failed'), ('edit', 102), ['new0', 'new1', 'new2']),
    (TimeoutError(), ('create', 104), ['new0', 'new1', 'new2', 'new3', 'new4']),
])
def test_transport_failure_after_successful_mutation_invalidates_receipt(
        monkeypatch, failure, failed_event, new_parts):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch, ('old0', 'old1', 'old2'))
        loader.return_value = new_parts
        rest.fail, rest.fail_exc = failed_event, failure
        ctx = Context(rest, first)
        action = panel.controls['weight'].split(':', 1)[1]
        await members.sort_members(ctx, action, object(), bot, object())
        assert ('edit', 101) in rest.events and rest.events.index(('edit', 101)) < rest.events.index(failed_event)
        assert not panel.valid and ctx.responses[-1][0] == members.RERUN
        if failed_event == ('create', 104):
            assert panel.message_ids == [100, 101, 102, 103]
        previous = list(rest.events)
        await members.sort_members(ctx, action, object(), bot, object())
        assert rest.events == previous
    run(scenario())


def test_initial_transport_timeout_retains_every_successfully_sent_part(monkeypatch):
    async def scenario():
        rest = Rest()
        rest.fail, rest.fail_exc = ('edit', 100), TimeoutError()
        ctx = Context(rest)
        monkeypatch.setattr(members, 'load_parts', AsyncMock(return_value=['a', 'b']))
        await members.show_members(ctx, object(), NS(rest=rest), object(), '#PY0')
        assert list(rest.messages) == [100, 101]
        assert members._panels[100].message_ids == [100, 101]
        assert not members._panels[100].valid
        assert ctx.responses[-1][0] == members.RERUN
    run(scenario())


def test_overflow_manifest_publishes_and_edits_every_part_then_shrinks_to_inline(monkeypatch):
    import json
    async def scenario():
        texts = [f'Row {index}' for index in range(20)]
        rest, bot, initial_ctx, panel, first, loader = await publish(
            monkeypatch, texts, start_id=2**63,
        )
        original_ids = list(panel.message_ids)
        assert len(original_ids) == 20 and panel.attachment_manifest
        attachment = initial_ctx.initial_edits[-1]['attachments'][0]
        assert json.loads(attachment.data) == original_ids
        assert all(len(cid) <= 100 for cid in panel.controls.values())
        assert all('members-parts' not in text for text in texts)
        assert [rest.messages[mid].components[0].components[0].content for mid in original_ids] == texts
        action = panel.controls['weight'].split(':', 1)[1]
        loader.return_value = [f'Updated {index}' for index in range(20)]
        ctx = Context(rest, first)
        await members.sort_members(ctx, action, object(), bot, object())
        assert panel.message_ids == original_ids and panel.attachment_manifest
        assert [rest.messages[mid].components[0].components[0].content for mid in original_ids] == loader.return_value
        assert json.loads(ctx.initial_edits[-1]['attachments'][0].data) == original_ids
        action = panel.controls['role'].split(':', 1)[1]
        loader.return_value = ['one row']
        await members.sort_members(ctx, action, object(), bot, object())
        assert panel.message_ids == original_ids[:1] and not panel.attachment_manifest
        assert ctx.initial_edits[-1]['attachments'] == []
        assert set(rest.messages) == {original_ids[0]}
        assert not ctx.responses
    run(scenario())


def test_load_parts_has_no_twelve_part_limit(monkeypatch):
    clan = NS(name='Fixture', members=[NS(tag='#PY0', name='Player', town_hall=17, role=coc.Role.member)])
    monkeypatch.setattr(members, '_weights', AsyncMock(return_value=({'#PY0': None}, False)))
    monkeypatch.setattr(members.war_lineup, 'owners_for', AsyncMock(return_value=({}, True)))
    monkeypatch.setattr(members, 'discord_names', AsyncMock(return_value={}))
    expected = [f'part {index}' for index in range(20)]
    monkeypatch.setattr(members.clan_members, 'render_parts', lambda *_args, **_kw: expected)
    assert run(members.load_parts(NS(get_clan=AsyncMock(return_value=clan)), NS(), '#PY0', 'th')) == expected


@pytest.mark.parametrize('source', [None, '', '  '])
def test_unconfigured_saved_source_warns_even_with_successful_feed(monkeypatch, source):
    if source is None:
        monkeypatch.delenv('CWL_WEB_DB_PATH', raising=False)
    else:
        monkeypatch.setenv('CWL_WEB_DB_PATH', source)
    monkeypatch.setattr(members, 'feed_weights', AsyncMock(return_value={'#PY0': 145000}))
    saved = lambda *_: pytest.fail('Unconfigured saved source must not open a database')
    monkeypatch.setattr(members, 'replacement_saved_weights', saved)
    assert run(members._weights(['#PY0'])) == ({'#PY0': 145000}, True)


def test_cancellation_after_partial_update_propagates_and_disables_stale_controls(monkeypatch):
    async def scenario():
        rest, bot, _, panel, first, loader = await publish(monkeypatch, ('old0', 'old1', 'old2'))
        loader.return_value = ['new0', 'new1', 'new2']
        rest.fail, rest.fail_exc = ('edit', 102), asyncio.CancelledError()
        ctx = Context(rest, first)
        action = panel.controls['weight'].split(':', 1)[1]
        with pytest.raises(asyncio.CancelledError):
            await members.sort_members(ctx, action, object(), bot, object())
        assert ('edit', 101) in rest.events and not panel.valid
        previous = list(rest.events)
        await members.sort_members(ctx, action, object(), bot, object())
        assert rest.events == previous
        assert ctx.responses[-1][0] == members.RERUN
    run(scenario())
