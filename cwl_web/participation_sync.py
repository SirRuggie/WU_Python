"""Bounded, read-only Clash CWL results synchronization for staff participation."""

from __future__ import annotations

import asyncio
import logging
import calendar
import json
import re
from datetime import datetime, timedelta, timezone

from aiohttp import web

from utils.cwl_working_roster import working_accounts, account_token
from utils.cwl_participation_status import ended_group_clans, saved_final_group_wars, saved_war_members
from utils.cwl_bonus_allowance import AllowanceStore
from .providers import (
    ProviderUnavailable,
    LEAGUE_GROUP_DIAGNOSTIC_STATES,
    tag as normalize_tag,
)

INTERVAL_SECONDS = 15 * 60
MAX_CLANS = 100
MAX_WARS = MAX_CLANS * 28
_CYCLE = re.compile(r"20\d\d-(?:0[1-9]|1[0-2])\Z")
_DATE_MONTH = re.compile(r"(20\d\d-(?:0[1-9]|1[0-2]))-\d\d\Z")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def carry_forward_capture(db, new_season_id, source_season_id, label, actor):
    """Carry enabled capture into a new month within the caller's transaction."""
    source = db.execute(
        "SELECT enabled FROM participation_sync_settings WHERE season_id=?",
        (source_season_id,),
    ).fetchone()
    if source is None or source["enabled"] != 1:
        return
    try:
        cycle = datetime.strptime(label, "%B %Y").strftime("%Y-%m")
    except ValueError:
        return
    if not _CYCLE.fullmatch(cycle):
        return
    db.execute(
        "INSERT INTO participation_sync_settings("
        "season_id,cycle,enabled,status,warning,last_checked_at,last_success_at,"
        "updated_by,updated_at) VALUES (?,?,1,'never',NULL,NULL,NULL,?,?)",
        (new_season_id, cycle, actor, now()),
    )


def _capture_failure(details, *, clan_tag, clan_name, reason, war_tag=None, round_number=None, diagnostic=None):
    """Record bounded capture diagnostics; never persist player or attack rows."""
    item = {
        'clan_tag': clan_tag,
        'clan_name': str(clan_name or clan_tag)[:100],
        'round': round_number,
        'war_tag': war_tag,
        'reason': reason,
    }
    if diagnostic:
        item.update({key: diagnostic[key] for key in ('http_status', 'error_type', 'reason_detail')
                     if diagnostic.get(key) is not None})
    if item not in details:
        details.append(item)
        # JSON keeps external clan names on one journal line, including newline
        # characters, without treating them as format strings or extra events.
        logging.getLogger(__name__).warning('CWL capture failure %s', json.dumps(item, sort_keys=True))
    return item


def _explicit_month(value):
    if not isinstance(value, str):
        return None
    if _CYCLE.fullmatch(value):
        return value
    date_month = _DATE_MONTH.fullmatch(value)
    if date_month is not None:
        return date_month[1]
    return None


def _missing_month(value):
    """Unreadable string months carry no cycle evidence; other types stay invalid."""
    return value is None or (isinstance(value, str) and _explicit_month(value) is None)


def _month_matches(value, cycle):
    return _missing_month(value) or _explicit_month(value) == cycle


def _log_war_months(war_fetches, cycle):
    counts = {kind: 0 for kind in ("none", "empty", "invalid", "valid", "date")}
    shapes = set()
    mismatches = 0
    for _, war, _ in war_fetches:
        if war is None:
            continue
        value = war.get("season")
        kind, shape = _group_season_diagnostic(value)
        counts[kind] += 1
        if kind in {"invalid", "date"}:
            shapes.add(shape)
        mismatches += not _month_matches(value, cycle)
    logging.getLogger(__name__).info(
        "CWL war months season_kind_counts=%s season_shapes=%s month_mismatches=%s",
        counts,
        sorted(shapes)[:5],
        mismatches,
    )


def _group_season_diagnostic(value):
    if value is None:
        return "none", "-"
    if value == "":
        return "empty", "-"
    if isinstance(value, str) and _CYCLE.fullmatch(value):
        return "valid", "-"
    date_shape = _DATE_MONTH.fullmatch(value) if isinstance(value, str) else None
    if date_shape is not None:
        return "date", date_shape[1] + "-dd"
    shape = (
        "".join(
            "d" if char.isdigit() else "a" if char.isalpha() else "x"
            for char in value[:12]
        )
        if isinstance(value, str)
        else "-"
    )
    return "invalid", shape


def _log_group_month(clan_tag, state, observed, inferred, matching):
    kind, shape = _group_season_diagnostic(observed)
    logging.getLogger(__name__).info(
        "CWL group month clan=%s group_state=%s season_present=%s inferred_current=%s matching_tags=%s season_kind=%s season_shape=%s",
        clan_tag,
        state if state in LEAGUE_GROUP_DIAGNOSTIC_STATES else "other",
        observed is not None,
        inferred,
        matching,
        kind,
        shape,
    )


def _upcoming_cycle(cycle: str | None) -> bool:
    if not isinstance(cycle, str) or not _CYCLE.fullmatch(cycle):
        return False
    current = datetime.now(timezone.utc)
    following_year = current.year + (current.month == 12)
    following_month = current.month % 12 + 1
    return cycle in {
        current.strftime("%Y-%m"),
        f"{following_year:04d}-{following_month:02d}",
    }


def _group_month_status(observed: str, cycle: str) -> str | None:
    if observed == cycle:
        return None
    if observed > cycle:
        return "season_later"
    previous = (datetime.now(timezone.utc).replace(day=1) - timedelta(days=1)).strftime(
        "%Y-%m"
    )
    return "season_older" if observed >= previous else "season_mismatch"


def _real_group_tags(group):
    if group is None:
        return set()
    rounds = (
        json.loads(group["war_tags_json"])
        if "war_tags_json" in group.keys()
        else group.get("rounds", [])
    )
    return {
        tag
        for row in rounds
        for tag in (row.get("war_tags", []) if isinstance(row, dict) else row)
        if tag != "#0"
    }


def _clan_month_evidence(db, season_id, cycle, clan_tag):
    group = db.execute(
        "SELECT * FROM participation_group_observations WHERE season_id=? AND cycle=? AND clan_tag=?",
        (season_id, cycle, clan_tag),
    ).fetchone()
    # A stored group is this clan's own cycle-bound evidence, including
    # PREPARATION before real war tags exist. Unattributed fetches are not proof.
    return group is not None


def _waiting_message(cycle: str) -> str:
    return f"{calendar.month_name[int(cycle[5:7])]} CWL has not started in Clash yet"


def _resolved_cycle(settings, binding):
    return settings['cycle'] if settings is not None else (binding['cycle'] if binding is not None else None)


def resolved_cwl_months(db, season_ids):
    """Resolve list metadata in one query, using the Results settings precedence."""
    ids = list(dict.fromkeys(season_ids))
    if not ids:
        return {}
    marks = ','.join('?' for _ in ids)
    rows = db.execute(
        'SELECT s.id,p.season_id AS settings_id,p.cycle AS settings_cycle,b.cycle AS binding_cycle '
        'FROM seasons s LEFT JOIN participation_sync_settings p ON p.season_id=s.id '
        'LEFT JOIN manage_campaign_bindings b ON b.season_id=s.id '
        f'WHERE s.id IN ({marks})', ids)
    return {row['id']: _resolved_cycle(
        {'cycle': row['settings_cycle']} if row['settings_id'] is not None else None,
        {'cycle': row['binding_cycle']} if row['binding_cycle'] is not None else None)
        for row in rows}


def settings_view(db, season_id: int) -> dict:
    row = db.execute(
        "SELECT * FROM participation_sync_settings WHERE season_id=?",
        (season_id,),
    ).fetchone()
    binding = db.execute(
        "SELECT cycle FROM manage_campaign_bindings WHERE season_id=?",
        (season_id,),
    ).fetchone()
    cycle = _resolved_cycle(row, binding)
    status = row["status"] if row else "never"
    warning = row["warning"] if row else None
    updated_at = row["updated_at"] if row else None
    if status == "waiting":
        if _upcoming_cycle(cycle) and not any(
            _clan_month_evidence(db, season_id, cycle, row["assigned_clan_tag"])
            for row in _participants(db, season_id).values()
            if row["assigned_clan_tag"]
        ):
            warning = _waiting_message(cycle)
            try:
                checked_age = (
                    datetime.now(timezone.utc)
                    - datetime.fromisoformat(row["last_checked_at"])
                ).total_seconds()
                if checked_age > 30 * 60:
                    status, warning = "stale", "Last Clash check is over 30 minutes old"
            except (TypeError, ValueError):
                status, warning = "stale", "Clash check timestamp is invalid"
        else:
            status = "season_mismatch"
            warning = "Clash CWL month differs from the selected month"
    season = db.execute(
        "SELECT status FROM seasons WHERE id=?", (season_id,)
    ).fetchone()
    if (
        row
        and row["last_success_at"]
        and status in {"complete", "partial", "preparation"}
    ):
        try:
            age = (
                datetime.now(timezone.utc)
                - datetime.fromisoformat(row["last_success_at"])
            ).total_seconds()
            if age > 30 * 60:
                if season and season["status"] == "archived":
                    status = "historical"
                    warning = "Archived CWL results are retained historical evidence"
                else:
                    status = "stale"
                    warning = "Last successful Clash refresh is over 30 minutes old"
        except (TypeError, ValueError):
            status = "stale"
            warning = "Clash refresh timestamp is invalid"
    return {
        "cycle": cycle,
        "cycle_source": "settings" if row else "manage_binding" if binding else "none",
        "enabled": bool(row["enabled"]) if row else False,
        "status": status,
        "warning": warning,
        "last_checked_at": row["last_checked_at"] if row else None,
        "last_success_at": row["last_success_at"] if row else None,
        "updated_at": updated_at,
    }


def source_rows(db, season_id: int, cycle: str | None):
    """Read a season's source results and ended-group proof once per response."""
    if not cycle:
        return {}
    rows = {row['tag']: row for row in db.execute(
        'SELECT * FROM participation_source_results WHERE season_id=? AND cycle=?',
        (season_id, cycle))}
    if any(row['status'] == 'no_data' for row in rows.values()):
        ended = ended_group_clans(db, season_id, cycle)
        rows = {tag: {**dict(row), 'ended_clans': ended} if row['status'] == 'no_data' else row
                for tag, row in rows.items()}
    return rows


def source_row(db, season_id: int, cycle: str | None, player_tag: str):
    if not cycle:
        return None
    row = db.execute(
        "SELECT * FROM participation_source_results "
        "WHERE season_id=? AND cycle=? AND tag=?",
        (season_id, cycle, player_tag),
    ).fetchone()
    if row is None or row["status"] != "no_data":
        return row
    # Did not join needs the assigned clan's finished group; members can
    # still be added while CWL runs.
    return {**dict(row), "ended_clans": ended_group_clans(db, season_id, cycle)}


def _participants(db, season_id: int) -> dict:
    # Historical records stay readable, but do not expand active API queries.
    return working_accounts(db, season_id)


def _valid_group(
    group: dict, cycle: str, clan_tag: str
) -> tuple[list[list[str]], list[str]]:
    if not isinstance(group, dict) or group.get("season") != cycle:
        raise ValueError("The CWL month from Clash does not match the month set here.")
    rounds = group.get("rounds")
    if not isinstance(rounds, list) or len(rounds) > 7:
        raise ValueError("Clash has not sent the rounds for this CWL group yet.")
    result = []
    for round_row in rounds:
        values = round_row.get("war_tags") if isinstance(round_row, dict) else None
        if not isinstance(values, list):
            raise ValueError("Clash has not sent the war tags for this round yet.")
        tags = []
        for raw in values:
            if raw == "#0":
                continue
            tags.append(normalize_tag(raw))
        result.append(list(dict.fromkeys(tags)))
    clans = group.get("clans")
    if not isinstance(clans, list):
        raise ValueError("Clash has not sent the clan list for this CWL group yet.")
    matching = [
        clan for clan in clans if isinstance(clan, dict) and clan.get("tag") == clan_tag
    ]
    if len(matching) != 1 or not isinstance(matching[0].get("members"), list):
        raise ValueError("CWL hosting clan is missing from its league group")
    members = [normalize_tag(member["tag"]) for member in matching[0]["members"]]
    return result, list(dict.fromkeys(members))


def _war_state(raw) -> str | None:
    value = str(raw or "").upper().replace("_", "")
    return {
        "PREPARATION": "PREPARATION",
        "WAR": "WAR",
        "INWAR": "WAR",
        "ENDED": "ENDED",
        "WARENDED": "ENDED",
    }.get(value)


def _side_observation(war: dict, clan_tag: str) -> dict | None:
    state = _war_state(war.get("state"))
    if state is None:
        return None
    side = None
    for key in ("clan", "opponent"):
        candidate = war.get(key)
        if isinstance(candidate, dict) and candidate.get("tag") == clan_tag:
            side = candidate
            break
    if side is None or not isinstance(side.get("members"), list):
        return None
    members = {}
    for member in side["members"]:
        try:
            player_tag = normalize_tag(member["tag"])
        except (KeyError, ValueError, TypeError):
            continue
        attacks = member.get("attacks")
        if attacks is None:
            members[player_tag] = {"attacks": None, "stars": None}
            continue
        if not isinstance(attacks, list) or len(attacks) > 1:
            continue
        stars = []
        for attack in attacks:
            value = attack.get("stars") if isinstance(attack, dict) else None
            if type(value) is not int or not 0 <= value <= 3:
                stars = []
                break
            stars.append(value)
        if len(stars) != len(attacks):
            members[player_tag] = {"attacks": None, "stars": None}
        else:
            members[player_tag] = {
                "attacks": len(attacks),
                "stars": sum(stars),
            }
    return {"state": state, "ended": state == "ENDED", "members": members}


async def _fetch_groups(providers, clans: list[str], cycle: str, known_groups=None, *, diagnostics=None):
    semaphore = asyncio.Semaphore(3)

    async def one(clan_tag):
        async with semaphore:
            group = None
            try:
                group = await asyncio.wait_for(
                    providers.league_group(clan_tag), timeout=10
                )
                reported = group.get("season") if isinstance(group, dict) else None
                observed = _explicit_month(reported) or reported
                state = (
                    str(group.get("state") or "").upper()
                    if isinstance(group, dict)
                    else ""
                )
                if state == "NOT_IN_WAR" and (
                    not group.get("clans") or not group.get("rounds")
                ):
                    _log_group_month(clan_tag, state, reported, False, False)
                    return clan_tag, None, "no_group"
                missing = isinstance(group, dict) and _missing_month(reported)
                if missing and state not in {"PREPARATION", "INWAR", "WAR", "ENDED"}:
                    raise ProviderUnavailable("CWL group state is unavailable")
                matching_final = False
                if missing:
                    # Shape/ownership validation applies even to a normal wait.
                    _valid_group(dict(group, season=cycle), cycle, clan_tag)
                    tags = _real_group_tags(group)
                    stored_tags = _real_group_tags((known_groups or {}).get(clan_tag))
                    matching_final = (
                        state == "ENDED" and bool(stored_tags) and stored_tags <= tags
                    )
                    if not matching_final and (
                        state == "ENDED"
                        or cycle != datetime.now(timezone.utc).strftime("%Y-%m")
                    ):
                        if _upcoming_cycle(cycle):
                            _log_group_month(clan_tag, state, reported, False, False)
                            return clan_tag, None, "no_group"
                inferred = missing and (
                    matching_final
                    or (
                        cycle == datetime.now(timezone.utc).strftime("%Y-%m")
                        and state in {"PREPARATION", "INWAR", "WAR"}
                    )
                )
                if not inferred and (
                    not isinstance(observed, str) or not _CYCLE.fullmatch(observed)
                ):
                    raise ProviderUnavailable("Clash CWL month is unavailable")
                # A local effective copy leaves the provider's observed month
                # untouched. Month and date shapes provide explicit cycle evidence.
                effective = dict(group, season=cycle if inferred else observed)
                validated = _valid_group(
                    effective, cycle if inferred else observed, clan_tag
                )
                _log_group_month(
                    clan_tag,
                    state,
                    reported,
                    inferred and not matching_final,
                    matching_final,
                )
                if inferred:
                    observed = cycle
                mismatch = _group_month_status(observed, cycle)
                if mismatch:
                    return clan_tag, None, mismatch
                state = str(group.get("state") or "").upper()
                league = None
                # Never infer a past season's league from a promoted clan profile.
                if state in {"INWAR", "WAR", "PREPARATION"} and cycle == datetime.now(
                    timezone.utc
                ).strftime("%Y-%m"):
                    try:
                        clan = await asyncio.wait_for(
                            providers.clan(clan_tag), timeout=10
                        )
                        if isinstance(clan, dict) and clan.get("tag") == clan_tag:
                            league = clan.get("cwl_league")
                    except (
                        ProviderUnavailable,
                        ValueError,
                        KeyError,
                        TypeError,
                        TimeoutError,
                    ):
                        pass
                return clan_tag, (*validated, state, league, missing), None
            except (
                ProviderUnavailable,
                ValueError,
                KeyError,
                TypeError,
                TimeoutError,
            ) as exc:
                status = getattr(exc, "status_code", None)
                category = (
                    "no_group"
                    if isinstance(exc, ProviderUnavailable) and status == 404
                    else "unavailable"
                )
                if (
                    isinstance(exc, ProviderUnavailable)
                    and getattr(exc, "group_absent", False)
                    and getattr(exc, "group_state", None) == "NOT_IN_WAR"
                ):
                    reported = getattr(exc, "group_season", None)
                    category = "no_group"
                    _log_group_month(clan_tag, "NOT_IN_WAR", reported, False, False)
                # Record categories on the ordinary capture; never probe again to
                # discover why a previous generic unavailable result was stored.
                reasons = {
                    "Clash CWL month is unavailable": "missing_month",
                    "CWL group state is unavailable": "invalid_group_state",
                    "Invalid Clash league-group response": "invalid_group_shape",
                    "Invalid Clash API response": "invalid_json_shape",
                    "Invalid Clash league-group clan": "invalid_clan",
                    "Invalid Clash league-group clan tag": "invalid_clan_tag",
                    "Invalid Clash league-group members": "invalid_members",
                    "Invalid Clash league-group member": "invalid_member",
                    "Invalid Clash league-group member tag": "invalid_member_tag",
                    "Invalid Clash league-group town hall": "invalid_town_hall",
                    "Invalid Clash league-group rounds": "invalid_rounds",
                    "Invalid Clash league war tag": "invalid_war_tag",
                    "Clash has not sent the rounds for this CWL group yet.": "invalid_rounds",
                    "Clash has not sent the war tags for this round yet.": "invalid_round_tags",
                    "Clash has not sent the clan list for this CWL group yet.": "invalid_clan_roster",
                    "CWL hosting clan is missing from its league group": "missing_hosting_clan",
                }
                reason = (
                    "not_in_war"
                    if getattr(exc, "group_absent", False) and category == "no_group"
                    else reasons.get(str(exc), "other")
                )
                if diagnostics is not None:
                    diagnostics.append({'phase': 'group', 'tag': clan_tag, 'http_status': status,
                                        'error_type': type(exc).__name__, 'reason_detail': reason})
                observed_state = (
                    group.get("state")
                    if isinstance(group, dict)
                    else getattr(exc, "group_state", None)
                )
                if (
                    not isinstance(observed_state, str)
                    or observed_state not in LEAGUE_GROUP_DIAGNOSTIC_STATES
                ):
                    observed_state = "other"
                logging.getLogger(__name__).info(
                    "CWL group refresh clan=%s category=%s http_status=%s error_type=%s reason=%s group_state=%s",
                    clan_tag,
                    category,
                    status,
                    type(exc).__name__,
                    reason,
                    observed_state,
                )
                return clan_tag, None, category

    return await asyncio.gather(*(one(tag) for tag in clans))


async def _fetch_wars(providers, tags: list[str], *, diagnostics=None):
    semaphore = asyncio.Semaphore(3)

    async def one(war_tag):
        async with semaphore:
            try:
                war = await asyncio.wait_for(providers.league_war(war_tag), timeout=10)
                if not isinstance(war, dict) or war.get("tag", war_tag) != war_tag:
                    raise ValueError("War unavailable")
                return war_tag, war, None
            except (ProviderUnavailable, ValueError, KeyError, TypeError, TimeoutError) as exc:
                if diagnostics is not None:
                    diagnostics.append({'phase': 'war', 'tag': war_tag,
                                        'http_status': getattr(exc, 'status_code', None),
                                        'error_type': type(exc).__name__})
                return war_tag, None, "unavailable"

    tasks = [asyncio.create_task(one(tag)) for tag in tags]
    results = []
    try:
        for completed in asyncio.as_completed(tasks, timeout=180):
            try:
                results.append(await completed)
            except TimeoutError:
                break
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    fetched = {tag for tag, _, _ in results}
    results.extend((tag, None, "timeout") for tag in tags if tag not in fetched)
    return results


def _group_rows(db, season_id: int, cycle: str):
    rows = db.execute(
        "SELECT * FROM participation_group_observations WHERE season_id=? AND cycle=?",
        (season_id, cycle),
    ).fetchall()
    return {row["clan_tag"]: row for row in rows}


def _war_rows(db, season_id: int, cycle: str):
    rows = db.execute(
        "SELECT * FROM participation_war_observations WHERE season_id=? AND cycle=?",
        (season_id, cycle),
    ).fetchall()
    return {(row["war_tag"], row["clan_tag"]): row for row in rows}


def _aggregate_for_account(
    identity,
    group,
    wars: dict,
    fresh_groups: set[str],
    fresh_wars: set[str],
    prior,
    cycle: str,
    *,
    final_results_saved: bool = False,
):
    clan = identity["assigned_clan_tag"]
    if not clan:
        return None, None, "unassigned", False, None, "No assigned hosting clan"
    if group is None:
        if prior:
            return (
                prior["attacks"],
                prior["stars"],
                "stale",
                False,
                prior["checked_at"],
                "League group unavailable; previous result retained",
            )
        return None, None, "unavailable", False, None, "League group unavailable"
    rounds = json.loads(group["war_tags_json"])
    group_members = (
        set(json.loads(group["members_json"])) if group["members_json"] else set()
    )
    registered = identity["tag"] in group_members
    if not rounds:
        return (
            None,
            None,
            "preparation",
            False,
            group["observed_at"],
            "CWL rounds have not been announced",
        )
    attacks_total = stars_total = 0
    member_seen = False
    known_rounds = 0
    all_ended = True
    stale = clan not in fresh_groups and not final_results_saved
    missing = False
    preparing = False
    member_missing = False
    checked = None
    seen_wars = set()
    for round_tags in rounds:
        matches = [
            wars[(war_tag, clan)] for war_tag in round_tags if (war_tag, clan) in wars
        ]
        if len(matches) != 1:
            all_ended = False
            missing = True
            continue
        war = matches[0]
        if war["war_tag"] in seen_wars:
            all_ended = False
            missing = True
            continue
        seen_wars.add(war["war_tag"])
        checked = max(checked, war["observed_at"]) if checked else war["observed_at"]
        if (war["war_tag"], clan) not in fresh_wars and not final_results_saved:
            stale = True
        if not war["ended"]:
            all_ended = False
        state = war["state"]
        if state == "PREPARATION":
            preparing = True
            continue
        members = saved_war_members(war)
        if members is None:
            missing = True
            all_ended = False
            continue
        member = members.get(identity["tag"])
        if (
            member
            and member.get("attacks") is not None
            and member.get("stars") is not None
        ):
            member_seen = True
            known_rounds += 1
            attacks_total += member["attacks"]
            stars_total += member["stars"]
        elif member is None and registered:
            # The league group confirms registration. Absence from this war's
            # 15-person side is a bench/rotation, so the observed round is zero.
            known_rounds += 1
        else:
            member_missing = True
    if checked is None:
        checked = group["observed_at"]
    if not known_rounds:
        attacks = stars = None
    elif attacks_total > 7 or stars_total > 21 or stars_total > attacks_total * 3:
        attacks, stars = None, None
        missing = True
    else:
        attacks, stars = attacks_total, stars_total
    complete = (
        all_ended
        and not missing
        and not member_missing
        and bool(rounds)
        and registered
        and (final_results_saved or str(group["state"]).upper().replace("_", "") == "ENDED")
    )
    if stale:
        status, warning = (
            "stale",
            "Cached CWL observations used; results are not freshly verified",
        )
    elif complete:
        status, warning = "complete", None
    elif preparing and not member_seen:
        status, warning = "preparation", "CWL wars have not all started"
    else:
        status, warning = "partial", "CWL wars are in progress or unavailable"
    if not registered and not member_seen:
        status, warning = (
            "no_data",
            "Player is not in the league-group roster or observed war rosters",
        )
    elif not registered and not stale:
        status, warning = (
            "partial",
            "Player was observed in a war but not the league-group roster",
        )
    return attacks, stars, status, complete, checked, warning


def _declaration_group_eligible(clan, group, wars, fresh_groups, war_fetches, prior_groups):
    """Prove that the completed group ended after activation, without backfill."""
    from utils.cwl_strike_rollout import cwl_strikes_enabled_for
    if clan not in fresh_groups or not saved_final_group_wars(group, wars, clan):
        return False
    try:
        group_members = json.loads(group['members_json'])
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    if (not isinstance(group_members, list) or not 15 <= len(group_members) <= 50
            or any(not isinstance(tag, str) or not re.fullmatch(r'#[0289PYLQGRJCUV]{3,15}', tag) for tag in group_members)
            or len(set(group_members)) != len(group_members)):
        return False
    declared = set(group_members)
    if any(not set(saved_war_members(war) or {}) <= declared
           for (war_tag, side), war in wars.items() if side == clan
           and war_tag in saved_final_group_wars(group, wars, clan)):
        return False
    rounds = json.loads(group['war_tags_json'])
    group_tags = {tag for tags in rounds for tag in tags}
    if any(error or war is None for war_tag, war, error in war_fetches if war_tag in group_tags):
        return False
    prior = prior_groups.get(clan)
    if prior is not None and str(prior['state']).upper() in {'WAR', 'INWAR', 'PREPARATION'}:
        try:
            observed = datetime.fromisoformat(prior['observed_at'])
            if cwl_strikes_enabled_for(observed):
                return True
        except (TypeError, ValueError):
            pass
    last_tags = set(rounds[-1])
    for war_tag, war, error in war_fetches:
        if error or not isinstance(war, dict) or war_tag not in last_tags:
            continue
        if _war_state(war.get('state')) != 'ENDED':
            continue
        if clan not in {value.get('tag') for side in ('clan', 'opponent')
                        if isinstance((value := war.get(side)), dict)}:
            continue
        try:
            ended = datetime.strptime(war['end_time'], '%Y%m%dT%H%M%S.%fZ').replace(tzinfo=timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        if cwl_strikes_enabled_for(ended):
            return True
    return False


async def sync_season(app, season_id: int, *, force: bool = False) -> dict:
    """Fetch outside SQLite transactions; commit only to the same draft snapshot."""
    from .app import _fail

    locks = app["participation_sync_locks"]
    lock = locks.setdefault(season_id, asyncio.Lock())
    async with lock:
        store = app["store"]
        clans: object
        cycle: object
        identities: object
        latest: object
        publication_version: object
        season: object
        settings: object
        working_snapshot: object
        def _sync_season_transaction_1(db):
            nonlocal clans, cycle, identities, latest, publication_version, season, settings, working_snapshot
            season = db.execute(
                "SELECT * FROM seasons WHERE id=?", (season_id,)
            ).fetchone()
            if season is None:
                _fail(404, "Season not found")
            if season["status"] != "draft":
                _fail(423, "Archived season is read-only")
            settings = settings_view(db, season_id)
            if not settings["cycle"]:
                _fail(409, "Select a CWL month before syncing")
            if not force and not settings["enabled"]:
                return (True, {"sync": settings, "updated_accounts": 0})
            latest = db.execute(
                "SELECT id,version FROM roster_publications "
                "WHERE withdrawn_at IS NULL AND season_id=? ORDER BY version DESC LIMIT 1",
                (season_id,),
            ).fetchone()
            identities = _participants(db, season_id)
            working_snapshot = working_accounts(db, season_id)
            clans = sorted(
                {
                    row["assigned_clan_tag"]
                    for row in identities.values()
                    if row["assigned_clan_tag"]
                }
            )
            cycle = settings["cycle"]
            publication_version = latest["version"] if latest else 0
        _outcome = await store.run_tx(_sync_season_transaction_1)
        if _outcome is not None:
            return _outcome[1]
        if len(clans) > MAX_CLANS:
            _fail(400, "Too many hosting clans for one sync")
        final: object
        known_groups: object
        known_sides: object
        row: object
        tags: object
        def _sync_season_transaction_2(db):
            nonlocal known_groups, known_sides, row, tags
            known_groups = _group_rows(db, season_id, cycle)
            known_sides = {}
            for row in db.execute(
                'SELECT war_tag,clan_tag FROM participation_war_observations WHERE season_id=? AND cycle=?',
                (season_id, cycle),
            ):
                known_sides.setdefault(row['war_tag'], set()).add(row['clan_tag'])
            # Final allowance evidence retains both real sides, including wars
            # between other group clans. Diagnostic reads never change capture.
            for row in db.execute(
                'SELECT war_tag,evidence_json FROM bonus_allowance_wars WHERE season_id=? AND cycle=?',
                (season_id, cycle),
            ):
                try:
                    final = json.loads(row['evidence_json'])
                    tags = {side['tag'] for side in final['sides']
                            if isinstance(side, dict) and isinstance(side.get('tag'), str)}
                except (ValueError, KeyError, TypeError):
                    continue
                known_sides.setdefault(row['war_tag'], set()).update(tags)
        await store.run_tx(_sync_season_transaction_2)
        failure_details = []
        fetch_diagnostics = []
        clan_names = {row['assigned_clan_tag']: row.get('assigned_clan_name') or row['assigned_clan_tag']
                      for row in working_snapshot.values() if row['assigned_clan_tag']}
        rounds_by_clan = {clan: json.loads(row['war_tags_json']) for clan, row in known_groups.items()}

        def record_failure(reason, *, clan_tag=None, war_tag=None):
            owners = [clan_tag] if clan_tag else sorted(known_sides.get(war_tag, set()))
            # A round lists every group war; it does not identify its sides.
            # An unreadable first fetch must remain unattributed, rather than
            # falsely accusing the hosting clan whose group listed that war.
            for clan in owners or [None]:
                rounds = [rounds_by_clan[clan]] if clan in rounds_by_clan else rounds_by_clan.values()
                round_number = next((number for group in rounds for number, tags in enumerate(group, 1)
                                     if war_tag in tags), None) if war_tag else None
                _capture_failure(failure_details, clan_tag=clan,
                                 clan_name=clan_names.get(clan) if clan else 'Unknown clans',
                                 reason=reason, war_tag=war_tag, round_number=round_number,
                                 diagnostic=next((item for item in fetch_diagnostics
                                     if item['phase'] == ('war' if war_tag else 'group')
                                     and item['tag'] == (war_tag or clan)), None))

        group_fetches = await _fetch_groups(
            app["providers"], clans, cycle, known_groups, diagnostics=fetch_diagnostics
        )
        fresh_groups = set()
        groups_to_write = []
        failures = []
        waiting_candidates = {}
        inferred_clans = set()
        for clan_tag, result, error in group_fetches:
            if result is None:
                if error in {"season_older", "no_group"}:
                    waiting_candidates[clan_tag] = error
                else:
                    failures.append(error or "unavailable")
                    if error != "season_later":
                        record_failure(error or 'unavailable', clan_tag=clan_tag)
                continue
            rounds, members, state, league, missing = result
            if missing:
                inferred_clans.add(clan_tag)
            groups_to_write.append((clan_tag, state, rounds, members, league))
            rounds_by_clan[clan_tag] = rounds
            fresh_groups.add(clan_tag)
        cached_fetches: object
        cached_groups: object
        captured_scores: object
        captured_score_evidence: object
        captured_details: object
        main_hosts: object
        cached_wars: object
        def _sync_season_transaction_3(db):
            nonlocal cached_fetches, cached_groups, captured_scores, captured_score_evidence, captured_details, main_hosts, cached_wars
            allowances = AllowanceStore(db, season_id, cycle)
            captured_scores = allowances.captured_wars()
            captured_score_evidence = {row['war_tag']: row['evidence_json'] for row in db.execute(
                'SELECT war_tag,evidence_json FROM bonus_allowance_wars WHERE season_id=? AND cycle=?',
                (season_id, cycle),
            )}
            captured_details = allowances.complete_war_detail_tags()
            main_hosts = allowances.main_host_tags()
            cached_groups = _group_rows(db, season_id, cycle)
            cached_wars = _war_rows(db, season_id, cycle)
            cached_fetches = {
                row["war_tag"]: row
                for row in db.execute(
                    "SELECT * FROM participation_war_fetches "
                    "WHERE season_id=? AND cycle=?",
                    (season_id, cycle),
                ).fetchall()
            }
        await store.run_tx(_sync_season_transaction_3)
        absent_404_clans = {
            item['tag'] for item in fetch_diagnostics
            if item['phase'] == 'group' and item['http_status'] == 404
        }
        final_clans = {
            clan for clan, error in waiting_candidates.items()
            if error == 'no_group' and clan in absent_404_clans
            and cycle <= datetime.now(timezone.utc).strftime('%Y-%m')
            and cached_groups.get(clan) is not None
            and cached_groups[clan]['season'] == cycle
            and saved_final_group_wars(cached_groups[clan], cached_wars, clan, group_removed=True,
                                       score_evidence=captured_score_evidence)
        }
        all_tags = set()
        for clan_tag in clans:
            if clan_tag in final_clans:
                continue
            fresh = next((row for row in groups_to_write if row[0] == clan_tag), None)
            if fresh:
                rounds = fresh[2]
            elif clan_tag in cached_groups:
                rounds = json.loads(cached_groups[clan_tag]["war_tags_json"])
            else:
                rounds = []
            for round_tags in rounds:
                all_tags.update(round_tags)
        if len(all_tags) > MAX_WARS:
            _fail(400, "Too many CWL wars for one sync")
        # A confirmed missing war cannot supply its final Main details. Keep
        # this process-local cache bounded; a restart safely checks once again.
        missing_cache = app.setdefault("participation_missing_main_details", {})
        cache_key = (season_id, cycle)
        for key in list(missing_cache):
            if key[0] == season_id and key != cache_key:
                del missing_cache[key]
        if cache_key not in missing_cache and len(missing_cache) >= MAX_CLANS:
            del missing_cache[next(iter(missing_cache))]
        missing_details = missing_cache.setdefault(cache_key, set())
        missing_details.intersection_update(all_tags)
        to_fetch = []
        detail_retries = set()
        for war_tag in sorted(all_tags):
            cached = cached_fetches.get(war_tag)
            scanned = set(json.loads(cached["scanned_clans_json"])) if cached else set()
            if (
                cached
                and cached["ended"]
                and set(clans) <= scanned
                and war_tag in captured_scores
            ):
                if (not main_hosts.intersection(known_sides.get(war_tag, set()))
                        or war_tag in captured_details or war_tag in missing_details):
                    continue
                detail_retries.add(war_tag)
            to_fetch.append(war_tag)
        war_fetches = await _fetch_wars(app["providers"], to_fetch, diagnostics=fetch_diagnostics)
        missing_details.update(
            item['tag'] for item in fetch_diagnostics
            if item['phase'] == 'war' and item['tag'] in detail_retries
            and item['error_type'] == 'ProviderUnavailable'
            and isinstance(item['http_status'], int)
            and not isinstance(item['http_status'], bool) and item['http_status'] == 404
        )
        _log_war_months(war_fetches, cycle)
        detail_fetches = [item for item in war_fetches if item[0] in detail_retries]
        war_fetches = [item for item in war_fetches if item[0] not in detail_retries]
        for war_tag, war, _ in war_fetches:
            if isinstance(war, dict):
                tags = {side['tag'] for key in ('clan', 'opponent')
                        if isinstance((side := war.get(key)), dict)
                        and isinstance(side.get('tag'), str)}
                known_sides.setdefault(war_tag, set()).update(tags)
        mismatching_tags = {
            tag
            for tag, war, _ in war_fetches
            if war and not _month_matches(war.get("season"), cycle)
        }
        rejected_clans = {
            clan
            for clan, _, rounds, _, _ in groups_to_write
            if clan in inferred_clans
            and any(tag in mismatching_tags for row in rounds for tag in row)
        }
        groups_to_write = [
            row for row in groups_to_write if row[0] not in rejected_clans
        ]
        fresh_groups.difference_update(rejected_clans)
        war_fetches = [
            (
                (tag, None, "season_mismatch")
                if war and not _month_matches(war.get("season"), cycle)
                else (
                    (tag, None, "invalid_war_state")
                    if war is not None and _war_state(war.get("state")) is None
                    else (tag, war, error)
                )
            )
            for tag, war, error in war_fetches
        ]
        fresh_wars = set()
        wars_to_write = []
        for war_tag, war, error in war_fetches:
            if war is None:
                failures.append(error or "unavailable")
                record_failure(error or 'unavailable', war_tag=war_tag)
                continue
            for clan_tag in clans:
                side = _side_observation(war, clan_tag)
                if side is not None:
                    wars_to_write.append((war_tag, clan_tag, side))
        stamp = now()
        _: object
        active_war: object
        allowances: object
        attacks: object
        checked_at: object
        clan: object
        clan_tag: object
        complete: object
        current: object
        end: object
        error: object
        existing_identity: object
        group_rows: object
        group_tags: object
        identity: object
        latest: object
        league: object
        members: object
        old: object
        overall: object
        player_tag: object
        prior: object
        reason: object
        result: object
        rounds: object
        season: object
        side: object
        stars: object
        state: object
        status: object
        statuses: object
        updated: object
        values: object
        waiting_clans: object
        war: object
        war_rows: object
        war_tag: object
        warning: object
        def _sync_season_transaction_4(db):
            nonlocal _, clan, clan_tag, error, latest, league, members, reason, result, rounds, season, side, state, updated, war, war_tag
            season = db.execute(
                "SELECT status FROM seasons WHERE id=?", (season_id,)
            ).fetchone()
            latest = db.execute(
                "SELECT version FROM roster_publications "
                "WHERE withdrawn_at IS NULL AND season_id=? ORDER BY version DESC LIMIT 1",
                (season_id,),
            ).fetchone()
            current = settings_view(db, season_id)
            if (
                season is None
                or season["status"] != "draft"
                or (latest["version"] if latest else 0) != publication_version
                or working_accounts(db, season_id) != working_snapshot
                or current["cycle"] != cycle
                or current["enabled"] != settings["enabled"]
                or current["updated_at"] != settings["updated_at"]
            ):
                _fail(
                    409,
                    "Season, signup assignments, or sync month changed during refresh",
                )
            allowances = AllowanceStore(db, season_id, cycle)
            for clan_tag, state, rounds, members, league in groups_to_write:
                # A stale active group near season end must not capture a promoted
                # league. Require a matching live war whose end is still ahead.
                active_war = False
                group_tags = {tag for values in rounds for tag in values}
                for war_tag, war, _ in war_fetches:
                    if (
                        war_tag not in group_tags
                        or not war
                        or _war_state(war.get("state")) not in {"WAR", "PREPARATION"}
                    ):
                        continue
                    if not any(
                        isinstance(war.get(key), dict)
                        and war[key].get("tag") == clan_tag
                        for key in ("clan", "opponent")
                    ):
                        continue
                    try:
                        end = datetime.strptime(
                            war["end_time"], "%Y%m%dT%H%M%S.%fZ"
                        ).replace(tzinfo=timezone.utc)
                        active_war = active_war or end > datetime.now(timezone.utc)
                    except (KeyError, ValueError, TypeError):
                        pass
                if league and active_war:
                    allowances.capture_league(clan_tag, league, stamp)
                db.execute(
                    "INSERT INTO participation_group_observations("
                    "season_id,cycle,clan_tag,season,state,war_tags_json,members_json,observed_at"
                    ") VALUES (?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(season_id,cycle,clan_tag) DO UPDATE SET "
                    "season=excluded.season,state=excluded.state,"
                    "war_tags_json=excluded.war_tags_json,"
                    "members_json=excluded.members_json,observed_at=excluded.observed_at",
                    (
                        season_id,
                        cycle,
                        clan_tag,
                        cycle,
                        state,
                        json.dumps(rounds),
                        json.dumps(members),
                        stamp,
                    ),
                )
            capture_main_hosts = allowances.main_host_tags()
            for war_tag, war, _ in detail_fetches:
                if war is not None and _month_matches(war.get('season'), cycle):
                    allowances.capture_war_details(
                        war_tag, war, main_hosts=capture_main_hosts, require_saved_score=True)
            for war_tag, war, error in war_fetches:
                if war is None:
                    continue
                if _month_matches(war.get("season"), cycle):
                    allowances.capture_war(war_tag, war, main_hosts=capture_main_hosts)
                db.execute(
                    "INSERT INTO participation_war_fetches("
                    "season_id,cycle,war_tag,ended,scanned_clans_json,observed_at"
                    ") VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(season_id,cycle,war_tag) DO UPDATE SET "
                    "ended=excluded.ended,scanned_clans_json=excluded.scanned_clans_json,"
                    "observed_at=excluded.observed_at",
                    (
                        season_id,
                        cycle,
                        war_tag,
                        int(
                            _war_state(war.get("state")) == "ENDED"
                            and all(
                                isinstance(war.get(key), dict)
                                and isinstance(war[key].get("members"), list)
                                and bool(war[key]["members"])
                                and isinstance(war[key].get("tag"), str)
                                for key in ("clan", "opponent")
                            )
                        ),
                        json.dumps(clans),
                        stamp,
                    ),
                )
            for war_tag, clan_tag, side in wars_to_write:
                old = db.execute(
                    "SELECT ended FROM participation_war_observations "
                    "WHERE season_id=? AND cycle=? AND war_tag=? AND clan_tag=?",
                    (season_id, cycle, war_tag, clan_tag),
                ).fetchone()
                if old and old["ended"] and not side["ended"]:
                    failures.append("war_state_regression")
                    record_failure('war_state_regression', clan_tag=clan_tag, war_tag=war_tag)
                    continue
                fresh_wars.add((war_tag, clan_tag))
                db.execute(
                    "INSERT INTO participation_war_observations("
                    "season_id,cycle,war_tag,clan_tag,state,ended,attacks_json,observed_at"
                    ") VALUES (?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(season_id,cycle,war_tag,clan_tag) DO UPDATE SET "
                    "state=excluded.state,ended=excluded.ended,"
                    "attacks_json=excluded.attacks_json,observed_at=excluded.observed_at",
                    (
                        season_id,
                        cycle,
                        war_tag,
                        clan_tag,
                        side["state"],
                        int(side["ended"]),
                        json.dumps(side["members"], sort_keys=True),
                        stamp,
                    ),
                )
            waiting_clans = {
                clan
                for clan in waiting_candidates
                if _upcoming_cycle(cycle)
                and not _clan_month_evidence(db, season_id, cycle, clan)
            }
            for clan in sorted(waiting_candidates.keys() - waiting_clans - final_clans):
                reason = (
                    "season_older"
                    if waiting_candidates[clan] == "season_older"
                    else "unavailable"
                )
                failures.append(reason)
                record_failure(reason, clan_tag=clan)
            group_rows = _group_rows(db, season_id, cycle)
            war_rows = _war_rows(db, season_id, cycle)
            updated = 0
            statuses = set()
            for player_tag, identity in identities.items():
                prior = db.execute(
                    "SELECT * FROM participation_source_results "
                    "WHERE season_id=? AND cycle=? AND tag=?",
                    (season_id, cycle, player_tag),
                ).fetchone()
                identity_changed = (prior is not None
                                    and prior["roster_token"] != account_token(identity))
                if identity_changed:
                    prior = None  # Never retain another assignment's cached totals.
                final_saved = identity['assigned_clan_tag'] in final_clans
                if final_saved:
                    # Preserve matching complete evidence. A changed identity
                    # must be recalculated from this assignment's saved wars.
                    if prior is not None and prior['complete']:
                        db.execute(
                            "UPDATE participation_source_results SET warning='Final results saved' "
                            "WHERE season_id=? AND cycle=? AND tag=?",
                            (season_id, cycle, player_tag),
                        )
                        statuses.add('final_saved')
                        continue
                    if prior is None and not identity_changed:
                        statuses.add('partial')
                        continue
                values = _aggregate_for_account(
                    identity,
                    group_rows.get(identity["assigned_clan_tag"]),
                    war_rows,
                    fresh_groups,
                    fresh_wars,
                    prior,
                    cycle,
                    final_results_saved=final_saved,
                )
                if final_saved and values[3]:
                    values = (*values[:5], 'Final results saved')
                if identity["assigned_clan_tag"] in waiting_clans:
                    values = (
                        None,
                        None,
                        "waiting",
                        False,
                        stamp,
                        _waiting_message(cycle),
                    )
                attacks, stars, status, complete, checked_at, warning = values
                clan = identity['assigned_clan_tag']
                if (status == 'no_data' and clan not in inferred_clans
                        and _declaration_group_eligible(clan, group_rows.get(clan), war_rows,
                                                       fresh_groups, war_fetches, known_groups)):
                    from utils.cwl_declaration_misses import DeclarationMissStore
                    DeclarationMissStore(db).record(season_id, cycle, identity, stamp)

                statuses.add(status)
                if attacks is not None or stars is not None:
                    existing_identity = db.execute(
                        "SELECT 1 FROM participation_records WHERE season_id=? AND tag=?",
                        (season_id, player_tag),
                    ).fetchone()
                    if existing_identity is None:
                        db.execute(
                            "INSERT INTO participation_records("
                            "season_id,tag,recorded_publication_version,user_id,"
                            "player_name,town_hall,pool,assigned_clan_tag,assigned_clan_name,"
                            "attacks,stars,notes,revision,updated_by,updated_at,"
                            "attacks_override,stars_override"
                            ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                season_id,
                                player_tag,
                                publication_version,
                                identity["user_id"],
                                identity["player_name"],
                                identity["town_hall"],
                                identity["pool"],
                                identity["assigned_clan_tag"],
                                identity["assigned_clan_name"],
                                None,
                                None,
                                "",
                                0,
                                "sync",
                                stamp,
                                0,
                                0,
                            ),
                        )
                if complete:
                    db.execute(
                        "UPDATE participation_records SET pool=?,assigned_clan_tag=?,assigned_clan_name=?,player_name=?,town_hall=?,user_id=? "
                        "WHERE season_id=? AND tag=? AND updated_by='sync' AND attacks_override=0 AND stars_override=0",
                        (
                            identity["pool"],
                            identity["assigned_clan_tag"],
                            identity["assigned_clan_name"],
                            identity["player_name"],
                            identity["town_hall"],
                            identity["user_id"],
                            season_id,
                            player_tag,
                        ),
                    )
                if prior is None or (
                    prior["attacks"],
                    prior["stars"],
                    prior["status"],
                    prior["complete"],
                    prior["checked_at"],
                    prior["warning"],
                ) != (attacks, stars, status, int(complete), checked_at, warning):
                    updated += 1
                db.execute(
                    "INSERT INTO participation_source_results("
                    "season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token"
                    ") VALUES (?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(season_id,cycle,tag) DO UPDATE SET "
                    "attacks=excluded.attacks,stars=excluded.stars,status=excluded.status,"
                    "complete=excluded.complete,checked_at=excluded.checked_at,"
                    "warning=excluded.warning,roster_token=excluded.roster_token",
                    (
                        season_id,
                        cycle,
                        player_tag,
                        attacks,
                        stars,
                        status,
                        int(complete),
                        checked_at,
                        warning,
                        account_token(identity),
                    ),
                )
            if not clans:
                overall = "unassigned"
                warning = "No assigned hosting clans to query"
            elif waiting_clans and not failures:
                overall, warning = (
                    ("partial", None)
                    if fresh_groups
                    else ("waiting", _waiting_message(cycle))
                )
            elif any(
                error in {"season_mismatch", "season_older", "season_later"}
                for error in failures
            ):
                overall = "season_mismatch"
                warning = (
                    "Clash reports a later CWL month than the selected month"
                    if "season_later" in failures
                    else "Clash CWL month differs from the selected month"
                )
            elif failures or "stale" in statuses:
                overall = "stale" if group_rows else "unavailable"
                warning = "Some Clash CWL data could not be refreshed; cached results are marked stale"
            elif statuses and statuses <= {"complete", "final_saved"}:
                overall, warning = "complete", None
            elif "partial" in statuses or "no_data" in statuses:
                overall, warning = "partial", "CWL observations are incomplete"
            else:
                overall, warning = "preparation", "CWL wars have not all started"
            db.execute(
                "INSERT INTO participation_sync_settings("
                "season_id,cycle,enabled,status,warning,last_checked_at,last_success_at,"
                "updated_by,updated_at"
                ") VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(season_id) DO UPDATE SET "
                "status=excluded.status,warning=excluded.warning,"
                "last_checked_at=excluded.last_checked_at,"
                "last_success_at=COALESCE(excluded.last_success_at,participation_sync_settings.last_success_at)",
                (
                    season_id,
                    cycle,
                    int(current["enabled"]),
                    overall,
                    warning,
                    stamp,
                    (
                        stamp
                        if (fresh_groups or final_clans)
                        and clans
                        and (fresh_wars or not all_tags)
                        and (not failures)
                        else None
                    ),
                    "sync",
                    stamp,
                ),
            )
            result = settings_view(db, season_id)
        await store.run_tx(_sync_season_transaction_4)
        return {"sync": result, "updated_accounts": updated, "failures": failure_details}


def history_season_for_cycle(db, cycle):
    """Resolve existing months with the same settings precedence as Results."""
    matches = [row['id'] for row in db.execute('SELECT id,label FROM seasons')
               if row['label'] == cycle or settings_view(db, row['id'])['cycle'] == cycle]
    if len(matches) > 1:
        raise ValueError('Multiple existing seasons match this CWL month; reconcile before import')
    return matches[0] if matches else None


def bind_history_month(db, season_id, cycle, actor):
    """Bind an imported history month through the existing sync settings owner.

    Existing bindings must agree; importing history must never move live results.
    No capture worker is enabled for a newly created history month.
    """
    if not isinstance(cycle, str) or not _CYCLE.fullmatch(cycle):
        raise ValueError('Cycle must be YYYY-MM')
    prior = settings_view(db, season_id)
    if prior['cycle'] and prior['cycle'] != cycle:
        raise ValueError('Existing season has a different CWL month')
    if prior['cycle']:
        return
    db.execute(
        "INSERT INTO participation_sync_settings(season_id,cycle,enabled,status,updated_by,updated_at) "
        "VALUES (?,?,0,'never',?,?)", (season_id, cycle, actor, now()))


async def sync_settings(request):
    from .app import _fail, _json, _require, _season, _sid, _store

    session = _require(request, "editor")
    body = await _json(request)
    allowed = {"cycle", "enabled", "expected_updated_at"}
    if set(body) - allowed or not {"cycle", "enabled"} <= set(body):
        _fail(400, "The request is not complete. Refresh the page and try again.")
    cycle = body["cycle"]
    enabled = body["enabled"]
    if not isinstance(cycle, str) or not _CYCLE.fullmatch(cycle):
        _fail(400, "Cycle must be YYYY-MM")
    if type(enabled) is not bool:
        _fail(400, "Enabled must be a boolean")
    expected_updated_at = body.get("expected_updated_at")
    if (
        "expected_updated_at" in body
        and expected_updated_at is not None
        and not isinstance(expected_updated_at, str)
    ):
        _fail(400, "expected_updated_at must be a timestamp or null")
    sid = _sid(request)
    result: object
    def _sync_settings_transaction_1(db):
        nonlocal result
        season = _season(db, sid)
        if season["status"] != "draft":
            _fail(423, "Archived season is read-only")
        prior = settings_view(db, sid)
        if "expected_updated_at" in body and expected_updated_at != prior["updated_at"]:
            _fail(409, "The participation sync settings changed. Refresh before you save.")
        stamp = now()
        changed_cycle = prior["cycle"] != cycle
        db.execute(
            "INSERT INTO participation_sync_settings("
            "season_id,cycle,enabled,status,warning,last_checked_at,last_success_at,"
            "updated_by,updated_at"
            ") VALUES (?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(season_id) DO UPDATE SET "
            "cycle=excluded.cycle,enabled=excluded.enabled,"
            "status=CASE WHEN cycle<>excluded.cycle THEN 'never' ELSE status END,"
            "warning=CASE WHEN cycle<>excluded.cycle THEN NULL ELSE warning END,"
            "last_checked_at=CASE WHEN cycle<>excluded.cycle THEN NULL ELSE last_checked_at END,"
            "last_success_at=CASE WHEN cycle<>excluded.cycle THEN NULL ELSE last_success_at END,"
            "updated_by=excluded.updated_by,updated_at=excluded.updated_at",
            (
                sid,
                cycle,
                int(enabled),
                "never" if changed_cycle else prior["status"],
                None if changed_cycle else prior["warning"],
                None if changed_cycle else prior["last_checked_at"],
                None if changed_cycle else prior["last_success_at"],
                session["user_id"],
                stamp,
            ),
        )
        result = settings_view(db, sid)
    await _store(request).run_tx(_sync_settings_transaction_1)
    return web.json_response({"sync": result})


async def force_sync(request):
    from .app import _require, _sid

    _require(request, "editor")
    result = await sync_season(request.app, _sid(request), force=True)
    return web.json_response(result)


def _worker_http_status(error):
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(error, "status", None)
    return status if type(status) is int and 100 <= status <= 599 else None


async def _worker(app):
    try:
        while True:
            await asyncio.sleep(INTERVAL_SECONDS)
            season_ids: object
            def __worker_transaction_1(db):
                nonlocal season_ids
                season_ids = [
                    row["season_id"]
                    for row in db.execute(
                        "SELECT s.season_id FROM participation_sync_settings s "
                        "JOIN seasons x ON x.id=s.season_id "
                        "WHERE s.enabled=1 AND x.status='draft'"
                    ).fetchall()
                ]
            try:
                await app['store'].run_tx(__worker_transaction_1)
            except Exception as error:
                logging.getLogger(__name__).error(
                    "CWL result check season read failed error=%s http_status=%s",
                    type(error).__name__, _worker_http_status(error),
                )
                continue
            for season_id in season_ids:
                try:
                    await sync_season(app, season_id)
                except Exception as error:
                    logging.getLogger(__name__).warning(
                        "CWL result check failed season_id=%s error=%s http_status=%s",
                        season_id, type(error).__name__, _worker_http_status(error),
                    )
    except asyncio.CancelledError:
        raise


async def lifecycle(app):
    task = asyncio.create_task(_worker(app), name="cwl-participation-sync")
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as error:
            logging.getLogger(__name__).error(
                "CWL result check cleanup found ended task error=%s http_status=%s",
                type(error).__name__, _worker_http_status(error),
            )


def routes():
    from .app import API

    return [
        web.post(
            API + "/seasons/{season_id}/participation/sync-settings", sync_settings
        ),
        web.post(API + "/seasons/{season_id}/participation/sync", force_sync),
    ]
