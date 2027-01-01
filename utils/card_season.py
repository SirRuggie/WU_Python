"""January 2027 card catalog and shared, side-effect-free matching rules."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import re

from utils.clash_tags import normalize

SEASON = "2027-01"
TRADE_WITHIN_GROUP_ONLY = True
_GROUP_NAMES = (
    ("common_equipment", "Common Equipment", "Barbarian Puppet|Rage Vial|Earthquake Boots|Vampstache|Archer Puppet|Invisibility Vial|Giant Arrow|Healer Puppet|Henchmen Puppet|Dark Orb|Metal Pants|Noble Iron|Eternal Tome|Life Gem|Rage Gem|Healing Tome|Seeking Shield|Royal Gem|Hog Rider Puppet|Haste Vial|Fire Heart|Stun Blaster|Flame Blower|Electro Fangs"),
    ("epic_equipment", "Epic Equipment", "Giant Gauntlet|Spiky Ball|Snake Bracelet|Stick Horse|Frozen Arrow|Magic Mirror|Action Figure|Monolith Arrow|Dark Crown|Meteor Staff|Portal Pendant|Fireball|Lavaloon Puppet|Heroic Torch|Rocket Spear|Electro Boots|Frost Flake|Rocket Backpack|Revenge Deck"),
    ("pets", "Pets", "L.A.S.S.I|Mighty Yak|Electro Owl|Unicorn|Frosty|Diggy|Poison Lizard|Phoenix|Spirit Fox|Angry Jelly|Sneezy|Greedy Raven"),
    ("heroes", "Heroes", "Barbarian King|Archer Queen|Minion Prince|Grand Warden|Royal Champion|Dragon Duke"),
)


def _card(name: str, group_id: str) -> dict:
    slug = "lassi" if name == "L.A.S.S.I" else re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return {"id": slug, "name": name, "group_id": group_id, "icon_url": f"/assets/card-events/2027-01/{slug.replace('-', '_')}.webp"}


GROUPS = tuple(
    {"id": group_id, "name": name, "cards": tuple(_card(card, group_id) for card in names.split("|"))}
    for group_id, name, names in _GROUP_NAMES
)
GROUPS_BY_ID = {group["id"]: group for group in GROUPS}
CARDS_BY_ID = {card["id"]: card for group in GROUPS for card in group["cards"]}


def card_ids(group_id: str) -> tuple[str, ...]:
    if group_id not in GROUPS_BY_ID:
        raise ValueError("Select a card group.")
    return tuple(card["id"] for card in GROUPS_BY_ID[group_id]["cards"])


def checked_cards(group_id: str, value) -> list[str]:
    allowed = card_ids(group_id)
    if not isinstance(value, (list, tuple)) or len(value) > len(allowed):
        raise ValueError("Select valid cards for this group.")
    if any(not isinstance(item, str) or item not in allowed for item in value):
        raise ValueError("Select valid cards for this group.")
    wanted = set(value)
    return [item for item in allowed if item in wanted]


def group_summary(row: Mapping, group_id: str) -> dict:
    ids = card_ids(group_id)
    group = row.get("groups", {}).get(group_id)
    saved = isinstance(group, Mapping)
    missing = [item for item in ids if item in (group or {}).get("missing", [])]
    spare = [item for item in ids if item in (group or {}).get("spare", [])]
    return {"id": group_id, "saved": saved, "total": len(ids),
            "collected": len(ids) - len(missing) if saved else None,
            "missing": len(missing) if saved else None, "spare": len(spare) if saved else None}


def entered_cards(row: Mapping, field: str) -> set[str]:
    groups = row.get("groups", {})
    return {item for group_id, group in groups.items() if group_id in GROUPS_BY_ID and isinstance(group, Mapping)
            for item in group.get(field, []) if item in CARDS_BY_ID and CARDS_BY_ID[item]["group_id"] == group_id}


def _return_cards(wanted: set[str], offered: set[str]) -> tuple[list[str], list[str]]:
    if TRADE_WITHIN_GROUP_ONLY:
        wanted_groups = {CARDS_BY_ID[item]["group_id"] for item in wanted}
        offered_groups = {CARDS_BY_ID[item]["group_id"] for item in offered}
        shared = wanted_groups & offered_groups
        offered = {item for item in offered if CARDS_BY_ID[item]["group_id"] in shared}
    return sorted(wanted), sorted(offered)


def match_row(own: Mapping, other: Mapping) -> dict | None:
    """Return both match directions, preserving one-way opportunities."""
    if own.get("tag") == other.get("tag") or str(own.get("discord_id")) == str(other.get("discord_id")):
        return None
    wanted = entered_cards(own, "missing") & entered_cards(other, "spare")
    offered = entered_cards(own, "spare") & entered_cards(other, "missing")
    wanted_list, return_list = _return_cards(wanted, offered)
    offered_list, _ = _return_cards(offered, wanted)
    if not wanted_list and not offered_list:
        return None
    result = {key: other.get(key) for key in ("tag", "player_name", "clan_tag", "discord_id", "updated_at", "revision")}
    result.update(wanted=wanted_list, offered=offered_list, return_cards=return_list,
                  two_way=bool(wanted_list and return_list), same_clan=normalize(own.get("clan_tag")) == normalize(other.get("clan_tag")))
    return result


def find_matches(own: Mapping, rows: Iterable[Mapping], family_tags: Iterable[str], *, limit: int = 50) -> dict:
    family = {normalize(tag) for tag in family_tags}
    if normalize(own.get("clan_tag")) not in family:
        return {"have": [], "need": []}
    found = []
    for other in rows:
        if other.get("visible") is not True or normalize(other.get("clan_tag")) not in family:
            continue
        if not str(other.get("discord_id") or "").isdigit():
            continue
        match = match_row(own, other)
        if match:
            found.append(match)
    found.sort(key=lambda row: (not row["two_way"], not row["same_clan"], -float(row.get("updated_at") or 0), str(row.get("tag"))))
    count = max(1, min(int(limit), 5000))
    return {"have": [row for row in found if row["wanted"]][:count],
            "need": [row for row in found if row["offered"]][:count]}
