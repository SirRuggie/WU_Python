"""January Main CWL bonus selection using captured league-war evidence."""

from itertools import groupby
import secrets
import re

from utils.cwl_bonus_raffle import safe_text


def applies(cycle):
    from datetime import datetime
    try:
        return datetime.strptime(cycle, '%Y-%m').strftime('%Y-%m') == cycle and cycle >= '2027-01'
    except (ValueError, TypeError):
        return False


def selection(accounts, count, *, resolve=False):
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


def announcement_pages(snapshot):
    header = f"**{safe_text(snapshot['clan_name'])} · Main CWL bonus winners**\n{snapshot['cycle']}"
    lines = ['\n**Top 3**']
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
        months = snapshot['sit_out_months']
        if months:
            lines.append('\n**Draw cooldown**')
            for row in draw:
                from datetime import datetime
                month = datetime.strptime(row['eligible_again'], '%Y-%m').strftime('%b %Y')
                lines.append(f"• {safe_text(row['player_name'])} · back {month}")
    footer = '\nCongratulations! Clan leaders will give the bonuses in the game.'
    pages, body = [], header
    for line in lines:
        if len((body + '\n' + line + footer).encode('utf-16-le')) // 2 > 1900:
            pages.append(body)
            body = header + '\n(continued)'
        body += '\n' + line
    pages.append(body + footer)
    return pages
