"""Fixture-only Discord checks for the let-me-in help sticky."""

import asyncio
import ast
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import hikari
import pytest

from extensions.tasks import cwl_help, let_me_in_help
from tests.test_cwl_help_sticky import NOW, Rest, message, seed
from tests.test_gauntlet_help import Collection


def fixture():
    mongo = SimpleNamespace(bot_config=Collection())
    rest = Rest()
    rest.history[let_me_in_help.CHANNEL_ID] = []
    return mongo, rest, SimpleNamespace(rest=rest)


def test_extension_is_registered_once_for_normal_startup():
    main = ast.parse(Path("main.py").read_text())
    extensions = next(
        ast.literal_eval(node.value)
        for node in ast.walk(main)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "explicit_extensions"
            for target in node.targets
        )
    )
    assert extensions.count("extensions.tasks.let_me_in_help") == 1


def test_quiet_post_has_exact_gold_components_and_disabled_mentions():
    async def run():
        mongo, rest, bot = fixture()
        rest.history[let_me_in_help.CHANNEL_ID] = [
            message(20, NOW - timedelta(minutes=30))
        ]
        await let_me_in_help.sweep_once(bot, mongo, now=NOW)
        assert len(rest.created) == 1
        call = rest.created[0]
        assert call["channel"] == 1087536314582323221
        assert call["role_mentions"] is call["user_mentions"] is False
        assert call["mentions_everyone"] is False
        assert call["flags"] & hikari.MessageFlag.IS_COMPONENTS_V2
        assert call["flags"] & hikari.MessageFlag.SUPPRESS_NOTIFICATIONS
        container = call["components"][0].build()[0]
        assert container["accent_color"] == 0xF2B62A
        assert container["components"] == [
            {"type": 10, "content": "### 🚪 Need back in?"},
            {"type": 14, "divider": True, "spacing": 1},
            {
                "type": 10,
                "content": "Ping <@&769130325460254740> with your clan name. Do not ping clan roles. A clan ping reaches every member of that clan.",
            },
        ]
        assert let_me_in_help.STICKY.target.key == (
            "sticky_message:644963518025826315:1087536314582323221"
        )
        assert rest.deleted == []

    asyncio.run(run())


@pytest.mark.parametrize(
    "guild, channel, author",
    [
        (123, let_me_in_help.CHANNEL_ID, SimpleNamespace(is_bot=False)),
        (let_me_in_help.GUILD_ID, cwl_help.CHANNEL_IDS[0], SimpleNamespace(is_bot=False)),
        (let_me_in_help.GUILD_ID, let_me_in_help.CHANNEL_ID, SimpleNamespace(is_bot=True)),
        (let_me_in_help.GUILD_ID, let_me_in_help.CHANNEL_ID, None),
    ],
)
def test_foreign_or_nonhuman_events_do_not_record_activity(guild, channel, author):
    async def run():
        mongo, _, _ = fixture()
        event = SimpleNamespace(
            guild_id=guild,
            channel_id=channel,
            message=SimpleNamespace(author=author, created_at=NOW),
        )
        await let_me_in_help.on_help_message(event, mongo)
        assert mongo.bot_config.rows == {}

    asyncio.run(run())


def test_human_event_resets_quiet_before_refresh():
    async def run():
        mongo, rest, bot = fixture()
        seed(mongo, rest, let_me_in_help.STICKY)
        event = SimpleNamespace(
            guild_id=let_me_in_help.GUILD_ID,
            channel_id=let_me_in_help.CHANNEL_ID,
            message=message(300, NOW),
        )
        await let_me_in_help.on_help_message(event, mongo)
        await let_me_in_help.sweep_once(bot, mongo, now=NOW + timedelta(minutes=29))
        assert not rest.created
        await let_me_in_help.sweep_once(bot, mongo, now=NOW + timedelta(minutes=30))
        assert len(rest.created) == 1
        assert rest.deleted == [(let_me_in_help.CHANNEL_ID, 100)]

    asyncio.run(run())


def test_initial_post_waits_thirty_minutes_with_empty_history():
    async def run():
        mongo, rest, bot = fixture()
        await let_me_in_help.sweep_once(bot, mongo, now=NOW)
        await let_me_in_help.sweep_once(bot, mongo, now=NOW + timedelta(minutes=29))
        assert not rest.created
        await let_me_in_help.sweep_once(bot, mongo, now=NOW + timedelta(minutes=30))
        assert len(rest.created) == 1

    asyncio.run(run())


def test_refresh_keeps_unmanaged_pinned_message_and_other_sticky_state():
    async def run():
        mongo, rest, bot = fixture()
        seed(mongo, rest, let_me_in_help.STICKY)
        pinned = message(1579481575433830401, NOW - timedelta(hours=4), bot=True)
        rest.history[let_me_in_help.CHANNEL_ID].append(pinned)
        other_key = cwl_help.STICKIES[cwl_help.CHANNEL_IDS[0]].target.key
        mongo.bot_config.rows[other_key] = {"_id": other_key, "sticky_state": "unknown"}
        other_before = dict(mongo.bot_config.rows[other_key])
        await let_me_in_help.sweep_once(bot, mongo, now=NOW)
        assert len(rest.created) == 1
        assert rest.deleted == [(let_me_in_help.CHANNEL_ID, 100)]
        assert pinned in rest.history[let_me_in_help.CHANNEL_ID]
        assert mongo.bot_config.rows[other_key] == other_before

    asyncio.run(run())


@pytest.mark.parametrize("field, value", [("wrong_guild", 123), ("wrong_channel", 456)])
def test_rest_destination_mismatch_blocks_state_and_discord_changes(field, value):
    async def run():
        mongo, rest, bot = fixture()
        setattr(rest, field, value)
        await let_me_in_help.sweep_once(bot, mongo, now=NOW)
        assert not rest.created and not rest.deleted
        assert mongo.bot_config.rows == {}

    asyncio.run(run())


def test_started_is_idempotent_and_stopping_cancels_worker(monkeypatch):
    async def run():
        monkeypatch.setattr(let_me_in_help, "_task", None)
        monkeypatch.setattr(let_me_in_help, "_bot", None)
        monkeypatch.setattr(let_me_in_help, "_mongo", None)
        mongo, _, bot = fixture()
        await let_me_in_help.on_started(SimpleNamespace(), bot, mongo)
        worker = let_me_in_help._task
        assert worker.get_name() == "let-me-in-help"
        await let_me_in_help.on_started(SimpleNamespace(), bot, mongo)
        assert let_me_in_help._task is worker
        assert let_me_in_help.CHECK_SECONDS == 60
        await let_me_in_help.on_stopping(SimpleNamespace())
        assert worker.cancelled()
        assert let_me_in_help._task is None

    asyncio.run(run())
