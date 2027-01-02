"""The one-time capture uses saved Main provenance and insert-only storage."""

from copy import deepcopy
import json

import pytest

from cwl_web.store import Store
from test_main_bonus_capture355 import detailed_war
from utils.cwl_bonus_allowance import AllowanceStore


def seeded_store(tmp_path):
    store = Store(tmp_path / 'fixture.sqlite')
    with store.tx() as db:
        db.execute("INSERT INTO seasons(id,label,status) VALUES(1,'December 2026','draft')")
        for tag, directory, configured in [('#C2Y', 'lazy', 'main'), ('#J2Y', 'main', 'lazy')]:
            db.execute('INSERT INTO clans(tag,name,pool) VALUES(?,?,?)', (tag, tag, directory))
            db.execute('INSERT INTO lineup VALUES(1,?)', (tag,))
            db.execute('INSERT INTO lineup_rules(season_id,tag,pool) VALUES(1,?,?)', (tag, configured))
            db.execute('INSERT INTO participation_group_observations VALUES(1,?,?,?,?,?,?,?)',
                       ('2026-12', tag, '2026-12', 'ENDED', '[["#Y2Y"]]', '[]', 'now'))
        owner = AllowanceStore(db, 1, '2026-12')
        owner.capture_war('#Y2Y', detailed_war())
        db.execute('DELETE FROM bonus_main_war_details')
    return store


def test_sources_use_saved_group_and_effective_main_pool(tmp_path):
    store = seeded_store(tmp_path)
    with store.read() as db:
        owner = AllowanceStore(db, 1, '2026-12')
        assert owner.main_host_tags() == {'#C2Y'}
        assert owner.saved_war_sources() == {
            '#Y2Y': {'side_tags': ('#C2Y', '#J2Y'), 'team_size': 15, 'clan_tags': ('#C2Y',)}}
        assert owner.saved_war_sources(clan_tag='#J2Y') == {}
        assert AllowanceStore(db, 1, '2027-01').saved_war_sources() == {}
        with pytest.raises(ValueError):
            owner.saved_war_sources(pool='lazy')


def test_shared_war_is_selected_once_and_unrelated_wars_are_excluded(tmp_path):
    store = seeded_store(tmp_path)
    with store.tx() as db:
        db.execute("UPDATE lineup_rules SET pool='main' WHERE tag='#J2Y'")
        extra = detailed_war()
        extra['tag'] = '#Y2P'
        AllowanceStore(db, 1, '2026-12').capture_war('#Y2P', extra)
    with store.read() as db:
        sources = AllowanceStore(db, 1, '2026-12').saved_war_sources()
        assert list(sources) == ['#Y2Y']
        assert sources['#Y2Y']['clan_tags'] == ('#C2Y', '#J2Y')
        assert AllowanceStore(db, 1, '2026-12').main_host_tags() == {'#C2Y', '#J2Y'}


def test_insert_preserves_existing_and_legacy_rows(tmp_path):
    store = seeded_store(tmp_path)
    with store.tx() as db:
        owner = AllowanceStore(db, 1, '2026-12')
        legacy = list(db.execute('SELECT * FROM bonus_allowance_wars'))
        war = detailed_war()
        args = {'expected_side_tags': ('#C2Y', '#J2Y')}
        before = db.total_changes
        assert owner.validate_war_details('#Y2Y', war, **args)['complete']
        assert db.total_changes == before
        assert owner.insert_war_details('#Y2Y', war, **args)
        saved = db.execute('SELECT evidence_json FROM bonus_main_war_details').fetchone()[0]
        war['clan']['members'][0]['name'] = 'Changed upstream'
        assert not owner.insert_war_details('#Y2Y', war, **args)
        assert db.execute('SELECT evidence_json FROM bonus_main_war_details').fetchone()[0] == saved
        assert list(db.execute('SELECT * FROM bonus_allowance_wars')) == legacy
        assert AllowanceStore(db, 1, '2027-01').existing_war_detail_tags() == set()


def test_corrupt_existing_key_still_prevents_overwrite(tmp_path):
    store = seeded_store(tmp_path)
    with store.tx() as db:
        db.execute('INSERT INTO bonus_main_war_details VALUES(1,?,?,?)', ('2026-12', '#Y2Y', '{}'))
        owner = AllowanceStore(db, 1, '2026-12')
        assert owner.existing_war_detail_tags() == {'#Y2Y'}
        assert owner.saved_war_details() == {}
        assert not owner.insert_war_details('#Y2Y', detailed_war(), expected_side_tags=('#C2Y', '#J2Y'))
        assert db.execute('SELECT evidence_json FROM bonus_main_war_details').fetchone()[0] == '{}'


@pytest.mark.parametrize('changes', ['tag', 'season', 'side', 'partial'])
def test_capture_rejects_wrong_or_incomplete_identity(tmp_path, changes):
    store = seeded_store(tmp_path)
    war = detailed_war()
    if changes == 'tag':
        war['tag'] = '#Y2P'
    elif changes == 'season':
        war['season'] = '2027-01'
    elif changes == 'side':
        war['opponent']['tag'] = '#G2Y'
    else:
        war['clan']['members'].pop()
    with store.tx() as db:
        owner = AllowanceStore(db, 1, '2026-12')
        with pytest.raises(ValueError):
            owner.insert_war_details('#Y2Y', war, expected_side_tags=('#C2Y', '#J2Y'))
        assert owner.existing_war_detail_tags() == set()


def test_sources_reject_wrong_group_month_and_malformed_tags(tmp_path):
    store = seeded_store(tmp_path)
    for field, value in [('season', '2027-01'), ('war_tags_json', '[[["#Y2Y"]]]')]:
        with store.tx() as db:
            db.execute(f'UPDATE participation_group_observations SET {field}=? WHERE clan_tag=?',
                       (value, '#C2Y'))
            with pytest.raises(ValueError):
                AllowanceStore(db, 1, '2026-12').saved_war_sources()
            db.execute("UPDATE participation_group_observations SET season='2026-12',war_tags_json='[[\"#Y2Y\"]]' WHERE clan_tag='#C2Y'")


def test_valid_cached_details_must_match_saved_side_pair(tmp_path):
    store = seeded_store(tmp_path)
    with store.tx() as db:
        owner = AllowanceStore(db, 1, '2026-12')
        owner.capture_war('#Y2Y', detailed_war())
        sources = owner.saved_war_sources()
        assert owner.saved_war_details(sources)['#Y2Y']['complete']
        changed = deepcopy(detailed_war())
        changed['opponent']['tag'] = '#G2Y'
        owner.capture_war('#Y2Y', changed)
        assert owner.saved_war_details(sources) == {}


def test_unrelated_corrupt_allowance_does_not_block_selected_main_group(tmp_path):
    store = seeded_store(tmp_path)
    with store.tx() as db:
        db.execute('INSERT INTO bonus_allowance_wars VALUES(1,?,?,?)',
                   ('2026-12', '#Y2P', '{invalid'))
        assert list(AllowanceStore(db, 1, '2026-12').saved_war_sources()) == ['#Y2Y']


def test_legacy_unconfigured_host_requires_only_main_current_assignments(tmp_path):
    store = seeded_store(tmp_path)
    with store.tx() as db:
        db.execute("UPDATE clans SET pool=NULL WHERE tag='#C2Y'")
        db.execute("DELETE FROM lineup_rules WHERE tag='#C2Y'")
        db.execute("DELETE FROM lineup WHERE tag='#C2Y'")
        owner = AllowanceStore(db, 1, '2026-12')
        assert owner.saved_war_sources() == {}
        db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) VALUES(1,'#P2Y','fixture','main',0,'Fixture',18)")
        db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES(1,'#P2Y','#C2Y')")
        assert list(owner.saved_war_sources()) == ['#Y2Y']
        db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) VALUES(1,'#P2P','fixture','lazy',0,'Fixture Lazy',18)")
        db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag) VALUES(1,'#P2P','#C2Y')")
        assert owner.saved_war_sources() == {}
        db.execute("UPDATE clans SET pool='lazy' WHERE tag='#C2Y'")
        db.execute("DELETE FROM roster_entries WHERE tag='#P2P'")
        assert owner.saved_war_sources() == {}


def test_validation_binds_team_size_to_saved_evidence(tmp_path):
    store = seeded_store(tmp_path)
    with store.read() as db:
        owner = AllowanceStore(db, 1, '2026-12')
        with pytest.raises(ValueError, match='team size'):
            owner.validate_war_details('#Y2Y', detailed_war(),
                                       expected_side_tags=('#C2Y', '#J2Y'), expected_team_size=30)
