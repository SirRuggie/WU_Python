"""Isolated saved FWA Rep list for strike-processing regression fixtures."""
import sqlite3

import pytest


@pytest.fixture(scope="session")
def strike_rep_database(tmp_path_factory):
    path = tmp_path_factory.mktemp("strike-reps") / "fixture.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE bonus_raffle_rep_accounts (tag TEXT PRIMARY KEY)")
    return path


@pytest.fixture(autouse=True)
def strike_rep_environment(request, monkeypatch, strike_rep_database):
    if request.module.__name__.split(".")[-1].startswith(("test_strike", "test_fwa_war_plan")):
        monkeypatch.setenv("CWL_WEB_DB_PATH", str(strike_rep_database))
