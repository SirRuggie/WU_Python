"""Restart preserves expiry and unfinished work without external requests."""
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import pytest
from cwl_web.store import Store
from utils import cwl_pool_roles as roles

USER = "111111111111111111"
OTHER = "222222222222222222"
ROLE = "333333333333333333"
NOW = datetime(2027, 1, 10, tzinfo=timezone.utc)
RECENT = datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp()
OLD = datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()


@pytest.fixture
def store(tmp_path):
    result = Store(str(tmp_path / "restart.sqlite"))
    with result.tx() as db:
        db.execute("INSERT INTO seasons(id,label) VALUES(1,'January')")
        db.execute("UPDATE member_season SET season_id=1 WHERE id=1")
        db.execute(
            "UPDATE cwl_pool_role_settings SET role_id=?,revision=2,next_expiry=? WHERE pool='main'",
            (ROLE, "2027-01-16T00:00:00+00:00"),
        )
        roles.pause_recovery(db)
    return result


def expectations(db):
    return {row["pool"]: {"revision": row["revision"], "member_basis": row["member_basis"]}
            for row in roles.snapshot(db)["pools"]}


def signup(db, uid=USER, tag="#ABC", updated="2027-01-02 00:00:00"):
    db.execute(
        "INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall,updated_at) "
        "VALUES(1,?,?,'main',0,'Member',16,?)", (tag, uid, updated),
    )
    db.execute("DELETE FROM cwl_pool_role_jobs WHERE user_id=?", (uid,))


def job(db, *, uid=USER, kind="sync", intent="add", stamp=RECENT, state="done"):
    key = ("expiry:main:2:2027-01-16T00:00:00+00:00" if kind == "scan"
           else f"fixture:{uid}:{kind}:{intent}")
    db.execute(
        "INSERT INTO cwl_pool_role_jobs(id,job_key,pool,role_id,setting_revision,kind,intent,season_id,"
        "user_id,requested_at,state,cursor,cycle_cutoff,lease_token,lease_until) "
        "VALUES(?,?,'main',?,2,?,?,1,?,?,?,'42',123,'old-token',9999999999)",
        (key,key,ROLE,kind,intent,uid,stamp,state),
    )
    return key


def audit(db, action="member_signup", *, uid=USER, tag="#ABC", stamp="2027-01-02 00:00:00", before=None, pool="main"):
    after = {"season_id":1,"tag":tag,"user_id":uid,"pool":pool}
    db.execute(
        "INSERT INTO roster_audit(season_id,tag,actor_id,action,before_json,after_json,created_at) VALUES(1,?,'actor',?,?,?,?)",
        (tag,action,json.dumps(before),json.dumps(after),stamp),
    )


@pytest.mark.parametrize("state", ["done", "failed", "superseded", "pending", "leased"])
def test_current_add_proof_requeues_and_preserves_settings_and_requested_time(store, state):
    with store.tx() as db:
        signup(db)
        key=job(db,state=state)
        before=[dict(r) for r in db.execute("SELECT * FROM cwl_pool_role_settings")]
        result=roles.restart(db,expectations(db),"actor",now=NOW)
        current=dict(db.execute("SELECT * FROM cwl_pool_role_jobs WHERE id=?",(key,)).fetchone())
        assert current["requested_at"] == RECENT
        assert (current["state"],current["generation"],current["attempts"],current["next_at"]) == ("pending",2,0,0)
        assert current["lease_token"] is None and current["lease_until"] is None
        assert [dict(r) for r in db.execute("SELECT * FROM cwl_pool_role_settings")] == before
        assert result["unverified"] == {"main":0,"lazy":0}


@pytest.mark.parametrize("action,before", [
    ("member_signup",None),("staff_signup",None),
    ("member_pool_change",{"pool":"lazy"}),("staff_pool_change",{"signup":{"pool":"lazy"}}),
])
def test_current_creation_or_move_audit_is_a_proof_without_a_job(store,action,before):
    with store.tx() as db:
        signup(db)
        audit(db,action,before=before)
        result=roles.restart(db,expectations(db),"actor",now=NOW)
        rows=db.execute("SELECT * FROM cwl_pool_role_jobs WHERE kind='sync'").fetchall()
        assert len(rows)==1 and rows[0]["requested_at"]==RECENT
        assert result["unverified"]["main"]==0


def test_an_edit_after_cutoff_does_not_revive_old_signup(store):
    with store.tx() as db:
        signup(db)
        audit(db,stamp="2026-12-01 00:00:00")
        audit(db,stamp="2027-01-03 00:00:00",before={"pool":"main"})
        roles.restart(db,expectations(db),"actor",now=NOW)
        assert not db.execute("SELECT * FROM cwl_pool_role_jobs").fetchall()


def test_a_different_current_incarnation_cannot_use_an_old_audit(store):
    with store.tx() as db:
        signup(db)
        audit(db,uid=OTHER)
        result=roles.restart(db,expectations(db),"actor",now=NOW)
        assert result["unverified"]["main"]==1
        assert not db.execute("SELECT * FROM cwl_pool_role_jobs").fetchall()


def test_unknown_member_does_not_block_proven_member_or_lose_pending_removal(store):
    with store.tx() as db:
        signup(db)
        signup(db,uid=OTHER,tag="#DEF")
        removal=job(db,kind="remove",state="leased")
        add=job(db,uid=OTHER)
        result=roles.restart(db,expectations(db),"actor",now=NOW)
        assert result["unverified"]=={"main":1,"lazy":0}
        row=dict(db.execute("SELECT * FROM cwl_pool_role_jobs WHERE id=?",(removal,)).fetchone())
        assert (row["kind"],row["cursor"],row["cycle_cutoff"],row["state"],row["generation"])==("remove","42",123,"pending",2)
        assert not roles.validate(db,removal,"old-token",1)["valid"]
        assert db.execute("SELECT state FROM cwl_pool_role_jobs WHERE id=?",(add,)).fetchone()[0]=="pending"
        record=db.execute("SELECT details_json,actor_id FROM cwl_pool_role_audit WHERE action='work_restarted'").fetchone()
        assert json.loads(record[0])["unverified"]=={"main":1,"lazy":0}
        assert USER not in record[0] and OTHER not in record[0] and record[1]=="actor"


@pytest.mark.parametrize("kind,intent", [("sync","cancel"),("sync","add"),("scan","add"),("remove","add")])
def test_pending_and_leased_unknown_work_is_preserved(store,kind,intent):
    with store.tx() as db:
        signup(db)
        key=job(db,kind=kind,intent=intent,stamp=OLD,state="leased")
        roles.restart(db,expectations(db),"actor",now=NOW)
        row=dict(db.execute("SELECT * FROM cwl_pool_role_jobs WHERE id=?",(key,)).fetchone())
        assert (row["kind"],row["intent"],row["cursor"],row["cycle_cutoff"],row["requested_at"]) == (kind,intent,"42",123,OLD)
        assert (row["state"],row["generation"])==("pending",2)


def test_overdue_restart_keeps_latest_cleanup_due_and_old_removal_runs(store):
    later=datetime(2027,2,17,tzinfo=timezone.utc)
    with store.tx() as db:
        signup(db,updated="2026-12-01 00:00:00")
        old=job(db,stamp=OLD,state="pending")
        before=db.execute("SELECT next_expiry FROM cwl_pool_role_settings WHERE pool='main'").fetchone()[0]
        roles.restart(db,expectations(db),"actor",now=later)
        assert db.execute("SELECT next_expiry FROM cwl_pool_role_settings WHERE pool='main'").fetchone()[0]==before
        scan=roles.claim(db,now=later)
        assert scan["kind"]=="scan"
        assert scan["cycle_cutoff"]==datetime(2027,2,16,tzinfo=timezone.utc).timestamp()
        assert db.execute("SELECT state FROM cwl_pool_role_jobs WHERE id=?",(old,)).fetchone()[0]=="superseded"
        assert roles.finish(
            db, scan["id"], scan["lease_token"], scan["generation"],
            page=[USER], cursor=USER,
        ) == {"accepted": True}
        continuation = roles.claim(db, now=later + timedelta(seconds=4))
        assert continuation["kind"] == "scan"
        assert roles.finish(
            db, continuation["id"], continuation["lease_token"], continuation["generation"],
            page=[], cursor=USER,
        ) == {"accepted": True}
        removal = roles.claim(db, now=later + timedelta(seconds=8))
        assert removal["kind"] == "remove" and removal["user_id"] == USER
        assert removal["skip"] is False


def test_stale_basis_revision_not_paused_and_failed_commit_keep_state(store):
    with store.tx() as db:
        expected=expectations(db)
    for field,value in (("revision",1),("member_basis","stale")):
        with pytest.raises(roles.Conflict), store.tx() as db:
            stale={pool:dict(row) for pool,row in expected.items()}
            stale["main"][field]=value
            roles.restart(db,stale,"actor",now=NOW)
    with pytest.raises(RuntimeError), store.tx() as db:
        roles.restart(db,expected,"actor",now=NOW)
        raise RuntimeError("commit failed")
    with store.read() as db:
        assert roles.recovery_paused(db)
        assert not db.execute("SELECT * FROM cwl_pool_role_audit WHERE action='work_restarted'").fetchall()
    with store.tx() as db:
        roles.restart(db,expected,"actor",now=NOW)
        with pytest.raises(roles.Conflict):
            roles.restart(db,expected,"actor",now=NOW)


def test_two_unknown_members_are_counted_without_new_adds_and_off_pool_stays_off(store):
    with store.tx() as db:
        signup(db)
        signup(db,uid=OTHER,tag="#DEF")
        result=roles.restart(db,expectations(db),"actor",now=NOW)
        assert result["unverified"]=={"main":2,"lazy":0}
        assert not db.execute("SELECT * FROM cwl_pool_role_jobs").fetchall()
        assert db.execute("SELECT role_id FROM cwl_pool_role_settings WHERE pool='lazy'").fetchone()[0] is None


def test_corrupt_stored_job_keeps_the_pause(store):
    with store.tx() as db:
        signup(db)
        key=job(db)
        db.execute("UPDATE cwl_pool_role_jobs SET kind='invalid' WHERE id=?",(key,))
        with pytest.raises(roles.Conflict):
            roles.restart(db,expectations(db),"actor",now=NOW)
        assert roles.recovery_paused(db)


def test_unknown_pending_removal_still_claims_and_old_lease_cannot_finish(store):
    with store.tx() as db:
        signup(db)
        key=job(db,kind="remove",state="leased")
        roles.restart(db,expectations(db),"actor",now=NOW)
        assert roles.owned(db,key,"old-token",1) is None
        assert roles.finish(db,key,"old-token",1) == {"accepted": False}
        current=roles.claim(db,now=NOW)
        assert current["id"]==key and current["kind"]=="remove" and current["skip"] is False


def test_unknown_member_in_both_pools_has_one_distinct_count(store):
    with store.tx() as db:
        signup(db)
        db.execute(
            "UPDATE cwl_pool_role_settings SET role_id=?,next_expiry=? WHERE pool='lazy'",
            (ROLE, "2027-01-16T00:00:00+00:00"),
        )
        db.execute(
            "INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) "
            "VALUES(1,'#DEF',?,'lazy',0,'Member',16)", (USER,),
        )
        db.execute("DELETE FROM cwl_pool_role_jobs")
        result = roles.restart(db, expectations(db), "actor", now=NOW)
        assert result["unverified"] == {"main": 1, "lazy": 1}
        assert result["unverified_count"] == 1
        details = json.loads(db.execute(
            "SELECT details_json FROM cwl_pool_role_audit WHERE action='work_restarted'"
        ).fetchone()[0])
        assert details["unverified_count"] == 1 and USER not in json.dumps(details)


def test_an_old_account_does_not_hide_an_unverified_account_of_the_same_member(store):
    with store.tx() as db:
        signup(db, tag="#OLD")
        audit(db, tag="#OLD", stamp="2026-12-01 00:00:00")
        signup(db, tag="#UNKNOWN")
        result = roles.restart(db, expectations(db), "actor", now=NOW)
        assert result["unverified"] == {"main": 1, "lazy": 0}
        assert result["unverified_count"] == 1
        assert not db.execute("SELECT * FROM cwl_pool_role_jobs").fetchall()


def test_restart_with_all_roles_off_is_not_paused_work(store):
    with store.tx() as db:
        db.execute("UPDATE cwl_pool_role_settings SET role_id=NULL")
        assert roles.work_state(db, recovery_error="Fixture pause", last_contact=0, now=9999) == "ok"
        with pytest.raises(roles.Conflict):
            roles.restart(db, expectations(db), "actor", recovery_error="Fixture pause", now=NOW)
        assert roles.recovery_paused(db)
        assert not db.execute("SELECT * FROM cwl_pool_role_audit WHERE action='work_restarted'").fetchall()


def test_audit_only_restart_add_is_superseded_by_later_withdrawal(store):
    with store.tx() as db:
        signup(db)
        audit(db)
        roles.restart(db, expectations(db), "actor", now=NOW)
        add = dict(db.execute("SELECT * FROM cwl_pool_role_jobs WHERE intent='add'").fetchone())
        assert add["job_key"] == f"sync:main:1:{USER}:2"
        db.execute("DELETE FROM signups WHERE season_id=1 AND user_id=?", (USER,))
        queued = dict(db.execute("SELECT * FROM cwl_pool_role_jobs WHERE job_key=?", (add["job_key"],)).fetchone())
        assert queued["intent"] == "cancel"
        removal = dict(queued, kind="remove", cycle_cutoff=RECENT)
        assert not roles.skip_change(db, removal)


def test_snapshot_waiting_includes_sync_work_while_expiry_stage_is_shown(store):
    with store.tx() as db:
        signup(db)
        job(db, kind="sync", state="pending")
        job(db, kind="scan", state="pending")
        job(db, kind="remove", state="pending")
        snapshot = roles.snapshot(db)
        assert snapshot["waiting"] == 3
        main = next(row for row in snapshot["pools"] if row["pool"] == "main")
        assert main["stage"] == "expiry"
        assert main["progress"].get("pending", 0) < snapshot["waiting"]


def test_cancelled_request_after_commit_still_clears_local_gate_once(store):
    import asyncio
    import threading

    async def check():
        entered = threading.Event()
        release = threading.Event()
        store.role_recovery_error = "Fixture pause"
        with store.read() as db:
            expected = expectations(db)

        def committed():
            entered.set()
            release.wait(5)
            store.role_recovery_error = None

        task = asyncio.create_task(store.run_tx(
            lambda db: roles.restart(db, expected, "actor", now=NOW),
            after_commit=committed,
        ))
        assert await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert store.role_recovery_error is None
        with store.tx() as db:
            assert not roles.recovery_paused(db)
            assert db.execute("SELECT COUNT(*) FROM cwl_pool_role_audit WHERE action='work_restarted'").fetchone()[0] == 1
            with pytest.raises(roles.Conflict):
                roles.restart(db, expected, "actor", now=NOW)

    asyncio.run(check())


def test_cancelled_restart_before_writer_starts_keeps_pause(store):
    import asyncio
    import threading

    async def check():
        entered = threading.Event()
        release = threading.Event()
        blocker = asyncio.create_task(store.run_writer(
            lambda: (entered.set(), release.wait(5))
        ))
        assert await asyncio.to_thread(entered.wait, 5)
        with store.read() as db:
            expected = expectations(db)
        store.role_recovery_error = "Fixture pause"
        task = asyncio.create_task(store.run_tx(
            lambda db: roles.restart(db, expected, "actor", now=NOW),
            after_commit=lambda: setattr(store, "role_recovery_error", None),
        ))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await blocker
        assert store.role_recovery_error == "Fixture pause"
        with store.read() as db:
            assert roles.recovery_paused(db)
            assert not db.execute("SELECT * FROM cwl_pool_role_audit WHERE action='work_restarted'").fetchall()

    asyncio.run(check())


def test_audit_proven_add_preserves_a_canonical_pending_cancel(store):
    with store.tx() as db:
        signup(db)
        audit(db)
        retained = job(db, intent="cancel", state="pending")
        canonical = f"sync:main:1:{USER}:2"
        db.execute("UPDATE cwl_pool_role_jobs SET job_key=? WHERE id=?", (canonical, retained))
        roles.restart(db, expectations(db), "actor", now=NOW)
        cancellation = dict(db.execute("SELECT * FROM cwl_pool_role_jobs WHERE id=?", (retained,)).fetchone())
        assert cancellation["intent"] == "cancel" and cancellation["state"] == "pending"
        assert (cancellation["cursor"], cancellation["cycle_cutoff"], cancellation["requested_at"]) == ("42", 123, RECENT)
        add = dict(db.execute("SELECT * FROM cwl_pool_role_jobs WHERE job_key=?", (canonical,)).fetchone())
        assert add["intent"] == "add"
        db.execute("DELETE FROM signups WHERE season_id=1 AND user_id=?", (USER,))
        assert not roles.skip_change(db, dict(add, kind="remove", cycle_cutoff=RECENT))
