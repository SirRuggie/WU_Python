import asyncio
import sqlite3
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from utils.cwl_dashboard_state import lazy_hosting_clans, read_lazy_hosting_clans, DashboardDurabilityError


def fixture():
    db = sqlite3.connect(':memory:')
    db.executescript('''
        CREATE TABLE member_season(id,season_id,revision);
        CREATE TABLE seasons(id,label,signup_open,status,history_only);
        CREATE TABLE participation_sync_settings(season_id,cycle);
        CREATE TABLE manage_campaign_bindings(season_id,cycle);
        CREATE TABLE clans(tag,name,archived);
        CREATE TABLE lineup_rules(season_id,tag,pool);
        INSERT INTO member_season VALUES(1,2,1);
        INSERT INTO seasons VALUES(1,'November 2026',0,'draft',0),(2,'December 2026',1,'draft',0);
        INSERT INTO clans VALUES('#P2Y','Lazy',0),('#P2L','Main',0),('#P2G','Archived',1),('#P2Q','Other season',0);
        INSERT INTO lineup_rules VALUES(2,'#P2Y','lazy'),(2,'#P2L','main'),(2,'#P2G','lazy'),(1,'#P2Q','lazy');
    ''')
    return db


def test_current_member_season_lazy_hosts_only_and_read_only():
    with fixture() as db:
        before = list(db.iterdump())
        assert lazy_hosting_clans(db) == dict(season_id=2,label='December 2026',cycle='2026-12',
                                             clans=[dict(tag='#P2Y',name='Lazy')])
        assert list(db.iterdump()) == before


def test_missing_pointer_fails_closed():
    with fixture() as db:
        db.execute('DELETE FROM member_season')
        with pytest.raises(DashboardDurabilityError):
            lazy_hosting_clans(db)


def test_snapshot_read_keeps_signup_assignment_and_lock_counts_by_pool():
    from cwl_web.store import SCHEMA

    with sqlite3.connect(':memory:') as db:
        db.executescript(SCHEMA)
        db.executescript("""
            INSERT INTO seasons(id,label) VALUES (1,'December 2026');
            UPDATE member_season SET season_id=1 WHERE id=1;
            INSERT INTO clans(tag,name) VALUES ('#P2Y','Lazy'),('#P2L','Main');
            INSERT INTO lineup VALUES (1,'#P2Y'),(1,'#P2L');
            INSERT INTO lineup_rules(season_id,tag,pool)
                VALUES (1,'#P2Y','lazy'),(1,'#P2L','main');
            INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall)
                VALUES (1,'#P2G','1','lazy',0,'Lazy One',16),(1,'#P2Q','2','lazy',0,'Lazy Two',16),
                       (1,'#P2V','3','main',0,'Main One',16),(1,'#P2R','4','main',0,'Main Two',16);
            INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,kept)
                VALUES (1,'#P2G','#P2Y',1),(1,'#P2Q',NULL,0),
                       (1,'#P2V','#P2L',0),(1,'#P2R','#P2L',1);
        """)

        def counts():
            return db.execute("""
                SELECT s.pool,COUNT(*),COUNT(r.assigned_clan_tag),SUM(r.kept)
                FROM signups s JOIN roster_entries r USING(season_id,tag)
                WHERE s.season_id=1 GROUP BY s.pool ORDER BY s.pool
            """).fetchall()

        before = counts()
        assert before == [('lazy', 2, 1, 1), ('main', 2, 2, 1)]
        assert lazy_hosting_clans(db)['clans'] == [{'tag': '#P2Y', 'name': 'Lazy'}]
        assert counts() == before


@pytest.mark.parametrize('document', [None, {}, {'revision':True}, {'revision':1,'owner':'x','payload':b'broken'}])
def test_invalid_snapshot_fails_closed(document):
    collection = NS(find_one=AsyncMock(return_value=document))
    collection.with_options = lambda **kw: collection
    with pytest.raises(DashboardDurabilityError):
        asyncio.run(read_lazy_hosting_clans(NS(cwl_dashboard_state=collection)))
