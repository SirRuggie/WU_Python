"""BSON integers cross the same isolated storage readers as ordinary integers."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bson.int64 import Int64

from tests.test_cwl_dashboard_integration import MemoryMongo
from utils import cwl_campaign, server_roles
from utils.ints import strict_int
from utils.player_activity_history import recent_wars
from utils.player_activity_signals import activity_signals
from utils.player_activity_store import PlayerActivityStore
from utils.strike_store import StrikeService
from utils.world_clock_store import WorldClockStore


@pytest.mark.parametrize(
    "value,expected",
    [
        (Int64(7), True),
        (7, True),
        (True, False),
        (7.0, False),
        ("7", False),
        (None, False),
    ],
)
def test_shared_integer_predicate(value, expected):
    assert strict_int(value) is expected


def test_mongo_legacy_card_state_integer_is_restored():
    from utils import card_scan

    async def run():
        source = {
            "identity_bound": True,
            "version": card_scan.SCAN_CHECKPOINT_VERSION,
            "card_states": {card.id: Int64(1) for card in card_scan.CARDS[:6]},
            "card_confidences": {card.id: 1.0 for card in card_scan.CARDS[:6]},
            "unseen_card_ids": [card.id for card in card_scan.CARDS[6:]],
        }
        from extensions.commands import cards
        from tests.test_cwl_post_update_store import Collection

        collection = Collection()
        collection.documents["fixture"] = {"_id": "fixture", "scan_checkpoint": source}
        row = await collection.find_one({"_id": "fixture"})
        resumed = await asyncio.to_thread(
            cards._scan_collection_payloads, (), prior_draft=row
        )
        assert resumed["accepted_global_rows"] == [1]
        assert all(
            resumed["card_states"][card.id] == cards.OWNED
            for card in card_scan.CARDS[:6]
        )
        assert card_scan._checkpoint_card_state(True) is None

    asyncio.run(run())


@pytest.mark.parametrize("field", ["revision", "order"])
def test_server_role_mongo_revision_and_order_are_normalized(field):
    async def run():
        source = {
            "revision": Int64(2) if field == "revision" else 2,
            "roles": [
                {
                    "role_id": "44",
                    "label": "Fixture",
                    "short_line": "",
                    "order": Int64(0) if field == "order" else 0,
                }
            ],
        }
        collection = SimpleNamespace(find_one=AsyncMock(return_value=deepcopy(source)))
        loaded = await server_roles.load(SimpleNamespace(bot_config=collection), 123)
        assert loaded == {**source, "exists": True}
        assert type(loaded["revision"]) is int
        assert type(loaded["roles"][0]["order"]) is int
        if field == "order":
            assert type(source["roles"][0]["order"]) is Int64
            with pytest.raises(ValueError):
                server_roles.validate(source["roles"])

    asyncio.run(run())


def test_world_clock_mongo_interval_is_preserved_and_normalized():
    async def run():
        store = object.__new__(WorldClockStore)
        store.settings_rows = SimpleNamespace(
            find_one=AsyncMock(return_value={"interval_minutes": Int64(10)})
        )
        loaded = await store.get_settings()
        assert loaded["interval_minutes"] == 10
        assert type(loaded["interval_minutes"]) is int

    asyncio.run(run())


@pytest.mark.parametrize("behavior", ["version_marker", "wording", "baseline"])
def test_campaign_mongo_copy_version_keeps_current_wording_and_baseline(behavior):
    async def run():
        mongo = MemoryMongo()
        source = cwl_campaign.default_campaign()
        source[cwl_campaign.DEFAULT_COPY_FIELD] = Int64(
            cwl_campaign.DEFAULT_COPY_VERSION
        )
        mongo.bot_config.documents[cwl_campaign.defaults_id(22)] = {
            "_id": cwl_campaign.defaults_id(22),
            "campaign": source,
        }
        loaded = await cwl_campaign.load_defaults_campaign(mongo, 22)
        if behavior == "version_marker":
            assert cwl_campaign._uses_new_default_copy(loaded)
        elif behavior == "wording":
            assert cwl_campaign._current_wording(loaded)
        else:
            baseline = cwl_campaign.default_campaign(
                copy_version=loaded[cwl_campaign.DEFAULT_COPY_FIELD]
            )
            assert type(baseline[cwl_campaign.DEFAULT_COPY_FIELD]) is int

    asyncio.run(run())


def test_campaign_mongo_roster_edit_revision_retains_field_metadata():
    async def run():
        mongo = MemoryMongo()
        stamp = "2026-12-01T00:00:00+00:00"
        key = cwl_campaign.cycle_id(22, "2026-12")
        current = cwl_campaign.default_campaign()
        current["messages"]["roster"]["variants"]["main"][
            "title"
        ] = "Local reviewed roster"
        mongo.bot_config.documents[key] = {
            "_id": key,
            "kind": "cwl_campaign_cycle",
            "guild_id": 22,
            "cycle": "2026-12",
            "revision": Int64(3),
            "campaign": current,
            "roster_copy_edit_revision": Int64(3),
            "roster_copy_edit_updated_at": {"main": stamp},
            "updated_at": stamp,
            "roster_copy_base_updated_at": "2026-11-01T00:00:00+00:00",
        }
        recurring_key = cwl_campaign.cycle_id(22, "2026-11")
        recurring = cwl_campaign.default_campaign()
        recurring["messages"]["signup"]["variants"]["main"][
            "title"
        ] = "New recurring signup"
        mongo.bot_config.documents[recurring_key] = {
            "_id": recurring_key,
            "kind": "cwl_campaign_cycle",
            "guild_id": 22,
            "cycle": "2026-11",
            "revision": 1,
            "recurring_campaign": recurring,
            "recurring_updated_at": "2026-11-15T00:00:00+00:00",
        }
        loaded = await cwl_campaign.load_campaign(mongo, 22, "2026-12")
        messages = loaded["campaign"]["messages"]
        assert messages["signup"]["variants"]["main"]["title"] == "New recurring signup"
        assert (
            messages["roster"]["variants"]["main"]["title"] == "Local reviewed roster"
        )

    asyncio.run(run())


def test_campaign_mongo_retry_count_allows_observed_snapshot_deletion():
    async def run():
        mongo = MemoryMongo()
        key = "cwl_campaign:22:2026-12:signup:main"
        mongo.cwl_pending_reminders.documents[key] = dict(
            _id=key,
            kind="campaign",
            guild_id=22,
            cycle="2026-12",
            message_id="signup",
            variants=["main"],
            generation="fixture",
            job_kind="retry",
            failure_count=Int64(1),
            status="scheduled",
            run_time="2026-12-01T00:00:00+00:00",
        )
        observed = await mongo.cwl_pending_reminders.find_one({"_id": key})
        await cwl_campaign.delete_catchup_job(mongo, observed, retired_retry=True)
        assert key not in mongo.cwl_pending_reminders.documents

    asyncio.run(run())


@pytest.mark.parametrize("behavior", ["history", "used", "available"])
def test_activity_mongo_wars_keep_history_and_signal_counts(behavior):
    async def run():
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        source = {
            "tag": "#PYY",
            "recent_wars": [
                {
                    "war_key": "fixture",
                    "occurred_at": now - timedelta(days=1),
                    "attacks_used": Int64(0) if behavior in ("history", "used") else 0,
                    "attacks_available": Int64(2) if behavior == "available" else 2,
                }
            ],
        }
        collection = SimpleNamespace(find_one=AsyncMock(return_value=deepcopy(source)))
        store = PlayerActivityStore(SimpleNamespace(player_activity=collection))
        row = await store.get("#PYY")
        if behavior == "history":
            history = recent_wars(row["recent_wars"], [])
            assert history[0]["attacks_used"] == 0
            assert type(history[0]["attacks_used"]) is int
        else:
            signals = activity_signals(row, [], now=now)
            assert signals["observed_wars"] == 1
            assert signals["missed_attacks"] == 2

    asyncio.run(run())


def test_mongo_strike_missed_attacks_are_counted():
    async def run():
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        record = {
            "war_key": "fixture",
            "occurred_at": now,
            "source": "war",
            "capture_source": "clash_api",
            "kind": "strike",
            "missed_attacks": Int64(2),
        }
        collection = SimpleNamespace(find_one=AsyncMock(return_value=record))
        row = await collection.find_one({"war_key": "fixture"})
        assert activity_signals({}, [row], now=now)["missed_attacks"] == 2

    asyncio.run(run())


@pytest.mark.parametrize("reader", ["activity", "strike"])
def test_mongo_projection_int64_dictionary_references_decode(reader):
    async def run():
        if reader == "activity":
            snapshot = {
                "players": [
                    {
                        "tag": "#PYY",
                        "recent_wars": [{"0": Int64(0)}],
                        "raid_weekends": [{"0": Int64(0)}],
                    }
                ],
                "war_keys": ["war"],
                "raid_keys": ["weekend"],
            }
        else:
            snapshot = {
                "records": [{"0": Int64(0), "1": Int64(0)}],
                "players": ["#PYY"],
                "wars": ["war"],
            }
        cursor = SimpleNamespace(to_list=AsyncMock(return_value=[snapshot]))
        collection = SimpleNamespace(aggregate=AsyncMock(return_value=cursor))
        if reader == "activity":
            result = await PlayerActivityStore(
                SimpleNamespace(player_activity=collection)
            ).overview()
            assert result[0]["recent_wars"] == [{"war_key": "war"}]
            assert result[0]["raid_weekends"] == [{"weekend_id": "weekend"}]
        else:
            result = await StrikeService(
                SimpleNamespace(strike_records=collection)
            ).activity_observations(123)
            assert result == [{"player_tag": "#PYY", "war_key": "war"}]

    asyncio.run(run())


@pytest.mark.parametrize(
    "reader,field",
    [
        ("registry", "schema_version"),
        ("registry", "revision"),
        ("registry", "lowest_fwa_town_hall"),
        ("registry", "weight"),
        ("roles", "schema_version"),
        ("roles", "revision"),
    ],
)
def test_town_hall_mongo_schema_and_numeric_registry_fields_load(
    monkeypatch, reader, field
):
    from tests.test_town_halls import registry
    from utils import town_halls

    async def run():
        if reader == "registry":
            source = registry()
            if field == "weight":
                source["levels"]["12"]["weight"]["min"] = Int64(111000)
            else:
                source[field] = Int64(source[field])
            collection = SimpleNamespace(find_one=AsyncMock(return_value=source))
            monkeypatch.setattr(town_halls, "_collection", lambda mongo: collection)
            loaded = await town_halls.load(object(), 123)
            assert loaded == source
            assert type(loaded["schema_version"]) is int
            assert type(loaded["revision"]) is int
            assert type(loaded["lowest_fwa_town_hall"]) is int
            assert type(loaded["levels"]["12"]["weight"]["min"]) is int
        else:
            source = {"schema_version": 1, "revision": 3, "roles": {}}
            source[field] = Int64(source[field])
            collection = SimpleNamespace(find_one=AsyncMock(return_value=source))
            monkeypatch.setattr(
                town_halls, "_roles_collection", lambda mongo: collection
            )
            loaded = await town_halls.load_roles(object(), 123)
            assert loaded["schema_version"] == 1
            assert type(loaded["schema_version"]) is int
            assert type(loaded["revision"]) is int

    asyncio.run(run())


@pytest.mark.parametrize("reader", ["member", "lazy"])
def test_mongo_dashboard_revisions_are_accepted_by_both_readers(reader):
    from tests.test_lazy_cwl_reminder_snapshot import fixture
    from utils import cwl_dashboard_state as state

    async def run():
        db = fixture()
        try:
            db.executescript(
                "CREATE TABLE signups(id); CREATE TABLE roster_entries(id);"
            )
            document = {
                **state.encode(db),
                "revision": Int64(1),
                "owner": "fixture",
                "lease_until": state.utcnow() + timedelta(minutes=1),
            }
        finally:
            db.close()
        collection = SimpleNamespace(find_one=AsyncMock(return_value=document))
        collection.with_options = lambda **kwargs: collection
        mongo = SimpleNamespace(cwl_dashboard_state=collection)
        if reader == "member":
            member = await state.read_member_signup_state(mongo)
            assert member["season_id"] == 2
            assert type(member["snapshot_revision"]) is int
        else:
            assert (await state.read_lazy_hosting_clans(mongo))["season_id"] == 2

    asyncio.run(run())


def test_mongo_town_hall_refresh_revision_reaches_runtime_as_plain_int(monkeypatch):
    from utils import manage_operations_runtime as runtime, town_halls
    from utils import dashboard_access

    async def run():
        source = dict(
            guild_id=644963518025826315,
            section="town_halls",
            action="refresh",
            values={},
            revision=Int64(7),
        )
        collection = SimpleNamespace(find_one=AsyncMock(return_value=source))
        row = await collection.find_one({"_id": "fixture"})
        monkeypatch.setattr(
            dashboard_access, "dashboard_allowed", AsyncMock(return_value=True)
        )
        monkeypatch.setattr(town_halls, "load", AsyncMock(return_value={"revision": 7}))
        refresh = AsyncMock(return_value=True)
        monkeypatch.setattr(runtime, "refresh_town_halls_cache", refresh)
        await runtime.apply_town_halls_refresh(object(), row, {"user_id": "123"})
        assert type(refresh.call_args.kwargs["expected_revision"]) is int

    asyncio.run(run())


def test_mongo_maintenance_intent_accepts_int64_revision():
    from utils.maintenance_alert_store import MaintenanceAlertStore
    from utils.constants import LOG_CHANNEL_ID

    async def run():
        store = object.__new__(MaintenanceAlertStore)
        store.rows = SimpleNamespace(
            find_one=AsyncMock(
                return_value=dict(
                    _id="clash",
                    revision=Int64(1),
                    state="uncertain",
                    message_id=None,
                    channel_id=LOG_CHANNEL_ID,
                    started_at=datetime.now(timezone.utc),
                )
            )
        )
        observed = await store.get()
        assert store.post_intent(observed)
        assert await store.can_post(observed)

    asyncio.run(run())


def test_mongo_band_status_int64_timestamp_keeps_fresh_status(monkeypatch):
    from cwl_web import manage_operations

    async def run():
        monkeypatch.setattr(manage_operations.time, "time", lambda: 1800000010)
        collection = SimpleNamespace(
            find_one=AsyncMock(
                return_value={
                    "checked_at": Int64(1800000000),
                    "task": "Fixture ready",
                    "health": "Ready",
                }
            )
        )
        document = await manage_operations.load_document(
            SimpleNamespace(bot_config=collection), "band_monitor"
        )
        assert (
            next(field for field in document["fields"] if field["key"] == "task")[
                "value"
            ]
            == "Fixture ready"
        )

    asyncio.run(run())


def test_mongo_roster_receipt_version_flows_from_store_to_public_adapter():
    from cwl_web.manage_bridge import _delivery
    from utils import cwl_web_bridge

    async def run():
        mongo = MemoryMongo()
        key = cwl_web_bridge.request_id(22, "2026-12", "main")
        mongo.bot_config.documents[key] = {
            "_id": key,
            "status": "pending",
            "publication_version": Int64(2),
        }
        observed = await cwl_web_bridge.get_roster_send_status(
            mongo, 22, "2026-12", "main"
        )
        assert _delivery(observed)["publication_version"] == 2
        assert type(_delivery(observed)["publication_version"]) is int

    asyncio.run(run())


def test_mongo_text_command_counter_flows_through_listing(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import text_commands as api
    from tests.test_cwl_post_update_store import Collection

    async def run():
        rows = Collection()
        rows.documents["fixture"] = {
            "_id": "fixture",
            "guild_id": api.GUILD_ID,
            "command": "!fixture",
            "use_count": Int64(5),
            "revision": "fixture",
        }

        @asynccontextmanager
        async def mongo(request):
            yield object()

        monkeypatch.setattr(api, "mongo", mongo)
        monkeypatch.setattr(api, "require_manage", AsyncMock())
        monkeypatch.setattr(api, "collection", lambda db: rows)
        response = await api.listing(object())
        assert json.loads(response.text)["commands"][0]["use_count"] == 5

    asyncio.run(run())


def test_mongo_town_hall_receipt_flows_through_overview(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import th_upgrade_alerts as api
    from tests.test_th_upgrade_alerts_dashboard import Rows, claim

    async def run():
        db = SimpleNamespace(
            clans=Rows([dict(tag="#P0Y", name="Fixture", type="FWA")]),
            th_upgrade_alerts=Rows([{**claim(), "town_hall": Int64(18)}]),
            player_activity=Rows([]),
        )

        @asynccontextmanager
        async def mongo(request):
            yield db

        monkeypatch.setattr(api, "mongo", mongo)
        monkeypatch.setattr(api, "require_manage", AsyncMock())
        response = await api.overview(object())
        assert json.loads(response.text)["clans"][0]["last_alert"]["town_hall"] == 18

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["file", "separator", "actions"])
def test_mongo_text_command_numeric_blocks_reach_trigger_payload(monkeypatch, kind):
    from utils import text_commands as core
    from utils import text_command_files

    async def run():
        blocks = {
            "file": {
                "type": "file",
                "file_id": "a" * 64,
                "filename": "fixture.txt",
                "size": Int64(1),
            },
            "separator": {"type": "separator", "spacing": Int64(2)},
            "actions": {
                "type": "actions",
                "buttons": [
                    {
                        "label": "Fixture",
                        "style": Int64(1),
                        "action": {"kind": "reply", "command": "!reply"},
                    }
                ],
            },
        }
        source = {"command": "!fixture", "text": "Fixture", "blocks": [blocks[kind]]}
        collection = SimpleNamespace(
            find_one=AsyncMock(return_value=source), update_one=AsyncMock()
        )
        monkeypatch.setattr(core, "collection", lambda db: collection)
        monkeypatch.setattr(
            text_command_files, "load_files", AsyncMock(return_value={"a" * 64: b"x"})
        )
        core._recent.clear()
        bot = SimpleNamespace(
            rest=SimpleNamespace(create_message=AsyncMock(), delete_message=AsyncMock())
        )
        event = SimpleNamespace(
            guild_id=core.GUILD_ID,
            channel_id=123,
            message=SimpleNamespace(
                id=555,
                author=SimpleNamespace(is_bot=False),
                content="!fixture",
                webhook_id=None,
            ),
        )
        assert await core.handle(event, object(), bot)
        bot.rest.create_message.assert_awaited_once()
        assert collection.find_one.await_args.args[0]["enabled"] is True

    asyncio.run(run())


def test_mongo_profile_manifest_revision_normalizes_after_confirmation(monkeypatch):
    from tests.test_member_profile_runs import ITEM, UID, ACTOR
    from tests.test_cwl_post_update_store import Collection
    from utils.member_profile_runs import ProfileRuns

    async def run():
        components, runs = Collection(), Collection()
        nonce = "00000000-0000-4000-8000-000000000001"
        key = "member-profile-preview:" + ACTOR
        components.documents[key] = {
            "_id": key,
            "type": "member_profile_preview",
            "user_id": ACTOR,
            "guild_id": 123,
            "nonce": nonce,
            "state": "draft",
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=1),
            "rows": [{**ITEM, "revision": Int64(3)}],
        }
        store = ProfileRuns(
            SimpleNamespace(bot_config=runs, component_state=components)
        )
        monkeypatch.setattr(store, "prune", AsyncMock())
        monkeypatch.setattr(store, "lane_backoff", AsyncMock(return_value=0))
        result = await store.confirm(
            actor_id=ACTOR, guild_id=123, nonce=nonce, selected=[UID]
        )
        assert result["items"] == [ITEM]
        assert type(result["items"][0]["revision"]) is int

    asyncio.run(run())


def test_mongo_replacement_weight_reaches_slot_selection_as_plain_int():
    from utils.replacement_view import find_slots
    from tests.test_strike_streaks import Collection

    async def run():
        now = datetime.now(timezone.utc)
        profile = {
            "guild_id": 123,
            "player_tag": "#PYY",
            "weight": Int64(150000),
            "current_clan_tag": "#P2Y",
            "replacement_listed": True,
            "replacement_clan_tag": "#P2Y",
            "roster_seen_at": now,
        }
        profiles, clans = Collection(), Collection()
        profiles.rows["fixture"] = profile
        clans.rows["fixture"] = {"tag": "#P2Y", "type": "FWA"}
        mongo = SimpleNamespace(
            strike_profiles=profiles,
            clans=clans,
            strike_records=SimpleNamespace(
                aggregate=AsyncMock(
                    return_value=SimpleNamespace(to_list=AsyncMock(return_value=[]))
                )
            ),
        )
        rows = await StrikeService(mongo).replacement(123, browse_all=True)
        assert type(rows[0]["weight"]) is int
        groups = find_slots(rows, [150000], fwa_tags={"#P2Y"})
        assert groups[0]["slots"][0]["player_tag"] == "#PYY"

    asyncio.run(run())


def test_mongo_management_interval_passes_validation_before_native_action(monkeypatch):
    from utils import manage_web_worker, lazy_cwl_store

    async def run():
        source = dict(
            section="cwl_rosters",
            action="start",
            revision="fixture",
            values={"every_minutes": Int64(60), "clan_tag": "#P2Y", "section": "FWA"},
        )
        collection = SimpleNamespace(find_one=AsyncMock(return_value=source))
        row = await collection.find_one({"_id": "fixture"})
        read = AsyncMock(side_effect=RuntimeError("fixture native boundary"))
        monkeypatch.setattr(lazy_cwl_store, "get_active", read)
        with pytest.raises(RuntimeError, match="fixture native boundary"):
            await manage_web_worker.dispatch(None, object(), row, None)
        read.assert_awaited_once()

    asyncio.run(run())


@pytest.mark.parametrize("path", ["finish", "snapshot", "restore"])
def test_mongo_campaign_task_retry_counts_are_recognized(monkeypatch, path):
    import pendulum
    from extensions.tasks import cwl_reminder as native

    async def run():
        due = pendulum.datetime(2026, 12, 1, 12, tz="America/New_York")
        key = native._campaign_job_id(22, "2026-12", "signup", "main")
        source = dict(
            _id=key,
            kind="campaign",
            guild_id=22,
            cycle="2026-12",
            message_id="signup",
            variants=["main"],
            failure_count=Int64(1),
            job_kind="retry",
            status="scheduled",
            generation="old",
            run_time=due.isoformat(),
        )
        collection = SimpleNamespace(find_one=AsyncMock(return_value=source))
        row = await collection.find_one({"_id": key})
        monkeypatch.setattr(native, "_remove_catchup_scheduler_job", lambda row: None)
        delete = AsyncMock()
        monkeypatch.setattr(cwl_campaign, "delete_catchup_job", delete)
        if path == "snapshot":
            assert native._campaign_retry_snapshot(row)
        elif path == "finish":
            monkeypatch.setattr(
                cwl_campaign, "record_catchup_decision", AsyncMock(return_value=True)
            )
            await native._finish_catchup_decision(row, due, "skipped", "Fixture")
            assert delete.call_args.kwargs["retired_retry"] is True
        else:
            monkeypatch.setattr(native, "_campaign_generation", lambda loaded: "new")
            monkeypatch.setattr(native, "_campaign_row_active", lambda row: False)
            monkeypatch.setattr(
                cwl_campaign,
                "catchup_state",
                AsyncMock(return_value={"reported": set(), "sent": set()}),
            )
            monkeypatch.setattr(
                native.catchup_policy,
                "handled_occurrences",
                lambda *args, **kwargs: {"2026-12|signup|main"},
            )
            handled, _ = await native._restore_scheduled_catchups(
                [row],
                due.subtract(hours=1),
                tagged_only=True,
                stale_generation="new",
                loaded={"guild_id": 22, "cycle": "2026-12"},
            )
            assert key in handled
            assert delete.call_args.kwargs["retired_retry"] is True

    asyncio.run(run())


def test_mongo_profile_action_revision_reaches_store_as_plain_int(monkeypatch):
    from extensions.warrior import profile_dashboard as actions
    from tests.test_member_profile_dashboard import UID, ACTOR, FIELDS

    async def run():
        store = SimpleNamespace(write=AsyncMock())
        monkeypatch.setattr(actions, "MemberProfiles", lambda mongo: store)
        monkeypatch.setattr(actions, "target_context", AsyncMock(return_value={}))
        collection = SimpleNamespace(
            find_one=AsyncMock(
                return_value=dict(
                    guild_id=actions.GUILD_ID,
                    action="save",
                    user_id=ACTOR,
                    revision=Int64(0),
                    values=dict(discord_id=UID, fields=FIELDS, rename=False),
                )
            )
        )
        row = await collection.find_one({"_id": "fixture"})
        await actions.apply(None, None, row)
        assert type(store.write.await_args.kwargs["expected_revision"]) is int

    asyncio.run(run())


@pytest.mark.parametrize(
    "key,value", [("ticket_inactivity_minutes", 1440), ("ticket_archive_quiet_days", 7)]
)
def test_mongo_ticket_timer_integer_values_validate_and_normalize(
    monkeypatch, key, value
):
    from tests.test_cwl_post_update_store import Collection
    from utils import manage_web_worker
    from utils.ticket_settings import settings_revision

    async def run():
        requests, setup = Collection(), Collection()
        requests.documents["fixture"] = {
            "_id": "fixture",
            "kind": "manage_web_request",
            "status": "running",
            "section": "ticket_settings",
            "action": "save",
            "user_id": "123",
            "revision": settings_revision({}),
            "values": {key: Int64(value)},
        }
        mongo = SimpleNamespace(bot_config=requests, ticket_setup=setup)
        precheck = AsyncMock(side_effect=RuntimeError("fixture precheck boundary"))
        monkeypatch.setattr(manage_web_worker, "_ticket_settings_precheck", precheck)
        row = await mongo.bot_config.find_one(
            {"_id": "fixture", "kind": "manage_web_request"}
        )
        with pytest.raises(RuntimeError, match="fixture precheck boundary"):
            await manage_web_worker.dispatch(
                SimpleNamespace(rest=object()), mongo, row, None
            )
        received = precheck.await_args.args[2]
        assert received[key] == value
        assert type(received[key]) is int
        requests.documents["fixture"]["values"][key] = True
        row = await mongo.bot_config.find_one(
            {"_id": "fixture", "kind": "manage_web_request"}
        )
        with pytest.raises(ValueError):
            await manage_web_worker.dispatch(
                SimpleNamespace(rest=object()), mongo, row, None
            )
        assert precheck.await_count == 1

    asyncio.run(run())
