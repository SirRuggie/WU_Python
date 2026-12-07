"""Town Hall alert domain regressions with local fixtures only."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from bson.int64 import Int64
import coc
import hikari
import pytest
from pymongo.errors import DuplicateKeyError

from utils import town_halls
from utils.constants import FWA_REP_ROLE_ID, WU_GOLD
from utils.th_upgrade_alerts import ThUpgradeAlertStore, build_alert, remaining_upgrades, upgrade_base
from utils.town_hall_base_views import GUILD_ID, base_choice, upgrade_components
from test_town_halls_bases import LINK


def run(awaitable):
    return asyncio.run(awaitable)


def event(**changes):
    fields = dict(player_tag='#P0Y', player_name='Name * <@123>', clan_tag='#Q0Y',
                  clan_name='Clan @everyone', town_hall=16)
    return NS(**(fields | changes))


def built(parts):
    return [part.build()[0] for part in parts]


@pytest.fixture
def snapshot(monkeypatch):
    doc = {'_id': str(GUILD_ID), 'schema_version': 2, 'revision': 0,
           'lowest_fwa_town_hall': 12, 'levels': {}}
    doc['levels']['12'] = {'emoji': '', 'weight': {'min': 111000, 'max': 120000}}
    for level in (11, 15, 16, 19):
        doc['levels'][str(level)] = {'emoji': '', 'bases': {
            'merged': {'link': LINK, 'upgrade_notes': 'Merged notes'},
            'non_merged': {'link': LINK, 'upgrade_notes': 'Non-merged notes'},
            'war_image': 'https://example.org/war.jpg',
            'active_image': 'https://example.org/active.jpg',
        }}
    monkeypatch.setattr(town_halls, '_snapshot', doc)
    monkeypatch.setattr(town_halls, '_snapshot_guild', str(GUILD_ID))
    return doc


def test_claim_accepts_bson_channel_and_persists_plain_int():
    async def scenario():
        collection = NS(insert_one=AsyncMock())
        store = ThUpgradeAlertStore(NS(th_upgrade_alerts=collection))
        assert await store.claim(event(), Int64(889892199188291664), 'user')
        row = collection.insert_one.await_args.args[0]
        assert row['channel_id'] == 889892199188291664
        assert type(row['channel_id']) is int

    run(scenario())


def test_base_rule_uses_single_below_16_and_only_nonmerged_above(snapshot):
    assert upgrade_base(15)['variant'] == 'merged'
    assert upgrade_base(16)['variant'] == 'non_merged'
    assert upgrade_base(11) is None
    del snapshot['levels']['16']['bases']['non_merged']['link']
    assert upgrade_base(16) is None
    assert base_choice('th16') is not None


def test_command_renderer_retains_exact_component_payload(snapshot):
    base = base_choice('th16_new')
    result = built(upgrade_components(base, user_mention='<@111>', requester_mention='<@222>'))
    assert result == [
        {'type': 10, 'content': '<@111>'},
        {'type': 17, 'accent_color': int(WU_GOLD), 'spoiler': False, 'components': [
            {'type': 10, 'content': '## Town Hall 16 Non-merged'},
            {'type': 12, 'items': [{'media': {'url': 'https://example.org/war.jpg'}, 'spoiler': False}]},
            {'type': 1, 'components': [{'type': 2, 'style': 5, 'label': 'Open base link', 'url': LINK, 'disabled': False}]},
        ]},
        {'type': 17, 'accent_color': int(WU_GOLD), 'spoiler': False, 'components': [
            {'type': 10, 'content': '### TH16 Upgrade Notes'},
            {'type': 10, 'content': 'Non-merged notes'},
            {'type': 12, 'items': [{'media': {'url': 'https://example.org/active.jpg'}, 'spoiler': False}]},
            {'type': 10, 'content': '-# Requested by <@222>'},
        ]},
    ]


@pytest.mark.parametrize('level,percent,base_expected', [(16, 19.83, True), (19, None, True), (11, None, False)])
def test_alert_text_escapes_external_names_and_preserves_phrase(snapshot, level, percent, base_expected):
    payload = built(build_alert(event(town_hall=level), ping='<@111>', remaining_percent=percent, base=upgrade_base(level)))
    text = str(payload)
    assert 'Name \\* ‹＠123›' in payload[1]['components'][0]['content']
    assert 'Clan ＠everyone' in text
    assert '<@123>' not in text and '@everyone' not in text
    assert ('with 19.83% remaining troop upgrades.' in text) == (percent is not None)
    assert (f'No FWA base is set for TH{level} yet.' in text) == (not base_expected)
    assert 'attachment://Gold_Footer.png' in text
    assert 'Requested by' not in text


@pytest.mark.parametrize('level,container_count', [(16, 3), (11, 2)])
def test_alert_footer_closes_last_container(snapshot, level, container_count):
    payload = built(build_alert(event(town_hall=level), ping='<@111>',
                                remaining_percent=None, base=upgrade_base(level)))
    containers = [part for part in payload if part['type'] == 17]
    assert len(containers) == container_count
    assert payload[0] == {'type': 10, 'content': '<@111>'}
    assert containers[0]['components'][0]['content'].startswith('## Name ')
    expected_body = ('### TH16 Upgrade Notes' if level == 16
                     else 'No FWA base is set for TH11 yet.')
    assert containers[-1]['components'][0]['content'] == expected_body
    assert containers[-1]['components'][-2:] == [
        {'type': 10, 'content': '-# Clan ＠everyone'},
        {'type': 12, 'items': [
            {'media': {'url': 'attachment://Gold_Footer.png'}, 'spoiler': False},
        ]},
    ]


def test_alert_build_preserves_command_components_and_base(snapshot):
    base = base_choice('th16_new')
    original_base = deepcopy(base)
    command_before = built(upgrade_components(base, user_mention='<@111>', requester_mention='<@222>'))
    first = built(build_alert(event(), ping='<@111>', remaining_percent=None, base=base))
    second = built(build_alert(event(), ping='<@111>', remaining_percent=None, base=base))
    assert first == second
    assert base == original_base
    assert built(upgrade_components(base, user_mention='<@111>', requester_mention='<@222>')) == command_before


class Claims:
    def __init__(self):
        self.rows = {}

    async def insert_one(self, row):
        if row['_id'] in self.rows:
            raise DuplicateKeyError('duplicate fixture')
        self.rows[row['_id']] = deepcopy(row)

    async def update_one(self, query, update):
        row = self.rows.get(query['_id'])
        matched = row is not None and row['state'] == query['state']
        if matched:
            row.update(deepcopy(update['$set']))
        return NS(matched_count=int(matched))


def test_claims_survive_restart_and_terminal_states_never_reclaim():
    async def scenario():
        mongo = NS(th_upgrade_alerts=Claims())
        store = ThUpgradeAlertStore(mongo)
        first = event()
        assert await store.claim(first, 333, 'user')
        assert not await ThUpgradeAlertStore(mongo).claim(first, 333, 'user')
        assert await store.mark_sent(first, hikari.Snowflake(444))
        assert not await store.mark_failed(first)
        assert not await store.claim(first, 333, 'rep_role')
        second = event(town_hall=17)
        assert await store.claim(second, 333, 'rep_role')
        assert await store.mark_failed(second)
        assert not await store.claim(second, 333, 'rep_role')
        row = mongo.th_upgrade_alerts.rows[store.key(first)]
        assert row['message_id'] == 444 and row['state'] == 'sent'
        assert row['ping_kind'] == 'user' and row['clan_tag'] == '#Q0Y'
        assert store.nonce(first) == ThUpgradeAlertStore(mongo).nonce(first)
        assert store.nonce(first) != store.nonce(second)
    run(scenario())


@pytest.mark.parametrize('channel,ping', [(True, 'user'), ('333', 'user'), (0, 'user'), (333, 'everyone')])
def test_claim_rejects_malformed_destination(channel, ping):
    store = ThUpgradeAlertStore(NS(th_upgrade_alerts=Claims()))
    with pytest.raises(ValueError):
        run(store.claim(event(), channel, ping))


class Unit:
    def __init__(self, maximum):
        self.maximum = maximum

    def get_max_level_for_townhall(self, townhall):
        if townhall > 18:
            raise ValueError('Unsupported Town Hall')
        return self.maximum


def test_percent_hand_calculation_missing_units_clamping_and_exclusions(monkeypatch):
    monkeypatch.setattr(coc, 'HOME_TROOP_ORDER', ['Barbarian', 'Wall Wrecker'])
    monkeypatch.setattr(coc, 'SPELL_ORDER', ['Rage Spell'])
    monkeypatch.setattr(coc, 'HERO_ORDER', ['Archer Queen', 'Battle Machine'])
    monkeypatch.setattr(coc, 'PETS_ORDER', ['L.A.S.S.I'])
    maxima = {'Barbarian': 10, 'Wall Wrecker': 5, 'Rage Spell': 6, 'Archer Queen': 90, 'L.A.S.S.I': 15}
    lookup = lambda name, **kwargs: Unit(maxima[name])
    client = NS(get_troop=lookup, get_spell=lookup, get_hero=lookup, get_pet=lookup)
    player = {'troops': [{'name': 'Barbarian', 'level': 20}, {'name': 'Super Barbarian', 'level': 999},
                         {'name': 'Seasonal', 'level': 999}, {'name': 'Wall Wrecker', 'level': 3},
                         {'name': 'Barbarian', 'level': 99, 'village': 'builderBase'}],
              'spells': [{'name': 'Rage Spell', 'level': 5}],
              'heroes': [{'name': 'Archer Queen', 'level': 80}, {'name': 'Battle Machine', 'level': 999}],
              'heroEquipment': [{'name': 'Giant Gauntlet', 'level': 999}]}
    # (10 + 3 + 5 + 80 + missing pet 0) / (10 + 5 + 6 + 90 + 15)
    assert remaining_upgrades(player, client, 16) == 22.22
    assert remaining_upgrades(player, client, 19) is None
    player['troops'].append({'name': 'L.A.S.S.I', 'level': 15})
    assert remaining_upgrades(player, client, 16) == 10.32
    assert remaining_upgrades(NS(troops=[], spells=[], heroes=[], pets=[], upgrade_units_complete=True), client, 16) == 100.0


def test_installed_public_game_data_works_with_existing_startup_setting(monkeypatch):
    # login_with_tokens opens the local HTTP session and loads packaged metadata.
    # Network requests are forbidden by this fixture, and the token is synthetic.
    async def scenario():
        import aiohttp
        async def forbid_request(*args, **kwargs):
            raise AssertionError('Fixture attempted a network request')
        monkeypatch.setattr(aiohttp.ClientSession, '_request', forbid_request)
        client = coc.Client(load_game_data=coc.LoadGameData(default=False))
        await client.login_with_tokens('fixture-token-unused')
        try:
            assert remaining_upgrades({}, client, 16) is None
            complete = {'troops': [], 'spells': [], 'heroes': []}
            assert remaining_upgrades(complete, client, 16) == 100.0
            assert remaining_upgrades(complete, client, 18) == 100.0
            assert remaining_upgrades({}, client, 19) is None
        finally:
            await client.close()
    run(scenario())


def test_shared_role_has_compatible_existing_consumers():
    from utils.fwa_war_plan_service import REP_ROLE
    from utils.cwl_bonus_raffle_store import CLAN_REP_ROLE_ID
    assert REP_ROLE == FWA_REP_ROLE_ID
    assert CLAN_REP_ROLE_ID == str(FWA_REP_ROLE_ID)


@pytest.mark.parametrize('field', ['troops', 'spells', 'heroes'])
@pytest.mark.parametrize('invalid', [None, {}, 'unavailable', (), False])
def test_partial_dict_collections_omit_percentage(field, invalid):
    player = {'troops': [], 'spells': [], 'heroes': []}
    player[field] = invalid
    client = NS(get_troop=lambda *args, **kwargs: pytest.fail('Incomplete payload used metadata'))
    assert remaining_upgrades(player, client, 16) is None
    del player[field]
    assert remaining_upgrades(player, client, 16) is None


@pytest.mark.parametrize('flag', [None, False, 1, 'true'])
def test_object_requires_explicit_complete_raw_unit_flag(flag):
    player = NS(troops=[], spells=[], heroes=[], pets=[], upgrade_units_complete=flag)
    client = NS(get_troop=lambda *args, **kwargs: pytest.fail('Incomplete payload used metadata'))
    assert remaining_upgrades(player, client, 16) is None


def test_object_with_complete_flag_still_rejects_invalid_collection(monkeypatch):
    monkeypatch.setattr(coc, 'HOME_TROOP_ORDER', ['Barbarian'])
    monkeypatch.setattr(coc, 'SPELL_ORDER', [])
    monkeypatch.setattr(coc, 'HERO_ORDER', [])
    monkeypatch.setattr(coc, 'PETS_ORDER', [])
    client = NS(get_troop=lambda *args, **kwargs: Unit(10),
                get_spell=None, get_hero=None, get_pet=None)
    player = NS(troops=[], spells=[], heroes=[], pets=[], upgrade_units_complete=True)
    assert remaining_upgrades(player, client, 16) == 100.0
    player.troops = None
    assert remaining_upgrades(player, client, 16) is None


def test_dict_pet_present_in_both_arrays_is_counted_once(monkeypatch):
    monkeypatch.setattr(coc, 'HOME_TROOP_ORDER', ['Barbarian'])
    monkeypatch.setattr(coc, 'SPELL_ORDER', [])
    monkeypatch.setattr(coc, 'HERO_ORDER', [])
    monkeypatch.setattr(coc, 'PETS_ORDER', ['L.A.S.S.I'])
    client = NS(get_troop=lambda *args, **kwargs: Unit(10),
                get_spell=None, get_hero=None, get_pet=lambda *args, **kwargs: Unit(10))
    pet = {'name': 'L.A.S.S.I', 'level': 5}
    player = {'troops': [pet], 'spells': [], 'heroes': [], 'pets': [pet]}
    assert remaining_upgrades(player, client, 16) == 75.0
    player['pets'] = {}
    assert remaining_upgrades(player, client, 16) is None


def test_official_player_requires_completeness_flag_before_defaulted_lists(monkeypatch):
    monkeypatch.setattr(coc, 'HOME_TROOP_ORDER', ['Barbarian'])
    monkeypatch.setattr(coc, 'SPELL_ORDER', [])
    monkeypatch.setattr(coc, 'HERO_ORDER', [])
    monkeypatch.setattr(coc, 'PETS_ORDER', [])
    client = NS(get_troop=lambda *args, **kwargs: Unit(10),
                get_spell=None, get_hero=None, get_pet=None)
    data = {'tag': '#P0Y', 'townHallLevel': 16, 'troops': [], 'spells': [], 'heroes': []}

    class CompleteActivityPlayer(coc.Player):
        upgrade_units_complete = True

    complete = CompleteActivityPlayer(data=data, client=None)
    assert isinstance(complete, coc.Player)
    assert remaining_upgrades(complete, client, 16) == 100.0
    complete.upgrade_units_complete = False
    assert remaining_upgrades(complete, client, 16) is None
    defaulted = coc.Player(data={'tag': '#P0Y', 'townHallLevel': 16}, client=None)
    assert remaining_upgrades(defaulted, client, 16) is None
