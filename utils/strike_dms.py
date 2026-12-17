"""Pure plain-text strike DM renderer; no persistence or Discord transport."""
from datetime import datetime, timezone
import re

from utils.ints import strict_int
from utils.strike_dm_rules import REMOVAL_LINE
from utils.discord_components import safe
from utils.strike_store import STRIKE_DAYS, utc
from utils.strike_warning import strike_warning


MAX_MESSAGE_UNITS = 2000


def _message_units(content):
    return len(content.encode('utf-16-le')) // 2


def _account_name(row):
    return safe(row.get('player_name') or row['player_tag'], 60)


def _code_tag(value):
    # Backslash escaping is literal inside a Discord code span.
    text = str(value or '')
    return f"`{text}`" if re.fullmatch(r'#[A-Z0-9]{1,16}', text) else safe(text, 18)


def _limit_reached_warning(channel):
    channel = str(channel or '')
    link = f' Appeal in <#{channel}>.' if re.fullmatch(r'[1-9][0-9]{14,21}', channel) else ''
    return '⚠️ Strike limit reached.' + link


def _compact_group(heading, event, rows):
    limit = event['strike_limit']
    channel = event.get('help_desk_channel_id')
    closing = []
    if any(row['active_strikes'] >= limit for row in rows):
        closing.append(_limit_reached_warning(channel))
    if any(row['active_strikes'] == limit - 1 for row in rows):
        closing.append(strike_warning(limit - 1, limit, channel))
    closing.append(f'-# {REMOVAL_LINE}')
    account_lines = [
        f"> {_account_name(row)} {safe(row['player_tag'], 18)} · {row['active_strikes']} active"
        for row in rows
    ]
    compact = '\n'.join([heading, *account_lines, *closing])
    if _message_units(compact) <= MAX_MESSAGE_UNITS:
        return compact

    used = _message_units('\n'.join([heading, *closing]))
    visible = []
    for index, line in enumerate(account_lines):
        after_line = used + _message_units(line) + 1
        remainder = f'> +{len(account_lines) - index - 1} more · see My strikes'
        if after_line + _message_units(remainder) + 1 > MAX_MESSAGE_UNITS:
            break
        visible.append(line)
        used = after_line
    remainder = f'> +{len(account_lines) - len(visible)} more · see My strikes'
    return '\n'.join([heading, *visible, remainder, *closing])


def stamp(value):
    if not isinstance(value, datetime):
        raise ValueError('Strike date is unavailable.')
    return f'<t:{int(utc(value).timestamp())}:D>'


def render_dm(event, rows):
    if not rows:
        raise ValueError('A strike is required.')
    clan = safe(event.get('clan_name') or event.get('clan_tag') or 'Clan', 60)
    title = (f"Strike · {_account_name(rows[0])}"
             if len(rows) == 1 else f'{len(rows)} new strikes')
    heading = f'## ⚠️ {title} · {clan}'
    lines = [heading]
    for row in rows:
        prefix = '> ' if len(rows) > 1 else ''
        if len(rows) > 1:
            lines.append(prefix + '**' + _account_name(row) + '**')
        manual = row.get('source') == 'manual'
        lines.append(prefix + (f"Added by staff · {stamp(row['occurred_at'])}" if manual else
            f"Missed both attacks · vs {safe(event.get('opponent_name') or 'Opponent', 60)} · {stamp(event['war_end'])}"))
        count, limit = row['active_strikes'], event['strike_limit']
        if not strict_int(count) or count < 0 or not strict_int(limit) or not 1 <= limit <= 20:
            raise ValueError('Strike total or limit is unavailable.')
        lines.append(prefix + f"{_code_tag(row['player_tag'])} · Active strikes: **{count} of {limit}** · expires {stamp(row['expires_at'])}")
        if manual:
            reason = safe(row.get('reason'), 300)
            # Do not display raw snowflakes from externally supplied staff text.
            reason = re.sub(r'(?<!\d)\d{15,22}(?!\d)', '[ID removed]', reason)
            lines.append('> ' + reason)
        warning = strike_warning(count, limit, event.get('help_desk_channel_id'))
        if count >= limit:
            warning = _limit_reached_warning(event.get('help_desk_channel_id'))
        if warning:
            lines.append(prefix + warning)
    lines.append('-# ' + REMOVAL_LINE)
    content = '\n'.join(lines)
    return _compact_group(heading, event, rows) if _message_units(content) > MAX_MESSAGE_UNITS else content


def sample_dm(context):
    now = datetime.now(timezone.utc)
    from datetime import timedelta
    return render_dm({**context, 'clan_name': 'Sample clan', 'opponent_name': 'Sample opponent', 'war_end': now},
        [{'_id': 'sample', 'player_name': 'Sample account', 'player_tag': '#P2Y',
          'active_strikes': context['strike_limit'] - 1, 'expires_at': now + timedelta(days=STRIKE_DAYS)}])
