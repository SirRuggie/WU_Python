"""Measured Components V2 strike cards, using only saved official strike rows."""
from datetime import datetime, timezone

from hikari.impl import TextDisplayComponentBuilder as Text, MessageActionRowBuilder as ActionRow
from hikari.impl import LinkButtonBuilder as LinkButton, MediaGalleryComponentBuilder as Media
from hikari.impl import MediaGalleryItemBuilder as MediaItem

from utils.dashboard_urls import DASHBOARD_ORIGIN
from utils.discord_components import gold_container, payload_budget, safe
from utils.town_halls import town_hall_emoji
from utils.strike_store import STRIKE_LIMIT, utc
from utils.strike_warning import strike_warning
from utils.ints import strict_int

FOOTER = 'assets/Gold_Footer.png'
MY_STRIKES_URL = DASHBOARD_ORIGIN + '/#my-strikes-title'


def serialize_notice(parts):
    return [[component.build()[0] for component in part] for part in parts]


def _part(event, lines, index, *, test, warning=None):
    title = f"⚠️ {safe(event.get('clan_name') or event['clan_tag'], 80)} vs {safe(event.get('opponent_name') or 'Opponent', 80)} · Strikes"
    end = event.get('war_end') or datetime.now(timezone.utc)
    label = '**Test · sample data · no mentions**\n' if test else ''
    children = [Text(content=f"### {label}{title}" + (f' · Part {index + 1}' if index else '') +
                     f"\nWar ended <t:{int(utc(end).timestamp())}:f>"),
                Text(content='\n'.join([*lines, warning] if warning else lines)),
                ActionRow(components=[LinkButton(url=MY_STRIKES_URL, label='My strikes')]),
                Media(items=[MediaItem(media='attachment://Gold_Footer.png')])]
    return [gold_container(children)]


def render_notice(event, rows, *, test=False):
    if not rows:
        return []
    lines = []
    for row in rows:
        member = row.get('member_id')
        disputed = row.get('link_status') == 'disputed' or row.get('link_reason') == 'owner_conflict'
        linked = not disputed and isinstance(member, (int, str)) and str(member).isdigit() and int(member) > 0
        if disputed:
            ping = 'Disputed link · no ping'
        elif row.get('link_status') == 'resolved_conflict':
            owner = str(row.get('link_owner_name') or 'Member')
            if owner.isdigit():
                owner = 'Member'
            ping = 'Link conflict · used ' + safe(owner, 80)
            if linked and not test:
                ping += f' <@{int(member)}>'
        elif test:
            ping = 'Sample member'
        elif linked:
            ping = f'<@{int(member)}>'
        else:
            ping = 'Not linked · no ping'
        th = row.get('town_hall')
        emoji = (town_hall_emoji(th) or f'TH{th}') if strict_int(th) and 1 <= th <= 99 else 'TH unknown'
        count = row.get('active_strikes', 0)
        if not strict_int(count) or count < 0:
            raise ValueError('Strike total is unavailable.')
        line = (f"{ping} · {safe(row.get('player_name') or row['player_tag'], 80)} {safe(row['player_tag'], 18)} "
                f"{emoji} · 0/2 · {count} active strike{'s' if count != 1 else ''}")
        warning = strike_warning(count, event.get('strike_limit'), event.get('help_desk_channel_id'))
        lines.append((line + (' ⚠️' if warning else ''), warning))
    result, current = [], []
    current_warning = None
    for line, warning in lines:
        candidate_warning = current_warning or warning
        candidate = _part(event, [*current, line], len(result), test=test, warning=candidate_warning)
        count, text = payload_budget(serialize_notice([candidate])[0])
        if current and (count > 40 or text > 4000 or len(current) >= 25):
            result.append(_part(event, current, len(result), test=test, warning=current_warning))
            current = [line]
            current_warning = warning
        else:
            current.append(line)
            current_warning = candidate_warning
    if current:
        result.append(_part(event, current, len(result), test=test, warning=current_warning))
    for part in serialize_notice(result):
        count, text = payload_budget(part)
        if count > 40 or text > 4000:
            raise ValueError('Strike notice exceeds Discord limits.')
    return result


def sample_notice(clan, *, strike_limit=STRIKE_LIMIT, help_desk_channel_id=None):
    event = {'guild_id': 0, 'war_key': 'sample', 'clan_tag': clan['tag'],
             'clan_name': clan.get('name'), 'opponent_name': 'Sample opponent',
             'war_end': datetime(2026, 1, 1, tzinfo=timezone.utc),
             'strike_limit': strike_limit, 'help_desk_channel_id': help_desk_channel_id}
    rows = [{'player_tag': '#P2Y', 'player_name': 'Sample account', 'town_hall': 16,
             'member_id': None, 'active_strikes': max(0, strike_limit - 1)},
            {'player_tag': '#P2Q', 'player_name': 'Sample conflict account', 'town_hall': 17,
             'member_id': 42, 'link_status': 'resolved_conflict', 'link_reason': 'in_server',
             'link_owner_name': 'Sample clan member', 'active_strikes': 1}]
    return event, rows
