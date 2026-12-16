"""Pure December preview of the Main rules approved for January 2027."""

import math
from decimal import Decimal

from utils.cwl_bonus_raffle import eligibility


LABEL = 'Preview · new rules from January 2027'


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


def _account(account, minimum, clan_tag, war_tags, wars, observations):
    failures = []
    # December is a retrospective hypothetical. Real recorded awards do not
    # exclude a player from the January-rule comparison.
    reason = eligibility({**account, 'already_confirmed_this_cycle': False}, minimum)
    if account.get('source_no_show'):
        reason = 'Did not join the CWL clan'
    if reason and reason != 'Below the minimum attacks':
        failures.append(_failure('existing_rule', reason))
    finally_excluded = account.get('source_no_show')
    stars, destruction, attack_count = 0, Decimal('0'), 0
    complete = True
    for war_tag in war_tags:
        war = wars.get(war_tag)
        side = next((war[key] for key in ('clan', 'opponent')
                     if war and isinstance(war.get(key), dict) and war[key].get('tag') == clan_tag), None)
        if side is None:
            # Older capture retained lineup presence and attack counts only.
            # It can prove a miss or bench, but cannot prove attack range.
            old = observations.get(war_tag, {})
            members = old.get('members', {})
            member = members.get(account['tag'])
            if old.get('ended') and member is not None and member.get('attacks') == 0:
                failures.append(_failure('missed_attack', 'Missed attack', war_tag=war_tag))
            complete = False
            continue
        size = war.get('team_size')
        if not _complete_lineup(side, size):
            complete = False
        members = side.get('members') if isinstance(side.get('members'), list) else []
        member = next((row for row in members if isinstance(row, dict) and row.get('tag') == account['tag']), None)
        if member is None:
            continue
        attacks = member.get('attacks')
        if not isinstance(attacks, list):
            complete = False
            continue
        if not attacks:
            failures.append(_failure('missed_attack', 'Missed attack', war_tag=war_tag))
        own_position = member.get('map_position')
        for attack in attacks:
            attack_count += 1
            attack_stars = attack.get('stars')
            attack_destruction = attack.get('destruction_percentage')
            defender_position = attack.get('defender_map_position')
            if type(attack_stars) is not int or not 0 <= attack_stars <= 3:
                complete = False
            else:
                stars += attack_stars
            if not _score(attack_destruction):
                complete = False
            else:
                destruction += Decimal(str(attack_destruction))
            if (type(size) is not int or not _position(own_position, size)
                    or not _position(defender_position, size) or not attack.get('defender_tag')):
                complete = False
            elif abs(own_position - defender_position) > 3:
                failures.append(_failure(
                    'out_of_range', f'Out of range: #{own_position} attacked #{defender_position}',
                    war_tag=war_tag, attacker_position=own_position,
                    defender_position=defender_position,
                ))
    if type(minimum) is int and type(account.get('attacks')) is int and account['attacks'] < minimum:
        # Keep this visible even when incomplete upstream evidence is the first
        # existing-rule failure.
        failures.append(_failure('below_minimum', f'Below minimum: {account["attacks"]} of {minimum} attacks'))
    if complete and (attack_count != account.get('attacks') or stars != account.get('stars')):
        complete = False
    if not complete and not finally_excluded and not any(failure['message'] == 'Results are not complete' for failure in failures):
        failures.append(_failure('incomplete_results', 'Results are not complete'))
    # A single reason can be supplied by both the current eligibility policy and
    # the detailed preview checks. Preserve each distinct diagnostic once.
    unique = []
    for failure in failures:
        if failure not in unique:
            unique.append(failure)
    return {
        'tag': account['tag'], 'player_name': account.get('player_name') or account['tag'],
        'attacks': account.get('attacks'), 'stars': account.get('stars'),
        'destruction': destruction if complete else None,
        'eligible': not unique, 'failures': unique,
    }


def _public_account(account):
    destruction = account['destruction']
    return {**account, 'destruction': float(destruction) if destruction is not None else None}


def preview_main_rules(*, season_id, view, clan_tag, war_tags, wars, observations,
                       expected_wars, unavailable_wars):
    """Evaluate in memory; never draw, mutate a snapshot, or create cooldowns."""
    clan = next((row for row in view['clans'] if row['tag'] == clan_tag), {})
    minimum = view['policies']['main']
    allowance = view.get('allowances', {}).get(clan_tag, {})
    bonus_count = allowance.get('total') if allowance.get('status') == 'ready' else clan.get('slots')
    source = 'automatic' if allowance.get('status') == 'ready' else 'staff'
    if type(bonus_count) is not int or not 0 <= bonus_count <= 50:
        bonus_count, source = None, 'unavailable'
    accounts = [_account(account, minimum, clan_tag, war_tags, wars, observations)
                for account in view['accounts']
                if account['pool'] == 'main' and account['assigned_clan_tag'] == clan_tag]
    accounts.sort(key=lambda row: (row['player_name'].casefold(), row['tag']))
    blocks = []
    # Current roster assignments have one season/tag owner. Refuse an
    # inconsistent view so separate clan requests cannot award a tag twice.
    main_accounts = [row for row in view['accounts'] if row['pool'] == 'main']
    main_tags = [row['tag'] for row in main_accounts]
    if len(main_tags) != len(set(main_tags)):
        blocks.append('A Main account has conflicting clan assignments. Reconcile the roster before previewing')
    if any(row.get('manual_candidate') for row in main_accounts):
        blocks.append('Main preview uses current signup assignments only')
    if expected_wars not in (5, 7) or len(war_tags) != expected_wars:
        blocks.append('Results are not complete: final war evidence is missing')
    if minimum is None:
        blocks.append('Set the minimum attacks')
    if bonus_count is None:
        blocks.append('Bonus count is unavailable. Confirm the total shown in Clash in the existing bonus settings.')
    if not accounts:
        blocks.append('No current Main signups assigned to this clan')
    if any(any(f['code'] == 'incomplete_results' or f['message'].startswith('Roster changed')
               or f['message'] == 'Results are not complete' for f in account['failures'])
           for account in accounts):
        blocks.append('Resolve incomplete or changed account results before ranking')
    complete = not blocks
    ranked = sorted((row for row in accounts if row['eligible']),
                    key=lambda row: (-row['stars'], -row['destruction'], row['tag']))
    top, ties, pool = [], [], []
    if complete:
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
        # Only a resolved Top 3 can define the exact remaining draw pool.
        # For a boundary tie the UI lists the candidates pending the real draw.
        if not ties and bonus_count > 3:
            winners = {row['tag'] for row in top}
            pool = [row for row in ranked if row['tag'] not in winners]
    return {
        'season_id': season_id, 'cycle': '2026-12', 'clan_tag': clan_tag,
        'clan_name': clan.get('name') or clan_tag, 'label': LABEL,
        'minimum': minimum, 'bonus_count': bonus_count, 'bonus_count_source': source,
        'complete': complete, 'top_three': [_public_account(row) for row in top],
        'top_ties': [{'spots': tie['spots'], 'accounts': [_public_account(row) for row in tie['accounts']]}
                     for tie in ties],
        'draw_pool': [_public_account(row) for row in pool],
        'failed_accounts': [_public_account(row) for row in accounts if not row['eligible']],
        'unavailable_wars': unavailable_wars, 'blocking_reasons': blocks,
    }
