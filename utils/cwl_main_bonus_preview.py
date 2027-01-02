"""Pure December preview of the Main rules approved for January 2027."""

import math
from decimal import Decimal

from utils.cwl_bonus_raffle import eligibility


LABEL = 'Preview · new rules from January 2027'
MINIMUM_REQUIRED = 'Enter a minimum attacks number above to see the result.'


def _failure(code, message, **details):
    return {'code': code, 'message': message, **details}


def _position(value, size):
    return type(value) is int and 1 <= value <= size


def _score(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100


def _complete_lineup(side, size):
    members = side.get('members')
    if type(size) is not int or size not in (15, 30) or not isinstance(members, list) or len(members) != size:
        return False
    if any(not isinstance(row, dict) for row in members):
        return False
    tags = [row.get('tag') for row in members]
    positions = [row.get('map_position') for row in members]
    return (all(isinstance(tag, str) for tag in tags) and len(set(tags)) == size
            and all(_position(value, size) for value in positions)
            and len(set(positions)) == size)


def _distinct(values):
    result = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _account(account, minimum, clan_tag, war_tags, wars, observations,
             war_numbers, unavailable_tags, missing_rounds, *, remaining_wars=None, allow_missing_attacks=False):
    failures, reasons = [], []
    unknown_attack_wars = set(missing_rounds)
    # Real December awards do not exclude a hypothetical January-rule candidate.
    reason = eligibility({**account, 'already_confirmed_this_cycle': False}, minimum)
    no_show = bool(account.get('source_no_show'))
    if no_show:
        failures.append(_failure('existing_rule', 'Did not join the CWL clan'))
    elif not account.get('in_current_roster') or account.get('roster_changed'):
        reasons.append(_failure('roster_changed', 'Roster changed after results were captured'))
    elif reason not in (None, 'Below the minimum attacks', 'Set the minimum attacks',
                        'Results are not complete', 'Attack total is not available'):
        failures.append(_failure('existing_rule', reason))
    stars, destruction, attack_count = 0, Decimal('0'), 0
    evidence_complete = True
    for number in missing_rounds:
        reasons.append(_failure('missing_war', f'War {number} results were not captured', war_number=number))
    for war_tag in war_tags:
        number = war_numbers.get(war_tag)
        if number is None:
            reasons.append(_failure('missing_round_number',
                                    f'Saved war {war_tag} has no unique CWL round',
                                    war_tag=war_tag))
            evidence_complete = False
            continue
        details = {'war_tag': war_tag, 'war_number': number}
        old = observations.get(war_tag, {})
        observed_members = old.get('members', {})
        observed_member = observed_members.get(account['tag']) if isinstance(observed_members, dict) else None
        observed_attacks = observed_member.get('attacks') if isinstance(observed_member, dict) else None
        observed_stars = observed_member.get('stars') if isinstance(observed_member, dict) else None
        observed_total_known = bool(old.get('ended') and type(observed_attacks) is int
                                    and 0 <= observed_attacks <= 1 and type(observed_stars) is int
                                    and 0 <= observed_stars <= observed_attacks * 3)
        if observed_total_known:
            unknown_attack_wars.discard(number)
        war = wars.get(war_tag)
        side = next((war[key] for key in ('clan', 'opponent')
                     if war and isinstance(war.get(key), dict) and war[key].get('tag') == clan_tag), None)
        if side is None:
            if not observed_total_known:
                unknown_attack_wars.add(number)
            if old.get('ended') and isinstance(observed_member, dict) and observed_member.get('attacks') == 0:
                failures.append(_failure('missed_attack', 'Missed attack', **details))
            message = (f'War {number} data no longer available from Clash' if war_tag in unavailable_tags
                       else f'War {number} results were not captured')
            reasons.append(_failure('war_unavailable' if war_tag in unavailable_tags else 'missing_war', message, **details))
            evidence_complete = False
            continue
        size = war.get('team_size')
        members = side.get('members') if isinstance(side.get('members'), list) else []
        member_rows = [row for row in members if isinstance(row, dict) and row.get('tag') == account['tag']]
        if not member_rows:
            # Only a full lineup can prove a bench rather than a missing row.
            if not _complete_lineup(side, size):
                if not observed_total_known:
                    unknown_attack_wars.add(number)
                reasons.append(_failure('lineup_incomplete', f'War {number} lineup data is incomplete', **details))
                evidence_complete = False
            continue
        if len(member_rows) != 1:
            if not observed_total_known:
                unknown_attack_wars.add(number)
            reasons.append(_failure('lineup_incomplete', f'War {number} lineup data is incomplete', **details))
            evidence_complete = False
            continue
        member = member_rows[0]
        attacks = member.get('attacks')
        if not isinstance(attacks, list):
            if not observed_total_known:
                unknown_attack_wars.add(number)
            reasons.append(_failure('attack_data_incomplete', f'War {number} attack data is incomplete', **details))
            evidence_complete = False
            continue
        if not attacks:
            failures.append(_failure('missed_attack', 'Missed attack', **details))
        own_position = member.get('map_position')
        for attack in attacks:
            attack_count += 1
            if not isinstance(attack, dict):
                reasons.append(_failure('attack_data_incomplete', f'War {number} attack data is incomplete', **details))
                evidence_complete = False
                continue
            attack_stars = attack.get('stars')
            attack_destruction = attack.get('destruction_percentage')
            defender_position = attack.get('defender_map_position')
            if type(attack_stars) is not int or not 0 <= attack_stars <= 3:
                reasons.append(_failure('attack_data_incomplete', f'War {number} attack stars were not captured', **details))
                evidence_complete = False
            else:
                stars += attack_stars
            if not _score(attack_destruction):
                reasons.append(_failure('attack_data_incomplete', f'War {number} destruction percentage was not captured', **details))
                evidence_complete = False
            else:
                destruction += Decimal(str(attack_destruction))
            if (type(size) is not int or not _position(own_position, size)
                    or not _position(defender_position, size) or not attack.get('defender_tag')):
                reasons.append(_failure('lineup_incomplete', f'War {number} lineup or defender position data is incomplete', **details))
                evidence_complete = False
            elif abs(own_position - defender_position) > 3:
                failures.append(_failure(
                    'out_of_range', f'Out of range: #{own_position} attacked #{defender_position}',
                    **details, attacker_position=own_position, defender_position=defender_position,
                ))
    possible_extra = len(unknown_attack_wars) if allow_missing_attacks else 0
    if (type(minimum) is int and type(account.get('attacks')) is int
            and account['attacks'] + (remaining_wars or 0) + possible_extra < minimum):
        failures.append(_failure('below_minimum', f'Below minimum: {account["attacks"]} of {minimum} attacks'))
    if evidence_complete and not missing_rounds and remaining_wars is None:
        if attack_count != account.get('attacks') or stars != account.get('stars'):
            saved_attacks = account.get('attacks')
            saved_stars = account.get('stars')
            reasons.append(_failure(
                'totals_changed',
                f'Attack/star totals differ: captured {attack_count} attacks and {stars} stars; '
                f'saved {saved_attacks if saved_attacks is not None else "unknown"} attacks and '
                f'{saved_stars if saved_stars is not None else "unknown"} stars',
                captured_attacks=attack_count, captured_stars=stars,
                saved_attacks=saved_attacks, saved_stars=saved_stars,
            ))
        elif not account.get('source_complete') or account.get('source_status') not in ('complete', 'stale', 'historical'):
            reasons.append(_failure('saved_results_incomplete', 'Saved participation results are incomplete; check Clash again'))
    reasons = [] if no_show else _distinct(reasons)
    failures = _distinct(failures)
    return {
        'tag': account['tag'], 'player_name': account.get('player_name') or account['tag'],
        'attacks': account.get('attacks'), 'stars': account.get('stars'),
        'destruction': destruction if evidence_complete and not missing_rounds else None,
        'eligible': not failures and not reasons and minimum is not None,
        'failures': failures, 'reasons': reasons,
    }


def saved_round_outcome_evidence(rounds, own_tags, ended_tags, fetched_ended):
    """Select own saved sides; scan scope never proves a clan played a war."""
    numbers, missing, completed = {}, [], 0
    total = len(rounds) if len(rounds) in (5, 7) else 7
    for number, tags in enumerate(rounds, 1):
        real = {tag for tag in tags if tag != '#0'}
        own = real.intersection(own_tags)
        if own:
            ended = own.intersection(ended_tags)
            numbers.update({tag: number for tag in ended})
            completed += bool(ended) and ended == own
        elif real and all(fetched_ended.get(tag) is True for tag in real):
            missing.append(number)
            completed += 1
    return numbers, missing, completed, total


def main_outcome(account, *, completed_wars, total_wars=7, in_progress=False):
    """Present shared rule evidence independently from draw reservations."""
    failures = account['failures']
    reasons = account['reasons']
    state = ('does_not_meet_rule' if failures else 'missing' if reasons else
             'in_progress' if in_progress else
             'meets_rule' if account['eligible'] else 'missing')
    progress = main_progress(completed_wars=completed_wars, total_wars=total_wars)
    return {'state': state, 'failures': failures, 'reasons': reasons,
            **progress, 'progress_label': progress['progress_label'] if in_progress else ''}


def main_progress(*, completed_wars, total_wars=7):
    """Describe the clan's schedule independently of individual rule results."""
    label = ('Before the first war' if not completed_wars else
             f'CWL in progress · War {min(completed_wars + 1, total_wars)} of {total_wars}')
    return {'completed_wars': completed_wars, 'total_wars': total_wars,
            'progress_label': label}


def _public_account(account):
    destruction = account['destruction']
    return {**account, 'destruction': float(destruction) if destruction is not None else None}


def preview_main_rules(*, season_id, view, clan_tag, war_tags, wars, observations,
                       expected_wars, unavailable_wars, war_numbers=None, missing_rounds=None):
    """Evaluate in memory; never draw, mutate a snapshot, or create cooldowns."""
    clan = next((row for row in view['clans'] if row['tag'] == clan_tag), {})
    minimum = view['policies']['main']
    allowance = view.get('allowances', {}).get(clan_tag, {})
    bonus_count = allowance.get('total') if allowance.get('status') == 'ready' else clan.get('slots')
    source = 'automatic' if allowance.get('status') == 'ready' else 'staff'
    if type(bonus_count) is not int or not 0 <= bonus_count <= 50:
        bonus_count, source = None, 'unavailable'
    if war_numbers is None:
        war_numbers = {tag: number for number, tag in enumerate(war_tags, 1)}
    if missing_rounds is None:
        missing_rounds = list(range(len(war_tags) + 1, expected_wars + 1)) if expected_wars in (5, 7) else []
    unavailable_tags = {row['war_tag'] for row in unavailable_wars}
    accounts = [_account(account, minimum, clan_tag, war_tags, wars, observations,
                         war_numbers, unavailable_tags, missing_rounds)
                for account in view['accounts']
                if account['pool'] == 'main' and account['assigned_clan_tag'] == clan_tag]
    accounts.sort(key=lambda row: (row['player_name'].casefold(), row['tag']))
    blocks = []
    main_accounts = [row for row in view['accounts'] if row['pool'] == 'main']
    main_tags = [row['tag'] for row in main_accounts]
    if len(main_tags) != len(set(main_tags)):
        blocks.append('A Main account has conflicting clan assignments. Reconcile the roster before previewing')
    if any(row.get('manual_candidate') for row in main_accounts):
        blocks.append('Main preview uses current signup assignments only')
    if expected_wars not in (5, 7):
        blocks.append('The final CWL round list was not captured. Check Clash now.')
    if minimum is None:
        blocks.append(MINIMUM_REQUIRED)
    if bonus_count is None:
        blocks.append('Bonus count is unavailable. Confirm the total shown in Clash in the existing bonus settings.')
    if not accounts:
        blocks.append('No current Main signups assigned to this clan')
    incomplete = [row for row in accounts if row['reasons']]
    ranked = sorted((row for row in accounts if row['eligible']),
                    key=lambda row: (-row['stars'], -row['destruction'], row['tag']))
    top, ties, pool = [], [], []
    if not blocks:
        open_spots = min(3, bonus_count)
        index = 0
        while index < len(ranked) and len(top) < open_spots:
            first = ranked[index]
            group = []
            while index < len(ranked) and (ranked[index]['stars'], ranked[index]['destruction']) == (first['stars'], first['destruction']):
                group.append(ranked[index])
                index += 1
            spots = open_spots - len(top)
            if len(group) > spots:
                ties.append({'spots': spots, 'accounts': group})
                break
            first_rank = len(top) + 1
            top.extend({**row, 'rank': first_rank + number} for number, row in enumerate(group))
        if not ties and bonus_count > 3:
            winners = {row['tag'] for row in top}
            pool = [row for row in ranked if row['tag'] not in winners]
    sync = view.get('preview_sync_status', view.get('sync')) or {}
    warning = sync.get('warning')
    refresh_warning = (warning if isinstance(warning, str) and warning
                       and (sync.get('status') in ('unavailable', 'season_mismatch', 'partial')
                            or 'could not' in warning.lower() or 'failed' in warning.lower()) else None)
    return {
        'season_id': season_id, 'cycle': '2026-12', 'clan_tag': clan_tag,
        'clan_name': clan.get('name') or clan_tag, 'label': LABEL,
        'minimum': minimum, 'bonus_count': bonus_count, 'bonus_count_source': source,
        'complete': not blocks and not incomplete, 'partial': bool(incomplete),
        'top_three': [_public_account(row) for row in top],
        'top_ties': [{'spots': tie['spots'], 'accounts': [_public_account(row) for row in tie['accounts']]}
                     for tie in ties],
        'draw_pool': [_public_account(row) for row in pool],
        'failed_accounts': [_public_account(row) for row in accounts if row['failures']],
        'incomplete_accounts': [_public_account(row) for row in incomplete],
        'unavailable_wars': unavailable_wars, 'blocking_reasons': blocks,
        'refresh_warning': refresh_warning,
    }
