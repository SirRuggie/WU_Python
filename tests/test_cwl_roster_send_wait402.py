"""Roster send waits use isolated SQLite and Mongo fixtures only."""

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cwl_web.roster_sequence_jobs import SequenceJobs
from tests.test_cwl_dashboard_integration import MemoryMongo
from tests import test_cwl_roster_sequence_store as sequence_fixtures
from utils import cwl_campaign, cwl_web_bridge
from utils.cwl_roster_messages import clan_image_message, closing_message

NOW = datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc)


@pytest.fixture
def sequence_case():
    case = sequence_fixtures.SequenceStoreTests()
    case.setUp()
    case.args['plan'] = {
        'clans': [{'tag': '#ABC', 'request_id': 'b' * 24,
                   'frozen': {'name': 'Clan', 'league': 'Gold', 'season_label': 'November',
                              'payload': clan_image_message('Clan', '#ABC')}}],
        'closing': {'request_id': 'c' * 24, 'payload': closing_message()},
    }
    case.images.prepare_sequence(**case.args)
    case.mongo = MemoryMongo()
    case.jobs = SequenceJobs({'store': case.store, 'manage_bridge_mongo': case.mongo})
    case.jobs.authorized = AsyncMock(return_value=True)
    case.transport = SimpleNamespace(
        image=AsyncMock(return_value='123456789012345680'),
        closing=AsyncMock(return_value='123456789012345681'),
    )
    yield case
    case.doCleanups()


async def install_send(case, *, status='sending', at=NOW, pool='lazy'):
    guild = __import__('cwl_web.server_management', fromlist=['GUILD_ID']).GUILD_ID
    loaded = await cwl_campaign.load_campaign(case.mongo, guild, case.args['cycle'])
    channel = int(case.args['channel'])
    loaded['campaign']['messages']['roster']['variants'][pool]['destination_channel_id'] = channel
    row = {
        '_id': cwl_web_bridge.request_id(guild, case.args['cycle'], pool),
        'kind': cwl_web_bridge.REQUEST_KIND, 'guild_id': guild,
        'cycle': case.args['cycle'], 'pool': pool, 'status': status,
        'publication_version': 1, 'generation': cwl_web_bridge.campaign_generation(loaded),
        'channel_id': channel, 'requested_by': int(case.args['actor']),
        'sequence_id': case.args['sequence_id'], 'started_at': at.isoformat(),
        'updated_at': at.isoformat(),
    }
    loaded['uncertain_occurrences'] = [f"{case.args['cycle']}|roster|{pool}"]
    with case.store.tx() as db:
        db.execute('UPDATE roster_image_sequences SET generation=? WHERE sequence_id=?',
                   (row['generation'], case.args['sequence_id']))
    await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': row}, upsert=True)
    return loaded, row


@pytest.mark.parametrize('status', ['sending', 'pending'])
def test_marker_during_send_waits_then_receipt_delivers_images_once(sequence_case, status):
    asyncio.run(marker_scenario(sequence_case, status))


async def marker_scenario(sequence_case, status):
    case = sequence_case
    loaded, row = await install_send(case, status=status)
    with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
         patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()), \
         patch('cwl_web.roster_sequence_jobs.SequenceTransport', return_value=case.transport), \
         patch('cwl_web.roster_sequence_jobs.queue_roster_send', AsyncMock()) as queue:
        await case.jobs.advance(case.args['sequence_id'])
        assert case.images.sequence(case.args['sequence_id'])['status'] == 'awaiting_announcement'
        case.transport.image.assert_not_awaited()
        loaded['deliveries'] = [{
            'status': 'sent', 'occurrence_id': loaded['uncertain_occurrences'][0],
            'channel_id': row['channel_id'], 'message_id': '123456789012345682',
        }]
        await case.jobs.advance(case.args['sequence_id'])
        await case.jobs.advance(case.args['sequence_id'])
        queue.assert_not_awaited()
    assert case.images.sequence(case.args['sequence_id'])['status'] == 'complete'
    case.transport.image.assert_awaited_once()
    case.transport.closing.assert_awaited_once()


@pytest.mark.parametrize('status', ['pending', 'sending'])
@pytest.mark.parametrize(('stamp', 'expected'), [
    (NOW - timedelta(minutes=4, seconds=59), 'wait'),
    (NOW - timedelta(minutes=5), 'uncertain'),
    (NOW - timedelta(minutes=5, seconds=1), 'uncertain'),
    (NOW.replace(tzinfo=None), 'wait'),
    (NOW.astimezone(timezone(timedelta(hours=-5))), 'wait'),
    (NOW + timedelta(seconds=4), 'wait'),
    (NOW + timedelta(seconds=6), 'uncertain'),
    (None, 'uncertain'),
    ('bad-time', 'uncertain'),
    (42, 'uncertain'),
])
def test_durable_wait_deadline_and_clock_validation(sequence_case, status, stamp, expected):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status=status)
        value = stamp.isoformat() if isinstance(stamp, datetime) else stamp
        row['updated_at'] = value
        row['started_at'] = value
        await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': row})
        before = dict(case.mongo.bot_config.documents[row['_id']])
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            first = await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool'])
            second = await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool'])
        assert first == second
        assert first['status'] == (status if expected == 'wait' else expected)
        if expected == 'uncertain':
            assert first['error'] == 'The send did not finish. Check Discord.'
        assert case.mongo.bot_config.documents[row['_id']] == before
    asyncio.run(scenario())


def test_pending_uses_updated_time_and_sending_uses_started_time(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case)
        old = (NOW - timedelta(minutes=6)).isoformat()
        await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': {'started_at': old}})
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            assert (await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool']))['status'] == 'uncertain'
            await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': {'status': 'pending'}})
            assert (await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool']))['status'] == 'pending'
            await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': {'status': 'sending'}, '$unset': {'started_at': ''}})
            assert (await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool']))['status'] == 'sending'
    asyncio.run(scenario())


@pytest.mark.parametrize(('field', 'value'), [
    ('guild_id', 1), ('cycle', '2027-01'), ('pool', 'main'),
])
def test_different_request_fields_cannot_hide_uncertainty(sequence_case, field, value):
    async def scenario():
        loaded, row = await install_send(sequence_case)
        await sequence_case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': {field: value}})
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            result = await cwl_web_bridge.get_roster_send_status(sequence_case.mongo, row['guild_id'], row['cycle'], row['pool'])
        assert result['status'] == 'uncertain'
    asyncio.run(scenario())


@pytest.mark.parametrize('field', ['channel_id', 'revision', 'generation'])
def test_different_existing_claim_metadata_stays_uncertain(sequence_case, field):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case)
        await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': {'revision': '1'}})
        claim = {'at': NOW.isoformat(), 'generation': row['generation'], field: 'other'}
        occurrence = loaded['uncertain_occurrences'][0]
        await case.mongo.bot_config.update_one({'_id': cwl_campaign.cycle_id(row['guild_id'], row['cycle'])},
            {'$set': {'delivery_claims': {occurrence: claim}}}, upsert=True)
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            result = await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool'])
        assert result['status'] == 'uncertain'
    asyncio.run(scenario())


@pytest.mark.parametrize('status', [None, 'uncertain', 'failed', 'stale', 'sent'])
def test_marker_without_an_active_row_stays_uncertain(sequence_case, status):
    async def scenario():
        loaded, row = await install_send(sequence_case)
        if status is None:
            await sequence_case.mongo.bot_config.delete_one({'_id': row['_id']})
        else:
            await sequence_case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': {'status': status}})
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)):
            result = await cwl_web_bridge.get_roster_send_status(sequence_case.mongo, row['guild_id'], row['cycle'], row['pool'])
        assert result['status'] == 'uncertain'
    asyncio.run(scenario())


@pytest.mark.parametrize('status', ['failed', 'stale'])
def test_without_marker_failure_rows_keep_their_status(sequence_case, status):
    async def scenario():
        loaded, row = await install_send(sequence_case, status=status)
        loaded['uncertain_occurrences'] = []
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)):
            result = await cwl_web_bridge.get_roster_send_status(sequence_case.mongo, row['guild_id'], row['cycle'], row['pool'])
        assert result == row
    asyncio.run(scenario())


def test_crash_deadline_stops_once_and_late_receipt_requires_staff_continuation(sequence_case, caplog):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case)
        clock = [NOW]
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', side_effect=lambda: clock[0].isoformat()), \
             patch('cwl_web.roster_sequence_jobs.SequenceTransport', return_value=case.transport), \
             patch('cwl_web.roster_sequence_jobs.queue_roster_send', AsyncMock()) as queue:
            await case.jobs.advance(case.args['sequence_id'])
            # A new dashboard process reads the original durable row after a crash.
            restarted = SequenceJobs(case.jobs.app)
            restarted.authorized = case.jobs.authorized
            clock[0] += timedelta(minutes=5, seconds=1)
            await restarted.advance(case.args['sequence_id'])
            await restarted.advance(case.args['sequence_id'])
            job = case.images.sequence(case.args['sequence_id'])
            assert job['status'] == 'stopped'
            assert job['error'] == 'The send did not finish. Check Discord.'
            loaded['deliveries'] = [{'status': 'sent', 'occurrence_id': loaded['uncertain_occurrences'][0],
                                    'channel_id': row['channel_id'], 'message_id': '123456789012345682'}]
            await restarted.advance(case.args['sequence_id'])
            case.transport.image.assert_not_awaited()
            bridge = await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool'])
            assert bridge['status'] == 'sent'
            # Exercise the actual explicit Post clan images now endpoint.
            from cwl_web.roster_sequence_review import assume_announcement
            body = {'sequence_id': job['sequence_id'], 'version': job['target_version'],
                    'channel_id': job['channel_id'], 'confirm_no_pings': True}
            with patch('cwl_web.roster_image_posts.staff', return_value={'user_id': case.args['actor']}), \
                 patch('cwl_web.app._json', AsyncMock(return_value=body)), \
                 patch('cwl_web.app._sid', return_value=1), \
                 patch('cwl_web.manage_bridge._pool', return_value='lazy'):
                response = await assume_announcement(case.jobs.request)
                assert response.status == 202
            await restarted.advance(case.args['sequence_id'])
            await restarted.advance(case.args['sequence_id'])
            queue.assert_not_awaited()
        case.transport.image.assert_awaited_once()
        case.transport.closing.assert_awaited_once()
        records = [record for record in caplog.records if record.message.startswith('Roster sequence stopped')]
        assert len(records) == 1
        assert f"sequence={case.args['sequence_id']} pool=lazy bridge_status=uncertain" in records[0].message
        assert 'The send did not finish. Check Discord.' in records[0].message
    asyncio.run(scenario())


@pytest.mark.parametrize('status', ['pending', 'sending'])
def test_concurrent_real_main_and_lazy_queues_finish_each_sequence_once(sequence_case, status):
    async def scenario():
        case = sequence_case
        loaded, lazy = await install_send(case, status=status)
        main_args = case.args | {
            'sequence_id': 'd' * 24, 'pool': 'main',
            'plan': {'clans': [{'tag': '#DEF', 'request_id': 'e' * 24,
                               'frozen': {'name': 'Main clan', 'league': 'Gold', 'season_label': 'November',
                                          'payload': clan_image_message('Main clan', '#DEF')}}],
                     'closing': {'request_id': 'f' * 24, 'payload': closing_message()}},
            'generation': lazy['generation'],
        }
        case.images.prepare_sequence(**main_args)
        main = lazy | {'_id': cwl_web_bridge.request_id(lazy['guild_id'], lazy['cycle'], 'main'),
                       'pool': 'main', 'sequence_id': main_args['sequence_id']}
        # Queue both requests through the public bridge before their native markers appear.
        await case.mongo.bot_config.delete_one({'_id': lazy['_id']})
        loaded['uncertain_occurrences'] = []
        loaded['campaign']['messages']['roster']['variants']['main']['destination_channel_id'] = main['channel_id']
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            async def queue(item):
                result = await cwl_web_bridge.queue_roster_send(case.mongo, guild_id=item['guild_id'],
                    cycle=item['cycle'], pool=item['pool'], publication_version=1,
                    expected_generation=item['generation'], expected_channel_id=item['channel_id'],
                    requested_by=item['requested_by'], sequence_id=item['sequence_id'])
                await case.mongo.bot_config.update_one({'_id': item['_id']},
                    {'$set': {'status': status, 'started_at': NOW.isoformat()}})
                return result
            await asyncio.gather(queue(main), queue(lazy))
        loaded['uncertain_occurrences'] = [f"{lazy['cycle']}|roster|main", f"{lazy['cycle']}|roster|lazy"]
        events = []

        async def image(job, item):
            events.append(('image', job['pool']))
            return '123456789012345680' if job['pool'] == 'main' else '123456789012345681'

        async def closing(job, item):
            events.append(('closing', job['pool']))
            return '123456789012345682' if job['pool'] == 'main' else '123456789012345683'

        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()), \
             patch('cwl_web.roster_sequence_jobs.SequenceTransport', return_value=SimpleNamespace(image=image, closing=closing)), \
             patch('cwl_web.roster_sequence_jobs.queue_roster_send', AsyncMock()) as queue:
            await asyncio.gather(case.jobs.advance(lazy['sequence_id']), case.jobs.advance(main['sequence_id']))
            assert events == []
            # One Manage send per occurrence owns each marker, independently of the web request.
            loaded['deliveries'] = [{'status': 'sent', 'occurrence_id': f"{lazy['cycle']}|roster|main",
                                     'channel_id': main['channel_id'], 'message_id': '123456789012345684'}]
            await case.jobs.advance(main['sequence_id'])
            assert case.images.sequence(main['sequence_id'])['status'] == 'complete'
            assert case.images.sequence(lazy['sequence_id'])['status'] == 'awaiting_announcement'
            loaded['deliveries'].append({'status': 'sent', 'occurrence_id': f"{lazy['cycle']}|roster|lazy",
                                        'channel_id': lazy['channel_id'], 'message_id': '123456789012345685'})
            await case.jobs.advance(lazy['sequence_id'])
            await asyncio.gather(case.jobs.advance(main['sequence_id']), case.jobs.advance(lazy['sequence_id']))
            queue.assert_not_awaited()
        assert events == [('image', 'main'), ('closing', 'main'), ('image', 'lazy'), ('closing', 'lazy')]
    asyncio.run(scenario())


def test_republish_preserves_original_frozen_sequence_without_new_update_intent(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case)
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()), \
             patch('cwl_web.roster_sequence_jobs.SequenceTransport', return_value=case.transport):
            await case.jobs.advance(case.args['sequence_id'])
            with case.store.tx() as db:
                db.execute('UPDATE roster_publications SET version=2')
            loaded['deliveries'] = [{'status': 'sent', 'occurrence_id': loaded['uncertain_occurrences'][0],
                                    'channel_id': row['channel_id'], 'message_id': '123456789012345682'}]
            await case.jobs.advance(case.args['sequence_id'])
        assert case.images.sequence(case.args['sequence_id'])['status'] == 'complete'
        assert case.transport.image.call_args.args[0]['target_version'] == 1
        case.transport.image.assert_awaited_once()
        case.transport.closing.assert_awaited_once()
    asyncio.run(scenario())


def test_campaign_edit_does_not_rebind_a_receipt_to_a_new_channel(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case)
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()), \
             patch('cwl_web.roster_sequence_jobs.SequenceTransport', return_value=case.transport):
            await case.jobs.advance(case.args['sequence_id'])
            loaded['revision'] += 1
            loaded['campaign']['messages']['roster']['variants']['lazy']['destination_channel_id'] += 1
            loaded['deliveries'] = [{'status': 'sent', 'occurrence_id': loaded['uncertain_occurrences'][0],
                                    'channel_id': row['channel_id'], 'message_id': '123456789012345682'}]
            await case.jobs.advance(case.args['sequence_id'])
        assert case.images.sequence(case.args['sequence_id'])['status'] == 'complete'
        assert case.transport.image.call_args.args[0]['channel_id'] == str(row['channel_id'])
    asyncio.run(scenario())


@pytest.mark.parametrize('status', ['pending', 'sending', 'uncertain', 'failed', 'stale', 'sent'])
def test_marker_blocks_another_announcement_for_every_row_status(sequence_case, status):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status=status)
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)):
            with pytest.raises(cwl_web_bridge.BridgeConflict, match='uncertain'):
                await cwl_web_bridge.queue_roster_send(case.mongo, guild_id=row['guild_id'],
                    cycle=row['cycle'], pool=row['pool'], publication_version=1,
                    expected_generation=row['generation'], expected_channel_id=row['channel_id'],
                    requested_by=row['requested_by'], retry_failed=True, sequence_id=row['sequence_id'])
        assert case.mongo.bot_config.documents[row['_id']] == row
    asyncio.run(scenario())


def test_stop_log_keeps_external_error_on_one_line_and_storage_keeps_text(sequence_case, caplog):
    async def scenario():
        case = sequence_case
        job = case.images.sequence(case.args['sequence_id'])
        await case.jobs.stop(job, 'First line\nsecond line', bridge_status='uncertain')
        assert case.images.sequence(case.args['sequence_id'])['error'] == 'First line\nsecond line'
        log = [r.message for r in caplog.records if r.message.startswith('Roster sequence stopped')]
        assert len(log) == 1 and '\n' not in log[0] and '\\n' in log[0]
    asyncio.run(scenario())


@pytest.mark.parametrize('status', ['pending', 'sending'])
@pytest.mark.parametrize('outcome', ['sent', 'unknown', 'rejected'])
def test_real_native_manage_overlap_waits_for_receipt_or_times_out(sequence_case, monkeypatch, status, outcome):
    from tests.test_cwl_dashboard_integration import StrictCampaignRest, applied_campaign, install_runtime
    from extensions.tasks import cwl_reminder
    from cwl_web.server_management import GUILD_ID

    async def scenario():
        case = sequence_case
        loaded = await applied_campaign(case.mongo, monkeypatch, cycle=case.args['cycle'], guild_id=GUILD_ID)
        generation = cwl_web_bridge.campaign_generation(loaded)
        channel = loaded['campaign']['messages']['roster']['variants']['lazy']['destination_channel_id']
        with case.store.tx() as db:
            db.execute('UPDATE roster_image_sequences SET generation=?,channel_id=?', (generation, str(channel)))
        entered, release = asyncio.Event(), asyncio.Event()

        class GatedRest(StrictCampaignRest):
            async def create_message(self, *args, **kwargs):
                entered.set()
                await release.wait()
                if outcome == 'rejected':
                    raise ValueError('fixture definitive rejection')
                if outcome == 'unknown':
                    raise RuntimeError('fixture lost outcome')
                return await super().create_message(*args, **kwargs)

        rest = GatedRest(guild_id=GUILD_ID)
        install_runtime(monkeypatch, case.mongo, rest=rest)
        clock = [NOW]
        with patch('utils.cwl_web_bridge._now', side_effect=lambda: clock[0].isoformat()), \
             patch('cwl_web.roster_sequence_jobs.SequenceTransport', return_value=case.transport):
            row = await cwl_web_bridge.queue_roster_send(case.mongo, guild_id=GUILD_ID,
                cycle=case.args['cycle'], pool='lazy', publication_version=1,
                expected_generation=generation, expected_channel_id=channel,
                requested_by=int(case.args['actor']), sequence_id=case.args['sequence_id'])
            if status == 'sending':
                task = asyncio.create_task(cwl_web_bridge.process_roster_request(
                    case.mongo, row, cwl_reminder.send_campaign_message))
            else:
                task = asyncio.create_task(cwl_reminder.send_campaign_message(
                    GUILD_ID, row['cycle'], 'roster', ['lazy'], generation, manual=True))
            await asyncio.wait_for(entered.wait(), timeout=3)
            observed = await cwl_web_bridge.get_roster_send_status(case.mongo, GUILD_ID, row['cycle'], 'lazy')
            assert observed['status'] == status
            if status == 'pending':
                # The bot poller may claim the dashboard request while Manage is sending.
                attempted = AsyncMock(side_effect=AssertionError('must not send again'))
                polled = await cwl_web_bridge.process_roster_request(case.mongo, row, attempted)
                assert polled['status'] == 'sending'
                attempted.assert_not_awaited()
            await case.jobs.advance(case.args['sequence_id'])
            assert case.images.sequence(case.args['sequence_id'])['status'] == 'awaiting_announcement'
            case.transport.image.assert_not_awaited()
            # The other native entry point cannot send while this marker/claim exists.
            assert not await cwl_reminder.send_campaign_message(
                GUILD_ID, row['cycle'], 'roster', ['lazy'], generation, manual=True)
            release.set()
            await task
            if outcome == 'sent':
                await cwl_web_bridge.process_pending_roster_requests(case.mongo, AsyncMock(), guild_id=GUILD_ID)
                await case.jobs.advance(case.args['sequence_id'])
                await case.jobs.advance(case.args['sequence_id'])
                assert len(rest.sent) == 1
                assert case.images.sequence(case.args['sequence_id'])['status'] == 'complete'
                case.transport.image.assert_awaited_once()
                case.transport.closing.assert_awaited_once()
            else:
                if outcome == 'unknown':
                    clock[0] += timedelta(minutes=5, seconds=1)
                await cwl_web_bridge.process_pending_roster_requests(case.mongo, AsyncMock(), guild_id=GUILD_ID)
                await case.jobs.advance(case.args['sequence_id'])
                assert case.images.sequence(case.args['sequence_id'])['status'] == 'stopped'
                case.transport.image.assert_not_awaited()
                assert rest.sent == []
    asyncio.run(scenario())


@pytest.mark.parametrize('status', ['pending', 'sending', 'uncertain'])
def test_caller_send_and_image_continuation_guards_remain_closed(sequence_case, status):
    from aiohttp import web
    from cwl_web.roster_sequence_review import prepare
    from cwl_web.roster_image_destination import new_post_destination
    from cwl_web.announcement_recovery import prepare_resend
    from utils.cwl_roster_image_store import ImageConflict

    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status=status)
        request = case.jobs.request
        with pytest.raises(web.HTTPConflict):
            await prepare(request, 1, 'lazy', row['cycle'], {}, {'user_id': row['requested_by']}, row)
        # No standalone images while the sequence is active.
        with pytest.raises(web.HTTPConflict):
            await new_post_destination(request, 1, 'lazy')
        with pytest.raises(ImageConflict):
            case.images.assume_announcement(case.images.sequence(case.args['sequence_id']), row, case.args['actor'])
        receipt = {'channel_id': str(row['channel_id']), 'message_id': '123456789012345682'}
        probe = AsyncMock()
        with patch('cwl_web.announcement_recovery.deleted_in_discord', probe):
            with pytest.raises(web.HTTPConflict):
                await prepare_resend(request, case.mongo, sid=1, cycle=row['cycle'], pool='lazy',
                    body={'confirm_resend': True, 'deleted_message_id': receipt['message_id']},
                    actor={'user_id': row['requested_by']}, previous=row | {'receipt': receipt})
            probe.assert_not_awaited()
    asyncio.run(scenario())


def test_new_publication_update_intent_stops_older_sequence(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case)
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()), \
             patch('cwl_web.roster_sequence_jobs.SequenceTransport', return_value=case.transport):
            await case.jobs.advance(case.args['sequence_id'])
            with case.store.tx() as db:
                db.execute('UPDATE roster_publications SET version=2')
                db.execute('INSERT INTO roster_image_update_intents '
                    '(season_id,pool,target_version,cycle,actor_id) VALUES(1,?,2,?,?)',
                    ('lazy', row['cycle'], case.args['actor']))
            loaded['deliveries'] = [{'status': 'sent', 'occurrence_id': loaded['uncertain_occurrences'][0],
                                    'channel_id': row['channel_id'], 'message_id': '123456789012345682'}]
            await case.jobs.advance(case.args['sequence_id'])
        assert case.images.sequence(case.args['sequence_id'])['status'] == 'stopped'
        case.transport.image.assert_not_awaited()
        case.transport.closing.assert_not_awaited()
    asyncio.run(scenario())


@pytest.mark.parametrize('stamp', [None, 'invalid', (NOW - timedelta(minutes=5, seconds=1)).isoformat()])
def test_receipt_only_deadline_cannot_be_reset_by_claim(sequence_case, stamp):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status='pending')
        row['updated_at'] = stamp
        await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': {'updated_at': stamp}})
        sender = AsyncMock(side_effect=AssertionError('receipt-only may not send'))
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            result = await cwl_web_bridge.process_roster_request(case.mongo, row, sender)
        assert result['status'] == 'uncertain'
        assert result['started_at'] == stamp
        assert result['error'] == 'The send did not finish. Check Discord.'
        sender.assert_not_awaited()
    asyncio.run(scenario())


def test_stale_polled_request_cannot_claim_a_replacement(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status='pending')
        newer = row | {'updated_at': (NOW + timedelta(seconds=1)).isoformat(),
                       'sequence_id': 'f' * 24, 'generation': 'new-generation'}
        await case.mongo.bot_config.update_one({'_id': row['_id']}, {'$set': newer})
        sender = AsyncMock()
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            result = await cwl_web_bridge.process_roster_request(case.mongo, row, sender)
        assert result == newer
        sender.assert_not_awaited()
    asyncio.run(scenario())


def test_postclaim_crash_recovers_without_marker_or_repeat_send(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status='pending')
        update = case.mongo.bot_config.update_one
        cancelled = False

        async def crash_after_claim(query, change, **kwargs):
            nonlocal cancelled
            result = await update(query, change, **kwargs)
            if not cancelled and change.get('$set', {}).get('error') == cwl_web_bridge.ROSTER_SEND_ACTIVE:
                cancelled = True
                raise asyncio.CancelledError()
            return result

        clock = [NOW]
        sender = AsyncMock(side_effect=AssertionError('recovery cannot send'))
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', side_effect=lambda: clock[0].isoformat()), \
             patch.object(case.mongo.bot_config, 'update_one', side_effect=crash_after_claim):
            with pytest.raises(asyncio.CancelledError):
                await cwl_web_bridge.process_roster_request(case.mongo, row, sender)
        # The other sender can clear its marker while this worker is down.
        loaded['uncertain_occurrences'] = []
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', side_effect=lambda: clock[0].isoformat()):
            clock[0] += timedelta(minutes=4, seconds=59)
            await cwl_web_bridge.process_pending_roster_requests(case.mongo, sender, guild_id=row['guild_id'])
            status = await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool'])
            assert status['status'] == 'sending' and 'error' not in status
            clock[0] += timedelta(seconds=2)
            await cwl_web_bridge.process_pending_roster_requests(case.mongo, sender, guild_id=row['guild_id'])
            current = await case.mongo.bot_config.find_one({'_id': row['_id']})
            assert current['status'] == 'uncertain'
            assert current['error'] == 'The send did not finish. Check Discord.'
        sender.assert_not_awaited()
    asyncio.run(scenario())


def test_concurrent_worker_cannot_take_active_sender_or_overwrite_replacement(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status='pending')
        loaded['uncertain_occurrences'] = []
        entered, release = asyncio.Event(), asyncio.Event()

        async def sender(*args, **kwargs):
            entered.set()
            await release.wait()
            loaded['deliveries'] = [{'status': 'sent', 'occurrence_id': f"{row['cycle']}|roster|lazy",
                                    'channel_id': row['channel_id'], 'message_id': '123456789012345682'}]
            return True

        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            active = asyncio.create_task(cwl_web_bridge.process_roster_request(case.mongo, row, sender))
            await asyncio.wait_for(entered.wait(), timeout=3)
            first = dict(case.mongo.bot_config.documents[row['_id']])
            forbidden = AsyncMock(side_effect=AssertionError('concurrent pass must not send'))
            await cwl_web_bridge.process_pending_roster_requests(case.mongo, forbidden, guild_id=row['guild_id'])
            assert case.mongo.bot_config.documents[row['_id']] == first
            replacement = row | {'sequence_id': 'f' * 24, 'generation': 'new-review',
                                  'updated_at': (NOW + timedelta(seconds=1)).isoformat()}
            replacement.pop('started_at', None)
            await case.mongo.bot_config.update_one({'_id': row['_id']},
                {'$set': replacement, '$unset': {'started_at': '', 'error': ''}})
            release.set()
            await active
            assert case.mongo.bot_config.documents[row['_id']] == replacement
            forbidden.assert_not_awaited()
    asyncio.run(scenario())


def test_waits_do_not_starve_pending_other_pool_at_poll_limit(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, waiting = await install_send(case)
        waiting['error'] = cwl_web_bridge.ROSTER_RECEIPT_WAIT
        await case.mongo.bot_config.update_one({'_id': waiting['_id']}, {'$set': waiting})
        other = waiting | {'_id': cwl_web_bridge.request_id(waiting['guild_id'], waiting['cycle'], 'main'),
                           'pool': 'main', 'status': 'pending', 'error': None}
        await case.mongo.bot_config.update_one({'_id': other['_id']}, {'$set': other}, upsert=True)
        process = AsyncMock()
        with patch('utils.cwl_web_bridge.process_roster_request', process):
            count = await cwl_web_bridge.process_pending_roster_requests(case.mongo, AsyncMock(),
                guild_id=waiting['guild_id'], limit=1)
        assert count == 1
        assert process.call_args.args[1]['pool'] == 'main'
    asyncio.run(scenario())


def test_converted_claim_cannot_enter_sender_after_original_claim_resumes(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case, status='pending')
        loaded['uncertain_occurrences'] = []
        update = case.mongo.bot_config.update_one
        converted = False

        async def independent_recovery_after_claim(query, change, **kwargs):
            nonlocal converted
            result = await update(query, change, **kwargs)
            if not converted and change.get('$set', {}).get('error') == cwl_web_bridge.ROSTER_SEND_ACTIVE:
                converted = True
                # Model a second process changing durable ownership at the crash boundary.
                current = await case.mongo.bot_config.find_one({'_id': row['_id']})
                await update(cwl_web_bridge._roster_row_snapshot(current),
                    {'$set': {'error': cwl_web_bridge.ROSTER_RECEIPT_WAIT,
                              'started_at': current['updated_at']}})
            return result

        sender = AsyncMock(side_effect=AssertionError('converted claim cannot send'))
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()), \
             patch.object(case.mongo.bot_config, 'update_one', side_effect=independent_recovery_after_claim):
            result = await cwl_web_bridge.process_roster_request(case.mongo, row, sender)
        assert result['status'] == 'sending'
        assert result['error'] == cwl_web_bridge.ROSTER_RECEIPT_WAIT
        sender.assert_not_awaited()
    asyncio.run(scenario())


def test_conflicting_claim_beats_failed_result_but_never_a_sent_receipt(sequence_case):
    async def scenario():
        case = sequence_case
        loaded, row = await install_send(case)
        await case.mongo.bot_config.update_one({'_id': row['_id']},
            {'$set': {'error': cwl_web_bridge.ROSTER_RECEIPT_WAIT}})
        occurrence = loaded['uncertain_occurrences'][0]
        await case.mongo.bot_config.update_one({'_id': cwl_campaign.cycle_id(row['guild_id'], row['cycle'])},
            {'$set': {'delivery_claims': {occurrence: {'generation': 'other-generation'}}}}, upsert=True)
        loaded['deliveries'] = [{'occurrence_id': occurrence, 'status': 'failed',
                                'error_type': 'ValueError', 'at': NOW.isoformat()}]
        with patch('utils.cwl_web_bridge.cwl_campaign.load_campaign', AsyncMock(return_value=loaded)), \
             patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            result = await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool'])
            assert result['status'] == 'uncertain'
            loaded['deliveries'].append({'occurrence_id': occurrence, 'status': 'sent',
                                         'channel_id': row['channel_id'], 'message_id': '123456789012345682'})
            result = await cwl_web_bridge.get_roster_send_status(case.mongo, row['guild_id'], row['cycle'], row['pool'])
            assert result['status'] == 'sent'
    asyncio.run(scenario())


def test_main_receipt_wait_does_not_block_lazy_actual_worker_send(sequence_case, monkeypatch):
    from tests.test_cwl_dashboard_integration import StrictCampaignRest, applied_campaign, install_runtime
    from extensions.tasks import cwl_reminder
    from cwl_web.server_management import GUILD_ID

    async def scenario():
        case = sequence_case
        loaded = await applied_campaign(case.mongo, monkeypatch, cycle=case.args['cycle'], guild_id=GUILD_ID)
        generation = cwl_web_bridge.campaign_generation(loaded)
        rest = StrictCampaignRest(guild_id=GUILD_ID)
        install_runtime(monkeypatch, case.mongo, rest=rest)
        rows = {}
        with patch('utils.cwl_web_bridge._now', return_value=NOW.isoformat()):
            for pool in ('main', 'lazy'):
                channel = loaded['campaign']['messages']['roster']['variants'][pool]['destination_channel_id']
                rows[pool] = await cwl_web_bridge.queue_roster_send(case.mongo, guild_id=GUILD_ID,
                    cycle=case.args['cycle'], pool=pool, publication_version=1,
                    expected_generation=generation, expected_channel_id=channel,
                    requested_by=int(case.args['actor']))
            await case.mongo.bot_config.update_one({'_id': rows['main']['_id']},
                {'$set': {'status': 'sending', 'started_at': NOW.isoformat(),
                          'error': cwl_web_bridge.ROSTER_RECEIPT_WAIT}})
            await case.mongo.bot_config.update_one({'_id': cwl_campaign.cycle_id(GUILD_ID, case.args['cycle'])},
                {'$addToSet': {'uncertain_occurrences': f"{case.args['cycle']}|roster|main"}}, upsert=True)
            count = await cwl_web_bridge.process_pending_roster_requests(
                case.mongo, cwl_reminder.send_campaign_message, guild_id=GUILD_ID, limit=2)
            assert count == 1  # Only the Lazy pending request contributes to this count.
            main = await cwl_web_bridge.get_roster_send_status(case.mongo, GUILD_ID, case.args['cycle'], 'main')
            lazy = await cwl_web_bridge.get_roster_send_status(case.mongo, GUILD_ID, case.args['cycle'], 'lazy')
        assert main['status'] == 'sending'
        assert lazy['status'] == 'sent'
        assert len(rest.sent) == 1
        assert rest.sent[0]['channel'] == rows['lazy']['channel_id']
    asyncio.run(scenario())
