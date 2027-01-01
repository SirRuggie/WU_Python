"""All linked accounts remain private until current family membership permits trading."""
import asyncio
from copy import deepcopy

import pytest

from extensions.commands import card_trades as cards
from tests.test_card_trades409 import env, run, saved, text, OWN, OTHER, CLAN, CARD
from utils import card_event_access as access
from utils.card_collections import CardCollections
from utils.card_event_settings import CardAccessError


def test_membership_flags_retain_every_account_and_failure_metadata():
    rows = access.LinkedAccounts([
        {"tag": "#PYY", "clan_tag": CLAN},
        {"tag": "#QYY", "clan_tag": "#RYY"},
        {"tag": "#GYY", "clan_tag": None},
    ], failed_tags=["#JYY"], source_failed=True)
    annotated = access.account_membership(rows, {CLAN: "Family"})
    assert [row["in_family"] for row in annotated] == [True, False, False]
    assert annotated.failed_tags == rows.failed_tags and annotated.source_failed
    assert all("in_family" not in row for row in rows)
    assert access.owned_account(annotated, "#GYY")["clan_tag"] is None


@pytest.mark.parametrize("clan", ["#RYY", None])
def test_discord_outside_account_saves_and_visibility_but_trade_screens_are_explained(env, clan):
    env.account.update(clan_tag=clan, clan_name="Other" if clan else None)
    output = run(env, "home")
    expected = "Other · Not a family clan" if clan else "No clan"
    assert expected in text(output)
    assert "Members can see these cards when this account is in a family clan." in text(output)
    run(env, "update")
    run(env, "have", [CARD])
    run(env, "save")
    run(env, "visibility")
    row = asyncio.run(env.store.read(OWN))
    assert row["clan_tag"] == clan and row["visible"] is False
    assert CARD not in row["groups"]["pets"]["missing"]
    for screen in ("matches", "ask"):
        result = run(env, screen)
        assert "This account is not in a family clan" in text(result)
        assert "Find trades works when it joins a family clan." in text(result)
        assert "No matches" not in text(result)
    env.bot.rest.create_message.assert_not_awaited()


@pytest.mark.parametrize("participant", ["sender", "holder"])
def test_outside_ask_is_refused_before_record_or_discord_send(env, participant):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = "ask", CARD, OTHER
        if participant == "sender":
            env.account["clan_tag"] = "#RYY"
        else:
            env.holder["clan_tag"] = "#RYY"
        before = deepcopy(env.mongo.card_collections.rows)
        with pytest.raises(CardAccessError):
            await cards.operate(env.panel, "send", [], env.ctx, env.mongo, env.bot, env.coc)
        assert env.mongo.card_collections.rows == before
        env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())


def test_48_discord_accounts_open_selected_page_and_keep_account(env):
    accounts = [dict(env.account, tag=f"#P{index:02}Y", name=f"Account {index:02}",
                     in_family=index < 20, clan_tag=CLAN if index < 20 else "#RYY" if index < 38 else None,
                     clan_name="Family" if index < 20 else "Other" if index < 38 else None)
                for index in range(48)]
    env.panel.tag = accounts[35]["tag"]
    async def exercise():
        result = await cards.render(env.panel, accounts, {CLAN: "Family"}, env.store)
        options = result[0].build()[0]["components"][1]["components"][0]["options"]
        assert len(options) == 23 and env.panel.account_page == 1
        assert options[10]["default"] and options[10]["value"] == env.panel.tag
        assert options[10]["description"] == "Other · Not a family clan"
        assert options[-1]["description"] == "No clan"
    # Store tags are strict Clash tags, so use valid synthetic alphabetic tags.
    alphabet = "0289PYLQGRJCUV"
    for index, account in enumerate(accounts):
        account["tag"] = "#P" + alphabet[index // len(alphabet)] + alphabet[index % len(alphabet)]
    env.panel.tag = accounts[35]["tag"]
    asyncio.run(exercise())




def test_stale_discord_ask_after_family_departure_has_home_and_no_receipt(env):
    async def exercise():
        await saved(env)
        panel = cards._remember(env.panel.owner)
        panel.tag, panel.screen, panel.card, panel.holder = OWN, "ask", CARD, OTHER
        env.account["clan_tag"] = "#RYY"
        result = await cards.handle(env.ctx, panel.token + "|send", mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert "This account is not in a family clan" in text(result)
        assert "Find trades works when it joins a family clan." in text(result)
        assert result[0].build()[0]["components"][-1]["components"][0]["label"] == "Home"
        assert (await env.store.read(OWN))["asks"] == []
        env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())
