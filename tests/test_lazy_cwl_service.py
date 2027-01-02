import asyncio
import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import coc
import pytest
from apscheduler.jobstores.base import JobLookupError
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from extensions.commands.fwa import lazy_cwl_service as service
from utils import account_links
from utils import lazy_cwl_store as store
from tests.test_lazy_cwl_store import _Collection, _Mongo, _list_doc as _historical_list_doc, NOW


def _list_doc(*args, **kwargs):
    kwargs.setdefault("expires_at", datetime.now(timezone.utc) + timedelta(days=12))
    return _historical_list_doc(*args, **kwargs)


REPO_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- fakes ----


class FakeMember:
    def __init__(self, tag, name, town_hall):
        self.tag = tag
        self.name = name
        self.town_hall = town_hall


class FakeClan:
    def __init__(self, tag, name, members):
        self.tag = tag
        self.name = name
        self.members = members


class FakeCoc:
    def __init__(self, clan=None, player=None, player_error=None):
        self.clan = clan
        self.player = player
        self.player_error = player_error
        self.get_clan_calls = []
        self.get_player_calls = []

    async def get_clan(self, tag):
        self.get_clan_calls.append(tag)
        if self.clan is None:
            raise coc.NotFound(SimpleNamespace(status=404), "not found")
        return self.clan

    async def get_player(self, tag):
        self.get_player_calls.append(tag)
        if self.player_error is not None:
            raise self.player_error
        return self.player


class FakeRest:
    def __init__(self):
        self.sent = []

    async def create_message(self, **kwargs):
        self.sent.append(kwargs)


class FakeBot:
    def __init__(self):
        self.rest = FakeRest()


class FakeScheduler:
    def __init__(self, fail_add=False):
        self.running = False
        self.jobs = {}
        self.add_job_calls = []
        self.removed = []
        self.fail_add = fail_add
        self.shutdown_calls = []

    def start(self):
        self.running = True

    def add_job(self, function, **kwargs):
        self.add_job_calls.append((function, kwargs))
        if self.fail_add:
            raise RuntimeError("scheduler unavailable")
        job_id = kwargs["id"]
        if job_id in self.jobs and not kwargs.get("replace_existing"):
            raise Exception(f"Job {job_id!r} already exists")
        self.jobs[job_id] = (function, kwargs)

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def remove_job(self, job_id):
        if job_id not in self.jobs:
            raise JobLookupError(job_id)
        self.removed.append(job_id)
        self.jobs.pop(job_id, None)

    def shutdown(self, wait=True):
        self.shutdown_calls.append(wait)


def _fake_mongo(docs=(), clans=None):
    mongo = _Mongo(docs)
    if clans is None:
        clans = [{'_id': 'fixture-clan', 'tag': '#ABC', 'type': 'FWA'}]
    mongo.clans = _Collection(clans)
    return mongo


def _wire(monkeypatch, *, mongo, coc_client=None, bot=None, scheduler=None, links):
    monkeypatch.setattr(service, "mongo_client", mongo)
    monkeypatch.setattr(service, "coc_client", coc_client)
    monkeypatch.setattr(service, "bot_instance", bot)
    monkeypatch.setattr(service, "scheduler", scheduler)

    async def fake_get_discord_ids(tags):
        return links

    monkeypatch.setattr(service, "get_discord_ids", fake_get_discord_ids)


# ------------------------------------------------------------ get_discord_ids


def test_get_discord_ids_uses_shared_authenticated_resolver(monkeypatch):
    """Ported from tests/test_lazy_cwl_scheduler.py (deleted by D019)'s
    test_snapshot_link_lookup_uses_shared_authenticated_resolver -
    get_discord_ids moved into this module (D019) but the guard test was not
    ported (refuter-14 MUST-FIX 2)."""
    calls = []

    async def resolved(tags):
        calls.append(tags)
        return {"#ABC": "123456789012345678"}

    monkeypatch.setattr(service, "linked_owners", resolved)
    result = asyncio.run(service.get_discord_ids(["#ABC", "#MISSING"]))

    assert calls == [["#ABC", "#MISSING"]]
    assert result == {"#ABC": "123456789012345678"}


def test_get_discord_ids_empty_list_returns_empty_dict_without_calling_resolver(monkeypatch):
    async def resolved(tags):
        raise AssertionError("linked_owners should not be called for an empty list")

    monkeypatch.setattr(service, "linked_owners", resolved)

    assert asyncio.run(service.get_discord_ids([])) == {}


@pytest.mark.parametrize("error", [account_links.LinksUnavailable("unavailable"), RuntimeError("failed")])
def test_get_discord_ids_propagates_none_on_failed_lookup(monkeypatch, error):
    """A failed lookup must surface as None, not {} - conflating the two
    means every player in the list gets written with discord_id=None and
    nothing downstream can tell a real empty answer from a down link
    service (docstring at lazy_cwl_service.py:70-79)."""
    async def resolved(tags):
        raise error

    monkeypatch.setattr(service, "linked_owners", resolved)

    assert asyncio.run(service.get_discord_ids(["#ABC"])) is None


def test_get_discord_ids_normalizes_lookup_and_preserves_original_keys(monkeypatch):
    calls = []

    async def resolved(tags):
        calls.append(tags)
        return {"#P0Y": "123"}

    monkeypatch.setattr(service, "linked_owners", resolved)
    assert asyncio.run(service.get_discord_ids(["#poy", "P0Y"])) == {
        "#poy": "123", "P0Y": "123",
    }
    assert calls == [["#P0Y", "#P0Y"]]


def _mock_link_sources(monkeypatch, king, perk):
    king_lookup = AsyncMock(return_value=king)
    perk_lookup = AsyncMock(return_value=perk)
    monkeypatch.setattr(account_links, "_lookup_shared_links", king_lookup)
    monkeypatch.setattr(account_links, "_lookup_clashperk_links", perk_lookup)
    return king_lookup, perk_lookup


@pytest.mark.parametrize("section", ["FWA", "MAIN"])
@pytest.mark.parametrize("king,perk,owner", [
    ([], [{"tag": "#PQ8GR", "userId": "444", "verified": False}], 444),
    ([{"player_tag": "#PQ8GR", "user_id": "444", "is_verified": False}], [], 444),
    ([{"player_tag": "#PQ8GR", "user_id": "444"}],
     [{"tag": "#PQ8GR", "userId": "444"}], 444),
    ([{"player_tag": "#PQ8GR", "user_id": "444"}],
     [{"tag": "#PQ8GR", "userId": "555"}], None),
])
def test_send_refreshes_both_link_sources_and_omits_disputed_owners(monkeypatch, section, king, perk, owner):
    doc = _list_doc("linked-list", clan_tag="ABC", clan_name="Alpha")
    doc["section"] = section
    doc["players"] = [{"tag": "#PQ8GR", "name": "Away", "discord_id": 999}]
    mongo = _fake_mongo([doc])
    bot = FakeBot()
    real_lookup = service.get_discord_ids
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=FakeClan("#ABC", "Alpha", [])),
          bot=bot, links={})
    monkeypatch.setattr(service, "get_discord_ids", real_lookup)
    king_lookup, perk_lookup = _mock_link_sources(monkeypatch, king, perk)

    recipients = asyncio.run(service.reminder_recipients(doc))
    assert recipients == [{**doc["players"][0], "discord_id": owner}]
    result = asyncio.run(service.remind_now("#ABC", section=section))

    assert result["ok"] and result["sent"]
    assert len(bot.rest.sent) == 1
    sent = bot.rest.sent[0]
    assert sent["user_mentions"] == ([owner] if owner else [])
    text_index = 8 if section == "FWA" else 5
    row = sent["components"][0].components[text_index].content
    assert row.endswith(f" · <@{owner}>" if owner else " · no Discord link")
    assert "<@999>" not in row
    assert doc["players"][0]["discord_id"] == 999
    assert king_lookup.await_count == perk_lookup.await_count == 2
    assert all(call.kwargs == {"player_tags": ["#PQ8GR"]} for call in king_lookup.await_args_list)
    assert all(call.kwargs == {"player_tags": ["#PQ8GR"]} for call in perk_lookup.await_args_list)


@pytest.mark.parametrize("section", ["FWA", "MAIN"])
@pytest.mark.parametrize("unavailable", ["king", "perk"])
def test_send_stops_when_either_link_source_is_unavailable(monkeypatch, section, unavailable):
    doc = _list_doc("linked-list", clan_tag="ABC", clan_name="Alpha")
    doc["section"] = section
    doc["players"] = [{"tag": "#PQ8GR", "name": "Away", "discord_id": 999}]
    mongo = _fake_mongo([doc])
    bot = FakeBot()
    real_lookup = service.get_discord_ids
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=FakeClan("#ABC", "Alpha", [])),
          bot=bot, links={})
    monkeypatch.setattr(service, "get_discord_ids", real_lookup)
    _mock_link_sources(monkeypatch,
                       None if unavailable == "king" else [{"player_tag": "#PQ8GR", "user_id": "444"}],
                       None if unavailable == "perk" else [{"tag": "#PQ8GR", "userId": "444"}])

    with pytest.raises(RuntimeError, match=r"^Could not reach the link service\. Nothing was sent\.$"):
        asyncio.run(service.remind_now("#ABC", section=section))
    assert bot.rest.sent == []
    saved = asyncio.run(store.get_by_id(mongo, "linked-list"))
    assert saved["players"] == doc["players"]
    assert saved["reminders"]["sent_count"] == 0


@pytest.mark.parametrize("unavailable", ["king", "perk"])
def test_fwa_capture_does_not_save_when_either_link_source_is_unavailable(monkeypatch, unavailable):
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    mongo = _fake_mongo()
    real_lookup = service.get_discord_ids
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), links={})
    monkeypatch.setattr(service, "get_discord_ids", real_lookup)
    _mock_link_sources(monkeypatch, None if unavailable == "king" else [],
                       None if unavailable == "perk" else [])

    result = asyncio.run(service.save_list("#ABC", saved_by=42))
    assert not result["ok"] and "link service" in result["error"]
    assert asyncio.run(store.list_active(mongo)) == []


def test_fwa_add_player_uses_clashperk_link(monkeypatch):
    doc = _list_doc("linked-list", clan_tag="ABC", clan_name="Alpha")
    mongo = _fake_mongo([doc])
    real_lookup = service.get_discord_ids
    _wire(monkeypatch, mongo=mongo,
          coc_client=FakeCoc(clan=FakeClan("#ABC", "Alpha", []),
                             player=FakeMember("#PQ8GR", "One", 15)), links={})
    monkeypatch.setattr(service, "get_discord_ids", real_lookup)
    _mock_link_sources(monkeypatch, [], [{"tag": "#PQ8GR", "userId": "444", "verified": False}])

    result = asyncio.run(service.add_player_by_tag("#ABC", "#PQ8GR"))
    assert result["ok"]
    saved = asyncio.run(store.get_by_id(mongo, "linked-list"))
    assert saved["players"][0]["discord_id"] == 444


# ------------------------------------------------------------ save_list ----


def test_save_list_happy_path(monkeypatch):
    clan = FakeClan("#ABC", "Alpha", [
        FakeMember("#PQ8GR", "One", 15),
        FakeMember("#P2", "Two", 14),
    ])
    mongo = _fake_mongo()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), links={"#PQ8GR": "111", "#P2": None})

    result = asyncio.run(service.save_list("#ABC", saved_by=42))

    assert result["ok"] is True
    assert result["clan_name"] == "Alpha"
    assert result["player_count"] == 2
    assert result["linked_count"] == 1
    assert result["already_saved"] is False
    doc = asyncio.run(store.get_active(mongo, "#ABC"))
    assert doc["players"][0]["discord_id"] == 111
    assert doc["players"][1]["discord_id"] is None


def test_save_list_link_service_down(monkeypatch):
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    mongo = _fake_mongo()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), links=None)

    result = asyncio.run(service.save_list("#ABC", saved_by=42))

    assert result["ok"] is False
    assert "link service" in result["error"]
    assert asyncio.run(store.get_active(mongo, "#ABC")) is None


def test_save_list_already_saved(monkeypatch):
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    existing = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    mongo = _fake_mongo([existing])
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), links={"#PQ8GR": None})

    result = asyncio.run(service.save_list("#ABC", saved_by=42))

    assert result["ok"] is False
    assert result["already_saved"] is True
    assert result["existing_saved_at"] == existing["saved_at"]


def test_main_capture_does_not_require_link_service_and_scheduled_reminders_are_rejected(monkeypatch):
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    mongo = _fake_mongo()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), links=None)

    result = asyncio.run(service.save_list("#ABC", saved_by=42, section="MAIN"))

    assert result["ok"] is True
    doc = asyncio.run(store.get_active(mongo, "#ABC", section="MAIN"))
    assert doc["section"] == "MAIN"
    assert doc["players"][0]["discord_id"] is None
    denied = asyncio.run(service.set_reminders("#ABC", True, 60, section="MAIN"))
    assert denied["ok"] is False and "manual only" in denied["error"]
    assert service.reminder_channel("MAIN") == service.MAIN_CWL_CHANNEL


def test_main_add_player_skips_link_and_away_clan_lookups(monkeypatch):
    doc = _list_doc("main-list", clan_tag="ABC", clan_name="Alpha")
    doc["section"] = "MAIN"
    mongo = _fake_mongo([doc])
    coc_client = FakeCoc(player=FakeMember("#P2", "Two", 14))
    _wire(monkeypatch, mongo=mongo, coc_client=coc_client, links={})

    async def unexpected_links(tags):
        raise AssertionError("MAIN player additions must not query links")

    monkeypatch.setattr(service, "get_discord_ids", unexpected_links)
    result = asyncio.run(service.add_player_by_tag("#ABC", "#P2", section="MAIN"))

    assert result["ok"] is True
    assert result["away_now"] is None
    assert coc_client.get_clan_calls == []
    persisted = asyncio.run(store.get_active(mongo, "#ABC", section="MAIN"))
    assert persisted is not None
    assert persisted["players"][0]["discord_id"] is None


# ------------------------------------------------------------ remind_now ----


def test_remind_now_none_away(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["players"] = [{"tag": "#PQ8GR", "name": "One", "town_hall": 15, "discord_id": 111,
                        "added_manually": False, "added_at": NOW}]
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    mongo = _fake_mongo([doc])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), bot=bot, links={})

    result = asyncio.run(service.remind_now("#ABC"))

    assert result == {
        "ok": True, "clan_name": "Alpha", "away_count": 0,
        "total_count": 1, "sent": False, "error": None,
    }
    assert bot.rest.sent == []


def test_remind_now_some_away_sends_once_and_records(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["players"] = [
        {"tag": "#PQ8GR", "name": "One", "town_hall": 15, "discord_id": 111,
         "added_manually": False, "added_at": NOW},
        {"tag": "#P2", "name": "Two", "town_hall": 14, "discord_id": None,
         "added_manually": False, "added_at": NOW},
    ]
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])  # P2 is away
    mongo = _fake_mongo([doc], clans=[{"_id": "c1", "tag": "#ABC", "role_id": "555"}])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), bot=bot, links={})

    result = asyncio.run(service.remind_now("#ABC"))

    assert result["sent"] is True
    assert result["away_count"] == 1
    assert len(bot.rest.sent) == 1
    assert bot.rest.sent[0]["role_mentions"] == [555]
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["reminders"]["sent_count"] == 1
    assert refreshed["reminders"]["last_sent_at"] is not None


def test_main_manual_reminder_refreshes_links_and_never_enables_schedule(monkeypatch):
    doc = _list_doc("main-list", clan_tag="ABC", clan_name="Alpha")
    doc["section"] = "MAIN"
    doc["players"] = [
        {"tag": "#HOME", "name": "Home", "discord_id": None},
        {"tag": "#AWAY", "name": "Away", "discord_id": None},
    ]
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#HOME", "Home", 16)])
    mongo = _fake_mongo([doc], clans=[{"_id": "main-clan", "tag": "#ABC", "role_id": "555"}])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), bot=bot,
          scheduler=FakeScheduler(), links={"#AWAY": "123456789"})

    result = asyncio.run(service.remind_now("#ABC", expected_list_id="main-list", section="MAIN"))

    assert result["ok"] and result["sent"] and result["away_count"] == 1
    assert len(bot.rest.sent) == 1
    sent = bot.rest.sent[0]
    assert sent["channel"] == service.MAIN_CWL_CHANNEL
    assert sent["user_mentions"] == [123456789]
    assert sent["role_mentions"] == []
    parts = sent["components"][0].components
    assert parts[0].content == "## ⚔️ Want to join the next war?"
    assert parts[2].content == (
        "Our next war starts soon. To join it and earn extra ore and loot, "
        "return to **Alpha**."
    )
    assert parts[4].content == "**Players currently away:**"
    assert parts[5].content == "**Away** · `#AWAY` · <@123456789>"
    assert "Home" not in parts[5].content
    assert parts[6].components[0].url == "https://link.clashofclans.com/en?action=OpenClanProfile&tag=%23ABC"
    assert parts[6].components[0].label == "Open Alpha in the game"
    refreshed = asyncio.run(store.get_by_id(mongo, "main-list"))
    assert refreshed["reminders"]["sent_count"] == 1
    assert refreshed["reminders"]["enabled"] is False
    assert service.scheduler.add_job_calls == []


@pytest.mark.parametrize("section", ["MAIN", "FWA"])
def test_reminder_does_not_send_if_roster_closes_during_link_lookup(monkeypatch, section):
    doc = _list_doc("main-list", clan_tag="ABC", clan_name="Alpha")
    doc["section"] = section
    doc["players"] = [{"tag": "#AWAY", "name": "Away", "discord_id": None}]
    mongo = _fake_mongo([doc])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=FakeClan("#ABC", "Alpha", [])),
          bot=bot, links={})

    async def close_during_lookup(tags):
        await store.finish(mongo, "#ABC", expected_list_id="main-list", section=section)
        return {"#AWAY": "123456789"}

    monkeypatch.setattr(service, "get_discord_ids", close_during_lookup)
    result = asyncio.run(service.remind_now("#ABC", expected_list_id="main-list", section=section))
    assert result["ok"] is False and result["stale"] is True
    assert bot.rest.sent == []


@pytest.mark.parametrize("section", ["MAIN", "FWA"])
def test_reminder_fails_closed_when_link_lookup_fails(monkeypatch, section):
    doc = _list_doc("main-list", clan_tag="ABC", clan_name="Alpha")
    doc["section"] = section
    doc["players"] = [{"tag": "#AWAY", "name": "Away", "discord_id": None}]
    mongo = _fake_mongo([doc])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=FakeClan("#ABC", "Alpha", [])),
          bot=bot, links=None)
    with pytest.raises(RuntimeError, match="link service"):
        asyncio.run(service.remind_now("#ABC", section=section))
    assert bot.rest.sent == []


def test_fwa_reminder_preserves_clan_link_player_tags_and_workflow(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["players"] = [{"tag": "#P1"}, {"tag": "#P2"}]
    mongo = _fake_mongo([doc], clans=[{"_id": "c1", "tag": "#ABC", "role_id": "555"}])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, bot=bot, links={})

    asyncio.run(service._send_reminder_message(
        doc, [{"tag": "#P2", "name": "Two", "discord_id": 123456789}]
    ))

    sent = bot.rest.sent[0]
    components = sent["components"][0].components
    assert components[0].content == "## 📢 FWA Sync War - Return to Alpha"
    assert components[2].content == "⚔️ **FWA SYNC WAR TIME** ⚔️"
    assert components[3].content == "Return to **Alpha** `#ABC` before the next FWA sync!"
    assert components[5].content == "**Workflow: Join CWL Clan ⇨ Attack ⇨ Return to FWA Clan (15-30min tops)**"
    assert components[7].content == "**Players to return:**"
    assert components[8].content == "**Two** · `#P2` · <@123456789>"
    assert components[10].content == "**Players not yet in their clan:** 1 of 2"
    assert components[12].components[0].label == "Open Alpha in the game"
    assert components[12].components[0].url == (
        "https://link.clashofclans.com/en?action=OpenClanProfile&tag=%23ABC"
    )
    assert sent["user_mentions"] == [123456789]
    assert sent["role_mentions"] == [555]


def test_reminder_message_splits_large_roster_and_whitelists_mentions(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["players"] = [{"tag": f"#P{i}"} for i in range(50)]
    mongo = _fake_mongo([doc], clans=[{"_id": "c1", "tag": "#ABC", "role_id": "555"}])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, bot=bot, links={})
    away = [
        {"tag": f"#P{i}", "name": f"Player {i} @everyone " + "x" * (600 if i == 0 else 100),
         "discord_id": str(1000 + i) if i % 2 == 0 else None}
        for i in range(50)
    ]

    asyncio.run(service._send_reminder_message(doc, away))

    assert len(bot.rest.sent) >= 2
    assert bot.rest.sent[0]["role_mentions"] == [555]
    assert all(message["role_mentions"] == [] for message in bot.rest.sent[1:])
    rows = []
    for message in bot.rest.sent:
        components = message["components"][0].components
        recipient_text = components[8].content
        rows.extend(recipient_text.splitlines())
        assert "@\u200beveryone" in recipient_text
        assert len(recipient_text) <= 3000
        assert len(components) <= 40
        assert components[10].content == "**Players not yet in their clan:** 50 of 50"
        assert components[12].components[0].url.endswith("tag=%23ABC")
        assert all(isinstance(user_id, int) for user_id in message["user_mentions"])
    assert len(rows) == 50
    assert all("`#P" in row for row in rows)
    assert any(row.endswith(" · no Discord link") for row in rows)
    assert rows[0].endswith(" · `#P0` · <@1000>")
    assert len(rows[0]) <= 500


def test_remind_now_no_active_list(monkeypatch):
    mongo = _fake_mongo()
    _wire(monkeypatch, mongo=mongo, links={})

    result = asyncio.run(service.remind_now("#ABC"))
    assert result == {
        "ok": False, "clan_name": None, "away_count": 0, "total_count": 0,
        "sent": False, "error": "No saved list for this clan.",
    }


# ------------------------------------------------------- add_player_by_tag ----


def test_add_player_by_tag_invalid_tag(monkeypatch):
    mongo = _fake_mongo()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(), links={})

    result = asyncio.run(service.add_player_by_tag("#ABC", "not-a-tag"))
    assert result["ok"] is False
    assert result["reason"] == "invalid_tag"


def test_add_player_by_tag_not_found(monkeypatch):
    mongo = _fake_mongo()
    error = coc.NotFound(SimpleNamespace(status=404), "not found")
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(player_error=error), links={})

    result = asyncio.run(service.add_player_by_tag("#ABC", "#PQ8GR"))
    assert result["ok"] is False
    assert result["reason"] == "not_found"


def test_add_player_by_tag_no_list(monkeypatch):
    mongo = _fake_mongo()
    player = FakeMember("#PQ8GR", "One", 15)
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(player=player), links={"#PQ8GR": None})

    result = asyncio.run(service.add_player_by_tag("#ABC", "#PQ8GR"))
    assert result["ok"] is False
    assert result["reason"] == "no_list"


def test_add_player_by_tag_already_listed(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC")
    doc["players"] = [{"tag": "#PQ8GR", "name": "One", "town_hall": 15, "discord_id": None,
                        "added_manually": False, "added_at": NOW}]
    mongo = _fake_mongo([doc])
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    player = FakeMember("#PQ8GR", "One", 15)
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan, player=player), links={"#PQ8GR": None})

    result = asyncio.run(service.add_player_by_tag("#ABC", "#PQ8GR"))
    assert result["ok"] is False
    assert result["reason"] == "already_listed"


def test_add_player_by_tag_link_service_down_still_adds(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC")
    mongo = _fake_mongo([doc])
    clan = FakeClan("#ABC", "Alpha", [])  # player absent from clan -> away
    player = FakeMember("#PQ8GR", "One", 15)
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan, player=player), links=None)

    result = asyncio.run(service.add_player_by_tag("#ABC", "#PQ8GR"))

    assert result["ok"] is True
    assert result["discord_id"] is None
    assert result["reason"] == "link_service_down"
    assert result["away_now"] is True


def test_add_player_by_tag_away_now_true(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC")
    mongo = _fake_mongo([doc])
    clan = FakeClan("#ABC", "Alpha", [])  # player not in clan
    player = FakeMember("#PQ8GR", "One", 15)
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan, player=player), links={"#PQ8GR": "222"})

    result = asyncio.run(service.add_player_by_tag("#ABC", "#PQ8GR"))

    assert result["ok"] is True
    assert result["discord_id"] == 222
    assert result["away_now"] is True
    assert result["reason"] is None


# --------------------------------------------------------- set_reminders ----


def test_set_reminders_enable_adds_job(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC")
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    result = asyncio.run(service.set_reminders("#ABC", True, every_minutes=30))

    assert result == {"ok": True, "error": None}
    assert "lazycwl_reminder_list-1" in scheduler.jobs
    _function, kwargs = scheduler.jobs["lazycwl_reminder_list-1"]
    trigger = kwargs["trigger"]
    assert isinstance(trigger, IntervalTrigger)
    assert trigger.interval.total_seconds() == 30 * 60
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["reminders"]["enabled"] is True


def test_set_reminders_without_frequency_uses_default_for_new_list(monkeypatch):
    """A new list defaults to hourly; saved lists retain their own cadence."""
    doc = _list_doc("list-1", clan_tag="ABC")
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    result = asyncio.run(service.set_reminders("#ABC", True, every_minutes=None))

    assert result == {"ok": True, "error": None}
    saved = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert saved["reminders"]["every_minutes"] == 60
    assert scheduler.add_job_calls[0][1]["trigger"].interval == timedelta(minutes=60)
    assert len(scheduler.add_job_calls) == 1
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["reminders"]["enabled"] is True


def test_set_reminders_add_job_failure_rolls_back(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC")
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler(fail_add=True)
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    result = asyncio.run(service.set_reminders("#ABC", True, every_minutes=30))

    assert result["ok"] is False
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["reminders"]["enabled"] is False


def test_stale_reminder_and_finish_do_not_change_replacement(monkeypatch):
    old = _list_doc("old", clan_tag="ABC")
    old["status"] = "finished"
    replacement = _list_doc("new", clan_tag="ABC")
    mongo = _fake_mongo([old, replacement])
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    reminders = asyncio.run(service.set_reminders(
        "#ABC", True, every_minutes=30, expected_list_id="old",
    ))
    finished = asyncio.run(service.finish("#ABC", expected_list_id="old"))

    assert reminders == {"ok": False, "stale": True, "error": "This saved list changed. Refresh and try again."}
    assert finished == {"ok": False, "stale": True, "error": "This saved list changed. Refresh and try again."}
    current = asyncio.run(store.get_active(mongo, "#ABC"))
    assert current["_id"] == "new"
    assert current["reminders"]["enabled"] is False


# ----------------------------------------------------------- reminder_job ----


def test_remove_job_logs_warning_on_unexpected_exception(monkeypatch, caplog):
    """builder-05 NOTED 8: JobLookupError stays silent, anything else logs
    at WARNING."""
    class BoomScheduler:
        def remove_job(self, job_id):
            raise RuntimeError("boom")

    monkeypatch.setattr(service, "scheduler", BoomScheduler())

    with caplog.at_level(logging.WARNING):
        service._remove_job("some-job")

    assert any("unexpected error" in record.message for record in caplog.records)


def test_remove_job_silent_on_job_lookup_error(monkeypatch, caplog):
    class MissingScheduler:
        def remove_job(self, job_id):
            raise JobLookupError(job_id)

    monkeypatch.setattr(service, "scheduler", MissingScheduler())

    with caplog.at_level(logging.WARNING):
        service._remove_job("missing-job")

    assert caplog.records == []


def test_reminder_job_coc_error_does_not_propagate(monkeypatch):
    """builder-05 NOTED 5: a coc outage inside remind_now must not escape
    reminder_job and reach APScheduler."""
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["reminders"]["enabled"] = True
    doc["reminders"]["every_minutes"] = 30
    doc["reminders"]["started_at"] = datetime.now(timezone.utc) - timedelta(hours=1)
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()

    class ExplodingCoc:
        async def get_clan(self, tag):
            raise RuntimeError("coc api outage")

    _wire(monkeypatch, mongo=mongo, coc_client=ExplodingCoc(), scheduler=scheduler, links={})

    asyncio.run(service.reminder_job("list-1"))  # must not raise


def test_reminder_job_inactive_removes_job(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", status="finished")
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    scheduler.jobs["lazycwl_reminder_list-1"] = (None, {})
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    asyncio.run(service.reminder_job("list-1"))

    assert "lazycwl_reminder_list-1" in scheduler.removed


def test_reminder_job_saved_window_disables(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["reminders"]["enabled"] = True
    doc["reminders"]["every_minutes"] = 30
    doc["reminders"]["started_at"] = datetime.now(timezone.utc) - timedelta(days=8)
    doc["reminders"]["schedule_end_at"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    scheduler.jobs["lazycwl_reminder_list-1"] = (None, {})
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, bot=bot, links={})

    asyncio.run(service.reminder_job("list-1"))

    assert "lazycwl_reminder_list-1" in scheduler.removed
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["reminders"]["enabled"] is False
    assert bot.rest.sent == []  # No messages after the cutoff.


def test_reminder_job_sends_when_eligible(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["reminders"]["enabled"] = True
    doc["reminders"]["every_minutes"] = 30
    doc["reminders"]["started_at"] = datetime.now(timezone.utc) - timedelta(hours=1)
    doc["players"] = [{"tag": "#PQ8GR", "name": "One", "town_hall": 15, "discord_id": None,
                        "added_manually": False, "added_at": NOW}]
    clan = FakeClan("#ABC", "Alpha", [])  # P1 away
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), scheduler=scheduler, bot=bot, links={})

    asyncio.run(service.reminder_job("list-1"))

    assert len(bot.rest.sent) == 1
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["reminders"]["sent_count"] == 1


# ------------------------------------------------------ restore_reminder_jobs ----


def test_restore_skips_existing_job(monkeypatch):
    """builder-05 must-fix 1: FakeScheduler.add_job now records every call
    and raises on a duplicate id, so the assertion below only holds if the
    get_job guard in restore_reminder_jobs actually skipped the call.
    Proven failing-first: with lazy_cwl_service.py's
    `if scheduler.get_job(job_id) is not None: continue` guard removed,
    add_job is called for list-1 and the seeded tuple is overwritten."""
    doc = _list_doc("list-1", clan_tag="ABC")
    doc["reminders"]["enabled"] = True
    doc["reminders"]["every_minutes"] = 30
    doc["reminders"]["started_at"] = datetime.now(timezone.utc) - timedelta(hours=1)
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    seeded = (None, {"id": "lazycwl_reminder_list-1"})
    scheduler.jobs["lazycwl_reminder_list-1"] = seeded
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    asyncio.run(service.restore_reminder_jobs())

    assert len(scheduler.add_job_calls) == 0
    assert scheduler.jobs["lazycwl_reminder_list-1"] is seeded


def test_restore_disables_at_saved_stop(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC")
    doc["reminders"]["enabled"] = True
    doc["reminders"]["every_minutes"] = 30
    doc["reminders"]["started_at"] = datetime.now(timezone.utc) - timedelta(days=8)
    doc["reminders"]["schedule_end_at"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    asyncio.run(service.restore_reminder_jobs())

    assert scheduler.jobs == {}
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["reminders"]["enabled"] is False


# --------------------------------------------------------------- reconcile ----


def test_reconcile_order_indexes_before_expire_before_restore(monkeypatch):
    calls = []

    async def fake_ensure_indexes(mongo):
        calls.append("ensure_indexes")

    async def fake_expire(now=None):
        calls.append("expire")
        return 0

    async def fake_restore():
        calls.append("restore")

    mongo = _fake_mongo()
    scheduler = FakeScheduler()
    scheduler.running = True
    monkeypatch.setattr(service, "mongo_client", mongo)
    monkeypatch.setattr(service, "scheduler", scheduler)
    monkeypatch.setattr(store, "ensure_indexes", fake_ensure_indexes)
    monkeypatch.setattr(service, "expire_due_and_stop_jobs", fake_expire)
    monkeypatch.setattr(service, "restore_reminder_jobs", fake_restore)

    asyncio.run(service.reconcile())

    assert calls == ["ensure_indexes", "expire", "restore"]
    assert service.EXPIRY_JOB_ID in scheduler.jobs
    _function, kwargs = scheduler.jobs[service.EXPIRY_JOB_ID]
    trigger = kwargs["trigger"]
    assert isinstance(trigger, CronTrigger)
    fields_by_name = {field.name: field for field in trigger.fields}
    assert str(fields_by_name["hour"]) == "0"
    assert str(fields_by_name["minute"]) == "10"
    assert str(trigger.timezone) == "UTC"


def test_reconcile_scheduler_none_raises(monkeypatch):
    """builder-05 NOTED 6: reconcile() must fail loudly, not silently skip
    start() and die later inside restore's get_job call."""
    monkeypatch.setattr(service, "scheduler", None)

    with pytest.raises(RuntimeError, match="service not started"):
        asyncio.run(service.reconcile())


def test_reconcile_reraises_on_index_failure_and_skips_restore(monkeypatch):
    calls = []

    async def fake_ensure_indexes(mongo):
        raise RuntimeError("index permission denied")

    async def fake_restore():
        calls.append("restore")

    mongo = _fake_mongo()
    scheduler = FakeScheduler()
    scheduler.running = True
    monkeypatch.setattr(service, "mongo_client", mongo)
    monkeypatch.setattr(service, "scheduler", scheduler)
    monkeypatch.setattr(store, "ensure_indexes", fake_ensure_indexes)
    monkeypatch.setattr(service, "restore_reminder_jobs", fake_restore)

    with pytest.raises(RuntimeError):
        asyncio.run(service.reconcile())

    assert calls == []
    assert service.EXPIRY_JOB_ID not in scheduler.jobs


# ------------------------------------------------- expire_due_and_stop_jobs ----


def test_expire_due_and_stop_jobs_removes_jobs(monkeypatch):
    past = NOW - timedelta(days=1)
    doc = _list_doc("list-1", clan_tag="ABC", expires_at=past)
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    scheduler.jobs["lazycwl_reminder_list-1"] = (None, {})
    monkeypatch.setattr(service, "mongo_client", mongo)
    monkeypatch.setattr(service, "scheduler", scheduler)

    count = asyncio.run(service.expire_due_and_stop_jobs(NOW))

    assert count == 1
    assert "lazycwl_reminder_list-1" in scheduler.removed
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["status"] == "expired"


# --------------------------------------------------------------- start/stop ----


def test_start_twice_creates_one_scheduler(monkeypatch):
    monkeypatch.setattr(service, "scheduler", None)
    monkeypatch.setattr(service, "startup_reconciler", None)

    started = []

    class FakeReconciler:
        def __init__(self, name, operation):
            started.append((name, operation))

        def start(self):
            started.append("start")

    monkeypatch.setattr(service, "StartupReconciler", FakeReconciler)

    bot, coc_api, mongo = FakeBot(), FakeCoc(), _fake_mongo()
    asyncio.run(service.start(bot, coc_api, mongo))
    first_scheduler = service.scheduler
    first_reconciler = service.startup_reconciler

    asyncio.run(service.start(bot, coc_api, mongo))

    assert service.scheduler is first_scheduler
    assert service.startup_reconciler is first_reconciler


def test_stop_shuts_down_scheduler_and_clears_globals(monkeypatch):
    scheduler = FakeScheduler()

    class FakeReconciler:
        def __init__(self):
            self.stopped = False

        async def stop(self):
            self.stopped = True

    reconciler = FakeReconciler()
    monkeypatch.setattr(service, "scheduler", scheduler)
    monkeypatch.setattr(service, "startup_reconciler", reconciler)

    asyncio.run(service.stop())

    assert scheduler.shutdown_calls == [False]
    assert reconciler.stopped is True
    assert service.scheduler is None
    assert service.startup_reconciler is None


def test_stop_twice_is_safe(monkeypatch):
    monkeypatch.setattr(service, "scheduler", None)
    monkeypatch.setattr(service, "startup_reconciler", None)

    asyncio.run(service.stop())  # must not raise

    assert service.scheduler is None


# ------------------------------------------------------------------ finish ----


def test_finish_happy_path(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    scheduler.jobs["lazycwl_reminder_list-1"] = (None, {})
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    result = asyncio.run(service.finish("#ABC"))

    assert result == {"ok": True, "clan_name": "Alpha", "error": None}
    assert "lazycwl_reminder_list-1" in scheduler.removed
    refreshed = asyncio.run(store.get_by_id(mongo, "list-1"))
    assert refreshed["status"] == "finished"


def test_finish_no_active_list(monkeypatch):
    mongo = _fake_mongo()
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})

    result = asyncio.run(service.finish("#ABC"))

    assert result == {"ok": False, "clan_name": None, "error": "No saved list for this clan."}


# ------------------------------------------------------------ away_players ----


def test_away_players_filters_current_members(monkeypatch):
    doc = _list_doc("list-1", clan_tag="ABC")
    doc["players"] = [
        {"tag": "#P1", "name": "One", "town_hall": 15, "discord_id": None,
         "added_manually": False, "added_at": NOW},
        {"tag": "#P2", "name": "Two", "town_hall": 14, "discord_id": None,
         "added_manually": False, "added_at": NOW},
    ]
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#P1", "One", 15)])  # P2 is away
    _wire(monkeypatch, mongo=_fake_mongo(), coc_client=FakeCoc(clan=clan), links={})

    away = asyncio.run(service.away_players(doc))

    assert [player["tag"] for player in away] == ["#P2"]


# ------------------------------------------------------- calculate_next_run ----
# Ported cadence cases from tests/test_lazy_cwl_scheduler.py:122-150, using
# reminders.last_sent_at / started_at / every_minutes instead of the old
# auto_ping_* field names.


def test_calculate_next_run_preserves_future_cadence_and_skips_missed_intervals():
    anchor = datetime(2026, 8, 4, 12, 0, tzinfo=timezone.utc)
    doc = {"reminders": {"last_sent_at": anchor, "every_minutes": 60}}

    assert service.calculate_next_run(
        doc, datetime(2026, 8, 4, 12, 25, tzinfo=timezone.utc),
    ) == datetime(2026, 8, 4, 13, 0, tzinfo=timezone.utc)
    assert service.calculate_next_run(
        doc, datetime(2026, 8, 4, 14, 5, tzinfo=timezone.utc),
    ) == datetime(2026, 8, 4, 15, 0, tzinfo=timezone.utc)


def test_calculate_next_run_uses_start_time_before_first_send():
    doc = {"reminders": {
        "started_at": datetime(2026, 8, 4, 12, 0),
        "last_sent_at": None,
        "every_minutes": 30,
    }}

    assert service.calculate_next_run(
        doc, datetime(2026, 8, 4, 12, 10, tzinfo=timezone.utc),
    ) == datetime(2026, 8, 4, 12, 30, tzinfo=timezone.utc)


# ---------------------------------------------------- result-dict key sets ----
# D008: the full key set declared in briefs/builder-04.md section 4 is a
# contract every orchestration function must honour on every return path.

SAVE_LIST_KEYS = {
    "ok", "clan_name", "clan_tag", "player_count", "linked_count",
    "already_saved", "existing_saved_at", "section", "cwl_season", "list_id", "error",
}
REMIND_NOW_KEYS = {"ok", "clan_name", "away_count", "total_count", "sent", "error"}
ADD_PLAYER_KEYS = {"ok", "name", "town_hall", "discord_id", "away_now", "error", "reason"}
SET_REMINDERS_KEYS = {"ok", "error"}
FINISH_KEYS = {"ok", "clan_name", "error"}


def test_save_list_key_set_matches_on_every_path(monkeypatch):
    happy_clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    happy = asyncio.run(_call_save_list(monkeypatch, clan=happy_clan, links={"#PQ8GR": None}))
    assert set(happy.keys()) == SAVE_LIST_KEYS

    not_found = asyncio.run(_call_save_list(monkeypatch, clan=None, links={}))
    assert set(not_found.keys()) == SAVE_LIST_KEYS

    link_down = asyncio.run(_call_save_list(monkeypatch, clan=happy_clan, links=None))
    assert set(link_down.keys()) == SAVE_LIST_KEYS

    existing = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    already_saved = asyncio.run(_call_save_list(
        monkeypatch, clan=happy_clan, links={"#PQ8GR": None}, seeded=[existing],
    ))
    assert set(already_saved.keys()) == SAVE_LIST_KEYS


async def _call_save_list(monkeypatch, *, clan, links, seeded=()):
    mongo = _fake_mongo(seeded)
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=clan), links=links)
    return await service.save_list("#ABC", saved_by=42)


def test_remind_now_key_set_matches_on_every_path(monkeypatch):
    mongo = _fake_mongo()
    _wire(monkeypatch, mongo=mongo, links={})
    no_list = asyncio.run(service.remind_now("#ABC"))
    assert set(no_list.keys()) == REMIND_NOW_KEYS

    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    doc["players"] = [{"tag": "#PQ8GR", "name": "One", "town_hall": 15, "discord_id": 111,
                        "added_manually": False, "added_at": NOW}]
    clan = FakeClan("#ABC", "Alpha", [FakeMember("#PQ8GR", "One", 15)])
    mongo2 = _fake_mongo([doc])
    _wire(monkeypatch, mongo=mongo2, coc_client=FakeCoc(clan=clan), bot=FakeBot(), links={})
    none_away = asyncio.run(service.remind_now("#ABC"))
    assert set(none_away.keys()) == REMIND_NOW_KEYS


def test_add_player_by_tag_key_set_matches_on_every_path(monkeypatch):
    mongo = _fake_mongo()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(), links={})
    invalid = asyncio.run(service.add_player_by_tag("#ABC", "not-a-tag"))
    assert set(invalid.keys()) == ADD_PLAYER_KEYS

    doc = _list_doc("list-1", clan_tag="ABC")
    mongo2 = _fake_mongo([doc])
    clan = FakeClan("#ABC", "Alpha", [])
    player = FakeMember("#PQ8GR", "One", 15)
    _wire(monkeypatch, mongo=mongo2, coc_client=FakeCoc(clan=clan, player=player), links={"#PQ8GR": "222"})
    happy = asyncio.run(service.add_player_by_tag("#ABC", "#PQ8GR"))
    assert set(happy.keys()) == ADD_PLAYER_KEYS


def test_set_reminders_key_set_matches_on_every_path(monkeypatch):
    mongo = _fake_mongo()
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})
    no_list = asyncio.run(service.set_reminders("#ABC", True, every_minutes=30))
    assert set(no_list.keys()) == SET_REMINDERS_KEYS

    doc = _list_doc("list-1", clan_tag="ABC")
    mongo2 = _fake_mongo([doc])
    scheduler2 = FakeScheduler()
    _wire(monkeypatch, mongo=mongo2, scheduler=scheduler2, links={})
    happy = asyncio.run(service.set_reminders("#ABC", True, every_minutes=30))
    assert set(happy.keys()) == SET_REMINDERS_KEYS


def test_finish_key_set_matches_on_every_path(monkeypatch):
    mongo = _fake_mongo()
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})
    no_list = asyncio.run(service.finish("#ABC"))
    assert set(no_list.keys()) == FINISH_KEYS

    doc = _list_doc("list-1", clan_tag="ABC", clan_name="Alpha")
    mongo2 = _fake_mongo([doc])
    scheduler2 = FakeScheduler()
    _wire(monkeypatch, mongo=mongo2, scheduler=scheduler2, links={})
    happy = asyncio.run(service.finish("#ABC"))
    assert set(happy.keys()) == FINISH_KEYS


# --------------------------------------------------------- repo-wide grep ----


def _lazy_cwl_collection_references(root):
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    return [
        name for raw_name in result.stdout.split(b"\0")
        if raw_name
        for name in [os.fsdecode(raw_name)]
        if "lazy_cwl_lists" in (root / name).read_text(encoding="utf-8")
    ]


def test_only_store_mongo_and_tests_reference_lazy_cwl_lists():
    hits = _lazy_cwl_collection_references(REPO_ROOT)
    allowed_exact = {
        "utils/lazy_cwl_store.py", "utils/mongo.py",
        "utils/mongo_routes.py", "tools/lazycwl_mongo.py",
    }
    disallowed = [
        hit for hit in hits
        if hit not in allowed_exact and not hit.startswith("tests/")
    ]
    assert disallowed == []
    assert "utils/lazy_cwl_store.py" in hits


def test_collection_scan_ignores_untracked_copies_and_checks_tracked_files(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "tracked.py").write_text("lazy_cwl_lists", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".local/\n", encoding="utf-8")
    ignored = tmp_path / ".local" / "copy"
    ignored.mkdir(parents=True)
    (ignored / "copy.py").write_text("lazy_cwl_lists", encoding="utf-8")
    (tmp_path / "untracked.py").write_text("lazy_cwl_lists", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.py", ".gitignore"], cwd=tmp_path, check=True)
    assert _lazy_cwl_collection_references(tmp_path) == ["tracked.py"]


def test_service_module_never_references_collection_or_registers_actions():
    source = (REPO_ROOT / "extensions/commands/fwa/lazy_cwl_service.py").read_text()
    assert "lazy_cwl_lists" not in source
    for marker in ("@loader", "register_action", "listener"):
        assert marker not in source


def test_custom_future_window_survives_restart_without_early_sends(monkeypatch):
    now = datetime.now(timezone.utc)
    doc = _list_doc('dated', expires_at=now + timedelta(days=12))
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})
    start, end = now+timedelta(days=1), now+timedelta(days=3)
    result = asyncio.run(service.set_reminders('#ABC', True, 60, schedule={'start':start.isoformat(),'end':end.isoformat()}))
    assert result['ok']
    saved = asyncio.run(store.get_by_id(mongo,'dated'))
    assert service.calculate_next_run(saved,now)==start
    scheduler.jobs.clear()
    asyncio.run(service.restore_reminder_jobs())
    assert scheduler.jobs['lazycwl_reminder_dated'][1]['next_run_time']==start
    send = AsyncMock()
    monkeypatch.setattr(service,'remind_now',send)
    asyncio.run(service.reminder_job('dated'))
    send.assert_not_awaited()
    assert service._reminder_expired(saved['reminders'],end)


def test_schedule_edit_rejects_stale_reminder_settings(monkeypatch):
    now = datetime.now(timezone.utc)
    doc = _list_doc('dated', expires_at=now+timedelta(days=12))
    mongo = _fake_mongo([doc])
    _wire(monkeypatch,mongo=mongo,scheduler=FakeScheduler(),links={})
    result=asyncio.run(service.set_reminders('#ABC',True,60,expected_list_id='dated',expected_reminders={'enabled':True},schedule={'start':(now+timedelta(days=1)).isoformat(),'end':(now+timedelta(days=2)).isoformat()}))
    assert result.get('stale')
    saved=asyncio.run(store.get_by_id(mongo,'dated'))
    assert not saved['reminders']['enabled']


def test_start_now_replaces_future_start_without_extending_stop(monkeypatch):
    now = datetime.now(timezone.utc)
    doc = _list_doc('immediate', expires_at=now + timedelta(days=12))
    doc['reminders'].update(started_at=now+timedelta(days=1),
                            schedule_start_at=now+timedelta(days=1),
                            schedule_end_at=now+timedelta(days=3))
    mongo = _fake_mongo([doc])
    scheduler = FakeScheduler()
    _wire(monkeypatch, mongo=mongo, scheduler=scheduler, links={})
    result = asyncio.run(service.set_reminders('#ABC', True, 60, start_now=True))
    assert result['ok']
    saved = asyncio.run(store.get_by_id(mongo, 'immediate'))
    assert now <= saved['reminders']['started_at'] <= datetime.now(timezone.utc)
    assert saved['reminders']['schedule_end_at'] == now+timedelta(days=3)
    assert scheduler.jobs['lazycwl_reminder_immediate'][1]['next_run_time'] <= datetime.now(timezone.utc)


def test_start_now_keeps_original_active_deadline(monkeypatch):
    now = datetime.now(timezone.utc)
    doc = _list_doc('active-window', expires_at=now+timedelta(days=12))
    doc['reminders']['started_at'] = now-timedelta(days=6)
    doc['reminders']['schedule_end_at'] = now+timedelta(days=1)
    mongo = _fake_mongo([doc])
    _wire(monkeypatch,mongo=mongo,scheduler=FakeScheduler(),links={})
    result = asyncio.run(service.set_reminders('#ABC',True,60,start_now=True))
    assert result['ok']
    saved = asyncio.run(store.get_by_id(mongo,'active-window'))
    assert saved['reminders']['started_at'] == now-timedelta(days=6)
    assert saved['reminders']['schedule_end_at'] == now+timedelta(days=1)


def test_capture_and_start_keeps_existing_lists_and_main_manual(monkeypatch):
    capture = AsyncMock(return_value={'ok':False,'error':'Already saved'})
    start = AsyncMock()
    monkeypatch.setattr(service,'save_list',capture)
    monkeypatch.setattr(service,'set_reminders',start)
    result = asyncio.run(service.capture_and_start_returns('#ABC',123,60,section='MAIN'))
    assert not result['ok']
    capture.assert_not_awaited()
    result = asyncio.run(service.capture_and_start_returns('#ABC',123,60))
    assert result['error'] == 'Already saved'
    start.assert_not_awaited()
    assert 'expected_list_id' not in capture.call_args.kwargs


def test_capture_and_start_uses_created_list_and_reports_partial_failure(monkeypatch):
    capture = AsyncMock(return_value={'ok':True,'list_id':'new','player_count':50})
    settings = {'enabled':False}
    monkeypatch.setattr(service,'save_list',capture)
    monkeypatch.setattr(store,'get_by_id',AsyncMock(return_value={'_id':'new','reminders':settings}))
    start = AsyncMock(return_value={'ok':True})
    monkeypatch.setattr(service,'set_reminders',start)
    result = asyncio.run(service.capture_and_start_returns('#ABC',123,120))
    assert result['saved_count'] == 50
    assert start.call_args.kwargs == dict(section='FWA',expected_list_id='new',expected_reminders=settings,start_now=True)
    start.return_value = {'ok':False,'error':'Stale list'}
    result = asyncio.run(service.capture_and_start_returns('#ABC',123,120))
    assert not result['ok']
    assert 'Members were saved' in result['error']


def test_fwa_send_uses_current_links_and_drops_stale_mentions(monkeypatch):
    doc = _list_doc("fwa-relinked", clan_tag="ABC", clan_name="Alpha")
    doc["section"] = "FWA"
    doc["players"] = [
        {"tag": "#HOME", "name": "Home", "discord_id": 111},
        {"tag": "#AWAY", "name": "Relinked", "discord_id": 222},
        {"tag": "#UNLINKED", "name": "Unlinked", "discord_id": 333},
    ]
    mongo = _fake_mongo([doc])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, coc_client=FakeCoc(clan=FakeClan("#ABC", "Alpha", [FakeMember("#HOME", "Home", 16)])), bot=bot, links={"#AWAY": "444"})
    lookup = AsyncMock(return_value={"#AWAY": "444"})
    monkeypatch.setattr(service, "get_discord_ids", lookup)
    result = asyncio.run(service.remind_now("#ABC", section="FWA"))
    assert result["ok"] and result["sent"]
    lookup.assert_awaited_once_with(["#AWAY", "#UNLINKED"])
    assert bot.rest.sent[0]["user_mentions"] == [444]
    text = bot.rest.sent[0]["components"][0].components[8].content
    assert "<@444>" in text and "#UNLINKED" in text
    assert "<@222>" not in text and "<@333>" not in text and "#HOME" not in text


def test_reminder_type_change_during_destination_lookup_blocks_send_and_resumes(monkeypatch):
    from utils.clan_directory import AWAITING
    doc = _list_doc('list-1', clan_tag='ABC', clan_name='Alpha')
    clan = {'_id': 'c1', 'tag': '#ABC', 'type': 'FWA', 'role_id': '555'}
    mongo = _fake_mongo([doc], clans=[clan])
    bot = FakeBot()
    _wire(monkeypatch, mongo=mongo, bot=bot, links={})
    current = {'tag': '#ABC', 'type': 'FWA', 'role_id': '555'}
    mongo.clans.find_one = AsyncMock(side_effect=lambda *_args, **_kwargs: dict(current))
    async def destination(_section):
        current['type'] = AWAITING
        return 123456789
    monkeypatch.setattr(service, 'effective_reminder_channel', destination)
    away = [{'tag': '#P2', 'name': 'Two', 'discord_id': 123456789}]
    with pytest.raises(ValueError, match='paused'):
        asyncio.run(service._send_reminder_message(doc, away))
    assert bot.rest.sent == []
    current['type'] = 'FWA'
    monkeypatch.setattr(service, 'effective_reminder_channel', AsyncMock(return_value=123456789))
    asyncio.run(service._send_reminder_message(doc, away))
    assert len(bot.rest.sent) == 1
