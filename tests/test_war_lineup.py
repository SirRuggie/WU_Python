"""Read-only last-war lineup in map order with linked Discord members."""
import asyncio
from datetime import datetime, timedelta, timezone

from utils import war_lineup
from utils.account_links import LinksUnavailable

GUILD = 7
NOW = datetime(2030, 1, 20, tzinfo=timezone.utc)


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, length=None):
        return list(self.rows)


class Snapshots:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []
        self.writes = 0

    def find(self, query, projection):
        self.queries.append((query, projection))
        return Cursor([row for row in self.rows
                       if row['guild_id'] == query['guild_id']
                       and row['war']['type'] in query['war.type']['$in']
                       and row['end_time'] >= query['end_time']['$gte']
                       and ('clan_tag' not in query or row['clan_tag'] == query['clan_tag'])])


def member(tag, name, position, hall=16):
    return {'tag': tag, 'name': name, 'map_position': position, 'town_hall': hall}


def war(clan, name, days_ago, members, kind='cwl'):
    return {'guild_id': GUILD, 'clan_tag': clan, 'end_time': NOW - timedelta(days=days_ago),
            'war': {'type': kind, 'clan_name': name, 'opponent_name': 'Rival',
                    'members': members}}


def rows():
    return [
        war('#AAA', 'Alpha', 3, [member('#P2', 'Two', 2), member('#P1', 'One', 1)]),
        war('#AAA', 'Alpha', 5, [member('#P1', 'One', 1), member('#P9', 'Bench', 2)]),
        war('#AAA', 'Alpha', 40, [member('#OLD', 'Old season', 1)]),
        war('#BBB', 'Bravo', 4, [member('#P3', 'Three', 1)]),
        war('#BBB', 'Bravo', 1, [member('#R1', 'Regular', 1)], kind='regular'),
    ]


def test_cwl_lineup_sorted_by_map_position_with_bench_from_same_season():
    store = Snapshots(rows())
    lineups = asyncio.run(war_lineup.load_lineups(store, GUILD, 'cwl', now=NOW))
    assert [item['clan_name'] for item in lineups] == ['Alpha', 'Bravo']
    alpha = lineups[0]
    assert [m['tag'] for m in alpha['members']] == ['#P1', '#P2']
    assert [m['tag'] for m in alpha['bench']] == ['#P9']
    assert war_lineup.player_tags(lineups) == ['#P1', '#P2', '#P3', '#P9']
    assert store.queries[0][0]['war.type'] == {'$in': ['cwl']}


def test_select_one_of_last_three_wars_for_one_clan():
    store = Snapshots(rows())
    pick = lambda index, kind='any': asyncio.run(war_lineup.load_lineups(
        store, GUILD, kind, now=NOW, clan_tag='#AAA', index=index))
    assert [m['tag'] for m in pick(0)[0]['members']] == ['#P1', '#P2']
    previous = pick(1)[0]
    assert [m['tag'] for m in previous['members']] == ['#P1', '#P9']
    assert previous['bench'] == [] and previous['index'] == 1
    assert [m['tag'] for m in pick(2)[0]['members']] == ['#OLD']
    assert pick(3) == []
    bravo = asyncio.run(war_lineup.load_lineups(store, GUILD, 'any', now=NOW, clan_tag='#BBB'))
    assert bravo[0]['type'] == 'regular' and [m['tag'] for m in bravo[0]['members']] == ['#R1']
    bravo = asyncio.run(war_lineup.load_lineups(store, GUILD, 'any', now=NOW, clan_tag='#BBB', index=1))
    assert bravo[0]['type'] == 'cwl' and bravo[0]['bench'] == []


def test_regular_and_clan_filter():
    store = Snapshots(rows())
    lineups = asyncio.run(war_lineup.load_lineups(store, GUILD, 'regular', now=NOW, clan_tag='#BBB'))
    assert [m['tag'] for m in lineups[0]['members']] == ['#R1']
    assert lineups[0]['bench'] == []
    assert asyncio.run(war_lineup.load_lineups(store, GUILD, 'regular', now=NOW, clan_tag='#AAA')) == []


def test_blocks_show_numbers_mentions_and_escape_names():
    lineups = asyncio.run(war_lineup.load_lineups(Snapshots(rows()), GUILD, 'cwl', now=NOW))
    lineups[0]['members'][0]['name'] = '@everyone <x>'
    owners = {'#P1': {'111'}, '#P9': {'222', '333'}}
    names = {'111': 'Sensai | GMT+5:30', '333': '<@999>'}
    text = '\n\n'.join(war_lineup.lineup_blocks(lineups, owners, names, now=NOW))
    assert '`# 1` **＠everyone ‹x›** · TH16 · [Sensai │ GMT+5:30](https://discord.com/users/111)' in text
    assert '`# 2` **Two** · TH16 · Not linked' in text
    assert '• **Bench** · TH16 · <@222> · [‹@\u200b999›](https://discord.com/users/333)' in text
    assert '<@111>' not in text
    assert '@everyone' not in text
    assert 'Current war · CWL · Ended · ended <t:' in text


def test_chunk_respects_limit():
    blocks = ['## A\n' + '\n'.join('x' * 50 for _ in range(200)), 'short']
    messages = war_lineup.chunk(blocks, limit=1000)
    assert all(len(message) <= 1000 for message in messages)
    assert ''.join(messages).count('x' * 50) == 200


def test_owners_fall_back_when_a_link_source_is_down():
    async def down(**_):
        raise LinksUnavailable('down')

    async def king(tags):
        return {'#P1': '111'}

    async def ok(**_):
        return [('#P1', '111', True), ('#P1', '222', False)]

    assert asyncio.run(war_lineup.owners_for(['#P1'], lookup=down, fallback=king)) == ({'#P1': {'111'}}, False)
    assert asyncio.run(war_lineup.owners_for(['#P1'], lookup=ok)) == ({'#P1': {'111', '222'}}, True)


def test_past_end_time_shows_ended_even_if_snapshot_says_in_war():
    lineups = asyncio.run(war_lineup.load_lineups(Snapshots(rows()), GUILD, 'regular', now=NOW))
    lineups[0]['state'] = 'inWar'
    text = war_lineup.lineup_blocks(lineups, {}, now=NOW)[0]
    assert 'Regular war · Ended · ended <t:' in text
    text = war_lineup.lineup_blocks(lineups, {}, now=NOW - timedelta(days=2))[0]
    assert 'Regular war · In war · ends <t:' in text


def test_discord_names_use_server_name_then_account_name():
    from types import SimpleNamespace
    from extensions.commands.lineup import discord_names

    class Cache:
        def get_member(self, guild, uid):
            return SimpleNamespace(display_name='Sensai') if uid == 1 else None

        def get_user(self, uid):
            return SimpleNamespace(global_name=None, username='gone') if uid == 2 else None

    class Rest:
        async def fetch_user(self, uid):
            return SimpleNamespace(global_name='Far', username='far')

    bot = SimpleNamespace(cache=Cache(), rest=Rest())
    assert asyncio.run(discord_names(bot, GUILD, ['1', '2', '3'])) == {
        '1': 'Sensai', '2': 'gone (not in server)', '3': 'Far (not in server)'}
