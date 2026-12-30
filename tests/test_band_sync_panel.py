import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import hikari
import pytest
from hikari.impl import MessageActionRowBuilder as ActionRow
from hikari.impl import SeparatorComponentBuilder as Separator

from extensions.tasks import band_monitor
from extensions.tasks import band_sync_panel as panel
from extensions.tasks import band_sync_schema as schema
from tests.test_band_sync_ical_delivery import FakeMongo, FakeRest
from utils.constants import WU_GOLD
from utils.emoji import emojis


class FakeInteraction:
    def __init__(self, guild_id=None, values=None):
        self.guild_id = guild_id
        self.values = values or []
        self.executed = []

    async def execute(self, content=None, flags=None):
        self.executed.append(content)


class FakeCtx:
    def __init__(self, user_id, guild_id=None, values=None):
        self.user = SimpleNamespace(id=user_id)
        self.interaction = FakeInteraction(guild_id=guild_id, values=values)
        self.responses = []

    async def respond(self, *, embed=None, components=None, edit=False):
        self.responses.append({"embed": embed, "components": components, "edit": edit})


def _event_row(uid="sync-1", start=None, panel_channel_id=None, panel_message_id=None):
    start = start or datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc)
    row = schema.new_event_doc(
        {"uid": uid, "start": start, "calendar": "Sync3", "summary": "FWA high sync"},
        panel_channel_id=panel_channel_id, panel_message_id=panel_message_id,
    )
    return row


async def _send_dm(mongo, bot, event, response, url, delivery_type, **kwargs):
    if schema.event_id(event["uid"]) not in mongo.fwa_sync_events.documents:
        mongo.fwa_sync_events.documents[schema.event_id(event["uid"])] = schema.new_event_doc(
            dict(event, start=panel._start_of(event))
        )
    return await panel.send_dm(mongo, bot, event, response, url, delivery_type, **kwargs)


def _texts(container):
    """Text.content of every direct child of a Container that has one, in order -
    what "exact Text contents and order" (brief) means to check against."""
    return [child.content for child in container.components if hasattr(child, "content")]


def _url_for(event):
    return panel.band_url(event, schema.new_config_doc())


# ---- panel_container: exact layout, DECISIONS.md D001 mockup, zero responses ----
def test_panel_container_exact_layout_zero_responses():
    event = _event_row()
    url = _url_for(event)
    components = panel.panel_container(event, url, [])

    assert len(components) == 1
    container = components[0]
    assert container.accent_color == WU_GOLD

    start = panel._start_of(event)
    assert _texts(container) == [
        panel.POSTED_TITLE,
        f"<@&{band_monitor.ALLOWED_ROLE_ID}>",
        "Check the **FWA Sync Time**. Then select your availability below.",
        f"{str(emojis.yes)} - I can start",
        f"{str(emojis.maybe)} - I may be able to start",
        f"{str(emojis.no)} - I cannot start",
        "## Rep Availability",
        "*No responses yet...*",
        panel.CHANGED_NOTE,
    ]
    assert len(container.components) <= 40


# ---- panel_container: exact layout with 3 responses, in -> maybe -> no order ----
def test_panel_container_exact_layout_three_responses():
    event = _event_row()
    url = _url_for(event)
    responses = [
        schema.normalize_response({"user_id": 1, "status": "in"}),
        schema.normalize_response({"user_id": 2, "status": "maybe"}),
        schema.normalize_response({"user_id": 3, "status": "no"}),
    ]
    components = panel.panel_container(event, url, responses)
    texts = _texts(components[0])

    assert texts[-1] == panel.CHANGED_NOTE
    assert texts[-2] == (
        f"{str(emojis.yes)} **Available** - <@1>\n"
        f"{str(emojis.maybe)} **Maybe** - <@2>\n"
        f"{str(emojis.no)} **Unavailable** - <@3>"
    )
    assert texts[-3] == "## Rep Availability"
    assert len(components[0].components) <= 40


# ---- status handler: upserts and clears reminders on leaving "in" ----
def test_opting_in_then_leaving_clears_reminders():
    mongo = FakeMongo(events=[_event_row(panel_channel_id=None, panel_message_id=None)])
    ctx = FakeCtx(user_id=42, guild_id=555)

    asyncio.run(panel.fwa_sync_in(ctx, "sync-1", bot=None, mongo=mongo))
    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] == "in"

    # give them a reminder, then have them opt out - reminders must be cleared
    asyncio.run(panel.upsert_response(
        mongo, "sync-1", mongo.fwa_sync_events.documents[schema.event_id("sync-1")],
        42, "in", [60],
    ))
    asyncio.run(panel.fwa_sync_no(ctx, "sync-1", bot=None, mongo=mongo))
    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] == "no"
    assert stored["reminders"] == []


# ---- status handler: switching in <-> maybe keeps reminders (DECISIONS.md D007) ----
def test_switching_in_to_maybe_keeps_reminders():
    mongo = FakeMongo(events=[_event_row()])
    ctx = FakeCtx(user_id=42, guild_id=555)

    asyncio.run(panel.fwa_sync_in(ctx, "sync-1", bot=None, mongo=mongo))
    asyncio.run(panel.upsert_response(
        mongo, "sync-1", mongo.fwa_sync_events.documents[schema.event_id("sync-1")],
        42, "in", [60],
    ))

    asyncio.run(panel.fwa_sync_maybe(ctx, "sync-1", bot=None, mongo=mongo))
    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] == "maybe"
    assert stored["reminders"] == [60]

    asyncio.run(panel.fwa_sync_in(ctx, "sync-1", bot=None, mongo=mongo))
    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] == "in"
    assert stored["reminders"] == [60]


# ---- reminder select: rejected unless "in" or "maybe" (D007) ----
def test_reminders_rejected_unless_opted_in():
    mongo = FakeMongo(events=[_event_row()])
    ctx = FakeCtx(user_id=42, guild_id=555, values=["60"])

    asyncio.run(panel.fwa_sync_reminders(ctx, "sync-1", bot=None, mongo=mongo))

    assert schema.response_id("sync-1", 42) not in mongo.fwa_sync_responses.documents
    assert ctx.interaction.executed == [panel.MSG_OPT_IN_FIRST]


def test_reminders_accepted_for_maybe():
    event = _event_row()
    response = schema.new_response_doc(
        "sync-1", 42, event["start_at"], event["event_version"], "maybe",
    )
    mongo = FakeMongo(events=[event], responses=[response])
    ctx = FakeCtx(user_id=42, guild_id=555, values=["60"])

    asyncio.run(panel.fwa_sync_reminders(ctx, "sync-1", bot=None, mongo=mongo))

    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] == "maybe"  # unchanged - the select never touches status
    assert stored["reminders"] == [60]


def test_reminders_accepted_once_opted_in():
    event = _event_row()
    response = schema.new_response_doc(
        "sync-1", 42, event["start_at"], event["event_version"], "in",
    )
    mongo = FakeMongo(events=[event], responses=[response])
    ctx = FakeCtx(user_id=42, guild_id=555, values=["10"])

    asyncio.run(panel.fwa_sync_reminders(ctx, "sync-1", bot=None, mongo=mongo))

    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["reminders"] == [10]


# ---- "All" -> [60, 10, 0] ----
def test_reminders_all_selects_every_offset():
    event = _event_row()
    response = schema.new_response_doc(
        "sync-1", 42, event["start_at"], event["event_version"], "in",
    )
    mongo = FakeMongo(events=[event], responses=[response])
    ctx = FakeCtx(user_id=42, guild_id=555, values=["all"])

    asyncio.run(panel.fwa_sync_reminders(ctx, "sync-1", bot=None, mongo=mongo))

    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["reminders"] == [60, 10, 0]


# ---- DM replace deletes previous id ----
def test_send_dm_deletes_previous_message_after_sending():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    mongo = FakeMongo()
    event = {"uid": "sync-1", "start": datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc),
             "summary": "FWA high sync", "calendar": "Sync3"}
    response = schema.new_response_doc(
        "sync-1", 42, event["start"], "v1", "in",
        dm_channel_id=111, dm_message_id=222,
    )
    mongo.fwa_sync_responses.documents[response["_id"]] = response

    result = asyncio.run(_send_dm(mongo, bot, event, response, "https://band.us", "once"))

    assert result.sent is True
    assert (111, 222) in rest.deleted_messages
    stored = mongo.fwa_sync_responses.documents[response["_id"]]
    assert stored["dm_channel_id"] == 42       # FakeRest.create_dm_channel(user_id) returns user_id
    assert stored["dm_message_id"] != 222


# ---- unknown uid message ----
def test_unknown_uid_gets_passed_message():
    mongo = FakeMongo()
    ctx = FakeCtx(user_id=42, guild_id=555)

    asyncio.run(panel.fwa_sync_in(ctx, "no-such-uid", bot=None, mongo=mongo))

    assert ctx.interaction.executed == [panel.MSG_PASSED]
    assert ctx.responses == []


# ---- role ping must notify: create_message needs role_mentions/user_mentions
# (refuter-01 must-fix 1) ----
def test_post_or_replace_panel_pings_the_allowed_role():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row()
    mongo = FakeMongo(events=[event])
    mongo.fwa_sync_config.documents["config"] = schema.new_config_doc(panel_channel_id=777)

    asyncio.run(panel.post_or_replace_panel(mongo, bot, event))

    channel, role_mentions, user_mentions = rest.create_calls[-1]
    assert channel == 777
    assert role_mentions == [band_monitor.ALLOWED_ROLE_ID]
    assert user_mentions is True


def test_refresh_panel_repost_on_not_found_also_pings_the_allowed_role():
    class NotFoundOnEditRest(FakeRest):
        async def edit_message(self, channel_id, message_id, embed=None, components=None):
            raise hikari.NotFoundError("https://discord.test", {}, {}, "unknown message")

    rest = NotFoundOnEditRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row(panel_channel_id=777, panel_message_id=888)
    mongo = FakeMongo(events=[event])

    asyncio.run(panel.refresh_panel_message(mongo, bot, event, [], "https://band.us"))

    channel, role_mentions, user_mentions = rest.create_calls[-1]
    assert channel == 777
    assert role_mentions == [band_monitor.ALLOWED_ROLE_ID]
    assert user_mentions is True


# ---- panel replacement deletes previous panel id ----
def test_post_or_replace_panel_deletes_previous_events_panel():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    old_event = _event_row(uid="old-sync", panel_channel_id=777, panel_message_id=888)
    new_event = _event_row(uid="new-sync")
    mongo = FakeMongo(events=[old_event, new_event])
    # current_panel (not the old event row) is the source of truth for what to delete -
    # see DECISIONS.md D013.
    mongo.fwa_sync_config.documents["config"] = schema.new_config_doc(
        panel_channel_id=777,
        current_panel={"uid": "old-sync", "channel_id": 777, "message_id": 888},
    )

    asyncio.run(panel.post_or_replace_panel(mongo, bot, new_event))

    assert (777, 888) in rest.deleted_messages
    stored = mongo.fwa_sync_events.documents[schema.event_id("new-sync")]
    assert stored["panel_channel_id"] == 777
    assert stored["panel_message_id"] is not None


# ---- builder-06 must-fix: a reschedule reposts the SAME uid's panel, and the old
# message for that uid must still be deleted - not skipped because the uid matches ----
def test_post_or_replace_panel_deletes_previous_panel_of_the_same_uid_on_reschedule():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row(uid="sync-1")  # handle_reschedule clears panel_message_id first
    mongo = FakeMongo(events=[event])
    mongo.fwa_sync_config.documents["config"] = schema.new_config_doc(
        panel_channel_id=777,
        current_panel={"uid": "sync-1", "channel_id": 777, "message_id": 888},
    )

    asyncio.run(panel.post_or_replace_panel(mongo, bot, event))

    assert (777, 888) in rest.deleted_messages
    stored = mongo.fwa_sync_events.documents[schema.event_id("sync-1")]
    assert stored["panel_message_id"] is not None
    assert stored["panel_message_id"] != 888
    assert mongo.fwa_sync_config.documents["config"]["current_panel"]["message_id"] == \
        stored["panel_message_id"]


# ---- NotFound repost once ----
def test_refresh_panel_reposts_once_on_not_found():
    class NotFoundOnEditRest(FakeRest):
        async def edit_message(self, channel_id, message_id, embed=None, components=None):
            raise hikari.NotFoundError("https://discord.test", {}, {}, "unknown message")

    rest = NotFoundOnEditRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row(panel_channel_id=777, panel_message_id=888)
    mongo = FakeMongo(events=[event])

    asyncio.run(panel.refresh_panel_message(mongo, bot, event, [], "https://band.us"))

    assert rest.attempts == [777]  # one repost create_message call
    stored = mongo.fwa_sync_events.documents[schema.event_id(event["uid"])]
    assert stored["panel_message_id"] != 888


# ---- repost-on-NotFound must update config.current_panel too (refuter-04 must-fix) ----
def test_refresh_panel_repost_updates_config_current_panel_and_old_message_is_deleted_later():
    class NotFoundOnEditRest(FakeRest):
        async def edit_message(self, channel_id, message_id, embed=None, components=None):
            raise hikari.NotFoundError("https://discord.test", {}, {}, "unknown message")

    rest = NotFoundOnEditRest()
    bot = SimpleNamespace(rest=rest)
    event_a = _event_row(uid="sync-A")
    mongo = FakeMongo(events=[event_a])
    mongo.fwa_sync_config.documents["config"] = schema.new_config_doc(panel_channel_id=777)

    # post m1
    asyncio.run(panel.post_or_replace_panel(mongo, bot, event_a))
    stored_a = mongo.fwa_sync_events.documents[schema.event_id("sync-A")]
    m1 = stored_a["panel_message_id"]
    assert mongo.fwa_sync_config.documents["config"]["current_panel"]["message_id"] == m1

    # hand-delete + click: refresh_panel_message's edit fails NotFound, reposts m2
    asyncio.run(panel.refresh_panel_message(mongo, bot, stored_a, [], "https://band.us"))
    stored_a = mongo.fwa_sync_events.documents[schema.event_id("sync-A")]
    m2 = stored_a["panel_message_id"]
    assert m2 != m1
    assert mongo.fwa_sync_config.documents["config"]["current_panel"]["message_id"] == m2

    # purge (deletes the event row, D003/D013) then discover event B - m2 must be
    # deleted, not orphaned, because config.current_panel now points at it.
    del mongo.fwa_sync_events.documents[schema.event_id("sync-A")]
    event_b = _event_row(uid="sync-B", start=datetime(2026, 8, 12, 18, 0, tzinfo=timezone.utc))
    mongo.fwa_sync_events.documents[schema.event_id("sync-B")] = event_b

    asyncio.run(panel.post_or_replace_panel(mongo, bot, event_b))

    assert (777, m2) in rest.deleted_messages
    assert mongo.fwa_sync_config.documents["config"]["current_panel"]["uid"] == "sync-B"


# ---- panel id lives on the config singleton, so it survives purge (refuter-03 must-fix 1) ----
def test_panel_survives_purge_and_old_panel_is_deleted_on_next_discovery():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    old_event = _event_row(uid="old-sync", panel_channel_id=777, panel_message_id=888)
    mongo = FakeMongo(events=[old_event])
    mongo.fwa_sync_config.documents["config"] = schema.new_config_doc(
        panel_channel_id=777,
        current_panel={"uid": "old-sync", "channel_id": 777, "message_id": 888},
    )

    # purge_finished_events() deletes the old event row but never touches config
    # (DECISIONS.md D003) - simulate that here rather than importing band_sync_ical.
    del mongo.fwa_sync_events.documents[schema.event_id("old-sync")]

    new_event = _event_row(uid="new-sync", start=datetime(2026, 8, 12, 18, 0, tzinfo=timezone.utc))
    mongo.fwa_sync_events.documents[schema.event_id("new-sync")] = new_event

    asyncio.run(panel.post_or_replace_panel(mongo, bot, new_event))

    assert (777, 888) in rest.deleted_messages
    stored_config = mongo.fwa_sync_config.documents["config"]
    assert stored_config["current_panel"]["uid"] == "new-sync"
    stored_event = mongo.fwa_sync_events.documents[schema.event_id("new-sync")]
    assert stored_event["panel_message_id"] is not None


# ---- times normalize through Mongo round trip (refuter-03 must-fix 2) ----
def test_panel_container_times_agree_after_mongo_round_trip():
    aware_start = datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc)
    event = _event_row(start=aware_start)
    event["start_at"] = event["start_at"].replace(tzinfo=None)  # mimic a Mongo read
    url = _url_for(event)

    assert not any(t.startswith("**Sync Time:**") for t in _texts(panel.panel_container(event, url, [])[0]))
    components = panel.dm_container(event, url, None)

    sync_line = next(t for t in _texts(components[0]) if t.startswith("**Sync Time:**"))
    assert panel.discord_timestamp(aware_start, "F") in sync_line
    assert panel.discord_timestamp(aware_start, "R") in sync_line


# ---- DM-once never sets a status (refuter-03 must-fix 3) ----
def test_dm_once_for_fresh_user_sets_no_status_and_is_unlisted():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row()
    mongo = FakeMongo(events=[event])
    ctx = FakeCtx(user_id=42, guild_id=555)

    asyncio.run(panel.fwa_sync_dm_once(ctx, "sync-1", bot=bot, mongo=mongo))

    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] is None

    lines = panel._availability_lines([schema.normalize_response(stored)])
    assert "<@42>" not in lines


# ---- _availability_lines caps at 4000 chars (Text component hard cap) ----
def test_availability_lines_caps_at_4000_chars_with_more_suffix():
    responses = [
        schema.normalize_response({"user_id": 100000000000000000 + i, "status": "in"})
        for i in range(200)
    ]
    result = panel._availability_lines(responses)

    assert len(result) <= 4000
    assert result.rstrip().split("\n")[-1].endswith("more*")


# ---- whole container stays under Discord's 4000-char-per-message-of-Text ceiling with
# a big roster, not just the availability Text on its own (refuter-01 must-fix 2) ----
def test_panel_container_total_text_chars_stay_under_4000_with_200_responders():
    event = _event_row()
    url = _url_for(event)
    responses = [
        schema.normalize_response({"user_id": 100000000000000000 + i, "status": "in"})
        for i in range(200)
    ]

    components = panel.panel_container(event, url, responses)
    texts = _texts(components[0])
    total_chars = sum(len(t) for t in texts)

    assert total_chars <= 4000
    assert texts[-2].rstrip().split("\n")[-1].endswith("more*")


# ---- a button click must never crash when an edit is rejected as too large
# (refuter-01 must-fix 2) ----
def test_apply_status_from_channel_survives_badrequest_on_edit():
    class RaisingCtx(FakeCtx):
        async def respond(self, *, embed=None, components=None, edit=False):
            raise hikari.BadRequestError("https://discord.test", {}, {}, "too long")

    event = _event_row()
    mongo = FakeMongo(events=[event])
    ctx = RaisingCtx(user_id=42, guild_id=555)

    asyncio.run(panel.fwa_sync_in(ctx, "sync-1", bot=None, mongo=mongo))

    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] == "in"  # the RSVP itself still landed


def test_refresh_panel_message_survives_badrequest_on_edit():
    class BadRequestOnEditRest(FakeRest):
        async def edit_message(self, channel_id, message_id, embed=None, components=None):
            raise hikari.BadRequestError("https://discord.test", {}, {}, "too long")

    rest = BadRequestOnEditRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row(panel_channel_id=777, panel_message_id=888)
    mongo = FakeMongo(events=[event])

    asyncio.run(panel.refresh_panel_message(mongo, bot, event, [], "https://band.us"))
    # no exception -> handler completed


# ---- real BAND uid shape driven through a handler and its custom_id (noted) ----
def test_real_band_uid_shape_survives_custom_id_and_handler():
    uid = "4/71428305/1006326105/19700101@band.us"
    mongo = FakeMongo(events=[_event_row(uid=uid)])
    ctx = FakeCtx(user_id=42, guild_id=555)

    # extensions/components.py:_dispatch does raw.partition(":") - exercise the same
    # split so a uid shape with no colon is proven to survive it.
    custom_id = f"fwa_sync_in:{uid}"
    command_name, _, action_id = custom_id.partition(":")
    assert command_name == "fwa_sync_in"
    assert action_id == uid

    asyncio.run(panel.fwa_sync_in(ctx, action_id, bot=None, mongo=mongo))

    stored = mongo.fwa_sync_responses.documents[schema.response_id(uid, 42)]
    assert stored["status"] == "in"


# ---- _render_after_change's DM branch (noted) ----
def test_apply_status_from_dm_edits_dm_and_refreshes_channel_panel():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row(panel_channel_id=777, panel_message_id=888)
    mongo = FakeMongo(events=[event])
    ctx = FakeCtx(user_id=42, guild_id=None)  # clicked from the DM, not the channel

    asyncio.run(panel.fwa_sync_in(ctx, "sync-1", bot=bot, mongo=mongo))

    assert len(ctx.responses) == 1
    assert ctx.responses[0]["edit"] is True  # the DM message itself was edited
    assert (777, 888) in rest.edits  # and the channel panel was refreshed too


# ---- D006: DM rerenders preserve the stored UTC deletion deadline ----
class _NaiveMongoUtcDate(datetime):
    """Fail if a Mongo-style naive UTC date reaches footer rendering unnormalized.

    This makes the regression independent of the machine's configured time zone. The
    production bug called timestamp() while the value was naive; normalize_start()
    gives it UTC before this method can be reached.
    """
    def timestamp(self):
        if self.tzinfo is None:
            raise AssertionError("naive Mongo UTC date rendered without normalization")
        return super().timestamp()


def _naive_mongo_utc(year, month, day, hour, minute):
    return _NaiveMongoUtcDate(year, month, day, hour, minute)


@pytest.mark.parametrize(
    ("handler", "values"),
    [
        (panel.fwa_sync_in, None),
        (panel.fwa_sync_maybe, None),
        (panel.fwa_sync_no, None),
        (panel.fwa_sync_reminders, ["60"]),
    ],
    ids=["yes", "maybe", "no", "reminders"],
)
@pytest.mark.parametrize(
    "delete_at",
    [
        datetime(2026, 8, 5, 18, 10, tzinfo=timezone.utc),
        _naive_mongo_utc(2026, 8, 5, 18, 10),
    ],
    ids=["aware-utc", "naive-mongo-utc"],
)
def test_dm_actions_keep_delete_footer_and_deadline(handler, values, delete_at):
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    event = _event_row(panel_channel_id=777, panel_message_id=888)
    mongo = FakeMongo(events=[event])
    existing = schema.new_response_doc(
        "sync-1", 42, event["start_at"], event["event_version"], "in",
        dm_channel_id=111, dm_message_id=222, dm_delete_at=delete_at,
    )
    mongo.fwa_sync_responses.documents[existing["_id"]] = existing
    ctx = FakeCtx(user_id=42, guild_id=None, values=values)  # clicked from the DM

    asyncio.run(handler(ctx, "sync-1", bot=bot, mongo=mongo))

    if handler is not panel.fwa_sync_reminders:
        assert ctx.interaction.executed == []
    texts = _texts(ctx.responses[0]["components"][0])
    expected = datetime(2026, 8, 5, 18, 10, tzinfo=timezone.utc)
    assert texts[-1] == f"-# This message will be deleted <t:{int(expected.timestamp())}:R>"
    stored = mongo.fwa_sync_responses.documents[existing["_id"]]
    assert stored["dm_delete_at"] == delete_at
    assert stored["dm_channel_id"] == 111
    assert stored["dm_message_id"] == 222


# ---- status_rows: exact button styles/custom_ids/labels/emoji, select present ----
def test_status_rows_buttons_and_select():
    row1, row2 = panel.status_rows("sync-1")

    buttons = row1.components
    assert [b.custom_id for b in buttons] == [
        "fwa_sync_in:sync-1", "fwa_sync_maybe:sync-1",
        "fwa_sync_no:sync-1",
    ]
    assert [b.label for b in buttons] == ["Yes", "Maybe", "No"]
    assert [b.style for b in buttons] == [
        hikari.ButtonStyle.SUCCESS, hikari.ButtonStyle.SECONDARY,
        hikari.ButtonStyle.DANGER,
    ]
    assert buttons[0].emoji == emojis.yes.partial_emoji
    assert buttons[1].emoji == emojis.maybe.partial_emoji
    assert buttons[2].emoji == emojis.no.partial_emoji

    select = row2.components[0]
    assert select.custom_id == "fwa_sync_reminders:sync-1"
    assert select.placeholder == "Reminders (select Yes or Maybe first)…"
    assert [option.value for option in select.options] == ["60", "10", "0", "all"]


# ---- dm_container: role ping and Rep Availability list are gone; status line instead ----
def test_dm_container_has_no_role_ping_or_availability_list():
    event = _event_row()
    url = _url_for(event)
    components = panel.dm_container(event, url, None)
    texts = _texts(components[0])

    assert not any(str(band_monitor.ALLOWED_ROLE_ID) in t for t in texts)
    assert "## Rep Availability" not in texts
    assert texts[0] == panel.POSTED_TITLE
    assert texts[-1].startswith("**Your response:**")


# ---- timed scheduled reminders are passive DMs without response controls ----
def test_timed_reminder_dm_container_has_live_time_and_no_controls():
    event = _event_row()
    start = panel._start_of(event)
    timestamp = int(start.timestamp())

    components = panel.dm_container(
        event, _url_for(event), None, delivery_type="timed_reminder"
    )
    texts = _texts(components[0])

    assert texts == [
        "## <a:alarm_clock:1549521421841997836> FWA SYNC TIME REMINDER",
        f"# <t:{timestamp}:R>",
        f"-# <t:{timestamp}:F>",
    ]
    assert not any(isinstance(component, ActionRow) for component in components[0].components)
    assert not any(word in "\n".join(texts) for word in ("Yes", "Maybe", "No", "Reminders"))


# ---- dm_container: "Your response" line for every status and unanswered ----
def test_dm_container_status_line_per_status():
    event = _event_row()
    url = _url_for(event)
    cases = [
        (None, "*not answered yet*"),
        ("in", str(emojis.yes)),
        ("maybe", str(emojis.maybe)),
        ("no", str(emojis.no)),
    ]
    for status, expect_fragment in cases:
        response = None if status is None else schema.normalize_response({"status": status})
        components = panel.dm_container(event, url, response)
        line = next(t for t in _texts(components[0]) if t.startswith("**Your response:**"))
        assert expect_fragment in line


# ---- dm_container: no "change" variant exists (DECISIONS.md D009) ----
def test_dm_container_has_no_old_start_parameter():
    """A reschedule is handled like a new sync - old panel deleted, fresh one posted,
    never a change-alert DM - so dm_container never renders a "Was" line or the old
    CHANGE_ALERT_TITLE; its title is always POSTED_TITLE."""
    event = _event_row()
    url = _url_for(event)

    components = panel.dm_container(event, url, None)
    texts = _texts(components[0])

    assert texts[0] == panel.POSTED_TITLE
    assert not any(t.startswith("**Was:**") for t in texts)
    assert not hasattr(panel, "CHANGE_ALERT_TITLE")


# ---- band_monitor no longer posts a panel of its own (band-sync-panel-restyle) ----
def test_band_monitor_posts_nothing_when_a_sync_post_is_seen():
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    # send_war_sync_to_discord reads the module-global bot_instance directly rather than
    # taking one as a parameter, so patch that global for the call.
    original_bot = band_monitor.bot_instance
    band_monitor.bot_instance = bot
    try:
        delivered = asyncio.run(band_monitor.send_war_sync_to_discord(
            {"post_key": "sync", "content": band_monitor.WAR_SYNC_MARKER}
        ))
    finally:
        band_monitor.bot_instance = original_bot

    assert delivered is True
    assert rest.attempts == []


# ---- dm_container is slim (user rule 2026-09-15): no instructions, no DM-me button ----
def test_dm_container_is_slim():
    event = _event_row()
    url = _url_for(event)
    start = panel._start_of(event)
    components = panel.dm_container(event, url, {"status": "in"})
    texts = _texts(components[0])
    assert texts == [
        panel.POSTED_TITLE,
        f"**Sync Time:** {panel.discord_timestamp(start, 'F')} · {panel.discord_timestamp(start, 'R')}",
        f"**Your response:** {str(emojis.yes)} Available",
    ]
    rows = [c for c in components[0].components if isinstance(c, ActionRow)]
    assert len(rows) == 2  # Yes/Maybe/No + reminders only; no BAND link row in a DM
    assert [b.label for b in rows[-2].components] == ["Yes", "Maybe", "No"]
    assert not any(hasattr(b, "url") for row in rows for b in row.components)
    custom_ids = [getattr(b, "custom_id", "") for row in rows for b in row.components]
    assert not any(c.startswith("fwa_sync_dm_once:") for c in custom_ids)
    assert "**Sync Time:**" not in _texts(panel.panel_container(event, url, [])[0])


# ---- D006: DM auto-delete footer ----
async def _instant_sleep(_seconds):
    return None


def test_dm_container_footer_present_and_last_text_when_delete_at_given():
    event = _event_row()
    url = _url_for(event)
    delete_at = datetime(2026, 8, 5, 18, 10, tzinfo=timezone.utc)

    components = panel.dm_container(event, url, {"status": "in"}, delete_at=delete_at)
    texts = _texts(components[0])

    assert texts[-1] == f"-# This message will be deleted <t:{int(delete_at.timestamp())}:R>"
    # Footer is the very last component, under its own separator, after the rows
    # (user rule 2026-09-15).
    inner = components[0].components
    rows = [c for c in inner if isinstance(c, ActionRow)]
    assert len(rows) == 2
    assert inner[-1].content == texts[-1]
    assert isinstance(inner[-2], Separator)
    assert isinstance(inner[-3], ActionRow)


def test_dm_container_no_footer_when_delete_at_omitted():
    event = _event_row()
    url = _url_for(event)
    components = panel.dm_container(event, url, {"status": "in"})
    assert not any(t.startswith("-#") for t in _texts(components[0]))


def test_send_dm_stores_dm_delete_at_about_ttl_from_now(monkeypatch):
    monkeypatch.setattr(panel.asyncio, "sleep", _instant_sleep)
    panel._dm_delete_tasks.clear()
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    mongo = FakeMongo()
    event = {"uid": "sync-1", "start": datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc),
             "summary": "FWA high sync", "calendar": "Sync3"}
    response = schema.new_response_doc("sync-1", 42, event["start"], "v1", "in")
    mongo.fwa_sync_responses.documents[response["_id"]] = response

    async def run():
        before = datetime.now(timezone.utc)
        result = await _send_dm(mongo, bot, event, response, "https://band.us", "once")
        stored = mongo.fwa_sync_responses.documents[response["_id"]]
        delta = (stored["dm_delete_at"] - before).total_seconds()
        assert result.sent is True
        assert abs(delta - panel.DM_MIN_VISIBLE_SECONDS) < 10
        assert stored["dm_message_id"] is not None
        # drain the timer task this scheduled (instant sleep) so it doesn't leak
        await asyncio.gather(*panel._dm_delete_tasks)

    asyncio.run(run())
    # An early timer wake must preserve the stored fields until the actual deadline.
    stored = mongo.fwa_sync_responses.documents[response["_id"]]
    assert stored["dm_message_id"] is not None
    assert stored["status"] == "in"


def test_send_timed_reminder_dm_is_passive_and_keeps_response_state(monkeypatch):
    class RecordingRest(FakeRest):
        async def create_message(self, channel, embed=None, components=None,
                                 role_mentions=None, user_mentions=None):
            self.sent_components = components
            return await super().create_message(
                channel, embed=embed, components=components,
                role_mentions=role_mentions, user_mentions=user_mentions,
            )

    monkeypatch.setattr(panel.asyncio, "sleep", _instant_sleep)
    panel._dm_delete_tasks.clear()
    rest = RecordingRest()
    bot = SimpleNamespace(rest=rest)
    mongo = FakeMongo()
    event = {"uid": "sync-1", "start": datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc),
             "summary": "FWA high sync", "calendar": "Sync3"}
    response = schema.new_response_doc(
        "sync-1", 42, event["start"], "v1", "in", reminders=[60],
        dm_channel_id=111, dm_message_id=222,
    )
    mongo.fwa_sync_responses.documents[response["_id"]] = response

    async def run():
        before = datetime.now(timezone.utc)
        result = await _send_dm(
            mongo, bot, event, response, "https://band.us", "timed_reminder"
        )
        stored = mongo.fwa_sync_responses.documents[response["_id"]]
        delta = (stored["dm_delete_at"] - before).total_seconds()
        texts = _texts(rest.sent_components[0])
        assert result.sent is True
        assert abs(delta - panel.DM_MIN_VISIBLE_SECONDS) < 10
        assert (111, 222) in rest.deleted_messages
        assert texts[0].endswith("FWA SYNC TIME REMINDER")
        assert "<t:" in texts[1] and ":R>" in texts[1]
        assert "<t:" in texts[2] and ":F>" in texts[2]
        assert not any(isinstance(c, ActionRow) for c in rest.sent_components[0].components)
        assert stored["status"] == "in"
        assert stored["reminders"] == [60]
        await asyncio.gather(*panel._dm_delete_tasks)

    asyncio.run(run())
    stored = mongo.fwa_sync_responses.documents[response["_id"]]
    assert stored["status"] == "in"
    assert stored["reminders"] == [60]


def test_send_dm_schedules_timer_at_real_ttl_delay(monkeypatch):
    """refuter-03 noted: every other test monkeypatches asyncio.sleep to a no-op, so
    nothing asserted the timer's actual delay - only that dm_delete_at was stored close
    to TTL. Record the seconds asyncio.sleep is called with here instead of skipping it."""
    recorded = []

    async def _record_sleep(seconds):
        recorded.append(seconds)

    monkeypatch.setattr(panel.asyncio, "sleep", _record_sleep)
    panel._dm_delete_tasks.clear()
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    mongo = FakeMongo()
    event = {"uid": "sync-1", "start": datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc),
             "summary": "FWA high sync", "calendar": "Sync3"}
    response = schema.new_response_doc("sync-1", 42, event["start"], "v1", "in")
    mongo.fwa_sync_responses.documents[response["_id"]] = response

    async def run():
        result = await _send_dm(mongo, bot, event, response, "https://band.us", "once")
        assert result.sent is True
        await asyncio.gather(*panel._dm_delete_tasks)

    asyncio.run(run())
    assert len(recorded) == 1
    assert 290 <= recorded[0] <= 300


def test_delete_dm_after_deletes_when_message_id_still_matches(monkeypatch):
    monkeypatch.setattr(panel.asyncio, "sleep", _instant_sleep)
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    mongo = FakeMongo()
    response = schema.new_response_doc(
        "sync-1", 42, datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc), "v1", "in",
        dm_channel_id=111, dm_message_id=222,
        dm_delete_at=datetime(2026, 8, 5, 18, 10, tzinfo=timezone.utc),
    )
    mongo.fwa_sync_responses.documents[response["_id"]] = response

    asyncio.run(panel._delete_dm_after(
        mongo, bot, response["_id"], 111, 222, response["dm_delete_at"],
    ))

    assert (111, 222) in rest.deleted_messages
    stored = mongo.fwa_sync_responses.documents[response["_id"]]
    assert "dm_message_id" not in stored
    assert "dm_channel_id" not in stored
    assert "dm_delete_at" not in stored
    assert stored["status"] == "in"  # status/reminders untouched


def test_delete_dm_after_leaves_fields_on_transient_failure(monkeypatch):
    monkeypatch.setattr(panel.asyncio, "sleep", _instant_sleep)
    rest = FakeRest()
    async def raise_runtime_error(channel_id, message_id):
        raise RuntimeError("temporary Discord failure")
    rest.delete_message = raise_runtime_error
    bot = SimpleNamespace(rest=rest)
    mongo = FakeMongo()
    response = schema.new_response_doc(
        "sync-1", 42, datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc), "v1", "in",
        dm_channel_id=111, dm_message_id=222,
        dm_delete_at=datetime(2026, 8, 5, 18, 10, tzinfo=timezone.utc),
    )
    mongo.fwa_sync_responses.documents[response["_id"]] = response

    asyncio.run(panel._delete_dm_after(
        mongo, bot, response["_id"], 111, 222, response["dm_delete_at"],
    ))

    stored = mongo.fwa_sync_responses.documents[response["_id"]]
    assert stored["dm_message_id"] == 222  # left in place for the sweep to retry


def test_delete_dm_after_skips_when_message_id_was_replaced(monkeypatch):
    monkeypatch.setattr(panel.asyncio, "sleep", _instant_sleep)
    rest = FakeRest()
    bot = SimpleNamespace(rest=rest)
    mongo = FakeMongo()
    response = schema.new_response_doc(
        "sync-1", 42, datetime(2026, 8, 5, 18, 0, tzinfo=timezone.utc), "v1", "in",
        dm_channel_id=111, dm_message_id=999,  # a newer DM already replaced 222
    )
    mongo.fwa_sync_responses.documents[response["_id"]] = response

    asyncio.run(panel._delete_dm_after(
        mongo, bot, response["_id"], 111, 222, datetime.now(timezone.utc),
    ))

    assert rest.deleted_messages == []
    stored = mongo.fwa_sync_responses.documents[response["_id"]]
    assert stored["dm_message_id"] == 999  # untouched


def test_panel_time_row_holds_band_link_and_dm_me_button():
    event = _event_row()
    url = _url_for(event)
    rows = [c for c in panel.panel_container(event, url, [])[0].components if isinstance(c, ActionRow)]
    time_row = rows[0]
    assert [getattr(b, "label", None) for b in time_row.components] == [panel.BAND_LINK_LABEL, panel.DM_ME_LABEL]
    assert getattr(time_row.components[1], "custom_id", "") == "fwa_sync_dm_once:sync-1"
    assert "BAND" in panel.BAND_LINK_LABEL


@pytest.mark.parametrize("handler,status", [
    (panel.fwa_sync_in, "in"), (panel.fwa_sync_maybe, "maybe"), (panel.fwa_sync_no, "no"),
])
def test_availability_updates_panel_without_private_confirmation(handler, status):
    mongo = FakeMongo(events=[_event_row()])
    ctx = FakeCtx(user_id=42, guild_id=555)
    asyncio.run(handler(ctx, "sync-1", bot=None, mongo=mongo))
    stored = mongo.fwa_sync_responses.documents[schema.response_id("sync-1", 42)]
    assert stored["status"] == status
    assert len(ctx.responses) == 1 and ctx.responses[0]["edit"] is True
    assert "<@42>" in "\n".join(_texts(ctx.responses[0]["components"][0]))
    assert ctx.interaction.executed == []


@pytest.mark.parametrize('minutes_after,delete_after', [(-60, 10), (-10, 10), (0, 10), (4, 10), (5, 10), (6, 11), (30, 35)])
@pytest.mark.parametrize('naive', [False, True])
def test_dm_delete_time_uses_sync_and_late_send_minimum(minutes_after, delete_after, naive):
    start = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)
    sent = start + timedelta(minutes=minutes_after)
    value = start.replace(tzinfo=None) if naive else start
    assert panel.dm_delete_time(value, sent) == start + timedelta(minutes=delete_after)


def test_send_failure_preserves_previous_dm_and_fields():
    event = _event_row()
    response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                       dm_channel_id=111, dm_message_id=222,
                                       dm_delete_at=event['start_at'])
    mongo = FakeMongo(responses=[response])
    rest = FakeRest(failures={42: 1})
    result = asyncio.run(_send_dm(mongo, SimpleNamespace(rest=rest), event,
                                      response, 'https://band.us', 'once'))
    assert not result.sent
    assert rest.deleted_messages == []
    assert mongo.fwa_sync_responses.documents[response['_id']] == response


@pytest.mark.parametrize('delete_failures', [1, 2])
def test_previous_delete_failure_retries_once_without_resending(delete_failures, monkeypatch):
    event = _event_row()
    response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                       dm_channel_id=111, dm_message_id=222)
    mongo = FakeMongo(responses=[response])
    rest = FakeRest(failures={222: delete_failures})
    calls = []
    delete_message = rest.delete_message

    async def deleting(channel, message):
        calls.append((channel, message))
        stored = mongo.fwa_sync_responses.documents[response['_id']]
        assert stored['dm_message_id'] != 222
        await delete_message(channel, message)

    rest.delete_message = deleting
    result = asyncio.run(_send_dm(mongo, SimpleNamespace(rest=rest), event,
                                      response, 'https://band.us', 'timed_reminder'))
    assert result.sent
    assert len(rest.create_calls) == 1
    assert calls == [(111, 222), (111, 222)]


@pytest.mark.parametrize('store_failures', [1, 2])
def test_acknowledged_send_stays_sent_after_tracking_store_failure(store_failures, monkeypatch):
    from extensions.tasks import band_sync_ical as sync
    start = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)
    event = {'uid': 'sync-1', 'start': start, 'calendar': 'Sync3', 'summary': 'FWA sync'}
    response = schema.new_response_doc('sync-1', 42, start, schema.event_version(event),
                                       'in', reminders=[60], dm_channel_id=111, dm_message_id=222)
    delivery = schema.new_delivery_doc(event, '60', 42)
    mongo = FakeMongo(events=[schema.new_event_doc(event)], responses=[response], deliveries=[delivery])
    rest = FakeRest()
    monkeypatch.setattr(sync, 'bot_instance', SimpleNamespace(rest=rest))
    update = mongo.fwa_sync_responses.update_one
    remaining = store_failures

    async def failing_store(query, value, **kwargs):
        nonlocal remaining
        if value.get('$set', {}).get('dm_message_id') and remaining:
            remaining -= 1
            raise RuntimeError('store unavailable')
        return await update(query, value, **kwargs)

    mongo.fwa_sync_responses.update_one = failing_store
    asyncio.run(sync.deliver_outstanding(mongo, event, start - timedelta(hours=1)))
    assert len(rest.create_calls) == 1
    assert mongo.fwa_sync_deliveries.documents[delivery['_id']]['status'] == 'sent'
    if store_failures == 2:
        assert mongo.fwa_sync_responses.documents[response['_id']]['dm_message_id'] == 222
        assert rest.deleted_messages == []
    else:
        assert mongo.fwa_sync_responses.documents[response['_id']]['dm_message_id'] == 9001
        assert rest.deleted_messages == [(111, 222)]


def test_returned_old_message_id_is_never_deleted():
    event = _event_row()
    response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                       dm_channel_id=42, dm_message_id=9001)
    mongo = FakeMongo(responses=[response])
    rest = FakeRest()
    result = asyncio.run(_send_dm(mongo, SimpleNamespace(rest=rest), event,
                                      response, 'https://band.us', 'once'))
    assert result.sent
    assert rest.deleted_messages == []


@pytest.mark.parametrize('failure', [False, True])
def test_button_send_has_one_result_log(failure, capsys):
    event = _event_row()
    mongo = FakeMongo(events=[event])
    rest = FakeRest(failures={42: 1} if failure else {})
    asyncio.run(panel.fwa_sync_dm_once(FakeCtx(42), 'sync-1',
                                      bot=SimpleNamespace(rest=rest), mongo=mongo))
    lines = [line for line in capsys.readouterr().out.splitlines() if 'button DM' in line]
    outcome = 'RuntimeError' if failure else 'sent'
    assert lines == [f'[FWA Sync Panel] button DM uid=sync-1 user=42 result={outcome}']


def test_replacement_timers_are_bounded_and_shutdown_clears_them():
    async def run():
        event = _event_row()
        response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in')
        mongo = FakeMongo(responses=[response])
        bot = SimpleNamespace(rest=FakeRest())
        for _ in range(25):
            result = await _send_dm(mongo, bot, event, response, 'https://band.us', 'once')
            assert result.sent
        assert len(panel._dm_delete_by_response) == 1
        assert len([task for task in panel._dm_delete_tasks if not task.cancelling()]) == 1
        await panel.cancel_dm_delete_tasks()
        assert panel._dm_delete_tasks == set()
        assert panel._dm_delete_by_response == {}
    asyncio.run(run())


def test_concurrent_replacements_refresh_tracking_under_lock():
    async def run():
        event = _event_row()
        response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                           dm_channel_id=111, dm_message_id=222)
        mongo = FakeMongo(responses=[response])
        rest = FakeRest()
        bot = SimpleNamespace(rest=rest)
        results = await asyncio.gather(*[
            _send_dm(mongo, bot, event, response, 'https://band.us', 'once')
            for _ in range(2)
        ])
        assert all(result.sent for result in results)
        assert rest.deleted_messages == [(111, 222), (42, 9001)]
        assert mongo.fwa_sync_responses.documents[response['_id']]['dm_message_id'] == 9002
        await panel.cancel_dm_delete_tasks()
    asyncio.run(run())


def test_late_slow_send_deadline_uses_message_creation_timestamp():
    start = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)

    class SlowRest(FakeRest):
        async def create_message(self, *args, **kwargs):
            message = await super().create_message(*args, **kwargs)
            message.timestamp = start + timedelta(minutes=30)
            return message

    event = _event_row(start=start)
    response = schema.new_response_doc('sync-1', 42, start, 'v1', 'in')
    mongo = FakeMongo(responses=[response])
    asyncio.run(_send_dm(mongo, SimpleNamespace(rest=SlowRest()), event,
                             response, 'https://band.us', 'once'))
    assert mongo.fwa_sync_responses.documents[response['_id']]['dm_delete_at'] == start + timedelta(minutes=35)


@pytest.mark.parametrize('steps', [('60', '10', '0'), ('60',), ('once',), ('once', '60'), ('60', 'once')])
def test_reminder_and_button_lifetime_sequences(steps, monkeypatch):
    start = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)
    clock = [start - timedelta(hours=1)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    class LiveRest(FakeRest):
        def __init__(self):
            super().__init__()
            self.live = set()
            self.footers = []

        async def create_message(self, channel, *, components=None):
            message = await super().create_message(channel, components=components)
            message.timestamp = clock[0]
            self.live.add(message.id)
            self.footers.append(_texts(components[0])[-1])
            return message

        async def delete_message(self, channel, message):
            await super().delete_message(channel, message)
            self.live.discard(message)

    monkeypatch.setattr(panel, 'datetime', Clock)
    event = _event_row(start=start)
    response = schema.new_response_doc('sync-1', 42, start, 'v1', 'in')
    mongo = FakeMongo(responses=[response])
    rest = LiveRest()
    bot = SimpleNamespace(rest=rest)

    async def run():
        for step in steps:
            if step != 'once':
                clock[0] = start - timedelta(minutes=int(step))
            result = await _send_dm(mongo, bot, event, response, 'https://band.us',
                                         'once' if step == 'once' else 'timed_reminder')
            assert result.sent
            assert len(rest.live) == 1
            stored = mongo.fwa_sync_responses.documents[response['_id']]
            assert stored['dm_delete_at'] == start + timedelta(minutes=10)
            assert rest.footers[-1] == f'-# This message will be deleted <t:{int(stored["dm_delete_at"].timestamp())}:R>'
        clock[0] = start + timedelta(minutes=9, seconds=59)
        await panel.delete_due_dm(mongo, bot, response['_id'], clock[0])
        assert len(rest.live) == 1
        clock[0] = start + timedelta(minutes=10)
        await panel.delete_due_dm(mongo, bot, response['_id'], clock[0])
        assert rest.live == set()
        await panel.cancel_dm_delete_tasks()
    asyncio.run(run())


@pytest.mark.parametrize('action', ['in', 'maybe', 'no', 'reminders'])
def test_every_dm_control_keeps_stored_delete_deadline(action):
    event = _event_row()
    deadline = event['start_at'] + timedelta(minutes=10)
    response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                       reminders=[60], dm_channel_id=42, dm_message_id=9001,
                                       dm_delete_at=deadline)
    mongo = FakeMongo(events=[event], responses=[response])
    ctx = FakeCtx(42, values=['10'])
    handler = getattr(panel, 'fwa_sync_' + action)
    asyncio.run(handler(ctx, 'sync-1', bot=None, mongo=mongo))
    assert mongo.fwa_sync_responses.documents[response['_id']]['dm_delete_at'] == deadline
    assert f'-# This message will be deleted <t:{int(deadline.timestamp())}:R>' in _texts(ctx.responses[0]['components'][0])


def test_rsvp_during_replacement_keeps_new_message_tracking():
    async def run():
        event = _event_row()
        response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in')
        mongo = FakeMongo(events=[event], responses=[response])
        started, resume = asyncio.Event(), asyncio.Event()

        class PausedRest(FakeRest):
            async def create_message(self, *args, **kwargs):
                started.set()
                await resume.wait()
                return await super().create_message(*args, **kwargs)

        bot = SimpleNamespace(rest=PausedRest())
        sending = asyncio.create_task(_send_dm(mongo, bot, event, response, 'https://band.us', 'once'))
        await started.wait()
        updating = asyncio.create_task(panel.upsert_response(mongo, 'sync-1', event, 42, 'maybe', [10]))
        resume.set()
        await asyncio.gather(sending, updating)
        stored = mongo.fwa_sync_responses.documents[response['_id']]
        assert stored['status'] == 'maybe'
        assert stored['dm_message_id'] == 9001
        assert stored['dm_delete_at'] is not None
        await panel.cancel_dm_delete_tasks()
    asyncio.run(run())


def test_older_nonce_replay_cannot_replace_newer_tracked_dm():
    event = _event_row()
    response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                       dm_channel_id=42, dm_message_id=9002,
                                       dm_delete_at=event['start_at'] + timedelta(minutes=10))
    mongo = FakeMongo(responses=[response])
    rest = FakeRest()  # returns the older 9001, as an enforced nonce replay would
    result = asyncio.run(_send_dm(mongo, SimpleNamespace(rest=rest), event,
                                      response, 'https://band.us', 'timed_reminder', nonce='old-delivery'))
    assert result.sent
    assert rest.deleted_messages == [(42, 9001)]
    assert mongo.fwa_sync_responses.documents[response['_id']] == response


def test_noop_tracking_store_still_counts_as_stored():
    event = _event_row()
    response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                       dm_channel_id=42, dm_message_id=9001)
    mongo = FakeMongo(responses=[response])
    update = mongo.fwa_sync_responses.update_one

    async def noop(query, value, **kwargs):
        await update(query, value, **kwargs)
        return SimpleNamespace(matched_count=1, modified_count=0)

    mongo.fwa_sync_responses.update_one = noop
    result = asyncio.run(_send_dm(mongo, SimpleNamespace(rest=FakeRest()), event,
                                      response, 'https://band.us', 'once'))
    assert result.sent
    assert result.error_type == ''


def test_cleanup_and_replacement_serialize_without_losing_new_tracking():
    async def run():
        event = _event_row()
        response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in',
                                           dm_channel_id=42, dm_message_id=222,
                                           dm_delete_at=event['start_at'])
        mongo = FakeMongo(events=[event], responses=[response])
        started, resume = asyncio.Event(), asyncio.Event()

        class PausedRest(FakeRest):
            async def delete_message(self, channel, message):
                if message == 222:
                    started.set()
                    await resume.wait()
                await super().delete_message(channel, message)

        bot = SimpleNamespace(rest=PausedRest())
        cleanup = asyncio.create_task(panel.delete_due_dm(mongo, bot, response['_id'], event['start_at']))
        await started.wait()
        replacement = asyncio.create_task(_send_dm(mongo, bot, event, response, 'https://band.us', 'once'))
        resume.set()
        await asyncio.gather(cleanup, replacement)
        assert mongo.fwa_sync_responses.documents[response['_id']]['dm_message_id'] == 9001
        await panel.cancel_dm_delete_tasks()
    asyncio.run(run())


def test_reschedule_during_send_deletes_stale_accepted_dm():
    async def run():
        event = _event_row()
        response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in')
        newer = dict(response, event_version='v2', dm_message_id=9999, dm_channel_id=42)
        mongo = FakeMongo(responses=[response])

        class RescheduledRest(FakeRest):
            async def create_message(self, *args, **kwargs):
                message = await super().create_message(*args, **kwargs)
                mongo.fwa_sync_responses.documents[response['_id']] = newer
                return message

        rest = RescheduledRest()
        result = await _send_dm(mongo, SimpleNamespace(rest=rest), event,
                                     response, 'https://band.us', 'once')
        assert result.sent
        assert result.error_type == 'ResponseChanged'
        assert mongo.fwa_sync_responses.documents[response['_id']] == newer
        assert rest.deleted_messages == [(42, 9001)]
        await panel.cancel_dm_delete_tasks()
    asyncio.run(run())


@pytest.mark.parametrize('edit_fails', [False, True])
def test_late_slow_send_corrects_footer_without_resending(edit_fails, monkeypatch, capsys):
    start = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return start + timedelta(minutes=4)

    class SlowRest(FakeRest):
        async def create_message(self, *args, **kwargs):
            message = await super().create_message(*args, **kwargs)
            message.timestamp = start + timedelta(minutes=6)
            return message

        async def edit_message(self, *args, **kwargs):
            if edit_fails:
                raise RuntimeError('edit unavailable')
            return await super().edit_message(*args, **kwargs)

    monkeypatch.setattr(panel, 'datetime', Clock)
    event = _event_row(start=start)
    response = schema.new_response_doc('sync-1', 42, start, 'v1', 'in')
    mongo = FakeMongo(responses=[response])
    rest = SlowRest()
    result = asyncio.run(_send_dm(mongo, SimpleNamespace(rest=rest), event,
                                      response, 'https://band.us', 'once'))
    assert result.sent
    assert len(rest.create_calls) == 1
    deadline = start + timedelta(minutes=11)
    assert mongo.fwa_sync_responses.documents[response['_id']]['dm_delete_at'] == deadline
    if edit_fails:
        assert 'DM deadline footer update failed' in capsys.readouterr().out
    else:
        assert _texts(rest.edit_components[0][0])[-1] == f'-# This message will be deleted <t:{int(deadline.timestamp())}:R>'


def test_repeated_tracking_failures_use_one_cleanup_worker():
    async def run():
        event = _event_row()
        response = schema.new_response_doc('sync-1', 42, event['start_at'], 'v1', 'in')
        mongo = FakeMongo(responses=[response])
        rest = FakeRest()

        async def failing(*args, **kwargs):
            raise RuntimeError('store unavailable')

        mongo.fwa_sync_responses.update_one = failing
        for _ in range(25):
            result = await _send_dm(mongo, SimpleNamespace(rest=rest), event,
                                         response, 'https://band.us', 'once')
            assert result.sent
        assert len(panel._untracked_dms) == 25
        assert len(panel._dm_delete_tasks) == 1
        await panel.cancel_dm_delete_tasks()
        assert panel._untracked_dms == {}
    asyncio.run(run())


@pytest.mark.parametrize('write', ['rsvp', 'button'])
def test_stale_response_creation_does_not_restore_rescheduled_answers(write):
    stale = _event_row()
    current = _event_row(start=stale['start_at'] + timedelta(hours=1))
    mongo = FakeMongo(events=[current])
    if write == 'rsvp':
        result = asyncio.run(panel.upsert_response(mongo, 'sync-1', stale, 42, 'in', [60]))
    else:
        result = asyncio.run(panel.upsert_dm_only(mongo, 'sync-1', stale, 42))
    assert result is None
    assert mongo.fwa_sync_responses.documents == {}
