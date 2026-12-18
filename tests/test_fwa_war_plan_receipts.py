"""Synthetic confirmed receipts: binding, corrections, ambiguity and strike policy."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from utils.fwa_war_plan_store import WarPlanStore, capture_binding
from utils.strike_store import war_key
from tests.test_strike_streaks import Collection, setup, war, GUILD, CLAN


def fixture():
    db, service = setup()
    db.clans.rows['clan']['type'] = 'FWA'
    db.fwa_war_plans = Collection()
    db.fwa_war_plans.create_index = AsyncMock()
    return db, service, WarPlanStore(db)


async def record(store, current, outcome='mismatch', message=1, **overrides):
    binding = {'clan_tag': CLAN, 'opponent_tag': current['opponent_tag'],
               'opponent_name': 'Enemy', 'bound': True,
               'preparation_start': current['end_time'] - timedelta(days=2),
               'war_end': current['end_time']}
    posted_at = overrides.pop('posted_at', current['end_time'] - timedelta(hours=1))
    binding.update(overrides)
    await store.record(guild_id=GUILD, message_id=message, channel_id=7, actor_id=8,
                       outcome=outcome, binding=binding, posted_at=posted_at)


@pytest.mark.parametrize('state,bound', [('preparation', True), ('inWar', True), ('notInWar', False)])
def test_capture_binding(state, bound):
    async def run():
        end = war(0)['end_time']
        current = SimpleNamespace(state=state, opponent=SimpleNamespace(tag='#8GG8', name='Enemy'),
            preparation_start_time=SimpleNamespace(time=end-timedelta(days=2)),
            end_time=SimpleNamespace(time=end))
        client = SimpleNamespace(get_clan_war=AsyncMock(return_value=current))
        result = await capture_binding(client, CLAN, 'Enemy')
        assert result['bound'] is bound
        if bound:
            assert result['war_end'] == end and result['opponent_tag'] == '#8GG8'
        conflict = await capture_binding(client, CLAN, 'Next opponent')
        assert not conflict['bound']
    asyncio.run(run())


@pytest.mark.parametrize('outcome,strikes', [('mismatch', 0), ('win', 1), ('lose', 0), ('blacklisted', 0), (None, 0)])
def test_fwa_policy(outcome, strikes):
    async def run():
        db, service, store = fixture()
        current = war(0, attacks=0)
        if outcome:
            await record(store, current, outcome)
        result = await service.process_war(GUILD, current)
        assert result['strikes'] == strikes
        row = next(iter(db.strike_records.rows.values()))
        assert row['kind'] == ('mismatch' if outcome == 'mismatch' else 'strike' if outcome == 'win' else 'plan_neutral')
        if outcome is None:
            assert row['war_plan_reason'] == 'War plan not found'
        # Repeated processing must not relabel an already finalized receipt.
        await record(store, current, 'win' if outcome == 'mismatch' else 'mismatch', message=2,
                     posted_at=current['end_time']-timedelta(minutes=1))
        await service.process_war(GUILD, current)
        assert next(iter(db.strike_records.rows.values()))['kind'] == row['kind']
    asyncio.run(run())


@pytest.mark.parametrize('kind', ['CWL', 'Tactical', 'Flexible Fun', 'fwa'])
def test_non_fwa_ignores_mismatch(kind):
    async def run():
        db, service, store = fixture()
        db.clans.rows['clan']['type'] = kind
        current = war(0, attacks=0)
        await record(store, current)
        assert (await service.process_war(GUILD, current))['strikes'] == (0 if kind == 'CWL' else 1)
    asyncio.run(run())


def test_latest_confirmed_correction_wins_and_rename_uses_tag():
    async def run():
        _, _, store = fixture()
        current = war(0)
        await record(store, current)
        await record(store, current, 'win', message=2, posted_at=current['end_time']-timedelta(minutes=1))
        current['opponent_name'] = 'Renamed'
        assert await store.outcome(GUILD, current) == ('win', 'Latest confirmed war plan used')
    asyncio.run(run())


@pytest.mark.parametrize('change', ['late', 'unbound', 'opponent', 'tie', 'start', 'early'])
def test_unclear_receipts_never_suppress(change):
    async def run():
        _, service, store = fixture()
        current = war(0, attacks=0)
        overrides = {'posted_at': current['end_time']+timedelta(seconds=1)} if change == 'late' else {}
        if change == 'unbound': overrides['bound'] = False
        if change == 'opponent': overrides['opponent_tag'] = '#999'
        if change == 'early': overrides['posted_at'] = current['end_time']-timedelta(days=3)
        await record(store, current, **overrides)
        if change == 'tie': await record(store, current, 'win', message=2)
        if change == 'start': await record(store, current, message=2, preparation_start=current['end_time']-timedelta(days=1))
        assert await store.outcome(GUILD, current) == (None, 'War plan unclear')
        assert (await service.process_war(GUILD, current))['strikes'] == 0
    asyncio.run(run())


def test_storage_failure_records_neutral_war():
    async def run():
        db, service, _ = fixture()
        db.fwa_war_plans.find = lambda *args: (_ for _ in ()).throw(RuntimeError('unavailable'))
        assert (await service.process_war(GUILD, war(0, attacks=0)))['strikes'] == 0
        assert next(iter(db.strike_records.rows.values()))['war_plan_reason'] == 'War plan check failed'
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['none', 'send', 'receipt'])
def test_command_records_only_confirmed_post_and_never_retries(monkeypatch, failure):
    from extensions.commands.fwa import war_plans
    from tests.test_fwa_war_messages import Context, mongo
    async def run():
        db = mongo()
        db.clans = SimpleNamespace(find_one=AsyncMock(return_value={'tag': CLAN, 'announcement_id': 777, 'role_id': 12345, 'type': 'FWA'}))
        db.fwa_war_plans = Collection()
        db.fwa_war_plan_auto = Collection()
        db.fwa_war_plan_alerts = Collection()
        db.fwa_war_plans.create_index = AsyncMock()
        if failure == 'receipt':
            db.fwa_war_plans.insert_one = AsyncMock(side_effect=RuntimeError('storage unavailable'))
        current = SimpleNamespace(state='inWar', opponent=SimpleNamespace(tag='#8GG8', name='Enemy'),
            preparation_start_time=SimpleNamespace(time=war(0)['end_time']-timedelta(days=2)),
            end_time=SimpleNamespace(time=war(0)['end_time']))
        client = SimpleNamespace(get_clan_war=AsyncMock(return_value=current))
        ctx = Context()
        ctx.member.display_name = 'Planner'
        send = AsyncMock(return_value=SimpleNamespace(id=555))
        if failure == 'send': send.side_effect = TimeoutError('uncertain send')
        ctx.client = SimpleNamespace(rest=SimpleNamespace(create_message=send,
            fetch_channel=AsyncMock(return_value=SimpleNamespace(guild_id=20))))
        command = war_plans.WarPlans()
        command.clan_name = f'Clan|{CLAN}|12345'
        command.war_result = 'mismatch'
        command.opponent = 'Enemy'
        await command.invoke(ctx, mongo=db, coc_client=client)
        assert send.await_count == 1
        assert len(db.fwa_war_plans.rows) == (1 if failure == 'none' else 0)
        if failure == 'receipt':
            response = next(event[2] for event in reversed(ctx.events) if event[0] == 'respond')
            assert response['content'].splitlines()[-1] == ('The message was posted, but its war plan record could not be saved. '
                                                       'Strikes use only saved, confirmed war plans. If no record is saved, the normal rules apply.')
            assert response['ephemeral'] is True
            assert response['user_mentions'] is False and response['role_mentions'] is False and response['mentions_everyone'] is False
            assert 'Error Posting Message' not in str(ctx.events)
        if failure == 'none':
            receipt = db.fwa_war_plans.rows['20:555']
            assert receipt['bound'] and receipt['outcome'] == 'mismatch'
    asyncio.run(run())


@pytest.mark.parametrize('outcome,expected', [('mismatch', 0), ('win', 1), ('lose', 0), ('blacklisted', 0), (None, 0)])
def test_import_uses_receipts_without_rewriting_existing_rows(outcome, expected):
    async def run():
        db, service, store = fixture()
        db.strike_imports = Collection()
        current = war(0, attacks=0)
        if outcome: await record(store, current, outcome)
        preview = await service.preview_import(GUILD, [current], 9)
        assert preview['strikes'] == expected
        result = await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']])
        assert result['strikes'] == expected and result['applied'] == 1
        saved = dict(next(iter(db.strike_records.rows.values())))
        await record(store, current, 'win', message=2, posted_at=current['end_time']-timedelta(minutes=1))
        later = await service.preview_import(GUILD, [current], 9)
        await service.apply_import(GUILD, later['preview_id'], 9, war_keys=[war['war_key'] for war in later['war_list']])
        assert next(iter(db.strike_records.rows.values())) == saved
    asyncio.run(run())


def test_changed_mismatch_preview_requires_new_review():
    async def run():
        db, service, store = fixture()
        db.strike_imports = Collection()
        current = war(0, attacks=0)
        await record(store, current)
        preview = await service.preview_import(GUILD, [current], 9)
        await record(store, current, 'win', message=2, posted_at=current['end_time']-timedelta(minutes=1))
        result = await service.apply_import(GUILD, preview['preview_id'], 9, war_keys=[war['war_key'] for war in preview['war_list']])
        assert result['applied'] == 0 and not db.strike_records.rows
        assert result['deferred_accounts'][0]['reason'] == 'War plan changed; create a new preview'
    asyncio.run(run())


@pytest.mark.parametrize('typed', ['  ENEMY   CLAN ', '#8gg8'])
def test_binding_normalizes_name_or_uses_explicit_tag(typed):
    async def run():
        end = war(0)['end_time']
        current = SimpleNamespace(state='inWar', opponent=SimpleNamespace(tag='#8GG8', name='Enemy  Clan'),
            preparation_start_time=SimpleNamespace(time=end-timedelta(days=2)), end_time=SimpleNamespace(time=end))
        result = await capture_binding(SimpleNamespace(get_clan_war=AsyncMock(return_value=current)), CLAN, typed)
        assert result['bound']
    asyncio.run(run())


def test_unbound_next_opponent_does_not_shadow_bound_receipt():
    async def run():
        _, _, store = fixture()
        current = war(0)
        await record(store, current)
        await record(store, current, 'win', message=2, bound=False, opponent_tag='#999')
        assert await store.outcome(GUILD, current) == ('mismatch', 'Confirmed war plan used')
    asyncio.run(run())


def test_shifted_war_end_uses_preparation_identity_and_keeps_receipt_immutable():
    async def run():
        db, _, store = fixture()
        original = war(0)
        preparation = original['end_time'] - timedelta(days=2)
        await record(store, original)
        saved = dict(next(iter(db.fwa_war_plans.rows.values())))
        shifted = {**original, 'preparation_start_time': preparation,
                   'end_time': original['end_time'] + timedelta(minutes=33)}
        assert await store.outcome(GUILD, shifted) == ('mismatch', 'Confirmed war plan used (end time moved)')
        assert await store.outcome(GUILD, {key: value for key, value in shifted.items()
                                         if key != 'preparation_start_time'}) == (None, 'War plan not found')
        assert next(iter(db.fwa_war_plans.rows.values())) == saved
    asyncio.run(run())


@pytest.mark.parametrize('change', ['late', 'unbound', 'tie', 'early'])
def test_shifted_war_end_keeps_receipt_ambiguity_guards(change):
    async def run():
        _, _, store = fixture()
        original = war(0)
        preparation = original['end_time'] - timedelta(days=2)
        shifted = {**original, 'preparation_start_time': preparation,
                   'end_time': original['end_time'] + timedelta(minutes=33)}
        overrides = {}
        if change == 'late':
            overrides['posted_at'] = shifted['end_time'] + timedelta(seconds=1)
        if change == 'unbound':
            overrides['bound'] = False
        if change == 'early':
            overrides['posted_at'] = preparation - timedelta(seconds=1)
        await record(store, original, **overrides)
        if change == 'tie':
            await record(store, original, outcome='win', message=2)
        reason = 'War plan not found' if change == 'unbound' else 'War plan unclear'
        assert await store.outcome(GUILD, shifted) == (None, reason)
    asyncio.run(run())


@pytest.mark.parametrize('changed', ['preparation', 'opponent'])
def test_modern_outcome_excludes_receipts_from_other_war_identity(changed):
    async def run():
        _, _, store = fixture()
        original = war(0)
        preparation = original['end_time'] - timedelta(days=2)
        overrides = ({'preparation_start': preparation + timedelta(days=1)}
                     if changed == 'preparation' else {'opponent_tag': '#999'})
        await record(store, original, **overrides)
        shifted = {**original, 'preparation_start_time': preparation,
                   'end_time': original['end_time'] + timedelta(minutes=33)}
        assert await store.outcome(GUILD, shifted) == (None, 'War plan not found')
        await record(store, original, outcome='win', message=2)
        assert await store.outcome(GUILD, shifted) == ('win', 'Confirmed war plan used (end time moved)')
    asyncio.run(run())


def test_shifted_war_end_allows_plan_posted_before_new_end():
    async def run():
        _, _, store = fixture()
        original = war(0)
        await record(store, original, posted_at=original['end_time'] + timedelta(minutes=1))
        shifted = {**original, 'preparation_start_time': original['end_time'] - timedelta(days=2),
                   'end_time': original['end_time'] + timedelta(minutes=33)}
        assert await store.outcome(GUILD, shifted) == ('mismatch', 'Confirmed war plan used (end time moved)')
    asyncio.run(run())


@pytest.mark.parametrize('old_preparation', [None, 'invalid'])
def test_unrelated_malformed_historical_receipt_does_not_hide_current_identity(old_preparation):
    async def run():
        db, _, store = fixture()
        original = war(0)
        preparation = original['end_time'] - timedelta(days=2)
        await record(store, original)
        saved = dict(next(iter(db.fwa_war_plans.rows.values())))
        historical = {**saved, '_id': 'historical', 'message_id': 2,
                      'preparation_start': old_preparation,
                      'war_end': original['end_time'] - timedelta(days=2)}
        db.fwa_war_plans.rows['historical'] = historical
        shifted = {**original, 'preparation_start_time': preparation,
                   'end_time': original['end_time'] + timedelta(minutes=33)}
        binding = {**saved, 'war_end': shifted['end_time']}
        assert (await store.latest(GUILD, binding))['message_id'] == saved['message_id']
        assert await store.outcome(GUILD, shifted) == ('mismatch', 'Confirmed war plan used (end time moved)')
    asyncio.run(run())


def test_shifted_win_plan_creates_strike_at_final_end_without_changing_plan():
    async def run():
        db, service, store = fixture()
        original = war(0, attacks=0)
        await record(store, original, outcome='win')
        saved = dict(next(iter(db.fwa_war_plans.rows.values())))
        shifted = {**original,
                   'preparation_start_time': original['end_time'] - timedelta(days=2),
                   'end_time': original['end_time'] + timedelta(minutes=51)}
        assert await store.outcome(GUILD, shifted) == ('win', 'Confirmed war plan used (end time moved)')
        assert (await service.process_war(GUILD, shifted))['strikes'] == 1
        receipt = next(iter(db.strike_records.rows.values()))
        assert receipt['occurred_at'] == shifted['end_time']
        assert receipt['war_key'] == war_key(shifted)
        assert receipt['war_plan_reason'] == 'Confirmed war plan used (end time moved)'
        assert next(iter(db.fwa_war_plans.rows.values())) == saved
    asyncio.run(run())


def test_later_shifted_plan_correction_wins_and_creates_strike():
    async def run():
        db, service, store = fixture()
        original = war(0, attacks=0)
        await record(store, original, outcome='lose')
        await record(store, original, outcome='win', message=2,
                     posted_at=original['end_time'] - timedelta(minutes=1))
        shifted = {**original,
                   'preparation_start_time': original['end_time'] - timedelta(days=2),
                   'end_time': original['end_time'] + timedelta(minutes=51)}
        assert await store.outcome(GUILD, shifted) == ('win', 'Confirmed war plan used (end time moved)')
        assert (await service.process_war(GUILD, shifted))['strikes'] == 1
        receipt = next(iter(db.strike_records.rows.values()))
        assert receipt['war_key'] == war_key(shifted)
        assert receipt['war_plan_reason'] == 'Confirmed war plan used (end time moved)'
    asyncio.run(run())


def test_exact_end_plan_wins_over_conflicting_preparation_fallback():
    async def run():
        _, _, store = fixture()
        original = war(0)
        preparation = original['end_time'] - timedelta(days=2)
        await record(store, original, outcome='lose')
        shifted = {**original, 'preparation_start_time': preparation,
                   'end_time': original['end_time'] + timedelta(minutes=51)}
        await record(store, shifted, outcome='win', message=2, preparation_start=preparation)
        assert await store.outcome(GUILD, shifted) == ('win', 'Confirmed war plan used')
    asyncio.run(run())


def test_shifted_ignore_late_keeps_historical_cleanup_semantics():
    async def run():
        _, _, store = fixture()
        original = war(0)
        preparation = original['end_time'] - timedelta(days=2)
        shifted = {**original, 'preparation_start_time': preparation,
                   'end_time': original['end_time'] + timedelta(minutes=51)}
        await record(store, original, outcome='win')
        await record(store, original, outcome='lose', message=2,
                     posted_at=shifted['end_time'] + timedelta(seconds=1))
        assert await store.outcome(GUILD, shifted) == (None, 'War plan unclear')
        assert await store.outcome(GUILD, shifted, ignore_late=True) == (
            'win', 'Confirmed war plan used (end time moved)')
    asyncio.run(run())


def test_invalid_exact_plan_does_not_fall_back_to_an_older_plan():
    async def run():
        _, _, store = fixture()
        original = war(0)
        preparation = original['end_time'] - timedelta(days=2)
        shifted = {**original, 'preparation_start_time': preparation,
                   'end_time': original['end_time'] + timedelta(minutes=51)}
        await record(store, original, outcome='win')
        await record(store, shifted, outcome='lose', message=2, preparation_start=preparation,
                     posted_at=shifted['end_time'] + timedelta(seconds=1))
        assert await store.outcome(GUILD, shifted) == (None, 'War plan unclear')
    asyncio.run(run())


def test_shifted_plan_stays_with_its_guild_and_clan():
    async def run():
        _, _, store = fixture()
        original = war(0)
        await record(store, original, outcome='win')
        shifted = {**original, 'preparation_start_time': original['end_time'] - timedelta(days=2),
                   'end_time': original['end_time'] + timedelta(minutes=51)}
        assert await store.outcome(GUILD + 1, shifted) == (None, 'War plan not found')
        assert await store.outcome(GUILD, shifted | {'clan_tag': '#P2Y'}) == (None, 'War plan not found')
    asyncio.run(run())
