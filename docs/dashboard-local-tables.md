# Dashboard local sessions and push claims

239 A2 Part 1 is the compatibility release. Before migration, dashboard sessions
and push delivery claims continue to use the durable dashboard database. After a
completed migration, the same code uses the separate local ledger. Part 1 moves
zero rows and retains any legacy tables restored by an older Mongo snapshot.
Authentication and push delivery in completed mode use the local ledger as the
authority.

## Files and storage owner

For a dashboard database at `<main>`, the local ledger is
`<main>.local.sqlite3`. Its independent completion receipt is
`<main>.local.sqlite3.complete`. `utils/dashboard_local_store.py` owns the schema,
validation and all local session and claim operations. The ledger uses WAL,
FULL synchronization and mode 0600. The receipt is atomically written with mode
0600, followed by file and directory fsync.

The local file contains all nine existing session fields, push claims keyed by
subscription/event/offset, and one permanent completion marker with version and
source digest. The receipt repeats the version and digest. Either completion
signal selects migrated mode. A valid marker can recover a missing receipt once,
with a startup log. An existing receipt requires a valid matching local marker.

A missing, unreadable, corrupt, unmarked or wrong-schema local ledger after
completion stops startup. The error names the file and directs the operator to
restore its verified SQLite backup with the marker. This also applies when an
older Mongo recovery image contains legacy session or claim tables. Code cannot
infer migration history if an operator removes both the local ledger and its
independent receipt, so recovery must preserve the receipt alongside the ledger.

## Sessions

Token hashes, expiry checks, CSRF, avatar/display names, identity and the existing
30-day cookie policy retain their behavior. Successful OAuth sign-in prunes
expired sessions and inserts the new session in one local transaction. Name
attribution selects the latest session by expiry, including an expired session.
Authentication still checks the dashboard durability fence.

Logout in completed mode commits local session revocation first. If requested,
it then removes the owned durable push subscription and clears the local claims
in the same ordered writer callback. A cleanup failure returns an error explaining
that sign-out succeeded but notifications could not be turned off. The session
remains revoked. The JSON 503 carries an explicit `signed_out: true` outcome and
clears the session cookie. The dashboard reuses its signed-out cleanup, clears
cached snapshots and CSRF state, and shows the cleanup message on the sign-in
screen. A successful response requires both requested steps to finish.
Legacy mode retains its existing single-file logout transaction.

## Push claims and durable subscriptions

Push subscriptions and every other dashboard business table remain durable.
Before claiming a delivery, one existing dashboard writer callback re-reads and
compares the full captured subscription row, then commits the local
`INSERT OR IGNORE`. A confirmed new claim permits one send. Failure, cancellation
or an unknown HTTP result retains the claim through restart.

Explicit unsubscribe confirms the owned durable delete before clearing local
claims. Expired delivery results also compare the captured subscription so they
preserve a newer edit. The serialized writer also captures a process-local
subscription generation and changes it on deletion and recreation. Stale claim
or expired-send work must match that identity, including a byte-identical
recreation within the same second. New subscription creation clears confirmed orphan claims
before inserting the durable parent. Existing subscription updates retain their
claims. Startup orphan cleanup checks the current durable parent set. Local-only
session, claim and pruning operations leave the Mongo revision unchanged.

## Backup and restore

The existing CWL backup job snapshots the main database and completed local ledger
using SQLite's online backup API. It stores the local artifact beside the staged
`cwl.sqlite`, plus its completion receipt, count map and both SHA-256 hashes. The
recovery verification checks the marker, schema, hashes and local counts. The two
files are captured sequentially while normal writes may continue.

For approved disaster recovery, stop the dashboard and restore the verified
`<main>.local.sqlite3` and `<main>.local.sqlite3.complete` pair to the recorded
paths with mode 0600 before starting the compatible code. Preserve both files
when transferring the dashboard to another host. Use the SQLite backup API for
a running ledger, because live WAL data belongs to the committed snapshot.

## Two releases

Part 1 must be released and verified before Part 2. Part 2 owns the one-time
startup row move, completion marker/receipt creation and legacy-table removal.
It requires the separate quoted owner release instruction `release 290 part 2`.
After Part 2, the supported code rollback target is the verified Part 1 release.
Code rollback uses the retained release and preserves the current local ledger.
