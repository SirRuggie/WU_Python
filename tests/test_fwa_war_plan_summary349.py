"""349 summary contract using built Discord components and isolated fixtures."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import hikari
import pytest

from extensions import fwa_war_plan_delivery as delivery
from tests.test_fwa_war_plan_automation import CLAN, binding, fixture, post, run, seed_record
from utils.emoji import Emojis
from utils.discord_components import payload_budget
from utils.fwa_war_plan_auto import WarPlanAutomationStore, binding_key, war_token
from utils.fwa_war_plan_service import GUILD, REP_CHANNEL, REP_ROLE
from utils.fwa_war_plan_store import instant


STAMP = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)
TAGS = ["#P" + letter + "Y" for letter in "0289PYLQGRJCUV"] + [
    "#Q" + letter + "Y" for letter in "0289PY"
]


def component_tree(doc):
    return [component.build()[0] for component in delivery.alert_components(doc)]


def contents(value):
    if isinstance(value, dict):
        result = [value["content"]] if isinstance(value.get("content"), str) else []
        return result + [text for child in value.values() for text in contents(child)]
    if isinstance(value, (tuple, list)):
        return [text for child in value for text in contents(child)]
    return []


def nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, (tuple, list)):
        for child in value:
            yield from nodes(child)


def row(index, state="open", outcome="win", *, bound=True):
    tag = TAGS[index]
    bound_war = {
        "clan_tag": tag,
        "opponent_tag": "#8GG8",
        "opponent_name": f"Opponent {index}",
        "preparation_start": STAMP.isoformat(),
        "bound": bound,
    }
    return {
        "clan": tag.lstrip("#"),
        "name": f"Clan {index}",
        "opponent": f"Opponent {index}",
        "binding": bound_war,
        "war_key": binding_key(bound_war),
        "reason": "Auto-post is off",
        "state": state,
        "outcome": outcome,
        "handled_name": "Auto",
        "handled_at": STAMP,
    }


def cycle(rows, *, key="604", page=0):
    return {"cycle": key, "rows": {item["clan"]: item for item in rows}, "page": page}


def reps_sends(f):
    return [call.kwargs for call in f.rest.create_message.call_args_list
            if call.kwargs["channel"] == REP_CHANNEL]


def open_pings(f):
    return [send for send in reps_sends(f) if "not posted." in send.get("content", "")]


@pytest.mark.parametrize("outcome,emoji", [("win", "✅"), ("lose", "❌"), ("blacklisted", "🛡️"), ("mismatch", "🤦")])
def test_handled_row_uses_outcome_emoji_and_small_receipt_line(outcome, emoji):
    item = row(0, "handled", outcome)
    item["handled_name"] = "Fixture Rep"
    item["review_note"] = "Receipt needs review"
    rendered = contents(component_tree(cycle([item])))
    assert rendered[0] == "## All plans posted · Sync 604\n-# 1 of 1 posted"
    assert rendered[1].startswith(f"{emoji} **Clan 0** vs Opponent 0\n-# {outcome.title()} · Fixture Rep · <t:")
    assert rendered[1].endswith("Receipt needs review")


def test_open_unknown_and_handled_groups_keep_their_insertion_order():
    entries = [row(0, "handled"), row(1, "unknown"), row(2), row(3, "claimed"), row(4), row(5, "handled", "lose")]
    tree = component_tree(cycle(entries))
    rendered = contents(tree)
    assert rendered[0] == "## FWA war plans · Sync 604\n-# 2 of 6 posted"
    assert [next(index for index in range(6) if f"**Clan {index}**" in text) for text in rendered[1:]] == [2, 4, 1, 3, 0, 5]
    assert rendered[1].startswith("<a:hourglass:1582594822458573001> **Clan 2**")
    assert "\n-# Not posted · Auto-post is off" in rendered[1]
    assert all("\n-# Status unknown · Check the clan channel." in rendered[index] for index in (3, 4))
    buttons = [node for node in nodes(tree) if node.get("label") == "Post plan"]
    assert len(buttons) == 2
    assert all(node["custom_id"].startswith("fwa_plan_open:604|") for node in buttons)
    assert sum("[Points page]" in text for text in rendered) == 2


@pytest.mark.parametrize("page,visible", [(0, 9), (1, 9), (2, 2)])
def test_twenty_rows_keep_global_count_and_three_pages(page, visible):
    entries = [row(index, "handled" if index < 11 else "open") for index in range(20)]
    tree = component_tree(cycle(entries, page=page))
    rendered = contents(tree)
    assert rendered[0] == "## FWA war plans · Sync 604\n-# 11 of 20 posted"
    assert sum("**Clan " in text for text in rendered) == visible
    assert f"Page {page + 1}/3" in rendered
    controls = {node["label"]: node for node in nodes(tree) if node.get("label") in ("Previous", "Next")}
    assert controls["Previous"].get("disabled", False) is (page == 0)
    assert controls["Next"].get("disabled", False) is (page == 2)


def test_date_fallback_and_unbound_failure_have_no_post_button():
    doc = cycle([row(0, bound=False)], key="2026-12-16")
    tree = component_tree(doc)
    expected = int(datetime(2026, 12, 16, tzinfo=timezone.utc).timestamp())
    assert contents(tree)[0] == f"## FWA war plans · <t:{expected}:D>\n-# 0 of 1 posted"
    assert "Not posted · Auto-post is off" in contents(tree)[1]
    assert not any(node.get("label") == "Post plan" for node in nodes(tree))


def test_all_twenty_receipts_set_global_posted_title_on_every_page():
    entries = [row(index, "handled", ("win", "lose", "blacklisted", "mismatch")[index % 4])
               for index in range(20)]
    for page in range(3):
        built = component_tree(cycle(entries, page=page))
        assert contents(built)[0] == "## All plans posted · Sync 604\n-# 20 of 20 posted"
        count, text_units = payload_budget(built)
        assert count <= 40 and text_units <= 4000


def test_external_names_remain_escaped_and_hourglass_definition_is_exact():
    item = row(0)
    item.update(name="123456789012345", opponent="Enemy **name** @everyone <@123>", reason="Unknown [unsafe](https://example.test)")
    text = contents(component_tree(cycle([item])))[1]
    assert "**123456789012345**" in text
    assert "Enemy **name**" not in text
    assert "@everyone" not in text and "<@123>" not in text
    assert Emojis().hourglass.emoji_string == "<a:hourglass:1582594822458573001>"


@pytest.mark.parametrize("outcome,emoji", [("win", "✅"), ("lose", "❌"), ("blacklisted", "🛡️")])
def test_auto_posts_enter_cycle_as_handled_without_an_open_ping(outcome, emoji):
    async def scenario():
        f = fixture()
        await seed_record(f, our_outcome=outcome, opponent_blacklisted=outcome == "blacklisted")
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        store = WarPlanAutomationStore(f.db)
        doc = await store.cycle(GUILD, "8")
        saved = doc["rows"][CLAN.lstrip("#")]
        assert saved["state"] == "handled" and saved["outcome"] == outcome
        assert saved["handled_name"] == "Auto"
        assert contents(component_tree(doc))[1].startswith(emoji)
        assert not open_pings(f)
        assert len([send for send in reps_sends(f) if send.get("components")]) == 1
        assert len([call for call in f.rest.create_message.call_args_list if call.kwargs["channel"] == 222]) == 1
        assert len(f.db.fwa_war_plans.rows) == 1
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len(f.db.fwa_war_plans.rows) == 1
        assert not open_pings(f)
    run(scenario())


def test_manual_receipt_without_earlier_cycle_row_is_handled_by_rep():
    async def scenario():
        f = fixture()
        await seed_record(f)
        result = await post(f, actor_name="Fixture **Rep**")
        assert result.state == "sent"
        assert not f.db.fwa_war_plan_alerts.rows
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        doc = await WarPlanAutomationStore(f.db).cycle(GUILD, "8")
        saved = doc["rows"][CLAN.lstrip("#")]
        assert saved["state"] == "handled" and saved["handled_name"] == "Fixture **Rep**"
        assert "Fixture **Rep**" not in contents(component_tree(doc))[1]
        assert not open_pings(f)
    run(scenario())


def test_bound_receipt_without_points_sync_creates_only_preparation_date_cycle():
    async def scenario():
        f = fixture()
        receipt_binding = await binding(f)
        result = await post(f, actor_name="Rep")
        assert result.state == "sent"
        assert not f.db.fwa_points.rows
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        key = instant(receipt_binding["preparation_start"]).date().isoformat()
        assert set(f.db.fwa_war_plan_alerts.rows) == {f"{GUILD}:{key}"}
        doc = await WarPlanAutomationStore(f.db).cycle(GUILD, key)
        assert doc["rows"][CLAN.lstrip("#")]["state"] == "handled"
        assert "All plans posted · <t:" in contents(component_tree(doc))[0]
        assert not open_pings(f)
    run(scenario())


def test_current_bound_receipt_outranks_an_older_scraped_key_without_authoritative_current_key():
    async def scenario():
        f = fixture()
        current = await seed_record(f)
        result = await post(f, actor_name="Rep")
        assert result.state == "sent"
        record = f.db.fwa_points.rows[CLAN.lstrip("#")]
        record.pop("current_war_key")
        record["coc_war_key"] = "older-scraped-war"
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        key = instant(current["preparation_start"]).date().isoformat()
        assert set(f.db.fwa_war_plan_alerts.rows) == {f"{GUILD}:{key}"}
        saved = await WarPlanAutomationStore(f.db).row(GUILD, key, CLAN)
        assert saved["state"] == "handled" and saved["war_key"] == binding_key(current)
        assert not open_pings(f)
    run(scenario())


def test_receipt_callback_respects_explicit_competing_authoritative_current_key():
    async def scenario():
        f = fixture()
        old = await seed_record(f)
        result = await post(f)
        assert result.state == "sent"
        receipt = next(iter(f.db.fwa_war_plans.rows.values()))
        f.db.fwa_points.rows[CLAN.lstrip("#")]["current_war_key"] = "newer-authoritative-war"
        await delivery.settle_receipt(f.db, f.rest, GUILD, old, receipt)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plan_alerts.rows
        assert not reps_sends(f)
    run(scenario())


def test_known_receipt_never_publishes_or_persists_an_intermediate_open_row():
    async def scenario():
        f = fixture()
        await seed_record(f)
        result = await post(f)
        assert result.state == "sent"
        collection = f.db.fwa_war_plan_alerts
        original = collection.update_one
        states = []
        async def capture(query, update, **kwargs):
            candidate = update.get("$set", {}).get("rows", {})
            states.extend(item["state"] for item in candidate.values())
            return await original(query, update, **kwargs)
        collection.update_one = capture
        await asyncio.gather(*(delivery.observe(f.db, f.coc, f.rest, 99, CLAN) for _ in range(3)))
        assert states and set(states) == {"handled"}
        assert not open_pings(f)
        assert all("Not posted" not in str([part.build() for part in send["components"]])
                   for send in reps_sends(f) if send.get("components"))
    run(scenario())


def test_partial_automatic_receipt_is_handled_before_concurrent_publication(monkeypatch):
    async def scenario():
        f = fixture()
        await seed_record(f, our_outcome="unknown", opponent_blacklisted=True)
        f.db.fwa_blacklist.update_one = AsyncMock(side_effect=RuntimeError("fixture write unavailable"))
        original = WarPlanAutomationStore.add_row
        observed = []
        async def publish_after_add(store, guild, key, bound, **kwargs):
            result = await original(store, guild, key, bound, **kwargs)
            doc = await store.cycle(guild, key)
            saved = deepcopy(doc["rows"][bound["clan_tag"].lstrip("#")])
            observed.append(saved)
            await delivery.publish_alert(f.db, f.rest, guild, key)
            return result
        monkeypatch.setattr(WarPlanAutomationStore, "add_row", publish_after_add)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len(f.db.fwa_war_plans.rows) == 1
        assert len([call for call in f.rest.create_message.call_args_list
                    if call.kwargs["channel"] == 222]) == 1
        assert observed and all(saved["state"] == "handled" for saved in observed)
        assert all(saved["outcome"] == "blacklisted" and saved["handled_name"] == "Auto"
                   for saved in observed)
        assert all("Blacklist update needs review" in saved["review_note"] for saved in observed)
        assert not open_pings(f)
        latest = await WarPlanAutomationStore(f.db).row(GUILD, "8", CLAN)
        assert "Blacklist update needs review" in latest["review_note"]
    run(scenario())


@pytest.mark.parametrize("case", ["missing", "old", "inactive", "not_fwa"])
def test_unready_or_out_of_scope_clan_does_not_create_cycle(case):
    async def scenario():
        f = fixture()
        await seed_record(f)
        if case == "missing":
            f.db.fwa_points.rows.pop(CLAN.lstrip("#"))
        elif case == "old":
            f.db.fwa_points.rows[CLAN.lstrip("#")]["coc_war_key"] = "older-war"
        elif case == "inactive":
            f.clan["archived"] = True
        else:
            f.clan["type"] = "CWL"
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not f.db.fwa_war_plan_alerts.rows
        assert not reps_sends(f)
    run(scenario())


def test_first_open_ping_survives_concurrent_publishers_restart_and_new_row():
    async def scenario():
        f = fixture()
        bound = await seed_record(f)
        f.db.fwa_points.rows["config"]["auto_post_enabled"] = False
        await asyncio.gather(*(delivery.observe(f.db, f.coc, f.rest, 99, CLAN) for _ in range(3)))
        store = WarPlanAutomationStore(f.db)
        doc = await store.cycle(GUILD, "8")
        ping = open_pings(f)
        assert len(ping) == 1
        assert f"<@&{REP_ROLE}> 1 plan not posted." in ping[0]["content"]
        assert f"https://discord.com/channels/{GUILD}/{REP_CHANNEL}/{doc['message_id']}" in ping[0]["content"]
        assert ping[0]["role_mentions"] == [REP_ROLE]
        assert ping[0]["user_mentions"] is False and ping[0]["mentions_everyone"] is False
        assert ping[0]["nonce"]
        for send in reps_sends(f):
            if send.get("components"):
                assert send["role_mentions"] is False and send["user_mentions"] is False
                assert f"<@&{REP_ROLE}>" not in str([c.build() for c in send["components"]])
        new_bound = {**bound, "clan_tag": "#PPY"}
        await store.add_row(GUILD, "8", new_bound, name="Second clan", opponent="Enemy", reason="Unknown")
        delivery._publish_locks.clear()
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert len(open_pings(f)) == 1
    run(scenario())


def test_first_open_row_after_handled_only_summary_gets_one_ping():
    async def scenario():
        f = fixture()
        bound = await seed_record(f)
        await delivery.observe(f.db, f.coc, f.rest, 99, CLAN)
        assert not open_pings(f)
        store = WarPlanAutomationStore(f.db)
        summary_id = (await store.cycle(GUILD, "8"))["message_id"]
        await store.add_row(GUILD, "8", {**bound, "clan_tag": "#PPY"},
                            name="Open clan", opponent="Enemy", reason="Unknown")
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        assert len(open_pings(f)) == 1
        assert str(summary_id) in open_pings(f)[0]["content"]
        assert len([send for send in reps_sends(f) if send.get("components")]) == 1
    run(scenario())


def test_first_ping_counts_all_current_open_rows_and_timeout_is_never_retried():
    async def scenario():
        f = fixture()
        bound = await binding(f)
        store = WarPlanAutomationStore(f.db)
        for index in range(2):
            await store.add_row(GUILD, "8", {**bound, "clan_tag": TAGS[index]}, name=f"Clan {index}", opponent="Enemy", reason="Unknown")
        async def send(**kwargs):
            if kwargs.get("content"):
                raise TimeoutError("accepted then acknowledgment lost")
            return SimpleNamespace(id=12345)
        f.rest.create_message.side_effect = send
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        assert len(open_pings(f)) == 1
        assert f"<@&{REP_ROLE}> 2 plans not posted." in open_pings(f)[0]["content"]
        nonce = open_pings(f)[0]["nonce"]
        delivery._publish_locks.clear()
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        assert len(open_pings(f)) == 1 and open_pings(f)[0]["nonce"] == nonce
        assert (await store.cycle(GUILD, "8"))["open_ping_claimed"] is True
    run(scenario())


def test_unknown_summary_send_still_claims_one_open_ping_without_a_link():
    async def scenario():
        f = fixture()
        bound = await binding(f)
        store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, "8", bound, name="Clan", opponent="Enemy", reason="Unknown")
        async def send(**kwargs):
            if kwargs.get("components"):
                raise TimeoutError("summary send uncertain")
            return SimpleNamespace(id=456)
        f.rest.create_message.side_effect = send
        with pytest.raises(TimeoutError):
            await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        assert len(open_pings(f)) == 1 and "View summary" not in open_pings(f)[0]["content"]
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        assert len(open_pings(f)) == 1
    run(scenario())


def test_confirmed_summary_recreation_never_repeats_the_open_ping():
    async def scenario():
        f = fixture()
        bound = await binding(f)
        store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, "8", bound, name="Clan", opponent="Enemy", reason="Unknown")
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        before = len(open_pings(f))
        await store.add_row(GUILD, "8", {**bound, "clan_tag": "#PPY"}, name="Other", opponent="Enemy", reason="Unknown")
        f.rest.edit_message.side_effect = hikari.NotFoundError("https://discord.test", {}, b"", "gone")
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        assert (await store.cycle(GUILD, "8"))["recreated"] is True
        assert len(open_pings(f)) == before == 1
        assert all(send["role_mentions"] is False for send in reps_sends(f) if send.get("components"))
    run(scenario())


def test_existing_legacy_summary_without_open_ping_marker_never_pings_again():
    async def scenario():
        f = fixture()
        bound = await binding(f)
        store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, "8", bound, name="Legacy clan", opponent="Enemy", reason="Unknown")
        document = f.db.fwa_war_plan_alerts.rows[f"{GUILD}:8"]
        document.update(message_id=12345, channel_id=REP_CHANNEL)
        document.pop("open_ping_claimed", None)
        document.pop("open_ping_claimed_at", None)
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        delivery._publish_locks.clear()
        await delivery.publish_alert(f.db, f.rest, GUILD, "8")
        assert not open_pings(f)
        assert "open_ping_claimed" not in await store.cycle(GUILD, "8")
        assert f.rest.edit_message.await_count == 1
    run(scenario())


def test_late_receipt_cannot_replace_newer_war_in_same_sync():
    async def scenario():
        f = fixture()
        old = await seed_record(f)
        result = await post(f)
        assert result.state == "sent"
        receipt = next(iter(f.db.fwa_war_plans.rows.values()))
        newer = deepcopy(old)
        newer["preparation_start"] = (instant(old["preparation_start"]) + timedelta(days=2)).isoformat()
        store = WarPlanAutomationStore(f.db)
        await store.add_row(GUILD, "8", newer, name="New war", opponent="New enemy", reason="Unknown")
        before = deepcopy(await store.row(GUILD, "8", CLAN))
        await delivery.settle_receipt(f.db, f.rest, GUILD, old, receipt)
        assert await store.row(GUILD, "8", CLAN) == before
        assert before["war_key"] == binding_key(newer) and before["state"] == "open"
    run(scenario())


def test_newer_cycle_arriving_after_freshness_read_keeps_its_row_and_suppresses_old_publication(monkeypatch):
    async def scenario():
        f = fixture()
        old = await seed_record(f)
        result = await post(f)
        assert result.state == "sent"
        receipt = next(iter(f.db.fwa_war_plans.rows.values()))
        newer = {**old, "preparation_start": (instant(old["preparation_start"]) + timedelta(days=2)).isoformat()}
        original = WarPlanAutomationStore.add_row
        inserted = False
        expected_newer = None
        async def insert_next_cycle_before_old_add(store, guild, key, bound, **kwargs):
            nonlocal inserted, expected_newer
            if not inserted and binding_key(bound) == binding_key(old):
                inserted = True
                await original(store, guild, "9", newer, name="Next war", opponent="Next enemy", reason="Unknown")
                expected_newer = deepcopy(await store.row(guild, "9", CLAN))
            return await original(store, guild, key, bound, **kwargs)
        monkeypatch.setattr(WarPlanAutomationStore, "add_row", insert_next_cycle_before_old_add)
        await delivery.settle_receipt(f.db, f.rest, GUILD, old, receipt)
        store = WarPlanAutomationStore(f.db)
        assert inserted and expected_newer is not None
        assert await store.row(GUILD, "9", CLAN) == expected_newer
        assert expected_newer["state"] == "open" and expected_newer["war_key"] == binding_key(newer)
        assert not reps_sends(f)
    run(scenario())


def test_signature_dedupe_tracks_visible_page_and_global_count():
    doc = cycle([row(index, "handled" if index < 10 else "open") for index in range(20)], page=0)
    before = delivery.alert_signature(delivery.alert_components(doc))
    doc["rows"][TAGS[19].lstrip("#")]["reason"] = "Changed off-page reason"
    assert delivery.alert_signature(delivery.alert_components(doc)) == before
    doc["rows"][TAGS[19].lstrip("#")].update(state="handled", handled_name="Rep")
    assert delivery.alert_signature(delivery.alert_components(doc)) != before
