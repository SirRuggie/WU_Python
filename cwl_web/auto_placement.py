"""Deterministic roster placement over saved accounts and supplied league metadata."""

def auto_plan(accounts, clans, pool=None, leaders=None, excluded_clan_tags=(), leagues=None):
    counts = {clan["tag"]: clan["assigned_count"] for clan in clans}
    totals = {clan["tag"]: 0 for clan in clans}
    presence = {}
    original_clans = {}
    for account in accounts:
        destination = account["assigned_clan_tag"]
        if destination in totals and account["effective_weight"] is not None:
            totals[destination] += account["effective_weight"]
        if destination:
            key = (account["user_id"], account["pool"])
            member = presence.setdefault(key, {})
            locked, assigned = member.get(destination, (0, 0))
            member[destination] = (locked + bool(account["kept"]), assigned + 1)
            original_clans.setdefault(key, set()).add(destination)

    def eligible(account, clan):
        weight = account["effective_weight"]
        return (not clan["archived"] and clan["tag"] not in excluded_clan_tags and clan["pool"] == account["pool"]
                and clan["capacity"] in (15, 30)
                and (clan["min_weight"] is None or (weight is not None and weight >= clan["min_weight"]))
                and (clan["max_weight"] is None or (weight is not None and weight <= clan["max_weight"])))

    candidates = sorted((a for a in accounts if not a.get("roster_filler")
                         and a["assigned_clan_tag"] is None
                         and (pool is None or a["pool"] == pool)),
                        key=lambda a: (-(a["effective_weight"] or 0), a["tag"]))
    placements, unassigned, groups = [], [], {}
    no_weight = []
    by_clan = {clan["tag"]: clan for clan in clans}
    leader_notes = []
    for account in accounts:
        host = by_clan.get((leaders or {}).get(account["tag"]))
        if (host and not host["archived"] and host["tag"] not in excluded_clan_tags and host["capacity"] in (15, 30)
                and host["pool"] == account["pool"]
                and (pool is None or account["pool"] == pool)
                and ((account["assigned_clan_tag"] is not None
                      and account["assigned_clan_tag"] != host["tag"])
                     or (account["kept"] and account["assigned_clan_tag"] is None))):
            leader_notes.append({"tag": account["tag"], "leader_clan_tag": host["tag"],
                                 "assigned_clan_tag": account["assigned_clan_tag"]})
    for account in candidates:
        host = by_clan.get((leaders or {}).get(account["tag"]))
        if (not account["kept"] and host and not host["archived"] and host["tag"] not in excluded_clan_tags
                and host["pool"] == account["pool"] and host["capacity"] in (15, 30)):
            destination = host["tag"]
            if counts[destination] >= host["capacity"]:
                unassigned.append({"tag": account["tag"], "reason": "leader_clan_full"})
            else:
                counts[destination] += 1
                if account["effective_weight"] is not None:
                    totals[destination] += account["effective_weight"]
                member = presence.setdefault((account["user_id"], account["pool"]), {})
                locked, assigned = member.get(destination, (0, 0))
                member[destination] = (locked + 1, assigned + 1)
                placements.append({"tag": account["tag"], "assigned_clan_tag": destination, "leader": True})
            continue
        reason = None
        if account["kept"]:
            reason = "kept"
        elif account["manual_weight"] is None and account["source_status"] == "unavailable":
            reason = "source_unavailable"
        elif account["effective_weight"] is None:
            reason = "missing_weight"
        elif not any(eligible(account, clan) for clan in clans):
            reason = "no_eligible_rule"
        if account["pool"] == "main" and reason in ("missing_weight", "source_unavailable"):
            no_weight.append((account, reason))
        elif reason:
            unassigned.append({"tag": account["tag"], "reason": reason})
        else:
            groups.setdefault((account["user_id"], account["pool"]), []).append(account)

    def place(account, clan):
        destination = clan["tag"]
        counts[destination] += 1
        if account["effective_weight"] is not None:
            totals[destination] += account["effective_weight"]
        member = presence.setdefault((account["user_id"], account["pool"]), {})
        locked, assigned = member.get(destination, (0, 0))
        member[destination] = (locked, assigned + 1)
        placements.append({"tag": account["tag"], "assigned_clan_tag": destination})

    def grouped_pass(selected, final):
        ordered = sorted(groups.items(), key=lambda item: (
            -max(a["effective_weight"] for a in item[1]), min(a["tag"] for a in item[1])))
        for key, group in ordered:
            member = presence.setdefault(key, {})
            if not final and any(tag in ranked_any for tag in member):
                continue

            def rank(clan, fit=None):
                destination = clan["tag"]
                locked, assigned = member.get(destination, (0, 0))
                return (-locked, -assigned, *((-fit,) if fit is not None else ()),
                        counts[destination], totals[destination], destination)

            whole = [clan for clan in selected if clan["capacity"] in (15, 30)
                     and clan["capacity"] - counts[clan["tag"]] >= len(group)
                     and all(eligible(account, clan) for account in group)]
            if whole:
                chosen = min(whole, key=rank)
                for account in group:
                    place(account, chosen)
                group.clear()
                continue
            remaining = list(group)
            while remaining:
                fits = []
                for clan in selected:
                    if clan["capacity"] not in (15, 30):
                        continue
                    room = max(0, clan["capacity"] - counts[clan["tag"]])
                    fitting = [account for account in remaining if eligible(account, clan)][:room]
                    if fitting:
                        fits.append((clan, fitting))
                if not fits:
                    if final:
                        unassigned.extend({"tag": account["tag"], "reason": "full"} for account in remaining)
                    break
                chosen, fitting = min(fits, key=lambda item: rank(item[0], len(item[1])))
                for account in fitting:
                    place(account, chosen)
                    remaining.remove(account)
            group[:] = remaining
        for key in list(groups):
            if not groups[key]:
                groups.pop(key)

    leagues = leagues or {}
    unranked = [clan for clan in clans if str(leagues.get(clan["tag"], "")).casefold() == "unranked"
                and not clan["archived"] and clan["tag"] not in excluded_clan_tags
                and clan["capacity"] in (15, 30) and clan["pool"] in ("main", "lazy")
                and (pool is None or clan["pool"] == pool)]
    ranked_ranges = [clan for clan in clans if clan not in unranked
                     and (clan["min_weight"] is not None or clan["max_weight"] is not None)]
    ranked_any = {clan["tag"] for clan in clans if clan not in unranked
                  and clan["min_weight"] is None and clan["max_weight"] is None}
    for index, clan in enumerate(unranked):
        reserved_later = set()
        pending = sorted((account for group in groups.values() for account in group),
                         key=lambda account: (-account["effective_weight"], account["tag"]))
        for later in unranked[index + 1:]:
            if later["min_weight"] is None:
                continue
            room = max(0, later["capacity"] - counts[later["tag"]])
            anchored_later = [account for account in pending
                              if account["tag"] not in reserved_later and eligible(account, later)
                              and later["tag"] in presence.get((account["user_id"], account["pool"]), {})]
            reserved_later.update(account["tag"] for account in anchored_later[:room])

        remaining = sorted((account for group in groups.values() for account in group
                            if eligible(account, clan)),
                           key=lambda account: (-account["effective_weight"], account["tag"]))
        if clan["min_weight"] is not None:
            anchored = [account for account in remaining
                        if clan["tag"] in presence.get((account["user_id"], account["pool"]), {})]
        else:
            anchored = []
        anchored_tags = {account["tag"] for account in anchored}
        ordered = anchored + [account for account in remaining if account["tag"] not in anchored_tags]
        while ordered and counts[clan["tag"]] < clan["capacity"]:
            account = ordered.pop(0)
            if account["tag"] in reserved_later:
                continue
            key = (account["user_id"], account["pool"])
            if account not in groups.get(key, []):
                continue
            place(account, clan)
            groups[key].remove(account)
            if clan["min_weight"] is not None and account["tag"] not in anchored_tags:
                siblings = [other for other in ordered
                            if other["user_id"] == account["user_id"] and other["pool"] == account["pool"]]
                ordered = siblings + [other for other in ordered if other not in siblings]
        for key in list(groups):
            if not groups[key]:
                groups.pop(key)
    grouped_pass(ranked_ranges, False)
    grouped_pass(clans, True)

    unranked_order = {clan["tag"]: index for index, clan in enumerate(unranked)}
    retained_weights = sorted(
        (item for item in no_weight if item[0]["effective_weight"] is not None),
        key=lambda item: (-item[0]["effective_weight"], item[0]["tag"]))
    missing_weights = sorted(
        (item for item in no_weight if item[0]["effective_weight"] is None),
        key=lambda item: (-(item[0].get("town_hall") or 0), item[0]["tag"]))
    for pending_no_weight in (retained_weights, missing_weights):
        while pending_no_weight:
            account, missing_reason = pending_no_weight.pop(0)
            key = (account["user_id"], account["pool"])
            siblings = [item for item in pending_no_weight
                        if (item[0]["user_id"], item[0]["pool"]) == key]
            allowed = [clan for clan in clans if eligible(account, clan)
                       and clan["min_weight"] is None and clan["max_weight"] is None]
            available = [clan for clan in allowed if counts[clan["tag"]] < clan["capacity"]]
            if not available:
                unassigned.append({"tag": account["tag"],
                                   "reason": "full" if allowed else missing_reason})
                continue
            member = presence.setdefault(key, {})

            def no_weight_rank(clan):
                destination = clan["tag"]
                locked, assigned = member.get(destination, (0, 0))
                room = clan["capacity"] - counts[destination]
                return (-locked, -assigned, room < len(siblings) + 1,
                        unranked_order.get(destination, len(unranked_order)),
                        counts[destination], totals[destination], destination)

            chosen = min(available, key=no_weight_rank)
            place(account, chosen)
            pending_no_weight = siblings + [item for item in pending_no_weight if item not in siblings]

    by_tag = {a["tag"]: a for a in accounts}
    by_clan = {clan["tag"]: clan for clan in clans}
    split = []
    deferred_main_tags = {account["tag"] for account, _reason in no_weight}
    for placement in placements:
        account = by_tag[placement["tag"]]
        key = (account["user_id"], account["pool"])
        others = set(presence[key]) - {placement["assigned_clan_tag"]}
        if not others:
            continue
        weight = account["effective_weight"]
        if placement.get("leader"):
            continue
        if len(original_clans.get(key, ())) > 1:
            reason = "locked_split"
        elif any(
            (by_clan[c]["min_weight"] is not None
             and (weight is None or account["tag"] in deferred_main_tags
                  or weight < by_clan[c]["min_weight"]))
            or (by_clan[c]["max_weight"] is not None
                and (weight is None or account["tag"] in deferred_main_tags
                     or weight > by_clan[c]["max_weight"]))
            for c in others if c in by_clan
        ):
            reason = "weight_rule"
        else:
            reason = "full"
        split.append({"tag": account["tag"], "reason": reason})
    candidate_order = {account["tag"]: index for index, account in enumerate(candidates)}
    unassigned.sort(key=lambda item: candidate_order[item["tag"]])
    result = (placements, unassigned, sorted(split, key=lambda item: item["tag"]))
    return result if leaders is None else (*result, leader_notes)
