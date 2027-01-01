"""January card collections and deliberate, single-attempt Discord asks."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
import time
from uuid import uuid4

import coc
import hikari
import lightbulb
from hikari.impl import (
    ContainerComponentBuilder as Container,
    InteractiveButtonBuilder as Button,
    LinkButtonBuilder as Link,
    MessageActionRowBuilder as Row,
    SelectOptionBuilder as Option,
    TextDisplayComponentBuilder as Text,
    TextSelectMenuBuilder as Select,
)

from extensions.components import MSG_STALE_PANEL, register_action
from utils import card_event_access as access, card_season
from utils.card_collections import CardCollections, ask_return_cards, group_revision
from utils.card_event_settings import CardAccessError, CardConflict, CardEventSettings
from utils.cards_config import cards_channel_id
from utils.constants import WARRIORS_UNITED_GUILD_ID, WU_GOLD, WU_GREEN, WU_RED
from utils.dashboard_access import OWNER_IDS
from utils.dashboard_urls import DASHBOARD_ORIGIN
from utils.member_events import safe_text
from utils.town_halls import town_hall_emoji
from utils.mongo import MongoClient

loader = lightbulb.Loader()
log = logging.getLogger(__name__)
PAGE_SIZE = 4
PANEL_SECONDS = 1800
PANELS_LIMIT = 1024


class RecoverableCardAccessError(CardAccessError):
    """A stale trade target can return to selection without weakening event access."""


@dataclass
class Draft:
    revision: int
    have: list[str]
    spare: list[str]
    conflict: bool = False


@dataclass
class Panel:
    owner: str
    token: str = field(default_factory=lambda: uuid4().hex)
    until: float = field(default_factory=lambda: time.monotonic() + PANEL_SECONDS)
    tag: str = ""
    group: str = "common_equipment"
    screen: str = "home"
    page: int = 0
    account_page: int | None = None
    card: str = ""
    holder: str = ""
    drafts: dict[tuple[str, str], Draft] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_panels: dict[str, Panel] = {}


def _remember(owner):
    now = time.monotonic()
    for token, panel in list(_panels.items()):
        if panel.until <= now:
            _panels.pop(token, None)
    while len(_panels) >= PANELS_LIMIT:
        _panels.pop(next(iter(_panels)))
    panel = Panel(str(owner))
    _panels[panel.token] = panel
    return panel


def _text(value, length=65):
    clean = safe_text(str(value or "").replace("\n", " "))
    return clean.encode("utf-16-le")[:length * 2].decode("utf-16-le", errors="ignore")


def _id(panel, action):
    return f"card27:{panel.token}|{action}"


def _button(panel, action, label, *, disabled=False):
    return Button(style=hikari.ButtonStyle.SECONDARY, custom_id=_id(panel, action),
                  label=label, is_disabled=disabled)


def _menu(panel, action, placeholder, choices, *, selected=(), multiple=False):
    choices = list(choices)
    if not 1 <= len(choices) <= 25:
        raise ValueError("Select a smaller card group.")
    defaults = set(selected)
    return Row(components=[Select(
        custom_id=_id(panel, action), placeholder=placeholder,
        min_values=0 if multiple else 1, max_values=len(choices) if multiple else 1,
        options=[Option(label=_text(label, 100), value=value, is_default=value in defaults)
                 for value, label in choices],
    )])


def _account_emoji(account):
    markup = town_hall_emoji(account.get("town_hall"))
    if markup:
        try:
            return hikari.CustomEmoji.parse(markup)
        except (TypeError, ValueError):
            pass
    return hikari.UNDEFINED


def _clan_line(account):
    if not account.get("clan_tag"):
        return "No clan"
    name = account.get("clan_name") or account["clan_tag"]
    if account.get("in_family", True):
        return name
    short_name = str(name).encode("utf-16-le")[:160].decode("utf-16-le", errors="ignore")
    return f"{short_name} · Not a family clan"


def _account_menu(panel, accounts):
    options = []
    for account in accounts:
        emoji = _account_emoji(account)
        level = account.get("town_hall")
        fallback = f"TH{level}" if level else "TH —"
        label = account["name"] if emoji is not hikari.UNDEFINED else f"{fallback} {account['name']}"
        options.append(Option(
            label=_text(label, 100), value=account["tag"],
            description=_text(_clan_line(account), 100),
            emoji=emoji, is_default=account["tag"] == panel.tag,
        ))
    return Row(components=[Select(
        custom_id=_id(panel, "account"), placeholder="Select an account",
        options=options, min_values=1, max_values=1,
    )])


def _account_controls(panel, accounts):
    if panel.account_page is None:
        panel.account_page = next((index // 25 for index, item in enumerate(accounts)
                                   if item["tag"] == panel.tag), 0)
    panel.account_page = min(max(0, panel.account_page), (len(accounts) - 1) // 25)
    page = accounts[panel.account_page * 25:(panel.account_page + 1) * 25]
    components = [_account_menu(panel, page)]
    if len(accounts) > 25:
        components.append(Row(components=[
            _button(panel, "accounts_previous", "Previous accounts", disabled=panel.account_page == 0),
            _button(panel, "accounts_next", "Next accounts", disabled=(panel.account_page + 1) * 25 >= len(accounts)),
        ]))
    return components


def _age(at):
    if not isinstance(at, (float, int)):
        return "Not entered yet"
    days = max(0, int((time.time() - at) // 86400))
    return "Updated today" if not days else f"Updated {days} day{'s' if days != 1 else ''} ago"


def _draft(panel, row):
    key = (panel.tag, panel.group)
    if key not in panel.drafts:
        group = row.get("groups", {}).get(panel.group)
        ids = card_season.card_ids(panel.group)
        panel.drafts[key] = Draft(
            group_revision(row, panel.group),
            [item for item in ids if group and item not in group.get("missing", []) and item not in group.get("spare", [])],
            list((group or {}).get("spare", [])),
        )
    return panel.drafts[key]


async def authorize(ctx, mongo, bot, coc_client):
    """Every interaction reads settings, membership and both account sources."""
    uid = str(ctx.user.id)
    settings = await CardEventSettings(mongo).read()
    access.require_event_access(settings, uid, guild_id=ctx.guild_id,
                                owner_ids=OWNER_IDS, role_ids=[settings.get("role_id")])
    try:
        member = await asyncio.wait_for(bot.rest.fetch_member(WARRIORS_UNITED_GUILD_ID, int(uid)), 10)
        roles = getattr(member, "role_ids", None)
        if roles is None:
            raise access.CardServiceUnavailable("Server membership could not be checked. Try again.")
    except hikari.NotFoundError:
        raise CardAccessError("Clash of Cards is available to WU family members.") from None
    except (hikari.HTTPError, asyncio.TimeoutError) as exc:
        raise access.CardServiceUnavailable("Server membership could not be checked. Try again.") from exc
    access.require_event_access(settings, uid, guild_id=ctx.guild_id,
                                owner_ids=OWNER_IDS, role_ids=roles)
    family = await access.family_clans(mongo)
    accounts = await access.load_accounts(uid, coc_client.get_player)
    return access.account_membership(accounts, family), family


async def _current_access(ctx, mongo, bot):
    settings = await CardEventSettings(mongo).read()
    member = await asyncio.wait_for(bot.rest.fetch_member(WARRIORS_UNITED_GUILD_ID, int(ctx.user.id)), 10)
    access.require_event_access(settings, str(ctx.user.id), guild_id=ctx.guild_id,
                                owner_ids=OWNER_IDS, role_ids=member.role_ids)


async def membership(coc_client, family):
    async def roster(tag):
        clan = await coc_client.get_clan(tag, lookup_cache=False)
        members = list(clan.members)
        if clan.member_count != len(members) or str(clan.tag).upper() != tag:
            raise access.CardServiceUnavailable("Family membership could not be checked. Try again.")
        return {"tag": str(clan.tag), "members": [{"tag": str(member.tag)} for member in members]}
    return await access.current_membership(family, roster)


def _identity(panel, account):
    return {"tag": account["tag"], "player_name": account["name"],
            "clan_tag": account["clan_tag"], "discord_id": panel.owner}


async def candidate(panel, store, account, accounts, family, current):
    access.owned_account(accounts, panel.tag)
    access.require_family(account, family, current)
    if panel.holder in {row["tag"] for row in accounts}:
        raise CardAccessError("Select another member's account.")
    try:
        holder = await store.public_account(panel.holder, family, current_membership=current)
    except CardAccessError as exc:
        raise RecoverableCardAccessError(str(exc)) from None
    if str(holder.get("discord_id")) == panel.owner:
        raise CardAccessError("Select another member's account.")
    own = {**await store.read(panel.tag), **_identity(panel, account)}
    own["clan_tag"] = current.get(panel.tag)
    pairs = card_season.find_matches(own, [holder], family)["have"]
    if not pairs or panel.card not in pairs[0]["wanted"]:
        raise CardConflict("The cards changed. Find trades again.")
    return holder, pairs[0]


def _groups(panel):
    return _menu(panel, "group", "Select a card group",
                 [(group["id"], group["name"]) for group in card_season.GROUPS], selected=[panel.group])


def _home(panel, account, row):
    emoji = _account_emoji(account)
    level = account.get("town_hall")
    prefix = str(emoji) if emoji is not hikari.UNDEFINED else f"TH{level}" if level else "TH —"
    lines = [f"## {prefix} {_text(account['name'])}", f"{_text(_clan_line(account), 100)} · {_age(row.get('updated_at'))}"]
    if account.get("in_family") is False:
        lines.append("Members can see these cards when this account is in a family clan.")
    for group in card_season.GROUPS:
        summary = card_season.group_summary(row, group["id"])
        counts = (f"{summary['collected']}/{summary['total']} collected · {summary['missing']} missing · {summary['spare']} spare"
                  if summary["saved"] else "Not entered yet")
        lines.append(f"**{group['name']}** · {counts}")
    return [Text(content="\n".join(lines)), Row(components=[
        _button(panel, "update", "Update cards"), _button(panel, "matches", "Find trades"),
        _button(panel, "visibility", f"Show my cards: {'On' if row.get('visible', True) else 'Off'}"),
    ]), Row(components=[Link(url=DASHBOARD_ORIGIN + "/events/cards", label="Open in dashboard")])]


def _update(panel, row):
    draft = _draft(panel, row)
    cards = card_season.GROUPS_BY_ID[panel.group]["cards"]
    options = [(card["id"], card["name"]) for card in cards]
    components = [_groups(panel),
                  Text(content=("Not entered yet. " if panel.group not in row.get("groups", {}) else "")
                       + "Select Have one and Spares. Every other card is Missing. Select Save group to save."),
                  _menu(panel, "have", "Have one", options, selected=draft.have, multiple=True),
                  _menu(panel, "spare", "Spares", options, selected=draft.spare, multiple=True)]
    buttons = [_button(panel, "save", "Save group"), _button(panel, "home", "Home")]
    if draft.conflict:
        components.append(Text(content="These cards changed somewhere else. Your draft is kept."))
        buttons.insert(1, _button(panel, "latest", "Load latest"))
    components.append(Row(components=buttons))
    return components


def _match_line(row, family, direction):
    cards = row["wanted" if direction == "have" else "offered"]
    names = [card_season.CARDS_BY_ID[card]["name"] for card in cards[:2]]
    if len(cards) > 2:
        names.append(f"+{len(cards) - 2} more")
    return (f"**{_text(row['player_name'], 45)}** · {_text(family.get(row['clan_tag']), 45)}\n"
            f"{', '.join(names)} · {_age(row.get('updated_at'))}\n"
            f"[Discord contact](https://discord.com/users/{int(row['discord_id'])})")


async def _matches(panel, store, account, accounts, family, current):
    found = await store.matches(panel.tag, family, offset=panel.page * PAGE_SIZE, limit=PAGE_SIZE,
                                own_account={"tag": account["tag"], "player_name": account["name"],
                                             "clan_tag": account["clan_tag"], "discord_id": panel.owner},
                                owned_tags=[item["tag"] for item in accounts], current_membership=current)
    components = []
    for direction, heading in [("have", "Members who have a card you need"), ("need", "Members who need your spares")]:
        lines = [_match_line(row, family, direction) for row in found[direction]]
        components.append(Text(content=f"## {heading}\n" + ("\n\n".join(lines) or "No matches on this page.")))
    total = max(found["have_total"], found["need_total"])
    components.extend([Text(content=f"Page {panel.page + 1} of {max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)}"), Row(components=[
        _button(panel, "previous", "Previous", disabled=panel.page == 0),
        _button(panel, "next", "Next", disabled=(panel.page + 1) * PAGE_SIZE >= total),
        _button(panel, "ask", "Ask"), _button(panel, "home", "Home"),
    ])])
    return components


async def _ask_screen(panel, store, account, accounts, family, current):
    found = await store.matches(panel.tag, family, offset=0, limit=100,
                                own_account={"tag": account["tag"], "player_name": account["name"],
                                             "clan_tag": account["clan_tag"], "discord_id": panel.owner},
                                owned_tags=[item["tag"] for item in accounts], current_membership=current)
    for offset in range(100, min(found["have_total"], 5000), 100):
        following = await store.matches(panel.tag, family, offset=offset, limit=100,
                                        own_account={"tag": account["tag"], "player_name": account["name"],
                                                     "clan_tag": account["clan_tag"], "discord_id": panel.owner},
                                        owned_tags=[item["tag"] for item in accounts], current_membership=current)
        found["have"].extend(following["have"])
    wanted = set(card for row in found["have"] for card in row["wanted"])
    cards = [card for card in card_season.GROUPS_BY_ID[panel.group]["cards"] if card["id"] in wanted]
    components = [_groups(panel)]
    if not cards:
        return components + [Text(content="No members have a spare you need in this group."),
                             Row(components=[_button(panel, "home", "Home")])]
    if panel.card not in {card["id"] for card in cards}:
        panel.card, panel.holder = cards[0]["id"], ""
    components.append(_menu(panel, "card", "Select a card", [(card["id"], card["name"]) for card in cards], selected=[panel.card]))
    holders = [row for row in found["have"] if panel.card in row["wanted"]]
    panel.page = min(panel.page, max(0, (len(holders) - 1) // 25))
    visible = holders[panel.page * 25:(panel.page + 1) * 25]
    if panel.holder not in {row["tag"] for row in visible}:
        panel.holder = ""
    components.append(_menu(panel, "holder", "Select a member", [
        (row["tag"], f"{row['player_name']} · {family.get(row['clan_tag'], 'Family clan')}") for row in visible
    ], selected=[panel.holder]))
    components.append(Row(components=[_button(panel, "send", "Ask", disabled=not panel.holder),
                                      _button(panel, "previous", "Previous", disabled=panel.page == 0),
                                      _button(panel, "next", "Next", disabled=(panel.page + 1) * 25 >= len(holders)),
                                      _button(panel, "home", "Home")]))
    return components


def _family_message(panel):
    return [Text(content="## This account is not in a family clan\nFind trades works when it joins a family clan."),
            Row(components=[_button(panel, "home", "Home")])]


async def render(panel, accounts, family, store, *, notice="", error=False, current=None):
    components = [Text(content="# Clash of Cards")]
    if notice:
        components.append(Text(content=notice))
    if getattr(accounts, "failed_tags", ()) or getattr(accounts, "source_failed", False):
        components.append(Text(content="Some linked accounts could not be checked. Try again."))
        components.append(Row(components=[_button(panel, "resume", "Try again")]))
    if not accounts:
        components.append(Text(content="## No linked accounts\nLink an account, then refresh."))
        return [Container(accent_color=WU_RED if error else WU_GOLD, components=components)]
    if not panel.tag:
        panel.tag = accounts[0]["tag"]
    account = access.owned_account(accounts, panel.tag)
    row = await store.read(panel.tag)
    if len(accounts) > 1:
        components.extend(_account_controls(panel, accounts))
    if panel.screen in {"matches", "ask"} and (account["clan_tag"] not in family or (current is not None and current.get(panel.tag) not in family)):
        components.extend(_family_message(panel))
    elif panel.screen == "update":
        components.extend(_update(panel, row))
    elif panel.screen == "matches":
        components.extend(await _matches(panel, store, account, accounts, family, current))
    elif panel.screen == "ask":
        components.extend(await _ask_screen(panel, store, account, accounts, family, current))
    else:
        components.extend(_home(panel, account, row))
    return [Container(accent_color=WU_RED if error else WU_GREEN if notice in {"Saved", "Ask sent"} else WU_GOLD, components=components)]


async def send_ask(panel, ctx, store, mongo, bot, coc_client, account, accounts, family):
    access.owned_account(accounts, panel.tag)
    access.require_family(account, family)
    current = await membership(coc_client, family)
    holder, _ = await candidate(panel, store, account, accounts, family, current)
    linked = await access.load_accounts(holder["discord_id"], coc_client.get_player)
    current_holder = access.owned_account(linked, panel.holder)
    access.require_family(current_holder, family, current)
    try:
        receipt = await store.record_ask(panel.tag, panel.owner, panel.holder, panel.card, family,
                                         own_account=_identity(panel, account), current_membership=current)
    except CardAccessError as exc:
        # record_ask checks the holder again after candidate. Only its public-card
        # denial is recoverable; requester identity and event denials stay terminal.
        if str(exc) == "This member's cards are unavailable.":
            try:
                await store.public_account(panel.holder, family, current_membership=current)
            except CardAccessError as unavailable:
                if str(unavailable) == "This member's cards are unavailable.":
                    raise RecoverableCardAccessError(str(unavailable)) from None
        raise
    token = receipt["ask"]["token"]
    try:
        await _current_access(ctx, mongo, bot)
        accounts, family = await authorize(ctx, mongo, bot, coc_client)
        account = access.owned_account(accounts, panel.tag)
        current = await membership(coc_client, family)
        holder, _ = await candidate(panel, store, account, accounts, family, current)
        holder_id = int(holder["discord_id"])
        await asyncio.wait_for(bot.rest.fetch_member(WARRIORS_UNITED_GUILD_ID, holder_id), 10)
        linked = await access.load_accounts(holder_id, coc_client.get_player)
        current_holder = access.owned_account(access.eligible_accounts(linked, family), panel.holder)
        current_own = await store.read(panel.tag)
        pair = card_season.find_matches(
            {**current_own, "discord_id": panel.owner, "clan_tag": account["clan_tag"]},
            [{**holder, "clan_tag": current_holder["clan_tag"]}], family,
        )["have"]
        if not pair or panel.card not in pair[0]["wanted"]:
            raise CardConflict("The cards changed. Find trades again.")
        channel_id = cards_channel_id()
        channel = await asyncio.wait_for(bot.rest.fetch_channel(channel_id), 10)
        if int(getattr(channel, "guild_id", 0)) != WARRIORS_UNITED_GUILD_ID:
            raise CardAccessError("The cards channel is unavailable. Try again.")
        wanted = card_season.CARDS_BY_ID[panel.card]["name"]
        returns = ask_return_cards(panel.card, pair[0])
        exchange = card_season.CARDS_BY_ID[returns[0]]["name"] if returns else None
        message = (f"<@{holder_id}>\n**{_text(account['name'])}** ({_text(family.get(account['clan_tag']))}) "
                   f"needs **{wanted}** from **{_text(current_holder['name'])}** "
                   f"({_text(family.get(current_holder['clan_tag']))}).")
        if exchange:
            message += f"\nPossible card in return: **{exchange}**."
        await _current_access(ctx, mongo, bot)
    except asyncio.CancelledError:
        raise
    except Exception:
        await store.clear_refused_ask(panel.tag, panel.owner, token)
        raise
    try:
        await bot.rest.create_message(channel_id, content=message, user_mentions=[holder_id],
                                      role_mentions=False, mentions_everyone=False)
    except (hikari.BadRequestError, hikari.ForbiddenError, hikari.NotFoundError):
        await store.clear_refused_ask(panel.tag, panel.owner, token)
        return "Discord refused the Ask. You can try again."
    except asyncio.CancelledError:
        raise
    except Exception:
        log.warning("Card Ask result unknown")
        return "The Ask result is unknown. Check the cards channel before asking again."
    return "Ask sent"


async def operate(panel, action, values, ctx, mongo, bot, coc_client):
    if panel.owner != str(ctx.user.id):
        raise CardAccessError("Run /cards to open your own cards.")
    accounts, family = await authorize(ctx, mongo, bot, coc_client)
    store = CardCollections(mongo)
    if not accounts:
        return await render(panel, accounts, family, store)
    if action == "account":
        selected = access.owned_account(accounts, values[0] if len(values) == 1 else "")
        panel.tag, panel.screen, panel.page = selected["tag"], "home", 0
        panel.account_page = next(index for index, item in enumerate(accounts) if item["tag"] == panel.tag) // 25
        return await render(panel, accounts, family, store)
    if not panel.tag:
        panel.tag = accounts[0]["tag"]
    try:
        account = access.owned_account(accounts, panel.tag)
    except access.CardServiceUnavailable as exc:
        if action in {"accounts_previous", "accounts_next"}:
            panel.account_page = min(max(0, (panel.account_page or 0) + (-1 if action.endswith("previous") else 1)), (len(accounts) - 1) // 25)
        return await retry_screen(panel, str(exc), store, accounts=accounts)
    notice = ""
    current = None
    if action == "group":
        if len(values) != 1 or values[0] not in card_season.GROUPS_BY_ID:
            raise ValueError("Select a card group.")
        panel.group, panel.card, panel.holder, panel.page = values[0], "", "", 0
    elif action in {"have", "spare"}:
        draft = _draft(panel, await store.read(panel.tag))
        chosen = card_season.checked_cards(panel.group, values)
        if action == "have":
            draft.have, draft.spare = chosen, [item for item in draft.spare if item not in chosen]
        else:
            draft.spare, draft.have = chosen, [item for item in draft.have if item not in chosen]
    elif action == "save":
        draft = _draft(panel, await store.read(panel.tag))
        missing = [item for item in card_season.card_ids(panel.group) if item not in draft.have and item not in draft.spare]
        await _current_access(ctx, mongo, bot)
        try:
            await store.save_group(panel.tag, panel.owner, draft.revision, panel.group, missing, draft.spare,
                                   player_name=account["name"], clan_tag=account["clan_tag"])
        except CardConflict:
            draft.conflict = True
            return await render(panel, accounts, family, store, error=True)
        panel.drafts.pop((panel.tag, panel.group), None)
        notice = "Saved"
    elif action == "latest":
        panel.drafts.pop((panel.tag, panel.group), None)
    elif action == "visibility":
        row = await store.read(panel.tag)
        await _current_access(ctx, mongo, bot)
        await store.set_visible(panel.tag, panel.owner, row.get("visibility_revision", 0), not row.get("visible", True),
                                player_name=account["name"], clan_tag=account["clan_tag"])
        notice = "Saved"
    elif action in {"home", "update", "matches", "ask"}:
        panel.screen, panel.page = action, 0
    elif action == "card":
        if len(values) != 1 or values[0] not in card_season.card_ids(panel.group):
            raise ValueError("Select a card.")
        panel.card, panel.holder, panel.page = values[0], "", 0
    elif action == "holder":
        if len(values) != 1:
            raise ValueError("Select a member.")
        panel.holder = values[0]
        current = await membership(coc_client, family)
        await candidate(panel, store, account, accounts, family, current)
    elif action in {"previous", "next"}:
        panel.page = max(0, panel.page + (-1 if action == "previous" else 1))
    elif action in {"accounts_previous", "accounts_next"}:
        panel.account_page = min(max(0, (panel.account_page or 0) + (-1 if action.endswith("previous") else 1)), (len(accounts) - 1) // 25)
    elif action == "send":
        if panel.screen != "ask" or not panel.card or not panel.holder:
            raise ValueError("Select a card and a member.")
        notice = await send_ask(panel, ctx, store, mongo, bot, coc_client, account, accounts, family)
        if notice.startswith(("Discord refused", "The Ask result")):
            return await retry_screen(panel, notice, store, label="Back")
    else:
        raise ValueError("Run /cards again.")
    if panel.screen in {"matches", "ask"} and account["clan_tag"] in family:
        current = await membership(coc_client, family)
    return await render(panel, accounts, family, store, notice=notice, current=current,
                        error=notice.startswith(("Discord refused", "The Ask result")))


def error_screen(text):
    return [Container(accent_color=WU_RED, components=[Text(content="# Clash of Cards"), Text(content=text)])]


async def retry_screen(panel, message, store, *, label="Try again", accounts=None):
    components = [Text(content="# Clash of Cards"), Text(content=message)]
    changed = False
    try:
        for (tag, group_id), draft in panel.drafts.items():
            group = (await store.read(tag)).get("groups", {}).get(group_id)
            spare = set((group or {}).get("spare", []))
            have = {card for card in card_season.card_ids(group_id)
                    if group and card not in group.get("missing", []) and card not in spare}
            if set(draft.have) != have or set(draft.spare) != spare:
                changed = True
                break
    except Exception:
        # A failed comparison must not turn a recoverable screen into an error.
        pass
    if changed:
        components.append(Text(content="Your card draft is kept."))
    if accounts:
        components.extend(_account_controls(panel, accounts))
    components.append(Row(components=[_button(panel, "resume", label)]))
    return [Container(accent_color=WU_RED, components=components)]


@register_action("card27", preload_state=False)
@lightbulb.di.with_di
async def handle(ctx, action_id: str, mongo: MongoClient = lightbulb.di.INJECTED,
                 bot: hikari.GatewayBot = lightbulb.di.INJECTED,
                 coc_client: coc.Client = lightbulb.di.INJECTED, **_):
    token, separator, action = action_id.partition("|")
    panel = _panels.get(token)
    if not separator or panel is None or panel.until <= time.monotonic():
        return error_screen(MSG_STALE_PANEL)
    if panel.owner != str(ctx.user.id):
        return error_screen("Run /cards to open your own cards.")
    async with panel.lock:
        try:
            if action == "resume":
                action = panel.screen
            return await operate(panel, action, list(getattr(ctx.interaction, "values", []) or []), ctx, mongo, bot, coc_client)
        except RecoverableCardAccessError as exc:
            return await retry_screen(panel, str(exc), CardCollections(mongo), label="Back")
        except CardAccessError as exc:
            if str(exc) == "This account is not in a family clan":
                return [Container(accent_color=WU_RED, components=[Text(content="# Clash of Cards"), *_family_message(panel)])]
            return error_screen(str(exc))
        except (access.CardServiceUnavailable, ValueError) as exc:
            return await retry_screen(panel, str(exc), CardCollections(mongo),
                                      label="Back" if action in {"send", "holder"} else "Try again")
        except Exception as exc:
            log.warning("Card collection request failed (%s)", type(exc).__name__)
            return await retry_screen(panel, "Cards could not be checked. Try again.", CardCollections(mongo))


@loader.command
class Cards(lightbulb.SlashCommand, name="cards", description="Update your card collection and find trades"):
    @lightbulb.invoke
    @lightbulb.di.with_di
    async def invoke(self, ctx: lightbulb.Context, mongo: MongoClient = lightbulb.di.INJECTED,
                     bot: hikari.GatewayBot = lightbulb.di.INJECTED,
                     coc_client: coc.Client = lightbulb.di.INJECTED):
        await ctx.defer(ephemeral=True)
        try:
            accounts, family = await authorize(ctx, mongo, bot, coc_client)
            panel = _remember(ctx.user.id)
            components = await render(panel, accounts, family, CardCollections(mongo))
        except (CardAccessError, access.CardServiceUnavailable, ValueError) as exc:
            components = error_screen(str(exc))
        except Exception as exc:
            log.warning("Card collection command failed (%s)", type(exc).__name__)
            components = error_screen("Cards could not be checked. Try again.")
        await ctx.interaction.edit_initial_response(components=components, user_mentions=False,
                                                    role_mentions=False, mentions_everyone=False)
