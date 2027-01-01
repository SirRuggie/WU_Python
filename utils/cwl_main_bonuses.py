"""January Main CWL bonus selection using captured league-war evidence."""

from itertools import groupby
import secrets
import re

from utils.cwl_bonus_raffle import draw_accounts, safe_text


MAIN_DRAW_TICKETS = 5
MAIN_DRAW_REDUCTION_MONTHS = 2


def applies(cycle):
    from datetime import datetime
    try:
        return datetime.strptime(cycle, '%Y-%m').strftime('%Y-%m') == cycle and cycle >= '2027-01'
    except (ValueError, TypeError):
        return False


def _legacy_selection(accounts, count, *, resolve=False):
    """Reserve Top spots before drawing, resolving boundary ties only when saved."""
    ranked = sorted(accounts, key=lambda row: (-row['stars'], -row['destruction'], row['tag']))
    top, ties = [], []
    rng = secrets.SystemRandom()
    assigned = 0
    for _, rows in groupby(ranked, key=lambda row: (row['stars'], row['destruction'])):
        group = list(rows)
        spots = min(3, count) - assigned
        if spots <= 0:
            break
        taken = min(len(group), spots)
        if len(group) > 1:
            ties.append({'spots': taken, 'accounts': group, 'first_rank': assigned + 1})
            if not resolve:
                assigned += taken
                if len(group) > spots:
                    return top, ties, []
                continue
            chosen = rng.sample(group, taken)
            ties[-1]['winners'] = [row['tag'] for row in chosen]
        else:
            chosen = group
        first_rank = assigned + 1
        top.extend({**row, 'rank': first_rank + index, 'award_type': 'top'}
                   for index, row in enumerate(chosen))
        assigned += taken
    selected = {row['tag'] for row in top}
    if not resolve:
        selected.update(row['tag'] for tie in ties if len(tie['accounts']) == tie['spots'] for row in tie['accounts'])
    pool = [row for row in ranked if row['tag'] not in selected
            and not row.get('main_cooldown', {}).get('three_cycle_cooldown')]
    if not resolve:
        return top, ties, pool if count > 3 else []
    remaining = max(0, count - len(top))
    winners = rng.sample(pool, min(remaining, len(pool))) if remaining else []
    draw = [{**row, 'rank': None, 'award_type': 'draw'} for row in winners]
    return top, ties, draw



def selection(accounts, count, *, resolve=False, legacy=False):
    """Award the complete top threshold, resolving only a shortage tie equally."""
    if legacy:
        return _legacy_selection(accounts, count, resolve=resolve)
    if type(count) is not int or count < 0:
        raise ValueError('Bonus count must be a nonnegative whole number')
    ranked = sorted(accounts, key=lambda row: (-row['stars'], -row['destruction'], row['tag']))
    if len({row['tag'] for row in ranked}) != len(ranked):
        raise ValueError('Duplicate accounts in raffle')
    if not ranked or count == 0:
        return [], [], []
    if count >= len(ranked):
        return [{**row, 'rank': None, 'award_type': 'everyone'} for row in ranked], [], []
    threshold = ranked[min(2, len(ranked) - 1)]
    cutoff = (threshold['stars'], threshold['destruction'])
    top, ties = [], []
    position = 1
    for score, rows in groupby(ranked, key=lambda row: (row['stars'], row['destruction'])):
        group = list(rows)
        if score < cutoff:
            break
        remaining = count - len(top)
        if remaining <= 0:
            return top, ties, []
        if len(group) > remaining:
            tie = {'spots': remaining, 'accounts': group, 'first_rank': position}
            ties.append(tie)
            if resolve:
                chosen = draw_accounts([{**row, 'multiplier': 1} for row in group], remaining)
                tie['winners'] = [row['tag'] for row in chosen]
                originals = {row['tag']: row for row in group}
                top.extend({**originals[row['tag']], 'rank': position, 'award_type': 'top'}
                           for row in chosen)
            return top, ties, []
        top.extend({**row, 'rank': position, 'award_type': 'top'} for row in group)
        position += len(group)
    selected = {row['tag'] for row in top}
    pool = [{**row, 'multiplier': row.get('multiplier', MAIN_DRAW_TICKETS)}
            for row in ranked if row['tag'] not in selected]
    remaining = count - len(top)
    if not resolve:
        return top, ties, pool if remaining else []
    draw = [{**row, 'rank': None, 'award_type': 'draw'}
            for row in draw_accounts(pool, remaining)] if remaining else []
    return top, ties, draw

def announcement_pages(snapshot):
    header = f"**{safe_text(snapshot['clan_name'])} · Main CWL bonus winners**\n{snapshot['cycle']}"
    modern = snapshot.get('rules_version', 0) >= 5
    lines = ['\n**Top players**' if modern else '\n**Top 3**']
    top = [row for row in snapshot['winners'] if row.get('award_type') == 'top']
    draw = [row for row in snapshot['winners'] if row.get('award_type') == 'draw']
    for row in top:
        mention = f" <@{row['user_id']}>" if re.fullmatch(r'[1-9][0-9]{14,21}', str(row.get('user_id') or '')) else ''
        lines.append(f"#{row['rank']} {safe_text(row['player_name'])} · {safe_text(row['tag'])} · "
                     f"{row['stars']} stars · {row['destruction']:g}%{mention}")
    if draw:
        lines.append('\n**Draw winners**')
        for row in draw:
            mention = f" <@{row['user_id']}>" if re.fullmatch(r'[1-9][0-9]{14,21}', str(row.get('user_id') or '')) else ''
            lines.append(f"• {safe_text(row['player_name'])} · {safe_text(row['tag'])}{mention}")
        months = snapshot.get('sit_out_months', 0)
        if modern:
            lines.append('\nDraw winners have an 80% lower chance in the next 2 CWL draws.')
        elif months:
            lines.append('\n**Draw cooldown**')
            for row in draw:
                from datetime import datetime
                month = datetime.strptime(row['eligible_again'], '%Y-%m').strftime('%b %Y')
                lines.append(f"• {safe_text(row['player_name'])} · back {month}")
    everyone = [row for row in snapshot['winners'] if row.get('award_type') == 'everyone']
    if modern and everyone:
        lines = ['\n**Bonus · enough for everyone**']
        for row in everyone:
            mention = f" <@{row['user_id']}>" if re.fullmatch(r'[1-9][0-9]{14,21}', str(row.get('user_id') or '')) else ''
            lines.append(f"• {safe_text(row['player_name'])} · {safe_text(row['tag'])}{mention}")
    footer = '\nCongratulations! Clan leaders will give the bonuses in the game.'
    pages, body = [], header
    for line in lines:
        if len((body + '\n' + line + footer).encode('utf-16-le')) // 2 > 1900:
            pages.append(body)
            body = header + '\n(continued)'
        body += '\n' + line
    pages.append(body + footer)
    return pages
