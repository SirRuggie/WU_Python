# Dashboard local sessions and push claims

239 A2 Part 2 moves sessions and push delivery claims into the local ledger at
startup, before HTTP and workers. Part 1 is already released and remains the only
supported code rollback target. Every other dashboard table stays durable.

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

## Startup migration and recovery

Under `database_lock`, the migration holds a main `BEGIN IMMEDIATE` transaction
while reading the source. Six-, seven-, eight- and nine-column historical session
schemas are supported; missing display name/avatar default to NULL and missing
`is_bot` defaults to 0. A historical database without a push-claim table has no
claims to move. Unknown column layouts fail closed.

One local `BEGIN IMMEDIATE` transaction inserts missing source keys, preserves
identical keys and distinct local keys, and refuses divergent same-key fields.
It verifies every source key and canonical field, then commits the permanent
version/digest marker with the rows. After full integrity/schema/marker readback
and an fsynced matching completion receipt, the main transaction drops only
`push_deliveries` and `sessions`, in that order. Runtime legacy CREATE/ALTER paths
are removed. No other durable table is rewritten by this move.

A crash before local commit leaves the source intact. After local commit, the
marker makes the local ledger authoritative. Restart recovers a missing receipt
from that verified marker and removes remaining/restored legacy tables without
re-importing their rows. A crash after main cleanup but before Mongo publish is
safe for the same reason. Runtime durability recovery validates the local marker
and strips only those legacy tables from its private decoded source before strict
table, column and trigger reconciliation. It preserves the original authoritative
receipt; any other schema mismatch keeps the writer fenced and the main database
unchanged. Deleted sessions and retained send receipts cannot be resurrected by
an old Mongo snapshot.

A genuinely empty main file initializes an empty completed ledger. An existing
business database with neither legacy sessions nor a valid local ledger refuses
startup, even if both local files have been lost. If both local signals are
removed *and* an older legacy Mongo image is restored, migration history cannot
be inferred; preserve the independent receipt during recovery.

Full `quick_check`, schema and marker validation run when the ledger opens and
when the backup is verified. Every local read/write transaction checks only its
single permanent marker, including digest identity, keeping authenticated-request
validation independent of claim-ledger size. File loss, corruption or a replaced
marker raises the named-path recovery error; no operation creates a replacement.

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
The retained Part 1 revision keeps legacy mode only for an unmigrated database.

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


The no-reimport guarantee relies on at least one completion signal surviving
(Shaka 1488). If both the local SQLite ledger and `.complete` receipt are lost,
stop before starting over any pre-migration Mongo snapshot. Restore a verified
local SQLite backup and its matching receipt first; then startup uses that local
state, keeps backed-up revocations and claims, and discards the legacy tables.
An older backup cannot prove later revocations or claims; follow the reviewed
recovery procedure before resuming service.

Record the original validated receipt JSON (version and source_digest) in the
release evidence. If no local backup exists, recreate only the completion receipt
from that verified release record to preserve the fact that migration completed
and prevent legacy re-import. The receipt alone cannot recover sessions or push
claims: leave the dashboard stopped and ask Ruggie to decide the recovery
(Shaka 1489). Startup with that receipt
and no valid matching ledger must continue to fail closed. Never create an empty
ledger or reconstruct its send receipts from Mongo to resume notifications.

## Two releases

Part 1 must be released and verified before Part 2. Part 2 owns the one-time
startup row move, completion marker/receipt creation and legacy-table removal.
Ruggie supplied `release 290 part 2` on December 1, 2026 (Shaka 1486); activation
still requires Shaka APPROVED naming the full Part 2 head SHA and the documented
backup/count checks.
After Part 2, the supported code rollback target is the verified Part 1 release.
Code rollback uses the retained release and preserves the current local ledger.
