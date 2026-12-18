"""370 waiting-clan replay; all Discord and database calls use local fixtures."""
import asyncio
from copy import deepcopy
from datetime import timedelta

import pytest

from extensions import fwa_war_plan_delivery as delivery
from tests.test_fwa_war_plan_automation import CLAN, fixture, run, seed_record
from tests.test_fwa_war_plan_summary349 import TAGS, component_tree, contents, nodes, open_pings
from utils.fwa_war_plan_auto import WarPlanAutomationStore, binding_key
from utils.fwa_war_plan_service import GUILD
from utils.fwa_war_plan_store import instant

NAMES = ['WONDER WALL', 'Edrag Rush', 'CoT Wildlings', 'Four and Twenty', 'THE HORDE', 'PlaneClashers', 'ClashofThrones']


async def replay_fixture():
    f = fixture()
    b = await seed_record(f, sync_number=605, current_war_state='active')
    tags = [CLAN] + TAGS[:6]
    for index, tag in enumerate(tags):
        raw = {**f.clan, '_id': f'clan{index}', 'tag': tag, 'name': NAMES[index]}
        if index == 0:
            f.db.clans.rows['clan'].update(raw)
        else:
            f.db.clans.rows[raw['_id']] = raw
        record = deepcopy(f.db.fwa_points.rows[CLAN.lstrip('#')])
        record.update(_id=tag.lstrip('#'), current_opponent_name='Enemy',
                      coc_war_key=binding_key(b) if index < 2 else 'old-war',
                      status='caught_up' if index < 2 else 'pending')
        f.db.fwa_points.rows[record['_id']] = record
    async def war_for(tag):
        war = deepcopy(f.war)
        war.clan.tag = tag
        return war
    f.coc.get_clan_war.side_effect = war_for
    f.tags = tags
    return f


async def replay_docs():
    f = await replay_fixture()
    for tag in f.tags[:2]:
        await delivery.observe(f.db, f.coc, f.rest, 99, tag)
    store = WarPlanAutomationStore(f.db)
    before = deepcopy(await store.cycle(GUILD, '605'))
    for tag in f.tags[2:]:
        record = f.db.fwa_points.rows[tag.lstrip('#')]
        record.update(coc_war_key=record['current_war_key'], status='caught_up')
        await delivery.observe(f.db, f.coc, f.rest, 99, tag)
    return before, await store.cycle(GUILD, '605')


def test_sync605_replay_and_all_seven_auto_post_without_ping():
    async def scenario():
        before, after = await replay_docs()
        tree = component_tree(before)
        rendered = contents(tree)
        assert rendered[0] == '## FWA war plans · Sync 605\n-# 2 of 7 posted'
        assert sum('Waiting for points' in text for text in rendered) == 5
        assert sum(text.startswith('<a:hourglass:1582594822458573001>') for text in rendered) == 5
        assert not any(node.get('label') == 'Post plan' for node in nodes(tree))
        assert not any('Points page' in text for text in rendered)
        assert contents(component_tree(after))[0] == '## All plans posted · Sync 605\n-# 7 of 7 posted'
        assert len(after['rows']) == 7
        assert all(row['state'] == 'handled' for row in after['rows'].values())
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not open_pings(f)
    run(scenario())


@pytest.mark.parametrize('mode', ['failure', 'battle'])
def test_waiting_failure_or_battle_replaces_row_and_pings_once(mode):
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        tag = f.tags[2]
        record = f.db.fwa_points.rows[tag.lstrip('#')]
        record.update(status='failed', last_attempt_war_key=record['current_war_key'])
        if mode == 'battle':
            f.war.state = 'inWar'
        for _ in range(2):
            await delivery.observe(f.db, f.coc, f.rest, 99, tag,
                failure=mode == 'failure', battle=mode == 'battle', expected_key=record['current_war_key'])
        store = WarPlanAutomationStore(f.db)
        target = '605' if mode == 'failure' else instant(f.war.preparation_start_time.time).date().isoformat()
        # A failed older scrape has no sync for this war; preserve date fallback.
        if mode == 'failure':
            target = instant(f.war.preparation_start_time.time).date().isoformat()
        row = await store.row(GUILD, target, tag)
        assert row['state'] == 'open'
        assert row['reason'] == ('Page not updated' if mode == 'failure' else 'Battle day started')
        assert await store.row(GUILD, '605', tag) is None
        assert len(open_pings(f)) == 1
    run(scenario())


@pytest.mark.parametrize('actual', ['606', '2026-12-18'])
def test_real_row_moves_from_waiting_cycle_to_sync_or_date(actual):
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        old = await store.row(GUILD, '605', f.tags[2])
        bound = {**old['binding'], 'bound': True}
        await store.add_row(GUILD, actual, bound, name=old['name'], opponent='Enemy', reason='Page not updated')
        f.rest.edit_message.reset_mock()
        await delivery.publish_alert(f.db, f.rest, GUILD, actual)
        assert await store.row(GUILD, '605', f.tags[2]) is None
        assert (await store.row(GUILD, actual, f.tags[2]))['state'] == 'open'
        assert f.rest.edit_message.await_count >= 1
    run(scenario())


def test_no_sync_document_never_creates_waiting_or_message():
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, f.tags[2], reconcile=True)
        assert not f.db.fwa_war_plan_alerts.rows
        assert not f.rest.create_message.called
    run(scenario())


@pytest.mark.parametrize('minutes,placed', [(60, True), (-60, True), (90, False)])
def test_preparation_window_inclusive_and_newest_numeric_cycle(minutes, placed):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        b = await seed_record(f, sync_number=605, current_war_state='active')
        anchor = {**b, 'preparation_start': (instant(b['preparation_start']) + timedelta(minutes=minutes)).isoformat()}
        for key in ('605', '606', '2026-12-18'):
            await store.add_row(GUILD, key, anchor, name='Anchor', opponent='Enemy', reason='Unknown')
        await store.fill_waiting(GUILD)
        assert bool(await store.row(GUILD, '606', f.tags[2])) is placed
        assert await store.row(GUILD, '605', f.tags[2]) is None
        assert await store.row(GUILD, '2026-12-18', f.tags[2]) is None
    run(scenario())


@pytest.mark.parametrize('change', [{'archived': True}, {'removed': True}, {'type': 'CWL'}])
def test_inactive_and_non_fwa_rows_cleaned_on_next_fill(change):
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        raw = next(row for row in f.db.clans.rows.values() if row['tag'] == f.tags[2])
        raw.update(change)
        await store.fill_waiting(GUILD)
        assert await store.row(GUILD, '605', f.tags[2]) is None
    run(scenario())


def test_concurrent_fill_promotion_restart_and_newer_cycle_leave_one_real_row():
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        tag = f.tags[2]
        record = f.db.fwa_points.rows[tag.lstrip('#')]
        record.update(coc_war_key=record['current_war_key'], status='caught_up')
        await asyncio.gather(store.fill_waiting(GUILD), delivery.observe(f.db, f.coc, f.rest, 99, tag),
                             delivery.observe(f.db, f.coc, f.rest, 99, tag))
        assert (await store.row(GUILD, '605', tag))['state'] == 'handled'
        row = await store.row(GUILD, '605', f.tags[3])
        await store.add_row(GUILD, '606', {**row['binding'], 'clan_tag': f.tags[1]}, name='Anchor', opponent='Enemy', reason='Unknown')
        await WarPlanAutomationStore(f.db).fill_waiting(GUILD)
        assert await store.row(GUILD, '605', f.tags[3]) is None
        assert (await store.row(GUILD, '606', f.tags[3]))['state'] == 'waiting'
        assert not open_pings(f)
    run(scenario())


def test_waiting_names_are_escaped_and_group_order_is_open_unknown_waiting_handled():
    from tests.test_fwa_war_plan_summary349 import row, cycle
    entries = [row(0, 'handled'), row(1, 'waiting', bound=True), row(2, 'unknown'), row(3)]
    entries[1].update(name='**12345678901**', opponent='Enemy @everyone <@123>')
    rendered = contents(component_tree(cycle(entries)))
    assert '**Clan 3**' in rendered[1] and '**Clan 2**' in rendered[2]
    assert 'Waiting for points' in rendered[3] and '**Clan 0**' in rendered[4]
    assert '**12345678901**' not in rendered[3] and '@everyone' not in rendered[3] and '<@123>' not in rendered[3]


def test_restart_after_fill_before_publish_reconciles_pending_summary():
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        b = await seed_record(f, sync_number=605, current_war_state='active')
        await store.add_row(GUILD, '605', b, name='Anchor', opponent='Enemy', reason='Unknown')
        await store.fill_waiting(GUILD)  # Simulated process exit before transport.
        assert (await store.cycle(GUILD, '605'))['waiting_publish_pending'] is True
        await delivery.observe(f.db, f.coc, f.rest, 99, f.tags[2], reconcile=True)
        assert 'message_id' in await store.cycle(GUILD, '605')
        assert not (await store.cycle(GUILD, '605')).get('waiting_publish_pending')
        assert len(open_pings(f)) == 1  # Only the anchor is open, never the waiting rows.
    run(scenario())


def test_stale_fill_snapshot_after_cross_cycle_promotion_prunes_itself(monkeypatch):
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        tag = f.tags[2]
        bound = {**(await store.row(GUILD, '605', tag))['binding'], 'bound': True}
        original = store.change
        inserted = False
        async def promote_before_fill_cas(guild, cycle, transform):
            nonlocal inserted
            if not inserted:
                inserted = True
                await WarPlanAutomationStore(f.db).add_row(guild, '606', bound,
                    name='Promoted', opponent='Enemy', reason='Page not updated')
                await WarPlanAutomationStore(f.db).remove_waiting_other_cycles(guild, '606', bound)
            return await original(guild, cycle, transform)
        monkeypatch.setattr(store, 'change', promote_before_fill_cas)
        await store.fill_waiting(GUILD)
        assert inserted
        assert await store.row(GUILD, '605', tag) is None
        assert (await store.row(GUILD, '606', tag))['state'] == 'open'
    run(scenario())


def test_waiting_fill_preserves_fixture_receipts_and_settings_and_is_idempotent():
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        await delivery.observe(f.db, f.coc, f.rest, 99, f.tags[1])
        protected = {name: deepcopy(getattr(f.db, name).rows) for name in
                     ('clans', 'bot_config', 'fwa_war_plans', 'fwa_war_plan_auto', 'fwa_points')}
        store = WarPlanAutomationStore(f.db)
        before = deepcopy((await store.cycle(GUILD, '605'))['rows'])
        await asyncio.gather(*(store.fill_waiting(GUILD) for _ in range(3)))
        assert (await store.cycle(GUILD, '605'))['rows'] == before
        assert {name: getattr(f.db, name).rows for name in protected} == protected
        assert len(before) == 7
    run(scenario())


@pytest.mark.parametrize('reconcile', [False, True])
def test_matching_scrape_key_with_pending_status_still_waits(reconcile):
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        tag = f.tags[2]
        record = f.db.fwa_points.rows[tag.lstrip('#')]
        record['coc_war_key'] = record['current_war_key']
        await delivery.observe(f.db, f.coc, f.rest, 99, tag, reconcile=reconcile)
        assert (await WarPlanAutomationStore(f.db).row(GUILD, '605', tag))['state'] == 'waiting'
        assert not open_pings(f)
    run(scenario())


def test_stored_receipt_prevents_waiting_even_before_callback():
    from utils.fwa_war_plan_store import WarPlanStore
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        tag = f.tags[2]
        row = await store.row(GUILD, '605', tag)
        await WarPlanStore(f.db).record(guild_id=GUILD, message_id=99999, channel_id=222,
            actor_id=99, outcome='win', binding={**row['binding'], 'bound': True},
            posted_at=instant(row['binding']['preparation_start']), actor_name='Auto', automatic=True)
        await store.fill_waiting(GUILD)
        assert await store.row(GUILD, '605', tag) is None
    run(scenario())


def test_waiting_observation_batches_directory_and_points_reads_once(monkeypatch):
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        calls = {'clans': 0, 'fwa_points': 0}
        for name in calls:
            collection = getattr(f.db, name)
            original = collection.find
            def count_find(*args, _name=name, _original=original, **kwargs):
                calls[_name] += 1
                return _original(*args, **kwargs)
            monkeypatch.setattr(collection, 'find', count_find)
        await delivery.observe(f.db, f.coc, f.rest, 99, f.tags[2], reconcile=True)
        assert calls == {'clans': 1, 'fwa_points': 1}
        assert not open_pings(f)
    run(scenario())


@pytest.mark.parametrize('stale_directory', [False, True])
def test_paused_old_fill_cannot_delete_or_replace_newer_waiting_war(monkeypatch, stale_directory):
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        tag = f.tags[2]
        raw = next(row for row in f.db.clans.rows.values() if row['tag'] == tag)
        if stale_directory:
            raw['archived'] = True
        original = store.change
        advanced = False
        newer_row = None
        async def advance_before_stale_cas(guild, cycle, transform):
            nonlocal advanced, newer_row
            if not advanced:
                advanced = True
                raw.pop('archived', None)
                record = f.db.fwa_points.rows[tag.lstrip('#')]
                current = await WarPlanAutomationStore(f.db).row(GUILD, '605', tag)
                preparation = instant(current['binding']['preparation_start']) + timedelta(minutes=10)
                record['current_war_key'] = '8GG8:' + preparation.strftime('%Y%m%dT%H%M%S.000Z')
                record['current_opponent_name'] = 'Newer opponent'
                await WarPlanAutomationStore(f.db).fill_waiting(GUILD)
                newer_row = deepcopy(await WarPlanAutomationStore(f.db).row(GUILD, '605', tag))
            return await original(guild, cycle, transform)
        monkeypatch.setattr(store, 'change', advance_before_stale_cas)
        await store.fill_waiting(GUILD)
        assert advanced and newer_row['state'] == 'waiting'
        assert await store.row(GUILD, '605', tag) == newer_row
        assert not open_pings(f)
    run(scenario())


@pytest.mark.parametrize('new_state', ['archived', 'removed', 'ended', 'receipt'])
def test_paused_active_fill_does_not_recreate_newly_removed_waiting_row(monkeypatch, new_state):
    from utils.fwa_war_plan_store import WarPlanStore
    async def scenario():
        f = await replay_fixture()
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        tag = f.tags[2]
        raw = next(row for row in f.db.clans.rows.values() if row['tag'] == tag)
        original = store.change
        removed = False
        async def remove_before_stale_cas(guild, cycle, transform):
            nonlocal removed
            if not removed:
                removed = True
                if new_state in ('archived', 'removed'):
                    raw[new_state] = True
                elif new_state == 'ended':
                    f.db.fwa_points.rows[tag.lstrip('#')]['current_war_state'] = 'notInWar'
                else:
                    row = await WarPlanAutomationStore(f.db).row(guild, '605', tag)
                    await WarPlanStore(f.db).record(guild_id=guild, message_id=99999,
                        channel_id=222, actor_id=99, outcome='win',
                        binding={**row['binding'], 'bound': True},
                        posted_at=instant(row['binding']['preparation_start']),
                        actor_name='Auto', automatic=True)
                await WarPlanAutomationStore(f.db).fill_waiting(guild)
                assert await WarPlanAutomationStore(f.db).row(guild, '605', tag) is None
            return await original(guild, cycle, transform)
        monkeypatch.setattr(store, 'change', remove_before_stale_cas)
        await store.fill_waiting(GUILD)
        assert removed
        assert await store.row(GUILD, '605', tag) is None
        assert not open_pings(f)
    run(scenario())


@pytest.mark.parametrize('new_state', ['newer_cycle', 'receipt'])
def test_paused_absent_row_fill_reconciles_newer_placement_or_receipt(monkeypatch, new_state):
    from utils.fwa_war_plan_store import WarPlanStore
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, sync_number=605, current_war_state='active')
        await store.add_row(GUILD, '605', bound, name='Anchor', opponent='Enemy', reason='Unknown')
        tag = f.tags[2]
        original = store.change
        inserted = False
        async def insert_before_stale_cas(guild, cycle, transform):
            nonlocal inserted
            if not inserted:
                inserted = True
                if new_state == 'newer_cycle':
                    await WarPlanAutomationStore(f.db).add_row(guild, '606', bound,
                        name='Anchor', opponent='Enemy', reason='Unknown')
                    await WarPlanAutomationStore(f.db).fill_waiting(guild)
                else:
                    await WarPlanStore(f.db).record(guild_id=guild, message_id=99999,
                        channel_id=222, actor_id=99, outcome='win',
                        binding={**bound, 'clan_tag': tag, 'bound': True},
                        posted_at=instant(bound['preparation_start']), actor_name='Auto', automatic=True)
            return await original(guild, cycle, transform)
        monkeypatch.setattr(store, 'change', insert_before_stale_cas)
        await store.fill_waiting(GUILD)
        assert inserted
        assert await store.row(GUILD, '605', tag) is None
        if new_state == 'newer_cycle':
            assert (await store.row(GUILD, '606', tag))['state'] == 'waiting'
    run(scenario())


@pytest.mark.parametrize('new_state', ['archived', 'removed', 'ended', 'different'])
def test_paused_first_insert_revalidates_concurrent_noop_observation(monkeypatch, new_state):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, sync_number=605, current_war_state='active')
        await store.add_row(GUILD, '605', bound, name='Anchor', opponent='Enemy', reason='Unknown')
        tag = f.tags[2]
        raw = next(row for row in f.db.clans.rows.values() if row['tag'] == tag)
        original = store.change
        advanced = False
        async def advance_before_first_insert(guild, cycle, transform):
            nonlocal advanced
            if not advanced:
                advanced = True
                record = f.db.fwa_points.rows[tag.lstrip('#')]
                if new_state in ('archived', 'removed'):
                    raw[new_state] = True
                elif new_state == 'ended':
                    record['current_war_state'] = 'notInWar'
                else:
                    record['current_war_key'] = '8GG8:20261225T030000.000Z'
                await WarPlanAutomationStore(f.db).fill_waiting(guild)
                assert await WarPlanAutomationStore(f.db).row(guild, '605', tag) is None
            return await original(guild, cycle, transform)
        monkeypatch.setattr(store, 'change', advance_before_first_insert)
        await store.fill_waiting(GUILD)
        assert advanced
        assert await store.row(GUILD, '605', tag) is None
    run(scenario())


def test_changed_waiting_tags_get_bounded_revalidation_and_steady_fill_does_not(monkeypatch):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, sync_number=605, current_war_state='active')
        await store.add_row(GUILD, '605', bound, name='Anchor', opponent='Enemy', reason='Unknown')
        queries = {'clans': [], 'fwa_points': []}
        for name in queries:
            collection = getattr(f.db, name)
            original = collection.find
            def capture(query, *args, _name=name, _original=original, **kwargs):
                queries[_name].append(deepcopy(query))
                return _original(query, *args, **kwargs)
            monkeypatch.setattr(collection, 'find', capture)
        await store.fill_waiting(GUILD)
        assert len(queries['clans']) == len(queries['fwa_points']) == 2
        assert set(queries['fwa_points'][1]['_id']['$in']) == {tag.lstrip('#') for tag in f.tags[2:]}
        assert set(queries['clans'][1]['tag']['$in']) == {value for tag in f.tags[2:] for value in (tag, tag.lstrip('#'))}
        for rows in queries.values():
            rows.clear()
        await store.fill_waiting(GUILD)
        assert len(queries['clans']) == len(queries['fwa_points']) == 1
    run(scenario())


@pytest.mark.parametrize('collection_name', ['clans', 'fwa_points'])
def test_verification_read_failure_removes_only_new_waiting_and_never_renders_it(monkeypatch, collection_name):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, sync_number=605, current_war_state='active')
        await store.add_row(GUILD, '605', bound, name='Real row', opponent='Enemy', reason='Unknown')
        real = deepcopy(await store.row(GUILD, '605', CLAN))
        collection = getattr(f.db, collection_name)
        original = collection.find
        def fail_verification(query, *args, **kwargs):
            if '$in' in query.get('tag' if collection_name == 'clans' else '_id', {}):
                raise TimeoutError('verification unavailable')
            return original(query, *args, **kwargs)
        monkeypatch.setattr(collection, 'find', fail_verification)
        await delivery.publish_alert(f.db, f.rest, GUILD, '605')
        doc = await store.cycle(GUILD, '605')
        assert doc['rows'] == {CLAN.lstrip('#'): real}
        sends = [call.kwargs for call in f.rest.create_message.call_args_list + f.rest.edit_message.call_args_list]
        assert sends
        assert all('Waiting for points' not in str([component.build() for component in send.get('components', [])]) for send in sends)
    run(scenario())


@pytest.mark.parametrize('outcome', ['failure', 'restart', 'promotion'])
def test_stale_observer_cannot_publish_or_verify_another_pending_insert(monkeypatch, outcome):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, sync_number=605, current_war_state='active')
        await store.add_row(GUILD, '605', bound, name='Real row', opponent='Enemy', reason='Unknown')
        stale = WarPlanAutomationStore(f.db)
        stale_ready, resume_stale = asyncio.Event(), asyncio.Event()
        verification_ready, resume_verification = asyncio.Event(), asyncio.Event()
        original_change = stale.change
        paused = False
        async def pause_stale(guild, cycle, transform):
            nonlocal paused
            if not paused:
                paused = True
                stale_ready.set()
                await resume_stale.wait()
            return await original_change(guild, cycle, transform)
        monkeypatch.setattr(stale, 'change', pause_stale)
        original_find = f.db.clans.find
        held = False
        class HeldCursor:
            async def to_list(self, length=None):
                verification_ready.set()
                await resume_verification.wait()
                raise TimeoutError('verification unavailable')
        def hold_verification(query, *args, **kwargs):
            nonlocal held
            if not held and '$in' in query.get('tag', {}):
                held = True
                return HeldCursor()
            return original_find(query, *args, **kwargs)
        monkeypatch.setattr(f.db.clans, 'find', hold_verification)
        stale_task = asyncio.create_task(stale.fill_waiting(GUILD))
        await stale_ready.wait()
        inserting_task = asyncio.create_task(store.fill_waiting(GUILD))
        await verification_ready.wait()
        resume_stale.set()
        await stale_task
        pending = await store.cycle(GUILD, '605')
        assert sum(row.get('waiting_verified') is False for row in pending['rows'].values()) == 5
        assert not any('Waiting for points' in text for text in contents(component_tree(pending)))
        await delivery.publish_filled_alert(f.db, f.rest, GUILD, '605')
        assert not any(call.kwargs.get('components') for call in f.rest.create_message.call_args_list)
        assert not f.rest.edit_message.called
        assert (await store.cycle(GUILD, '605'))['waiting_publish_pending'] is True
        if outcome in ('failure', 'promotion'):
            if outcome == 'promotion':
                row = await store.row(GUILD, '605', f.tags[2])
                await store.add_row(GUILD, '605', {**row['binding'], 'bound': True},
                    name=row['name'], opponent='Enemy', reason='Status needs review', state='unknown')
            resume_verification.set()
            await inserting_task
            assert len((await store.cycle(GUILD, '605'))['rows']) == (2 if outcome == 'promotion' else 1)
            if outcome == 'promotion':
                row = await store.row(GUILD, '605', f.tags[2])
                assert row['state'] == 'unknown' and 'waiting_verified' not in row
        else:
            inserting_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await inserting_task
            await WarPlanAutomationStore(f.db).fill_waiting(GUILD)
            recovered = await store.cycle(GUILD, '605')
            assert sum(row.get('waiting_verified') is True for row in recovered['rows'].values()) == 5
            await delivery.publish_filled_alert(f.db, f.rest, GUILD, '605')
            assert any(call.kwargs.get('components') for call in f.rest.create_message.call_args_list)
    run(scenario())


def test_failed_new_insertion_verification_preserves_existing_verified_waiting(monkeypatch):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, sync_number=605, current_war_state='active')
        await store.add_row(GUILD, '605', bound, name='Real row', opponent='Enemy', reason='Unknown')
        tag = f.tags[-1]
        record = f.db.fwa_points.rows[tag.lstrip('#')]
        record['current_war_state'] = 'notInWar'
        await store.fill_waiting(GUILD)
        before = deepcopy((await store.cycle(GUILD, '605'))['rows'])
        assert len(before) == 5
        record['current_war_state'] = 'active'
        original = f.db.clans.find
        def fail_verification(query, *args, **kwargs):
            if '$in' in query.get('tag', {}):
                raise TimeoutError('verification unavailable')
            return original(query, *args, **kwargs)
        monkeypatch.setattr(f.db.clans, 'find', fail_verification)
        await delivery.publish_alert(f.db, f.rest, GUILD, '605')
        assert (await store.cycle(GUILD, '605'))['rows'] == before
        sends = [call.kwargs for call in f.rest.create_message.call_args_list + f.rest.edit_message.call_args_list]
        assert all('ClashofThrones' not in str([component.build() for component in send.get('components', [])]) for send in sends)
    run(scenario())


def test_fill_reads_only_eight_newest_numeric_cycles_on_both_server_queries(monkeypatch):
    from utils.fwa_war_plan_auto import RECENT_SYNC_CYCLES
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, current_war_state='active')
        old = {**bound, 'preparation_start': (instant(bound['preparation_start']) - timedelta(days=120)).isoformat()}
        for cycle in map(str, range(900, 950)):
            await store.add_row(GUILD, cycle, old, name='Old anchor', opponent='Enemy', reason='Unknown')
        for cycle in ('999', '1000'):
            await store.add_row(GUILD, cycle, bound, name='Current anchor', opponent='Enemy', reason='Unknown')
            f.db.fwa_war_plan_alerts.rows[f'{GUILD}:{cycle}']['created_at'] = instant(old['preparation_start'])
        await store.add_row(GUILD, '2099-01-01', bound, name='Date anchor', opponent='Enemy', reason='Unknown')
        reads, server_limits, bounded_cycles = [], [], []
        original = f.db.fwa_war_plan_alerts.find
        def capture_find(query, projection=None):
            cursor = original(query, projection)
            original_list, original_limit = cursor.to_list, cursor.limit
            def capture_limit(count):
                server_limits.append(count)
                return original_limit(count)
            cursor.limit = capture_limit
            async def capture_list(length=None):
                rows = await original_list(length)
                reads.append((deepcopy(query), projection, length, len(rows)))
                if 'cycle' in query:
                    bounded_cycles.append([row['cycle'] for row in rows])
                return rows
            cursor.to_list = capture_list
            return cursor
        monkeypatch.setattr(f.db.fwa_war_plan_alerts, 'find', capture_find)
        await store.fill_waiting(GUILD)
        numeric_reads = [entry for entry in reads if 'cycle' in entry[0]]
        assert len(numeric_reads) == 2
        assert server_limits == [RECENT_SYNC_CYCLES, RECENT_SYNC_CYCLES]
        assert bounded_cycles[0] == ['1000', '999', '949', '948', '947', '946', '945', '944']
        for query, projection, length, count in numeric_reads:
            assert query == {'guild_id': GUILD, 'cycle': {'$regex': '^[0-9]+$'}}
            assert projection == {'_id': 1, 'guild_id': 1, 'cycle': 1, 'rows': 1, 'waiting_publish_pending': 1}
            assert length == count == RECENT_SYNC_CYCLES == 8
        assert all(query != {'guild_id': GUILD} for query, *_ in reads)
        assert (await store.row(GUILD, '1000', f.tags[2]))['state'] == 'waiting'
        assert await store.row(GUILD, '999', f.tags[2]) is None
        assert await store.row(GUILD, '2099-01-01', f.tags[2]) is None
    run(scenario())


def test_exact_war_query_retains_date_real_row_without_waiting_duplicate(monkeypatch):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, current_war_state='active')
        tag = f.tags[2]
        binding = {**bound, 'clan_tag': tag}
        await store.add_row(GUILD, '605', bound, name='Sync anchor', opponent='Enemy', reason='Unknown')
        await store.add_row(GUILD, '2026-12-18', binding, name='Real date row', opponent='Enemy', reason='Check failed', state='unknown')
        await store.add_row(GUILD, '604', {**binding, 'preparation_start': (instant(binding['preparation_start']) - timedelta(days=2)).isoformat()}, name='Other war', opponent='Enemy', reason='Unknown')
        await store.add_row(GUILD + 1, '2026-12-18', binding, name='Other guild', opponent='Enemy', reason='Unknown')
        queries = []
        original = f.db.fwa_war_plan_alerts.find
        def capture(query, projection=None):
            queries.append(deepcopy(query))
            return original(query, projection)
        monkeypatch.setattr(f.db.fwa_war_plan_alerts, 'find', capture)
        matching = await store.cycles_for_war(GUILD, binding)
        assert [doc['cycle'] for doc in matching] == ['2026-12-18']
        assert queries[-1] == {'guild_id': GUILD, f'rows.{tag.lstrip("#")}.war_key': binding_key(binding)}
        before = deepcopy((await store.cycle(GUILD, '2026-12-18'))['rows'])
        await store.fill_waiting(GUILD)
        assert await store.row(GUILD, '605', tag) is None
        assert (await store.cycle(GUILD, '2026-12-18'))['rows'] == before
    run(scenario())


def test_bounded_postfill_recheck_finds_concurrent_real_date_row(monkeypatch):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f, current_war_state='active')
        await store.add_row(GUILD, '605', bound, name='Anchor', opponent='Enemy', reason='Unknown')
        tag = f.tags[2]
        real_binding = {**bound, 'clan_tag': tag}
        original = store.change
        inserted = False
        async def add_date_before_fill_cas(guild, cycle, transform):
            nonlocal inserted
            if not inserted:
                inserted = True
                await WarPlanAutomationStore(f.db).add_row(guild, '2026-12-18', real_binding,
                    name='Real date row', opponent='Enemy', reason='Check failed', state='unknown')
            return await original(guild, cycle, transform)
        monkeypatch.setattr(store, 'change', add_date_before_fill_cas)
        await store.fill_waiting(GUILD)
        assert inserted
        assert await store.row(GUILD, '605', tag) is None
        assert (await store.row(GUILD, '2026-12-18', tag))['state'] == 'unknown'
    run(scenario())


@pytest.mark.parametrize('newer_cycle', ['1', '2026-12-18'])
def test_newer_war_guard_queries_exact_clan_history_without_numeric_limit(monkeypatch, newer_cycle):
    async def scenario():
        f = await replay_fixture()
        store = WarPlanAutomationStore(f.db)
        bound = await seed_record(f)
        for cycle in map(str, range(900, 950)):
            await store.add_row(GUILD, cycle, {**bound, 'clan_tag': f.tags[2]},
                name='Unrelated clan', opponent='Enemy', reason='Unknown')
        await store.add_row(GUILD, '1000', bound, name='Same war', opponent='Enemy', reason='Unknown')
        newer = {**bound, 'preparation_start': (instant(bound['preparation_start']) + timedelta(days=2)).isoformat()}
        await store.add_row(GUILD, newer_cycle, newer, name='Newer war', opponent='Enemy', reason='Unknown')
        reads = []
        original = f.db.fwa_war_plan_alerts.find
        def capture(query, projection=None):
            cursor = original(query, projection)
            original_list = cursor.to_list
            async def capture_list(length=None):
                rows = await original_list(length)
                reads.append((deepcopy(query), projection, length, len(rows)))
                return rows
            cursor.to_list = capture_list
            return cursor
        monkeypatch.setattr(f.db.fwa_war_plan_alerts, 'find', capture)
        assert await store.newer_war_observed(GUILD, bound)
        clan = CLAN.lstrip('#')
        assert reads == [({'guild_id': GUILD, f'rows.{clan}.binding.preparation_start': {'$exists': True}},
                          {'_id': 0, f'rows.{clan}.war_key': 1, f'rows.{clan}.binding.preparation_start': 1}, None, 2)]
        del f.db.fwa_war_plan_alerts.rows[f'{GUILD}:{newer_cycle}']
        assert not await store.newer_war_observed(GUILD, bound)
    run(scenario())
