# CWL Dashboard

Open `/manage` → **CWL**. Administrator permission is required and rechecked on every action. The private editor opens the current month and retains your setup across months and bot restarts.

## Publish Final Roster

Choose **Publish Final Roster** on the opening screen. **Both** is selected initially; Main CWL and Lazy CWL are also available separately. Existing spreadsheet links and saved announcements are reused.

Press **Publish to Both Channels** to send immediately, without a required preview or confirmation. Each audience has optional Edit message, Change link, and Preview controls. Each successful send shows View post. Retry failed announcement sends only failed audiences; successful announcements are not duplicated. Automatic signup reminders can remain paused while publishing a final roster.

## Editing

Messages contains the Main and Lazy templates. Submitted text, link, artwork, channel, and ping-role changes save automatically for future posts. There is no separate Save step. Dismissing a modal cancels its unsubmitted input. Preview never pings members, and saving does not send a message or rewrite an existing announcement.

Artwork supports PNG, JPG, GIF, and WEBP up to 10 MB. Existing Upload replacement, Restore default image, and template customization tools remain available. Saving content does not apply a previously rejected timing edit. Concurrent edits use revision checks.

## Signup Reminders

The screen shows running/paused/problem status, the next send, and the latest delivery result. Choose Main CWL, Lazy CWL, or Both; edit signup opening, closing, and reminder timing. Valid submissions save automatically. Running schedules update upcoming messages; paused schedules remain paused. Use Start Reminders or Pause Reminders separately. New setups do not start simply because a form was submitted.

The signup-open message waits while the member season's signups are closed. Staff are
alerted. It sends once signups open. Signups never open automatically.

Staff alert channel for reminder holds: not configured; dashboard only.

This gate is limited to the existing WU dashboard guild. The worker reads the
majority-committed recovery head into memory without opening the dashboard SQL
file, acquiring its writer lease, or changing signup state. Closed/not-draft
occurrences stay durably held; an unavailable state is a separate durable wait.
A campaign month posts that month's roster and then opens signups for the next
month: the December campaign's signup message is for the January member season
(`signup_season_cycle`, 2026-12-22). Opening that next member month releases eligible
held copy through its existing claim and receipt path. A hold bound to a season of
another month is void and is retired; a hold bound to another season of the same
month never moves. Changed dates, disabled or replaced copy, skipped events
and changed member months do not replay obsolete holds. A permanent pre-POST
reservation prevents automatic retries after cancellation or uncertain delivery.
A fresh state read immediately precedes that reservation; SQL/Mongo/Discord are
not one transaction, so a later staff change can still race the Discord POST.

Choose evenly spaced reminders or an hourly gap. The final reminder is included in the pattern, with an editable lead time before signups close. Minimum spacing remains available. The setup repeats monthly until manually changed and never resets at month rollover. Specific-date inputs also carry forward as monthly rules. Monthly days 29–31 clamp to the last day in shorter months.

Times are entered in the displayed campaign timezone; Discord timestamps display in the viewer's local timezone. Invalid timing retains the previous active schedule and reports the problem. Previously sent messages are not resent. Skip this message retains its confirmation. Failed reminders have a contextual retry action.

## Related tools

**CWL Return Pings** manages saved clan members and return pings, not the published assignment spreadsheet. See [CWL Return Pings](lazycwl-dashboard.md) and the [agreed War Operations decisions](war-operations-ux-review.md).

The retired `/cwl dashboard` and `/cwl rosters` slash-command entry points remain retired. Use `/manage`.

## Dashboard database recovery (2026-10-21)

Production entrypoint `python -m cwl_web` now requires the Mongo recovery head.
SQLite is the relational working copy, not the sole durable copy. The storage
owner is `utils/cwl_dashboard_state.py`; collection alias `cwl_dashboard_state`
defaults to `settings.cwl_dashboard_state` and follows `MONGODB_ROUTES`. Its one
head contains a compressed, checksummed SQL image of **every** dashboard table,
including signups, assignments, publications, bonus draws/delivery reservations,
trial weights and history, sessions, and pending outboxes. These are recovery
images, not a migration to individual Mongo documents per signup. No TTL applies.

For changed transactions, publish the candidate image with majority+journal
acknowledgement and a revision/owner compare-and-set **before** local commit and
before HTTP success. On acknowledgement uncertainty, fence further local reads
and writes; restart and recover Mongo's authoritative result before retrying.
A notification reservation is checkpointed before delivery, so recovery does not
silently retry an uncertain Discord send. A local commit failure also fences the
process. A server crash after Mongo acceptance can preserve a change whose HTTP
response was lost; check the recovered result instead of assuming it failed.

The writer lease is renewed every 20 seconds and expires after 90 seconds.
A second server must wait for a crashed writer's lease to expire; a clean stop
releases it. Revision and owner checks fence the old writer. Use synchronized
system clocks. The local process lock also prevents recovery racing the running
service. Mongo outages fail saves closed; the service logs a critical error and
needs restart after connectivity is restored. Do not bypass this by running
`create_app` directly in production or editing SQLite while the service runs.

### Changed-part image compatibility (404, December 31, 2026)

The reader release (PR 1) accepts both image formats. Its publisher continues
writing format 1. Format 1 stores one zlib-compressed SQL dump in `payload`.
Format 2 stores an ordered `parts` list of lowercase raw SHA-256 strings in the
same head, with the same owner, lease, revision, write token, saved time, total
raw size, total checksum and table counts. Each part is in the same routed
collection with `_id` equal to its raw hash, a zlib `payload`, `raw_bytes`, and
`last_used_at`. Concatenating raw fragments in manifest order yields the SQL
image. A part is bounded to 256 KiB raw. Whole-image bounds remain 64 MiB raw and
12 MiB compressed across all parts. Readers verify every part and the ordered
image before executing SQL, then check integrity, foreign keys and table counts.

The writer release (PR 2) groups rows by fixed rowid ranges and raw part size.
It retains observable rowids for rowid tables, including sparse rowids, and
handles tables without rowids. The image also retains schema, indexes, triggers
and SQLite sequences. Parts carried forward from the last confirmed head are already verified.
Before publishing, the writer checks and refreshes only the other referenced
parts. Missing parts upload in bounded BSON batches with majority and journal
acknowledgement. The head changes with the existing owner and revision
compare-and-set. A write from the same owner can renew an expired lease.
A different owner or revision loses the compare-and-set.

The application commits SQLite and returns success after Mongo confirms the
head. Uncertain results fence the writer. Recovery accepts a known receipt and
uses a bounded process-local cache of verified parts to fetch only missing
hashes. A fresh process verifies and downloads all referenced parts. Recovery
never retries an application save.

Maintenance refreshes the current head's referenced parts and removes old unused
parts in batches of at most 20. Each batch is a separate job on the serialized
writer queue, so a save can run before the next batch. A pass ends when the
backlog clears or its time budget expires. The cleanup transaction guards the
exact head receipt and owner lease and matches each candidate's prior timestamp
before deleting it. Each transaction has a two-second deadline and a failed
pass leaves save state intact. If PyMongo resends a commit, it resends the same
transaction commit without replaying the callback.

Readers reread the head once when a part is missing and then fail closed.
Async snapshot readers use one bounded cursor to fetch parts with
majority/primary read concerns and reject missing, unexpected and duplicate
part identities.

The recovery CLI verifies and exports both formats. Apply tools compare local
SQL with the decoded canonical image when the current head uses format 2. The
standard Mongo backup excludes the routed dashboard collection from the
database-wide export. It exports the dashboard head, the parts referenced by
that head, and non-part documents such as role progress in a filtered
collection dump. It preserves index and collection options metadata. If the
export is missing a referenced part, the backup rereads the head and retries
only the routed collection once. The complete replacement image and metadata
are verified before staging. Other collections retain their first exports.

The routed collection and exactly one head are required whenever its database
belongs to the export scope. Other database-only exports retain their explicit
scope. The backup manifest records the namespace for restore verification.
Legacy manifests without namespace metadata use the configured route and fail
closed when the expected head is unavailable. Restore verification decodes the
exported image. The export remains a logical backup with no cross-collection
point-in-time guarantee.

Release PR 1 to both WU Wizard and the dashboard backend before enabling PR 2.
Format 2 preserves complete typed SQLite values, including TEXT that contains
an embedded U+0000. Format 1 truncates that TEXT at its first U+0000 during
encoding. The format 1 writer and input validation stay as they are.

The normal rollback fixture checks exact rows, types and schema at every phase.
A separate synthetic U+0000 fixture checks that PR 1 starts on format 2 and
publishes format 1 without fencing or failing. It records the TEXT value cut
by the format 1 publish.

The dashboard uses SQLite's default DELETE journal. In the 125-account
fixture, a five-player save and full publication allowed a read of the prior
revision during a held publish. A separate synthetic transaction that modified
more data than the page-cache size blocked the read until the publisher
finished. The review report records both normal timings and the stress result.

A PR 2 rollback uses PR 1, which reads format 2 and publishes format 1 during its
normal startup. Never roll back past PR 1 while the head is format 2. Code
rollback never restores a database.

Season list metadata, signup lists, roster GET, its hosting-rule read, arrival snapshot, Auto-place preview,
publication preview and legacy announcement status use `Store.run_read`, which
opens `Store.read()` on a worker thread outside the writer queue. SQLite's
query-only snapshot returns committed data while a candidate waits for Mongo
confirmation. A hidden SQL write fails. Revision checks inside write operations
remain serialized with those writes. The plan-metadata validation, refresh-weight
validations, send/edit validations and image-post reconciliation remain on the
writer lane because they decide or perform writes.

### Initial migration

Take a fresh encrypted backup, stop `wu-cwl-demo-web.service`, then run:

```sh
./.venv/bin/python tools/backup/dashboard_recovery.py initialize --env-file .local/cwl-web.env
```

Initialization refuses to overwrite an existing Mongo head, rejects empty or
invalid SQLite, and verifies integrity/foreign keys. Start the service only after
initialization succeeds. Subsequent starts read Mongo first, restore the working
copy, run idempotent schema migrations, and checkpoint them before workers start.
A missing head or unavailable Mongo fails startup; it never creates an empty
replacement roster. The former local database is retained as `.before-mongo`.

### Replacement server and independent recovery verification

Provision the same code/dependencies, private environment (Mongo credentials,
Discord credentials, public origin), and VAPID private key from secure backup.
Set `CWL_WEB_DB_PATH` to a writable local path. Stop the old web service, or wait
for its lease to expire after a crash, then run the production entrypoint. Do
**not** run initialization on the replacement host: startup restores from Mongo.
Keep only one production bot/web deployment active to avoid unrelated bot jobs
running twice. Domain changes also require OAuth callback/DNS updates.

Verify or export without touching the live working database or acquiring its
writer lease:

```sh
./.venv/bin/python tools/backup/dashboard_recovery.py verify --env-file .local/cwl-web.env
./.venv/bin/python tools/backup/dashboard_recovery.py export --env-file .local/cwl-web.env --output /secure/new-recovered.sqlite
```

Export refuses an existing destination. Keep exported files private: they contain
session and subscription data. A Mongo recovery checkpoint is not historical
backup against mistakes/deletions. Existing encrypted Restic/R2 snapshots remain
necessary: SQLite every five minutes, Mongo on its configured timer, and daily
isolated restore verification. Keep the Restic password and service credentials
accessible independently of this server. A simultaneous loss of Mongo and this
host has the off-site backup's recovery window, not a zero-loss guarantee.

Current image safety bounds are 64 MiB uncompressed and 12 MiB compressed; an
oversize image rejects the transaction rather than silently dropping recovery.
The initial live image was approximately 43 KiB compressed (44 tables). Revisit
chunked checkpoint storage before growth approaches the limit.

Validation: isolated rollback, unavailable/ambiguous Mongo, post-Mongo/pre-local
crash, stale writer, active second writer, corrupt image/local file, seed replay,
missing head, and weight/history recovery tests. Real Mongo drill uses an
authenticated temporary loopback server via `CWL_RECOVERY_MONGOD`; it never uses
production credentials. Live source rows were independently round-tripped
read-only. No frontend controls changed; no live notification test is implied.

## Home and public game search (250, development)

Home keeps the green signup status in one summary line. Its native Show/Hide
disclosure starts closed and retains only view state in memory for the current
session and season. Staff shortcuts precede My accounts. The local Filter
accounts field appears only above ten linked accounts and never searches Clash.
Home and the sidebar share one player/clan search component.

Per Shaka1207, family matching stays in the browser over the already-authorized
linked-account and approved-clan data loaded by the existing normal readers.
Home reuses its account snapshot; the sidebar loads account display and, only
with the existing editor permission, the approved-clan directory once when
opened. Typing a query does not reload those readers or fan out player reads.
Family results appear first and retain their authorized tasks/details actions.
Family loading or failure is distinct from public search, so public rows can
arrive while family data is still loading. No new family-directory grant exists.

`GET /api/cwl/search` and `/api/cwl/search/details` accept any signed-in session
and return only whitelisted public Clash data (`source: "clash"`). The search
endpoint never resolves account links or family data. Tags (optional #, three to
twelve normalized tag characters for search) look up player and clan concurrently;
404 results are skipped. Clan-name queries require three characters. Player-name
matches use loaded family accounts only; the browser explains that rule when no
family player matches a non-tag query. Details accept the existing public tag
validator and expose public name/tag, Town Hall/clan/trophies, or clan level,
member count, war league, public-war-log flag and an official HTTPS badge URL.
Public results never imply ownership, roster weight, Discord identity or staff
access. They use the same existing details dialog in its public mode.

One process-local owner counts every search/details request against its session
hash before cache reads: twenty per minute and two hundred per hour. Quotas do
not depend on query text or cache hits. Only public provider results are cached,
for sixty seconds with at most five hundred entries and bounded in-flight reads;
combined family responses are never cached. The UI debounces 350ms, Enter uses the
same read, and older responses cannot replace a newer query. Upstream failure
keeps client-side family matches visible, with a single retry action; 429 has a
separate wait message. Query text is not logged by the feature; the existing web
runner disables request access logs. This change adds no schema, persistent data,
provider write, Discord action or migration. Focused/integrated checks and browser
review are recorded in the250 review artifact before READY; this development
section is not a live-delivery or deployment claim.
