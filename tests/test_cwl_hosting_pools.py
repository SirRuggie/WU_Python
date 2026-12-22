import asyncio
import sqlite3
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from utils import cwl_dashboard_state as state


@pytest.fixture
def season_rules():
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
            CREATE TABLE seasons(id,label,signup_open,status,history_only);
            CREATE TABLE member_season(id,season_id,revision);
            CREATE TABLE participation_sync_settings(season_id,cycle);
            CREATE TABLE manage_campaign_bindings(season_id,cycle);
            CREATE TABLE lineup_rules(season_id,tag,pool);
            INSERT INTO seasons VALUES (1,'December 2026',0,'archived',0),(2,'January 2027',1,'draft',0);
            INSERT INTO member_season VALUES (1,2,1);
            INSERT INTO lineup_rules VALUES (1,'#P2L','lazy'),(2,'#P2L','main'),(2,'#P2Y','lazy');
        """)
        yield db


def test_exact_month_explicit_pool_only_and_read_only(season_rules):
    before = list(season_rules.iterdump())
    assert state.cwl_hosting_pools(season_rules, "2026-12") == {}
    assert state.cwl_hosting_pools(season_rules, "2027-01") == {"#P2L": "main", "#P2Y": "lazy"}
    assert state.cwl_hosting_pools(season_rules, "2027-02") == {}
    assert list(season_rules.iterdump()) == before


def test_current_member_pointer_not_other_same_month_season_controls_pools(season_rules):
    season_rules.execute("INSERT INTO seasons VALUES(3,'January 2027',0,'draft',0)")
    season_rules.execute("INSERT INTO lineup_rules VALUES(3,'#P2L','lazy')")
    assert state.cwl_hosting_pools(season_rules, "2027-01")["#P2L"] == "main"
    season_rules.execute("UPDATE member_season SET season_id=3")
    assert state.cwl_hosting_pools(season_rules, "2027-01")["#P2L"] == "lazy"


def test_published_reader_uses_majority_primary_and_reads_document_once(monkeypatch):
    read = AsyncMock(return_value={
        "revision": 1, "owner": "fixture", "lease_until": state.utcnow() + timedelta(seconds=30),
        "payload": b"fixture",
    })
    seen = []

    def with_options(**options):
        seen.append(options)
        return SimpleNamespace(find_one=read)

    monkeypatch.setattr(state, "decode", lambda document: sqlite3.connect(":memory:"))
    monkeypatch.setattr(state, "cwl_hosting_pools", lambda db, cycle: {cycle: "main"})
    mongo = SimpleNamespace(cwl_dashboard_state=SimpleNamespace(with_options=with_options))

    assert asyncio.run(state.read_cwl_hosting_pools(mongo, "2027-01")) == {"2027-01": "main"}
    assert seen[0]["read_concern"].level == "majority"
    assert seen[0]["read_preference"] == state.ReadPreference.PRIMARY
    read.assert_awaited_once_with({"_id": "warriors-united-dashboard"})



def test_confirmed_missing_snapshot_is_history_only():
    collection = SimpleNamespace(find_one=AsyncMock(return_value=None))
    collection.with_options = lambda **options: collection
    mongo = SimpleNamespace(cwl_dashboard_state=collection)
    assert asyncio.run(state.read_cwl_hosting_pools(mongo, "2027-01")) == {}
