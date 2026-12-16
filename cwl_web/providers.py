"""Read-only, fail-closed identity and Clash API adapters."""

from utils.clan_directory import active_directory

import asyncio
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, urlencode

import aiohttp
from pymongo import AsyncMongoClient, timeout
from pymongo.errors import PyMongoError

from utils.mongo_routes import collection_for, load_routes
from utils.account_links import lookup_links, LinksUnavailable
from utils.cwl_map_spots import cwl_map_spots
from utils.clash_links import _lookup_shared_links
from utils.clashperk_links import lookup as _lookup_clashperk_links


TAG_RE = re.compile(r"^#[0289PYLQGRJCUV]{3,15}$")


def _clan_badge_url(clan):
    """Accept only Clash's HTTPS badge assets from the official asset host."""
    badges = clan.get("badgeUrls")
    if not isinstance(badges, dict):
        return None
    for size in ("medium", "small"):
        value = badges.get(size)
        if not isinstance(value, str):
            continue
        try:
            parsed = urlsplit(value)
        except ValueError:
            continue
        if (parsed.scheme == "https" and parsed.netloc == "api-assets.clashofclans.com"
                and parsed.path.startswith("/badges/") and not parsed.query and not parsed.fragment):
            return value
    return None


def tag(value):
    result = str(value or "").strip().upper().replace("O", "0")
    if result and not result.startswith("#"):
        result = "#" + result
    if not TAG_RE.fullmatch(result):
        raise ValueError("Invalid Clash tag")
    return result


def _coc_state(value):
    """Normalize Clash API camelCase and enum states for sync consumers."""
    if not isinstance(value, str):
        return value
    compact = re.sub(r"[^a-z]", "", value.casefold())
    known = {
        "preparation": "PREPARATION", "war": "WAR", "inwar": "WAR",
        "ended": "ENDED", "warended": "ENDED",
        "notinwar": "NOT_IN_WAR", "groupnotfound": "GROUP_NOT_FOUND",
        "clannotfound": "CLAN_NOT_FOUND", "accessdenied": "ACCESS_DENIED",
        "inmatchmaking": "IN_MATCHMAKING", "enterwar": "ENTER_WAR",
        "matched": "MATCHED",
    }
    return known.get(compact, value.upper())


class ProviderUnavailable(Exception):
    pass


LEAGUE_GROUP_DIAGNOSTIC_STATES = frozenset({
    "NOT_IN_WAR", "GROUP_NOT_FOUND", "CLAN_NOT_FOUND", "ACCESS_DENIED",
    "IN_MATCHMAKING", "ENTER_WAR", "MATCHED", "PREPARATION", "WAR", "ENDED",
})


WEIGHTS_URL = "https://www.fwastats.com/Weights.json"
WEIGHTS_CACHE_SECONDS = 15 * 60
WEIGHTS_MAX_BYTES = 8 * 1024 * 1024


class LiveProviders:
    def __init__(self, coc_token=None, mongo_uri=None, routes=None):
        self.coc_token = os.getenv("COC_API_TOKEN", "").strip() if coc_token is None else coc_token.strip()
        self.mongo_uri = os.getenv("MONGODB_URI", "").strip() if mongo_uri is None else mongo_uri.strip()
        self.routes = routes if routes is not None else load_routes()
        self._mongo_client = None
        self._owned_mongo = None
        self._weights_cache = None
        self._weights_cache_until = 0.0
        self.weights_checked_at = None
        self._weights_lock = asyncio.Lock()

    def bind_mongo(self, client):
        """Bind the application-owned pool before serving HTTP requests."""
        if client is not None and self._owned_mongo is not None:
            raise RuntimeError("Close the standalone provider pool before binding")
        self._mongo_client = client

    async def close(self):
        """Close only a standalone provider's own pool, never the app's pool."""
        if self._owned_mongo is not None:
            await self._owned_mongo.close()
            self._owned_mongo = None

    async def family_clans(self, *, strict=False):
        """Read the existing directory through the shared pool, without index writes."""
        if not self.mongo_uri:
            raise ProviderUnavailable("Family-clan directory is not configured")
        client = self._mongo_client
        if client is None:
            if self._owned_mongo is None:
                self._owned_mongo = AsyncMongoClient(
                    self.mongo_uri, serverSelectionTimeoutMS=5000, timeoutMS=5000,
                    maxPoolSize=20, appName="wu-dashboard-provider-standalone",
                )
            client = self._owned_mongo
        try:
            collection = collection_for(client, "clans", routes=self.routes)
            # Awaiting allowlist: family membership includes kept clans; active choices filter separately.
            cursor = collection.find(
                {"archived": {"$ne": True}, "removed": {"$ne": True}},
                {"_id": 0, "tag": 1, "name": 1, "type": 1, "archived": 1, "removed": 1},
                max_time_ms=5000,
            )
            with timeout(5):
                docs = await cursor.to_list(length=201)
            if len(docs) >= 201:
                raise ProviderUnavailable("Family-clan directory exceeds supported size")
        except (PyMongoError, TimeoutError) as exc:
            raise ProviderUnavailable("Family-clan directory unavailable") from exc
        result = {}
        for doc in docs:
            if not isinstance(doc, dict):
                if strict:
                    raise ProviderUnavailable('Incomplete family clan directory')
                continue
            if doc.get("archived") or doc.get("removed"):
                continue
            try:
                value = tag(doc.get("tag"))
            except ValueError:
                if strict:
                    raise ProviderUnavailable('Incomplete family clan directory') from None
                continue
            name = doc.get("name")
            if not isinstance(name, str) or not name.strip():
                if strict:
                    raise ProviderUnavailable('Incomplete family clan directory')
                continue
            if strict and (value in result or not isinstance(doc.get('type'), str)):
                raise ProviderUnavailable('Incomplete family clan directory')
            result[value] = {"tag": value, "name": name.strip(), "type": doc.get("type") if isinstance(doc.get("type"), str) else "Unknown"}
        if not result:
            raise ProviderUnavailable("No eligible family clans found in bot directory")
        return {"source": "bot_mongo", "status": "ok", "checked_at": datetime.now(timezone.utc).isoformat(),
                "clans": sorted(result.values(), key=lambda clan: clan["name"].casefold())}

    async def active_clans(self):
        return await active_directory(self)

    async def home_roster_directory(self):
        return await active_directory(self, strict=True)

    def snapshot_mongo(self):
        """Return the shared read-only upstream pool used by snapshot adapters."""
        if self._mongo_client is not None:
            return self._mongo_client
        if not self.mongo_uri:
            raise ProviderUnavailable('Home snapshot sources unavailable')
        if self._owned_mongo is None:
            self._owned_mongo = AsyncMongoClient(self.mongo_uri, connect=False, serverSelectionTimeoutMS=5000,
                                                timeoutMS=5000, maxPoolSize=20)
        return self._owned_mongo

    async def home_roster_war(self, clan_tag, before):
        from utils.strike_tracking import regular_before_prep
        collection = collection_for(self.snapshot_mongo(), 'strike_war_snapshots', routes=self.routes)
        return await regular_before_prep(collection, 644963518025826315, clan_tag, before)

    async def home_roster_links(self, player_tags):
        return await lookup_links(player_tags=player_tags)

    async def home_roster_member_names(self, user_ids):
        from utils.member_events import MemberEventStore
        source = MemberEventStore(collection_for(self.snapshot_mongo(), 'member_events', routes=self.routes))
        result = {}
        for uid in sorted(user_ids):
            row = await source.latest_identity(644963518025826315, int(uid))
            name = (row or {}).get('display_name')
            if isinstance(name, str) and name.strip() and name != str(uid):
                result[str(uid)] = name[:120]
        return result

    async def weights(self, tags):
        """Read FWA Stats' public player weights once per 15-minute cache window."""
        wanted = {tag(value) for value in tags}
        if not wanted:
            return {}
        async with self._weights_lock:
            if self._weights_cache is None or time.monotonic() >= self._weights_cache_until:
                timeout = aiohttp.ClientTimeout(total=25)
                try:
                    async with aiohttp.ClientSession(timeout=timeout) as session:
                        async with session.get(WEIGHTS_URL, headers={"Accept": "application/json"}) as response:
                            if response.status != 200 or response.content_type != "application/json":
                                raise ProviderUnavailable("FWA Stats weight feed unavailable")
                            raw = bytearray()
                            async for chunk in response.content.iter_chunked(64 * 1024):
                                raw.extend(chunk)
                                if len(raw) > WEIGHTS_MAX_BYTES:
                                    raise ProviderUnavailable("FWA Stats weight feed exceeds size limit")
                    payload = json.loads(raw)
                except (aiohttp.ClientError, TimeoutError, UnicodeError, ValueError) as exc:
                    raise ProviderUnavailable("FWA Stats weight feed unavailable") from exc
                if not isinstance(payload, list) or not payload or len(payload) > 100_000:
                    raise ProviderUnavailable("Invalid FWA Stats weight feed")
                checked_at = datetime.now(timezone.utc).isoformat()
                index = {}
                for item in payload:
                    if not isinstance(item, dict):
                        raise ProviderUnavailable("Invalid FWA Stats weight feed")
                    try:
                        player_tag = tag(item.get("tag"))
                    except ValueError as exc:
                        raise ProviderUnavailable("Invalid FWA Stats player tag") from exc
                    weight = item.get("weight")
                    modified = item.get("lastModified")
                    if (type(weight) is not int or weight <= 0 or weight > 1_000_000_000
                            or not isinstance(modified, str) or not modified.endswith("Z")):
                        raise ProviderUnavailable("Invalid FWA Stats weight record")
                    try:
                        datetime.fromisoformat(modified.replace("Z", "+00:00"))
                    except ValueError as exc:
                        raise ProviderUnavailable("Invalid FWA Stats modification time") from exc
                    if player_tag in index:
                        raise ProviderUnavailable("Duplicate FWA Stats player tag")
                    index[player_tag] = {"weight": weight, "source_name": "FWA Stats",
                                         "source_modified_at": modified,
                                         "source_checked_at": checked_at}
                self._weights_cache = index
                self.weights_checked_at = checked_at
                self._weights_cache_until = time.monotonic() + WEIGHTS_CACHE_SECONDS
            return {player_tag: self._weights_cache[player_tag]
                    for player_tag in wanted if player_tag in self._weights_cache}

    async def _combined_links(self, **query):
        try:
            return await lookup_links(king=_lookup_shared_links, perk=_lookup_clashperk_links, **query)
        except LinksUnavailable as exc:
            raise ProviderUnavailable(str(exc)) from exc


    async def linked_owner(self, value):
        value = tag(value)
        owners = {uid for player, uid, _ in await self._combined_links(player_tags=[value]) if player == value}
        # Only auto-fill an unambiguous owner; staff can associate one manually.
        return next(iter(owners)) if len(owners) == 1 else None

    async def linked_tags(self, user_id):
        result = {}
        for value, uid, verified in await self._combined_links(discord_ids=[str(user_id)]):
            if uid == str(user_id):
                result[value] = result.get(value, False) or verified
        return result

    async def _coc(self, kind, value):
        if not self.coc_token:
            raise ProviderUnavailable("Clash API is not configured")
        body = await self._clash_json(f"/{kind}/{quote(tag(value), safe='')}")
        try:
            valid = isinstance(body, dict) and tag(body.get("tag")) == tag(value)
        except ValueError:
            valid = False
        if not valid:
            raise ProviderUnavailable("Invalid Clash API response")
        return body

    async def player(self, value):
        body = await self._coc("players", value)
        if not isinstance(body.get("name"), str) or not isinstance(body.get("townHallLevel"), int):
            raise ProviderUnavailable("Incomplete player data")
        clan = body.get("clan") or {}
        if not isinstance(clan, dict):
            raise ProviderUnavailable("Invalid player clan data")
        try:
            clan_tag = tag(clan["tag"]) if clan.get("tag") else None
        except ValueError as exc:
            raise ProviderUnavailable("Invalid player clan data") from exc
        return {"tag": tag(body["tag"]), "name": body["name"], "town_hall": body["townHallLevel"],
                "current_clan_tag": clan_tag,
                "current_clan_name": clan.get("name") if isinstance(clan.get("name"), str) else None,
                "current_clan_badge_url": _clan_badge_url(clan),
                **({"trophies": body["trophies"]} if type(body.get("trophies")) is int and body["trophies"] >= 0 else {})}

    async def search_clans(self, name, limit=10):
        """Public official-API clan search; no account-link/history fallback."""
        if not isinstance(name, str) or len(name.strip()) < 3:
            return []
        if len(name.strip()) > 40 or type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("Invalid clan search")
        body = await self._clash_json("/clans?" + urlencode({"name": name.strip(), "limit": limit}))
        if not isinstance(body, dict) or not isinstance(body.get("items"), list) or len(body["items"]) > limit:
            raise ProviderUnavailable("Invalid clan search response")
        result = []
        seen = set()
        for item in body["items"]:
            if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                    or not 1 <= len(item["name"].strip()) <= 100 or type(item.get("clanLevel")) is not int
                    or not 1 <= item["clanLevel"] <= 100 or type(item.get("members")) is not int
                    or not 0 <= item["members"] <= 50):
                raise ProviderUnavailable("Invalid clan search result")
            try:
                value = tag(item.get("tag"))
            except ValueError as exc:
                raise ProviderUnavailable("Invalid clan search tag") from exc
            if value in seen:
                raise ProviderUnavailable("Duplicate clan search result")
            seen.add(value)
            league = item.get("warLeague")
            if league is None:
                league = {}
            if not isinstance(league, dict) or not isinstance(league.get("name", "Unranked"), str):
                raise ProviderUnavailable("Invalid clan search league")
            result.append({"tag": value, "name": item["name"], "level": item["clanLevel"],
                           "members": item["members"], "badge_url": _clan_badge_url(item),
                           "war_league": league.get("name", "Unranked")})
        return result

    async def clan(self, value):
        body = await self._coc("clans", value)
        league = body.get("warLeague") or {}
        if not isinstance(body.get("name"), str) or not isinstance(league, dict):
            raise ProviderUnavailable("Incomplete clan data")
        result = {"tag": tag(body["tag"]), "name": body["name"],
                  "cwl_league": league.get("name") or "Unranked",
                  "badge_url": _clan_badge_url(body)}
        for source, target, low, high in (("clanLevel", "level", 1, 100), ("members", "members", 0, 50)):
            if source in body:
                if type(body[source]) is not int or not low <= body[source] <= high:
                    raise ProviderUnavailable("Invalid public clan details")
                result[target] = body[source]
        if "isWarLogPublic" in body:
            if type(body["isWarLogPublic"]) is not bool:
                raise ProviderUnavailable("Invalid public war log flag")
            result["public_war_log"] = body["isWarLogPublic"]
        return result


    async def clan_roster(self, value):
        """Fetch and validate the current official clan member list."""
        clan_tag = tag(value)
        body = await self._coc("clans", clan_tag)
        raw = body.get("memberList")
        count = body.get("members")
        if (not isinstance(raw, list) or type(count) is not int or count != len(raw)
                or not 0 <= count <= 50 or not isinstance(body.get("name"), str)):
            raise ProviderUnavailable("Incomplete Clash clan roster")
        members = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise ProviderUnavailable("Incomplete Clash clan roster member")
            try:
                player_tag = tag(item.get("tag"))
            except ValueError as exc:
                raise ProviderUnavailable("Invalid Clash clan roster member") from exc
            if player_tag in seen:
                raise ProviderUnavailable("Duplicate Clash clan roster member")
            seen.add(player_tag)
            th = item.get("townHallLevel")
            if th is not None and (type(th) is not int or not 0 < th < 100):
                raise ProviderUnavailable("Invalid Clash clan member Town Hall")
            members.append({
                "tag": player_tag, "name": item["name"], "town_hall": th,
                "role": item.get("role") if item.get("role") in ("leader", "coLeader", "admin", "member") else None,
                "clan_position": item.get("clanRank") if type(item.get("clanRank")) is int and 1 <= item["clanRank"] <= 50 else None,
            })
        return {"tag": clan_tag, "name": body["name"], "members": members}

    async def weight_war_lineup(self, value):
        """Public current-war ordering for manual spreadsheet exports."""
        clan_tag = tag(value)
        body = await self._league_get(f"/clans/{quote(clan_tag, safe='')}/currentwar")
        if body.get('state') not in ('preparation', 'inWar', 'warEnded'):
            raise ProviderUnavailable('No current war lineup is available.')
        clan = body.get('clan') or {}
        rows = clan.get('members')
        if clan.get('tag') != clan_tag or not isinstance(rows, list) or not rows or len(rows) > 50:
            raise ProviderUnavailable('Incomplete war lineup.')
        if 'teamSize' in body and (type(body['teamSize']) is not int or body['teamSize'] != len(rows)):
            raise ProviderUnavailable('Incomplete war roster size.')
        order = {}
        names = {}
        town_halls = {}
        for row in rows:
            if not isinstance(row, dict):
                raise ProviderUnavailable('Invalid war lineup member.')
            position = row.get('mapPosition')
            player = tag(row.get('tag'))
            if type(position) is not int or position < 1 or player in order:
                raise ProviderUnavailable('Invalid war lineup.')
            order[player] = position
            if isinstance(row.get('name'), str) and row['name'].strip():
                names[player] = row['name']
            town_hall = row.get("townhallLevel", row.get("townHallLevel"))
            if town_hall is not None:
                if type(town_hall) is not int or not 0 < town_hall < 100:
                    raise ProviderUnavailable("Invalid war member Town Hall.")
                town_halls[player] = town_hall
        if set(order.values()) != set(range(1, len(rows) + 1)):
            raise ProviderUnavailable('Incomplete war positions.')
        return {
            "order": order,
            "names": names,
            "town_halls": town_halls,
            "state": body["state"],
            "end_time": body.get("endTime"),
            "opponent": (
                body["opponent"].get("name")
                if isinstance(body.get("opponent"), dict)
                else None
            ),
        }

    async def weight_war_order(self, value):
        return (await self.weight_war_lineup(value))["order"]

    async def _clash_json(self, path):
        """Retry only this failed upstream read, never a whole dashboard action."""
        if not self.coc_token:
            raise ProviderUnavailable("Clash API is not configured")
        timeout = aiohttp.ClientTimeout(total=10)
        url = f"https://api.clashofclans.com/v1{path}"
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for attempt in range(3):
                try:
                    async with session.get(url, headers={"Authorization": f"Bearer {self.coc_token}"}) as response:
                        if response.status != 200:
                            error = ProviderUnavailable(f"Clash API returned {response.status}")
                            error.status_code = response.status
                            if response.status not in (500, 502, 503, 504):
                                error.read_retry_blocked = True
                                raise error
                        else:
                            return await response.json()
                except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
                    error = ProviderUnavailable("Couldn’t refresh game data. Try again later.")
                    error.__cause__ = exc
                if attempt == 2:
                    error.read_retries_exhausted = True
                    raise error
                await asyncio.sleep((0.4, 1.0)[attempt])

    async def _league_get(self, path):
        body = await self._clash_json(path)
        if not isinstance(body, dict):
            raise ProviderUnavailable("Invalid Clash API response")
        return body

    async def league_group(self, clan_tag):
        """Fetch a current league group, preserving API round order and #0 placeholders."""
        clan_tag = tag(clan_tag)
        body = await self._league_get(
            f"/clans/{quote(clan_tag, safe='')}/currentwar/leaguegroup"
        )
        state, season = _coc_state(body.get("state")), body.get("season")
        clans, rounds = body.get("clans"), body.get("rounds")
        if (not isinstance(state, str) or not state
                or (season is not None and not isinstance(season, str))
                or not isinstance(clans, list) or not isinstance(rounds, list)):
            error = ProviderUnavailable("Invalid Clash league-group response")
            error.group_state = state if isinstance(state, str) and state in LEAGUE_GROUP_DIAGNOSTIC_STATES else "other"
            # Preserve the public failure contract; only sync interprets this
            # explicit no-group state as a per-clan normal wait.
            if state == "NOT_IN_WAR" and (
                not clans
                or not rounds
                or not isinstance(clans, list)
                or not isinstance(rounds, list)
            ):
                error.group_absent = True
                error.group_season = season
            raise error
        result_clans = []
        for clan in clans:
            if not isinstance(clan, dict) or not isinstance(clan.get("name"), str):
                raise ProviderUnavailable("Invalid Clash league-group clan")
            try:
                clan_value = tag(clan.get("tag"))
            except ValueError as exc:
                raise ProviderUnavailable("Invalid Clash league-group clan tag") from exc
            members = clan.get("members", [])
            if not isinstance(members, list):
                raise ProviderUnavailable("Invalid Clash league-group members")
            result_members = []
            for member in members:
                if not isinstance(member, dict) or not isinstance(member.get("name"), str):
                    raise ProviderUnavailable("Invalid Clash league-group member")
                try:
                    member_tag = tag(member.get("tag"))
                except ValueError as exc:
                    raise ProviderUnavailable("Invalid Clash league-group member tag") from exc
                th = member.get("townHallLevel")
                if th is not None and type(th) is not int:
                    raise ProviderUnavailable("Invalid Clash league-group town hall")
                result_members.append({"tag": member_tag, "name": member["name"], "town_hall": th})
            result_clans.append({"tag": clan_value, "name": clan["name"], "members": result_members})
        result_rounds = []
        for round_data in rounds:
            if not isinstance(round_data, dict) or not isinstance(round_data.get("warTags"), list):
                raise ProviderUnavailable("Invalid Clash league-group rounds")
            war_tags = []
            for war_tag in round_data["warTags"]:
                if war_tag == "#0":
                    war_tags.append("#0")
                else:
                    try:
                        war_tags.append(tag(war_tag))
                    except ValueError as exc:
                        raise ProviderUnavailable("Invalid Clash league war tag") from exc
            result_rounds.append({"war_tags": war_tags})
        return {"tag": clan_tag, "season": season, "state": state,
                "clans": result_clans, "rounds": result_rounds,
                "checked_at": datetime.now(timezone.utc).isoformat()}

    async def league_war(self, war_tag):
        """Fetch CWL war sides; absent attack arrays remain unknown, not zero."""
        war_tag = tag(war_tag)
        body = await self._league_get(
            f"/clanwarleagues/wars/{quote(war_tag, safe='')}"
        )
        raw_state = body.get("state")
        if not isinstance(raw_state, str) or not raw_state:
            raise ProviderUnavailable("Invalid Clash league-war response")
        state = _coc_state(raw_state)
        season, team_size = body.get("season"), body.get("teamSize")
        if season is not None and not isinstance(season, str):
            raise ProviderUnavailable("Invalid Clash league-war season")
        if team_size is not None and type(team_size) is not int:
            raise ProviderUnavailable("Invalid Clash league-war team size")
        result = {"tag": war_tag, "state": state, "season": season,
                  "team_size": team_size,
                  "preparation_start_time": body.get("preparationStartTime"),
                  "start_time": body.get("startTime"), "end_time": body.get("endTime")}
        for side in ("clan", "opponent"):
            value = body.get(side)
            if not isinstance(value, dict) or not isinstance(value.get("name"), str):
                raise ProviderUnavailable("Incomplete Clash league-war data")
            try:
                side_tag = tag(value.get("tag"))
            except ValueError as exc:
                raise ProviderUnavailable("Invalid Clash league-war clan tag") from exc
            members = value.get("members", [])
            if not isinstance(members, list):
                raise ProviderUnavailable("Invalid Clash league-war members")
            result_members = []
            for member in members:
                if not isinstance(member, dict) or not isinstance(member.get("name"), str):
                    raise ProviderUnavailable("Invalid Clash league-war member")
                try:
                    member_tag = tag(member.get("tag"))
                except ValueError as exc:
                    raise ProviderUnavailable("Invalid Clash league-war member tag") from exc
                attacks = member.get("attacks")
                if attacks is None and state in {"WAR", "ENDED"}:
                    # The API omits an empty optional attack list once battle
                    # is underway or ended; that means zero attacks. Before
                    # battle, absence means results are not ready yet.
                    attacks = []
                elif attacks is not None:
                    if not isinstance(attacks, list):
                        raise ProviderUnavailable("Invalid Clash league-war attacks")
                    normalized = []
                    for attack in attacks:
                        stars = attack.get("stars") if isinstance(attack, dict) else None
                        if type(stars) is not int or not 0 <= stars <= 3:
                            raise ProviderUnavailable("Invalid Clash league-war attack")
                        destruction = attack.get("destructionPercentage")
                        if (type(destruction) not in (int, float)
                                or not math.isfinite(destruction)
                                or not 0 <= destruction <= 100):
                            destruction = None
                        try:
                            defender_tag = tag(attack.get("defenderTag"))
                        except ValueError:
                            defender_tag = None
                        normalized.append({"stars": stars,
                                           "destruction_percentage": destruction,
                                           "defender_tag": defender_tag})
                    attacks = normalized
                opponent_attacks = member.get("opponentAttacks")
                if opponent_attacks is not None and (type(opponent_attacks) is not int or opponent_attacks < 0):
                    raise ProviderUnavailable("Invalid Clash league-war opponent attacks")
                th = member.get("townhallLevel")
                if th is not None and type(th) is not int:
                    raise ProviderUnavailable("Invalid Clash league-war town hall")
                position = member.get("mapPosition")
                if type(position) is not int or position < 1:
                    position = None
                result_members.append({"tag": member_tag, "name": member["name"],
                                       "map_position_raw": position,
                                       "map_position": None,
                                       "town_hall": th, "attacks": attacks,
                                       "opponent_attacks": opponent_attacks})
            result[side] = {"tag": side_tag, "name": value["name"], "members": result_members,
                            "stars": value.get("stars"), "destruction": value.get("destructionPercentage")}
        result["checked_at"] = datetime.now(timezone.utc).isoformat()
        for side in ("clan", "opponent"):
            members = result[side]["members"]
            spots = cwl_map_spots(members, team_size)
            for member in members:
                member["map_position"] = spots.get(member["tag"])
        for side, opposite in (("clan", "opponent"), ("opponent", "clan")):
            members = result[opposite]["members"]
            positions = {member["tag"]: member["map_position"] for member in members}
            for member in result[side]["members"]:
                for attack in member["attacks"] or []:
                    attack["defender_map_position"] = positions.get(attack["defender_tag"])
        return result


class FixtureProviders:
    """Clearly fictional local data, used only with explicit loopback dev mode."""

    def __init__(self, owner_id):
        self.owner_id = str(owner_id)
        self.players = {
            "#P2Y": {"tag": "#P2Y", "name": "Dev Scout", "town_hall": 16, "current_clan_tag": "#R2Y", "current_clan_name": "Fixture Family", "role": "coLeader"},
            "#Q2Y": {"tag": "#Q2Y", "name": "Dev Guardian", "town_hall": 15, "current_clan_tag": "#R2Y", "current_clan_name": "Fixture Family"},
            "#G2Y": {"tag": "#G2Y", "name": "Dev Wanderer", "town_hall": 14, "current_clan_tag": "#J2Y", "current_clan_name": "Other Fixture Clan"},
        }
        self.search_players = {
            "#V2Y": {"tag": "#V2Y", "name": "Fixture visitor", "town_hall": 19,
                      "current_clan_tag": "#Y2Y", "current_clan_name": "Fixture public clan", "trophies": 3210},
        }

    async def weights(self, tags):
        fictional = {"#P2Y": 176000, "#Q2Y": 168000, "#G2Y": 159000}
        return {value: {"weight": fictional[value], "source_name": "fictional fixture",
                        "source_modified_at": "2026-10-14T00:00:00Z"}
                for value in tags if value in fictional}

    async def family_clans(self):
        return {"source": "fixture", "status": "ok", "checked_at": datetime.now(timezone.utc).isoformat(),
                "clans": [{"tag": "#R2Y", "name": "Fixture Family", "type": "FWA"}]}

    async def active_clans(self):
        return await active_directory(self)

    async def home_roster_directory(self):
        return await active_directory(self)

    async def home_roster_war(self, clan_tag, before):
        return None

    async def home_roster_links(self, player_tags):
        return [(value, self.owner_id, True) for value in player_tags if value in self.players]

    async def home_roster_member_names(self, user_ids):
        return {self.owner_id: 'Fixture member'} if self.owner_id in user_ids else {}

    async def linked_owner(self, value):
        return self.owner_id if tag(value) in self.players else None

    async def linked_tags(self, user_id):
        return {value: True for value in self.players} if str(user_id) == self.owner_id else {}

    async def player(self, value):
        value = tag(value)
        if value in self.search_players:
            return self.search_players[value].copy()
        if value not in self.players:
            error = ProviderUnavailable("Fixture player not found")
            error.status_code = 404
            raise error
        return self.players[value].copy()

    async def clan(self, value):
        value = tag(value)
        names = {"#R2Y": "Fixture Family", "#J2Y": "Other Fixture Clan", "#C2Y": "Fixture Hosting", "#Y2Y": "Fixture public clan"}
        return {"tag": value, "name": names.get(value, "Fixture Clan"), "level": 18,
                "members": 25, "cwl_league": "Gold League I", "public_war_log": True, "badge_url": None}

    async def search_clans(self, name, limit=10):
        if not isinstance(name, str) or len(name.strip()) < 3:
            return []
        clans = [{"tag": "#R2Y", "name": "Fixture Family", "level": 20, "members": 25,
                  "badge_url": None, "war_league": "Crystal League I"},
                 {"tag": "#C2Y", "name": "Fixture Hosting", "level": 18, "members": 30,
                  "badge_url": None, "war_league": "Gold League I"},
                 {"tag": "#Y2Y", "name": "Fixture public clan", "level": 18, "members": 25,
                  "badge_url": None, "war_league": "Gold League I"}]
        return [row for row in clans if name.casefold().strip() in row["name"].casefold()][:limit]

    async def weight_war_lineup(self, value):
        raise ProviderUnavailable('No current war lineup is available.')

    async def clan_roster(self, value):
        clan_tag = tag(value)
        clan = await self.clan(clan_tag)
        return {**clan, "members": [{"tag": row["tag"], "name": row["name"],
                                     "town_hall": row.get("town_hall"),
                                     "role": row.get("role") if row.get("role") in ("leader", "coLeader", "admin", "member") else "member"}
                                     for row in self.players.values()
                                     if row.get("current_clan_tag") == clan_tag]}

    async def league_group(self, clan_tag):
        raise ProviderUnavailable("League data is unavailable in fixture mode")

    async def league_war(self, war_tag):
        raise ProviderUnavailable("League data is unavailable in fixture mode")
