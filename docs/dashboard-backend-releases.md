# Dashboard backend releases

## Dashboard image formats — 404 release order

Release PR 1, the dual-format reader, to both WU Wizard and the dashboard backend
before releasing PR 2, the changed-part writer. Record both runtime revisions
and list other merged changes picked up by each restart. PR 1 keeps writing
format 1. PR 2 requires the owner's explicit “release part 2”, a verified backup,
and the existing exact protected-count checks.

Do not roll back past PR 1 while the recovery head is format 2. Rollback from
PR 2 uses the PR 1 build on both services. PR 1 reads the existing parts and
writes format 1 through normal startup publishing. Never restore a database to
roll back code. Verify the head and all its parts in the exported Mongo backup;
the backup exports only the routed dashboard head, its referenced parts, and
non-part documents, with collection metadata. A missing part requires rereading
the head and retrying only this collection.
Before releasing PR 2, verify that the workspace checkout used by the hourly
backup has the filtered dashboard export and scoped retry tool. Coordinate that workspace update
through the release owner. The backup timer and monitor use their existing
configuration.

For PR 2, capture the pre-release image format and the exact protected counts.
After the normal switch, verify the writer revision, confirm that the head and
all referenced parts decode successfully, and compare the protected counts.
Measure existing saves through read-only observations. Roll back code to PR 1
if readiness, recovery verification or a protected-count check fails.

## Dependency installation step (239 Part D)

For an authorized dependency-changing backend/bot release, install the generated
`requirements.lock` from the clean merged checkout with the target runtime
venv's pip. Keep package installation separate from fixture-only validation:

```bash
"$runtime_python" -m pip install -r "$clean_checkout/requirements.lock"
```

Do not re-resolve `requirements.txt` during release. Verify the lock's exact
name/version differences against both installed runtimes before switching code,
and retain the recorded versions for rollback planning. A code-only release
keeps the existing shared dependencies. All backup, protected-count, atomic
switch, readiness, smoke and rollback procedures remain unchanged.


## Strikes-activity-1 — October 31, 2026

PR [#109](https://github.com/SirRuggie/WU_Python/pull/109), tag `strikes-activity-1`,
revision `df1ef46ea683dbfa3ca8c8f2c399e7b3fd2fb95a`. Claude accepted runtime
`4aee816` in214; `cdf8d8c` adds the requested limitations. A's seed-free
observation passed before activation, and A release docs PR113 merged first.
Bot, backend and external immutable frontend activated at19:35:53EDT.
Bot PID667192 and backend PID667517 passed two readiness samples; runtime imports,
startup journals, exact protected state and public assets passed.

The first backfill completed by19:39:12:25/25clans,178cached wars, no failed
clans,560/560player documents on version3. Collection585documents/3,834,464bytes
(3.657MiB versus the approximately10MiB estimate):560players and25derived clan
caches. Protected state stayed3,560active strikes/301accounts/581profiles/
274eligible replacement rows, with identical streaks. No TTL indexes changed.
A read-only probe using the dashboard environment resolved512Discord IDs and
479names across563roster accounts;1,448directory members were read. No test
messages or notification delivery were attempted. An initial probe omitted the
dashboard environment and reported an empty cache; the configured repeat above
supersedes that diagnostic result.

Validation before release:5,489guarded backend tests/26skips/221subtests,
1,179frontend tests, TypeScript/build,76focused backend cases, five real Mongo
checks, eight mutation kills, and all seven integrated layout stages. Narrow/wide
fixture screenshots and79measurements were reviewed. Known limitations remain:
a moved player's old-clan unread war can carry a chain; sampled FWA history had
unknown October20–29coverage. See member-activity.md; these are accepted gaps.

Mongo archives were restored and checked in isolated Mongo. Actual SQLite backup
and integrity/count verification are retained under repository
`.local/member-activity-page-1-backup-20261031T232958Z`; Mongo evidence is under
`.local/member-activity-page-1-mongo-20261031T225930Z`. SQLite protected tables,
lineup cache and unrelated service drop-ins were unchanged. The initial helper
CLI was a no-op; explicit `data.backup()` produced the verified fresh backup
before activation. Release evidence:
`/tmp/wu-activity-page-release/{live.json,activation.log,backup-result.json,
first-backfill.json,name-coverage.json,name-coverage-observed.log}`.

Public entry `index-8-BLJHk9.js` SHA256
`bd4d06a5533d7bac76817f82ff9677466e6e1efa224ffd2622a48a120dde9fed`;
Strikes JS `StrikesWorkspace-D-cuRiXo.js` SHA256
`38572a5d62e9fd95e4b06640dfdd82d12e579615facb6211e89c80c91473c673`;
Strikes CSS `StrikesWorkspace-DmM9-KnT.css` SHA256
`f3e1bd23e4421366cbf82bfc54d2a4d5566105b69057c06e4d752ea39cc92116`.
All matched the immutable tagged manifest after the atomic switch.

Rollback retains bot/backend `44142eb` and independent frontend `26fc7da`.
Use the guarded `/tmp/wu-activity-page-release/activate.py rollback` only for an
actual rollback: stop bot, export/hash/read back the derived clan caches, delete
only exact kind/ID/revision matches, downgrade, then lease/readiness gates.
Player-shaped documents are refused. Preserve player recent_wars, TTL indexes
and all protected data; do not restore the database. The full coordinator was
rehearsed with isolated real Mongo: two caches removed, two player documents
unchanged, old A reader saw no metadata. No rollback was executed.

Claude read-only production smoke220 **PASSED** at360/1440: activity rows and
search populated, no overflow or list loop, only GET requests in the observed
flow. One console503 had no identified source. Tracking initially showed four
clans needing review; a later read-only query showed six behind, two with
unresolved accounts (2 and5), zero skipped wars and zero quarantined snapshots.
These counts are time dependent; no Retry or resolve was pressed. A separate
45-second diagnostic read found287unique linked owners and16quarantined
ownership conflicts, which are distinct from quarantined wars. Poppa had no
matching current directory display name; this does not establish the absence
of links under another nickname. PR112 subsequently activated with the B bot
unchanged; its smoke and documentation are tracked separately.


## Member-activity-1 — October 31, 2026

PR [#108](https://github.com/SirRuggie/WU_Python/pull/108), tag `member-activity-1`,
backend/bot `44142ebffd648e0d5560e3002e5792715d4713fc`. Claude ACCEPT203 and
read-only SMOKE206 passed. The first-hour checkpoint returned REVIEW for a seed
overlap; the required seed-free follow-up passed at 19:21 per reviews209–211.

The bot owns paced official-player observations, bounded raid membership evidence
and a separate ClashKing observed-attack seed. Persistent activity has one owner;
unresolved or quarantined wars have no TTL. Review holds require an authorized,
audited, revision-checked staff resolution. No live test messages were sent.

Accepted source validation:5,441 backend passed,19 skipped,221 subtests; four real
isolated Mongo checks and22 killed mutations. Clean tagged build, archive hashes,
network-blocked runtime imports in dashboard and bot venvs passed. The required
war-reminder check passed212 backend and35 frontend tests, one skipped. BotPID514877
and backendPID515068 passed startup/readiness; public entry `index-DAigbCmj.js`
SHA256 `b3729886083302b9cb894e043ad8738e6a5811b66193528148c145abd35ff771`
and affected strikes assets matched the immutable manifest. The later frontend-only
outside-family-1 switch retained these backend/bot revisions and PIDs.

Production Mongo8.0.36; unresolved snapshots older than30days:0. Backups restored
and compared on a separate local mongod before enabling the three TTL indexes.
The immediate expiry plan was810 explained rows dated July23–August2:578 expired
strikes,179 exemptions,53 misses; zero war snapshots. Before/after backup, TTL and
startup, active strikes stayed3560 across301 accounts;581profiles, exact streaks
and274 replacement rows stayed identical. SQLite protected tables and all seven
lineup cache rows matched. The16:41 midpoint observed6962 remaining ledger rows
(exactly810 removed),18snapshots,581profiles,194activity documents, with protected
metrics still identical and no current-invocation activity failures or tracebacks.
At 17:22, the first-hour probe found 560 activity documents and a full sweep with
560 successful reads and zero failures; protected metrics remained identical,
public config returned 200, and neither service restarted. There were zero
tracebacks and 53 membership CAS conflicts during the 17:21:47–49 seed overlap.
Claude assessed the overlap as benign so far (209–211), requiring a subsequent
sweep with no seed batch running before PASS. The first seed batch reported
298 seeded, 213 unavailable, 50 timeouts and 50 pending; these are not final totals.
At 18:21:08 the second full tracker report again had 560 successes and zero
failures. The final seed batch finished at 18:21:21 with zero pending/retryable
work; projected persisted statuses are 324 seeded, 234 unavailable and two
accounts not requiring a seed. Current sources are 304 ClashKing, 22 official and
234 unknown. The 122-minute follow-up retained exact protected state, 6962 ledger
rows, 18 snapshots, 581 profiles and 560 activity documents, with no new CAS
conflicts or tracebacks. Service PIDs and config health remained unchanged.
At 19:21:08 the next full sweep completed with 560 successes and zero failures,
following final seed completion at 18:21:21. There were zero new activity warnings,
CAS conflicts or tracebacks; the lifetime 53 CAS warnings remain confined to the
original seed overlap. Exact protected metrics and service identities still
matched, expired-retention rows remaining were zero, and public config was 200.
The seed-free gate is PASS. The legacy probe's 55 candidate warning lines are the
53 historical CAS messages and two informational seed summaries containing
`failed: 0`; the journal-aware follow-up separates these rather than erasing
history. No bot or backend restart occurred before this gate closed.

Durable SQLite backup: repository
`.local/member-activity-1-backup-20261031T201407Z`; verified Mongo archives:
`.local/member-activity-1-retention-20261031T201506Z` and the `-apply` sibling.
Counts, hashes and collStats are retained there and under
`/tmp/wu-activity-release/{live,retention-result,mongo-post,midpoint,rollback}.json`.

Rollback preserves data: first stop the bot and remove only the three recorded TTL
indexes to prevent further expiry; never restore a database over ongoing writes.
Retain code rollback bot `248a5aadef133fd231dd6ab9243456b63d321772`, backend
`56c9ab4613c7ec5c1d052e4de17c32837dca4a50`. At the current boundary preserve the
independent Outside family frontend `26fc7dabd5cf535bf59f957db1c322e89b43c71c`.
The prepared current-boundary code/index rollback is
`"/nvme0n1-disk/Projects/Bot - Warriors United/.venv/bin/python" -I
/tmp/wu-activity-release/rollback_current.py`; it guards revisions, clean bot,
protected drop-ins, lease expiry and readiness, and never restores a database.
The original activation rollback remains evidence for its earlier boundary.
Current per-index inventory is `/tmp/wu-activity-release/rollback-current.json`.
Final observation evidence is retained privately in repository
`.local/member-activity-1-observation-20261031T232208Z`, including the original REVIEW, seed totals,
third-hour protected-state comparison and explicit gate result.

## No-war-strikes-1 — October 30, 2026

Released PR [#77](https://github.com/SirRuggie/WU_Python/pull/77), tag
`no-war-strikes-1`, frontend/backend/bot `73eda11a1e883b711bc40494f023b4d87efd5a6b`.
Includes prompts 40 and 37/41. Claude read-only smoke 131 PASSED at 360px:
20 clans on track, 5 behind, no request errors, exact NO WAR opponent setting,
and removed strike history retained. The preceding strike-scan-1 incident was
closed by Claude smoke 128; recovery observed seven state changes and five durable
finals, with zero ended observations missing. Unobserved-and-gone wars cannot be
proven absent; no speculative history import was performed.

Clean tagged checks: 4,985 backend passed, 21 skipped, 162 subtests; 1,034 frontend
passed, TypeScript/build passed. Both required pre-apply guard mutations were
killed (stale fingerprint and neutral history label). Production entry
`index-BipoOtjv.js` SHA-256
`bea1b2f126251a5c63bf144354f930b6a8138f288540f32c9413277484e80297`
and 36 affected asset hashes matched the manifest. Bot PID 3402328 and dashboard
PID 3402568 were healthy; dashboard cwd was the matching isolated backend archive.
Two consecutive config 200s passed after five attempts; anonymous protected reads
returned 401. First scanner pass covered 25 clans; current journals were clean.
No live test messages were sent. Claude smoke was read-only.

Backup: `.local/no-war-strikes-1-backup-20261030T191903Z` under the repository;
SQLite integrity passed, SHA-256
`3467f6c8fb029c3bd1c3d9383e2686ec56b167de9711881d2715de67ecc4379b`.
Twelve Mongo archives were verified. With the scanner stopped, the reviewed exact
war-key correction examined 77 rows, soft-revoked 50 strikes, relabelled two neutral
misses and left 25 unchanged. Active strikes changed 3,608 → 3,558, precisely one
per affected account; all 7,727 records were retained, all 577 profiles unchanged
during application, unrelated row hashes unchanged, no streak-review accounts.
Post-start active count remained 3,558 with zero unexplained changes. Protected
SQLite and Mongo checks passed (approved lineup cache projection reconciled).
Private per-account evidence remains outside Git; no account tags are copied here.

Evidence: `/tmp/wu-no-war-release/{live.json,correction-plan.json,correction-apply.json,
account-changes.json,mongo-postcheck.json,strike-comparison.json}`. The coordinator
waited 210 seconds after stopping the bot and verified no future identity leases
before restart. Scratch verifier fixes: explicitly empty optional Mongo test URI,
an accessible exact-tag bot import export, and recursive frontend asset staging.

Rollback code only, never restore the DB or reverse the approved revokes:
`"/nvme0n1-disk/Projects/Bot - Warriors United/.venv/bin/python" -I /tmp/wu-no-war-release/run.py rollback`.
The guarded coordinator restores frontend/backend
`cb0052dc93cc30b127e2cbe5006a06c149c43671` and bot
`c9b4ac0f5ca7f64a6fc329d06dde419af403ab46`, with lease wait and readiness/hash checks.
Current frontend/backend directories are under
`/home/ruggie/.local/share/wu-dashboard/{releases,backend}/73eda11a1e883b711bc40494f023b4d87efd5a6b`.

Later: show active versus removed counts and the No-attack war label in Find war;
bound pending staff retries for private/deferred clans and consume removed-clan
retries, with regression coverage (Claude 130–131). Neither blocks linked weights.


## Moderation-logs-1 — October 30, 2026

PR [#68](https://github.com/SirRuggie/WU_Python/pull/68), tag `moderation-logs-1`,
released frontend, isolated backend and bot at
`c494022e924994435496c3e4f0722eb781460380`. Claude ACCEPT 95 required **bot first**:
the old bot cannot resolve newly saved inherited destinations. Activation waited
for new bot PID 3015926, clean main, startup and gateway readiness, then restarted
the isolated backend (PID 3016201), waited for two consecutive public config 200s
(six attempts), and finally switched frontend assets. Anonymous commands returned
401. Current-invocation journals were clean; the old bot PID 2920748 shutdown
CancelledError is outside the new invocation and is not a new-process failure.

Claude read-only smoke 98 passed: public entry hash matched, runtime revisions
matched, and the 360px history/settings screens reflected the preserved routing.
No production **Send test**, live test message, or staff settings save was made.
Three of eight avatar reads returned 503 and fell back to initials; prompt 33 item 6
tracks that defect. Mocked transport tests do not prove real Discord delivery.

The integrated revision `1b27627` passed **4863 backend tests, 21 skipped, 162
subtests**, and **933 frontend tests**, TypeScript/build. The final tag differs
from that checked tree only in three documentation files; clean tagged `npm ci`,
933 frontend tests, TypeScript/build passed again. Seventeen mocked release
checks covered bot-first order, readiness failures, public hashes, protected data,
rollback refusal after settings changes, and late bot journal failure. Staged
1,581 backend files and 120 frontend files. The installed frontend stager's nested
asset defect required the reviewed recursive staging finalizer; it did not change
production configuration or the helper. The tag's final delta was docs only.

Read-only settings normalization was verified before and after activation:
raw settings unchanged, revision 1 retained, zero normalization writes.

| Event | Before enabled / channel / forum tag | After enabled / channel / forum tag |
| --- | --- | --- |
| Join | true / 1564485264364011580 / null | true / 1564485264364011580 / null |
| Leave | true / 1564485264364011580 / null | true / 1564485264364011580 / null |
| Kick | false / null / null | false / null / null |
| Ban | false / null / null | false / null / null |

Durable backup: repository `.local/moderation-logs-1-backup-20261030T121900Z/`.
SQLite `dashboard.sqlite3` is 1,282,048 bytes, integrity `ok`, SHA256
`ecbb1a47bd0cc6fd6e38826486e2f81612e98bff0a5a41e7e2126acc53fa295e`.
Its 58 table counts include 152 signups, 139 roster entries, 350 clan weights,
387 clan-weight history rows and 7 war lineups. Protected SQLite digest stayed
`34449fa23beafcae682188bf3d7cfddaf47b12a455f10d433119288a004cc4f7`.
Twelve Mongo JSONL archives and index inventories were verified: 3 commands,
10 command-history rows, 7,722 strike records, 1 strike settings, 0 leaves,
0 leave history, 577 profiles, 0 imports, 25 tracking, 10 war snapshots,
25 member-events rows and 0 test-audit rows. Protected definitions, policy/history
and test audit matched; raw moderation settings matched exactly. Live history
and receipts, roster profile fields, tracking snapshots and TTL imports are
explicitly volatile and were not falsely treated as frozen. Full pre/post evidence:
`/tmp/wu-moderation-release/{preflight.json,live.json,mongo-postcheck.json,backup.log}`;
durable backup manifests remain alongside the archives.

### Guarded moderation rollback

Only with rollback authorization, restore **frontend a803108**, then **backend
23235cc**, verify old-backend readiness and public assets, and only then restore
**bot b517afd**. Keep the newer bot if any gate fails. If staff has saved inherited
settings since release, the old bot may silently stop logging: stop for an explicit
effective-destination review. Never restore data to make a guard pass. Retain the
older rollback chain: back-to-top frontend→23235cc; weight-range frontend/backend
→b517afd; trigger-delete all layers→6a2f8d7.

The following commands use durable archives, not `/tmp` release coordinators.
They intentionally reject **any** raw settings change, including a same-destination
staff save. Run in one Bash session only at this exact release boundary. Preserve
absolute environment paths and the frontend-routing/storage-guard drop-ins.

```bash
set -euo pipefail
release_root=/home/ruggie/.local/share/wu-dashboard
release_sha=c494022e924994435496c3e4f0722eb781460380
old_fe=a8031084eed09ee89b8063828d4bc2c5d40cc628
old_be=23235ccf2671dfe5675f0bc98d38ab11a011ab09
old_bot=b517afd46ecfa9cc08488798eba53393ed5b649f
repo='/nvme0n1-disk/Projects/Bot - Warriors United'
dropin=/home/ruggie/.config/systemd/user/wu-cwl-demo-web.service.d
settings_unchanged() {
  PYTHONDONTWRITEBYTECODE=1 "$repo/.venv/bin/python" -I - <<'PY'
import gzip, hashlib, json, sys
from pathlib import Path
from bson import json_util
from dotenv import dotenv_values
from pymongo import MongoClient
repo = Path('/nvme0n1-disk/Projects/Bot - Warriors United')
root = Path('/home/ruggie/.local/share/wu-dashboard/backend/c494022e924994435496c3e4f0722eb781460380')
sys.path.insert(0, str(root))
from utils.mongo_routes import RoutedCollections
backup = repo / '.local/moderation-logs-1-backup-20261030T121900Z/mongo'
with gzip.open(backup / 'member_events.jsonl.gz', 'rt') as stream:
    rows = [json_util.loads(line) for line in stream]
canonical = lambda row: json_util.dumps(row, json_options=json_util.CANONICAL_JSON_OPTIONS,
                                        sort_keys=True, separators=(',', ':'))
expected = json.loads((backup / 'manifest.json').read_text())['collections']['member_events']
digest = hashlib.sha256(''.join(canonical(row) + '\n' for row in rows).encode()).hexdigest()
assert len(rows) == expected['count'] and digest == expected['protected_sha256'], 'Backup changed'
sid = 'member-events-settings:644963518025826315'
before = next((row for row in rows if row.get('_id') == sid), None)
config = dotenv_values(repo / '.env')
with MongoClient(config['MONGODB_URI'], retryWrites=False, serverSelectionTimeoutMS=10000,
                 connectTimeoutMS=10000, socketTimeoutMS=30000) as client:
    routes = RoutedCollections(client, overrides=json.loads(config.get('MONGODB_ROUTES') or '{}'))
    after = routes.member_events.find_one({'_id': sid}, max_time_ms=10000)
assert before == after, 'STOP: settings changed; review inherited destinations before old bot'
print('Raw settings match the verified release backup; no writes performed')
PY
}
test "$(readlink -f "$release_root/current")" = "$release_root/releases/$release_sha"
test "$(systemctl --user show -p WorkingDirectory --value wu-cwl-demo-web.service)" = "$release_root/backend/$release_sha"
test "$(readlink /proc/$(systemctl --user show -p MainPID --value wu-cwl-demo-web.service)/cwd)" = "$release_root/backend/$release_sha"
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot rev-parse HEAD)" = "$release_sha"
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot branch --show-current)" = main
test -z "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot status --porcelain)"
test -d "$release_root/releases/$old_fe"
test -d "$release_root/backend/$old_be"
sudo -n -u botrunner git -C /home/botrunner/wu-bot cat-file -e "$old_bot^{commit}"
settings_unchanged
preserved=$(sha256sum "$dropin/frontend-routing.conf" "$dropin/storage-guard.conf")
"$release_root/switch-release.py" "$old_fe"
printf '[Service]\nWorkingDirectory=%s/backend/%s\n' "$release_root" "$old_be" > "$dropin/release.conf"
test "$preserved" = "$(sha256sum "$dropin/frontend-routing.conf" "$dropin/storage-guard.conf")"
systemctl --user daemon-reload
systemctl --user restart wu-cwl-demo-web.service
consecutive=0
for attempt in $(seq 1 30); do
  code=$(curl --max-time 3 -sS -o /dev/null -w '%{http_code}' https://dash.warriorsunited.cc/api/cwl/config || true)
  if [ "$code" = 200 ]; then consecutive=$((consecutive + 1)); else consecutive=0; fi
  [ "$consecutive" -ge 2 ] && break
  sleep 3
done
test "$consecutive" -ge 2
systemctl --user is-active --quiet wu-cwl-demo-web.service
test "$(readlink /proc/$(systemctl --user show -p MainPID --value wu-cwl-demo-web.service)/cwd)" = "$release_root/backend/$old_be"
invocation=$(systemctl --user show -p InvocationID --value wu-cwl-demo-web.service)
test -n "$invocation"
web_journal=$(journalctl --user _SYSTEMD_INVOCATION_ID="$invocation" --no-pager)
if printf '%s' "$web_journal" | grep -Eqi 'Traceback|ModuleNotFoundError|ImportError|SyntaxError'; then exit 1; fi
# Exact retained public index and affected owning bundle, before bot downgrade.
test "$(curl --max-time 15 -fsS https://dash.warriorsunited.cc/ | sha256sum | cut -d' ' -f1)" = 884abc0df5506c94094e8c5c30c4b290f106a05654cbe7644396bbff052d1a41
test "$(curl --max-time 15 -fsS https://dash.warriorsunited.cc/assets/index-zCmtmF3Z.js | sha256sum | cut -d' ' -f1)" = 9f28a7a1b9aebbe14da09d48a5b2f94f3ee42ea9b7b5668da11929d4b774b5a0
test "$(curl --max-time 15 -fsS https://dash.warriorsunited.cc/assets/ModerationWorkspace-TKsK06cB.js | sha256sum | cut -d' ' -f1)" = 448ac5bbf55fed2fea319161086043edb9e4194e8a2a78976b348394a9ea917c
# Recheck after old backend is ready, closing the staff-save race during rollback.
settings_unchanged
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot rev-parse HEAD)" = "$release_sha"
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot branch --show-current)" = main
test -z "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot status --porcelain)"
sudo -n -u botrunner git -C /home/botrunner/wu-bot reset --hard "$old_bot"
sudo -n systemctl restart wu-bot.service
```

After the bot restart, require a new active PID, clean main at b517afd, startup and
`shard is ready:` in its new InvocationID journal, with no new traceback/import
failure. Recheck anonymous commands401, selected public asset hashes and protected
data against a fresh rollback preflight snapshot. A failure is a stop for operator
review, never a reason to restore SQLite/Mongo or retry a Discord notification.


## Weight-range-1 — October 30, 2026

PR [#64](https://github.com/SirRuggie/WU_Python/pull/64), tag `weight-range-1`,
released frontend and backend `23235ccf2671dfe5675f0bc98d38ab11a011ab09`.
The bot stayed at `b517afd46ecfa9cc08488798eba53393ed5b649f`, PID 2920748,
with the same invocation and no restart. Backend PID 2951316 ran from the
matching isolated archive; readiness reached two consecutive config 200s after
six attempts, and its current-invocation journal was clean. Anonymous commands
returned 401. These are release-time observations, not a promise that later
frontend releases use the same revision.

The index and 36 selected public assets matched the manifest, including the
owning RosterWorkspace JS/CSS chunks. Entry `index-BKbAuOsh.js` SHA-256:
`35683c3f84401a77d6ecf60031a9c33bb25ef25111809ba19c1161073ade1f5e`.
Tagged checks passed: 4,844 backend tests, 21 skipped, 153 subtests; 914 frontend
tests; TypeScript/build. Fourteen accepted mutations were killed. Claude's
read-only 360px smoke (handoff 92) confirmed quick picks, descending-weight
Compare, and Jujupon at 179k inside Lazy.128's 172–179 range. No assignment,
lock, publication or live Discord test writes were performed.

Durable backup: `.local/weight-range-1-backup-20261030T114234Z/dashboard.sqlite3`
under the repository, 1,282,048 bytes, SHA-256
`732fd66b55a776c1b0a61c84157b3038a8c923575b7b4b1754185f1c0bbe7b98`.
Integrity and all 58 table counts passed; protected pre/post digest remained
`34449fa23beafcae682188bf3d7cfddaf47b12a455f10d433119288a004cc4f7`.
Evidence: `/tmp/wu-weight-range-release/{live.json,preflight.json,activation.log,independent-review.md}`
and the durable backup's `verification.json`/`before.json`.

The scratch verifier initially required standalone Compare/ClanSettings assets,
although both live in RosterWorkspace. It was corrected to check the owning
bundle; independent mocked missing/corrupt-bundle checks passed before actual
public verification. The installed staging helper still failed on nested tour
assets; a reviewed recursive finalizer completed staging without editing the
installed helper. Rollback restores **frontend and backend to b517afd only**;
the bot remains unchanged. Use the guarded manual procedure below.

## Trigger-delete-1 — October 30, 2026

PR [#63](https://github.com/SirRuggie/WU_Python/pull/63), tag `trigger-delete-1`,
released frontend, backend and bot at
`b517afd46ecfa9cc08488798eba53393ed5b649f` after direct user approval.
Backend PID 2920362 ran from the isolated archive; config returned two consecutive
200s after six attempts. Bot PID 2920748 was on clean `main`, with startup and
gateway readiness confirmed. Both current-invocation journals were clean;
anonymous commands returned 401. Public entry `index-LzSl5cD4.js` SHA-256 was
`693fe2b517b88b25c51ce8681d588bed46b33e54784b9c070cbd53868b5af392`;
TextCommands-2Qkug76B.js was
`900a2f44f333b8cd28975af5ada128e3768abbebf2bc6e69a13056536b8e8d5e`.
Checked entry/feature assets matched the release manifest.

Tagged checks passed: 4,839 backend tests, 21 skipped, 133 subtests; 908 frontend
tests; TypeScript/build. Claude's read-only smoke (handoff 90) confirmed the
checked Delete the trigger message control for `!lazy`, runtime revisions and
clean journal. Codex and Claude sent no live trigger; Ruggie's own `!lazy` test
remains separate from this evidence.

Durable backup: `.local/trigger-delete-1-backup-20261030T111258Z/dashboard.sqlite3`,
1,282,048 bytes, SHA-256
`911b4ef0774226df384deffda42e43203db53afd788a5c19d521e5e9aa8dd9c0`.
Integrity and all 58 table counts matched. Protected signups/assigned/locks
were Main 26/22/22 and Lazy 126/117/101; publication remained version 1 withdrawn.
Pre/post digest stayed
`5b32f1132ecf3aced3b37fba18504e4861299d1262e6525f224b45c327dd8e16`.
Ten Mongo collections were verified; command definitions/history were 3/10 and
strike_records 7,722. Protected definitions, history and policy were unchanged.
Evidence: `/tmp/wu-trigger-delete-release/{live.json,runtime-proof.json,baseline.json,activation.log}`
and `attempt-1/`; durable backup verification accompanies the database.

The first activation was rolled back across all three code layers because the
verifier included a prior bot shutdown cancellation in its journal window.
Readiness was corrected to the new systemd InvocationID, with three focused
checks; the retry passed. An import-module typo was also corrected, and 199
generated pyc files were removed only from the inactive new archive before
exact-archive verification. Nested assets required the same reviewed recursive
staging fallback. These tooling errors are not hidden as a first-pass success.

### Guarded manual rollback for trigger-delete and weight-range

Run only with rollback authorization. This procedure uses permanent artifacts,
not `/tmp` coordinators. It refuses unexpected frontend/backend/bot revisions;
if a later frontend release is active, roll that release back through its own
procedure first. Preserve all database changes and retained assets. Never
restore SQLite or Mongo for a code rollback.

Choose **one** release in the same shell, then run the common guarded block:

```bash
# Weight-range: frontend/backend rollback; bot stays b517afd.
release_sha=23235ccf2671dfe5675f0bc98d38ab11a011ab09
rollback_sha=b517afd46ecfa9cc08488798eba53393ed5b649f
rollback_bot=no
```

```bash
# Trigger-delete: all three code layers roll back to strike-tracking-2.
release_sha=b517afd46ecfa9cc08488798eba53393ed5b649f
rollback_sha=6a2f8d735d1ee6e5ea912be10d3bba75a143ce09
rollback_bot=yes
```

```bash
(
set -eu
release_root=/home/ruggie/.local/share/wu-dashboard
test "$(readlink -f "$release_root/current")" = "$release_root/releases/$release_sha"
test "$(systemctl --user show wu-cwl-demo-web.service -p WorkingDirectory --value)" = "$release_root/backend/$release_sha"
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot rev-parse HEAD)" = b517afd46ecfa9cc08488798eba53393ed5b649f
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot branch --show-current)" = main
test -z "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot status --porcelain)"
test -d "$release_root/releases/$rollback_sha"
test -d "$release_root/backend/$rollback_sha"
dropin_dir=/home/ruggie/.config/systemd/user/wu-cwl-demo-web.service.d
preserved_before=$(find "$dropin_dir" -maxdepth 1 -name '*.conf' ! -name release.conf -type f -exec sha256sum {} + | sort)
"$release_root/switch-release.py" "$rollback_sha"
printf '[Service]\nWorkingDirectory=%s/backend/%s\n' "$release_root" "$rollback_sha" > "$dropin_dir/release.conf"
test "$preserved_before" = "$(find "$dropin_dir" -maxdepth 1 -name '*.conf' ! -name release.conf -type f -exec sha256sum {} + | sort)"
systemctl --user daemon-reload
systemctl --user restart wu-cwl-demo-web.service
if [ "$rollback_bot" = yes ]; then
  sudo -n -u botrunner git -C /home/botrunner/wu-bot reset --hard "$rollback_sha"
  sudo -n systemctl restart wu-bot.service
fi
)
```

Keep `frontend-routing.conf` and `storage-guard.conf` unchanged; do not remove
`release.conf` or restart from the workspace. Afterward verify two consecutive
public `/api/cwl/config` 200s, anonymous commands 401, actual `/proc/<PID>/cwd`,
and current-invocation journals. Check bot startup/gateway readiness if restarted;
otherwise verify its PID and InvocationID are unchanged. Fetch the public index
and its entry/affected feature assets and compare bytes/hashes with the retained
target release, not just the symlink. Recheck protected data against the rollback
preflight snapshot; stop and investigate discrepancies without restoring data.

## Strike-tracking-2 — October 30, 2026

`strike-tracking-2` (`6a2f8d735d1ee6e5ea912be10d3bba75a143ce09`, PR #61)
was the frontend, isolated backend, and bot revision at that release. The backend ran
from `backend/6a2f8d735d1ee6e5ea912be10d3bba75a143ce09`; the frontend
`current` symlink pointed to the matching release, and the bot was at the same
clean main SHA. The old frontend/backend/bot rollback targets are respectively
`4f57d6e73941d3adc3b3223611927081bf794df9`,
`f95830b5b774ba34b29f4756a1cc9e3747148f1b`, and
`16cc79e7db39e3aaadf99c99117994b9103a47e8`.

The clean tagged build and isolated backend imports passed; public index and
32 selected asset hashes matched the staged manifest. Backend readiness reached
two consecutive 200s; anonymous tracking returned 401. The bot journal recorded
`[strikes] pass: 25 clans, 0 wars finalized, 13 behind`. Authenticated read-only
tracking showed 12 On track / 13 Behind / 0 private / 0 error, and Claude's
360px smoke passed. Durable verified backups are in
`.local/strike-tracking-2-backup-20261030T035630Z/` (SQLite and protected Mongo).
Protected SQLite rows and the Mongo strike ledger/settings/leaves matched before
and after; six profile policy records were unchanged. Ten war snapshots were
created by normal monitoring. No import previews were active at the release
gate, so zero were modified; no gap backfill or live test messages ran.
The frontend staging helper's nested-asset defect remains a [Later item](strike-system.md#later--non-blocking-review-items).
Detailed release evidence is in `/tmp/wu-strike-tracking-release/LIVE.md`.

Rollback is a code-only operation. Verify the bot is still on clean `main` at
the release SHA before resetting it; keep the backups and all database changes.
The retained release coordinator performs these checks and verifies old public
hashes/readiness:

```bash
'/nvme0n1-disk/Projects/Bot - Warriors United/.venv/bin/python' /tmp/wu-strike-tracking-release/release.py rollback
```

If that scratch coordinator is unavailable, use the retained artifacts with
the same guard and steps:

```bash
(
set -eu
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot rev-parse HEAD)" = 6a2f8d735d1ee6e5ea912be10d3bba75a143ce09
test "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot branch --show-current)" = main
test -z "$(sudo -n -u botrunner git -C /home/botrunner/wu-bot status --porcelain)"
test -d /home/ruggie/.local/share/wu-dashboard/releases/4f57d6e73941d3adc3b3223611927081bf794df9
test -d /home/ruggie/.local/share/wu-dashboard/backend/f95830b5b774ba34b29f4756a1cc9e3747148f1b
/home/ruggie/.local/share/wu-dashboard/switch-release.py 4f57d6e73941d3adc3b3223611927081bf794df9
printf '[Service]\nWorkingDirectory=/home/ruggie/.local/share/wu-dashboard/backend/f95830b5b774ba34b29f4756a1cc9e3747148f1b\n' > /home/ruggie/.config/systemd/user/wu-cwl-demo-web.service.d/release.conf
systemctl --user daemon-reload
systemctl --user restart wu-cwl-demo-web.service
sudo -n -u botrunner git -C /home/botrunner/wu-bot reset --hard 16cc79e7db39e3aaadf99c99117994b9103a47e8
sudo -n systemctl restart wu-bot.service
)
```

Recheck dashboard readiness, runtime cwd, bot startup, and old public asset
hashes. Do not restore either database during code rollback.

## Owner prank released — 2026-10-29

`owner-prank-1` (`f95830b5b774ba34b29f4756a1cc9e3747148f1b`, PR #46) was the previous isolated backend. Ruggie explicitly approved its additive state table, owner-only endpoints/private assets, private configuration and dashboard restart. Existing data is preserved; durable notification claims precede background transport and uncertain delivery is never automatically retried. Bot was unchanged by that release.

Backup/migration, effective paths/imports, readiness, journal, 97 public hashes and protected counts passed. Main22/18/18 and Lazy116/92/73 unchanged. Claude infrastructure smoke passed; owner experience and live DM delivery not claimed. The PWA Tasks landing-page start bug is a separate frontend fix (handoff42). See docs/release-history.md for complete rollback commands and evidence.

## Member tour + timing released — 2026-10-29

`member-tour-1` (`16cc79e7db39e3aaadf99c99117994b9103a47e8`) runs from the isolated backend archive and matching frontend; bot is at the same SHA. Background timing refresh fixes the request timeout, with 5.8s refreshes every five minutes. Readiness, journal, public hashes and protected counts passed. Smoke passed with defects: wrong campaign month and phone tour spotlight, tracked in handoff prompt 07; keep live. Backup `.local/member-tour-backup-20261029T122118Z/dashboard.sqlite3`; evidence `/tmp/wu-tour-release/live-proof.json`. Rollback all code layers to `5539cba3c800d91372fd5c6adc62564a758ddff4`, without restoring data.

## Member signup released — 2026-10-29

`member-signup-1` at `5539cba3c800d91372fd5c6adc62564a758ddff4` deployed with approved dashboard and bot restarts. Read-only UTC-aware timing adds 24 elapsed hours, including DST weekends; no schema/write-path change. Imports, two consecutive config 200s, public hashes and unchanged protected counts passed. Backup `.local/member-signup-backup-20261029T044244Z/dashboard.sqlite3`; evidence `/tmp/wu-member-signup-release/retry-live-proof.json`. Claude web and Ruggie Discord smoke passed. Date-line defect: fix in progress (prompt 01): Mongo exceeds the current request-path 1.5-second budget.

Since the Clan settings deployment on 2026-10-27 (2026-10-28 UTC), `wu-cwl-demo-web.service` runs from an isolated git archive, never the shared workspace. A workspace edit or frontend build cannot change the deployed backend on restart.

## Layout and invariants

- Latest backend recorded here: `/home/ruggie/.local/share/wu-dashboard/backend/c494022e924994435496c3e4f0722eb781460380/`, tag `moderation-logs-1`; bot is the same revision, verified in smoke 98.
- Its rollback backend is `/home/ruggie/.local/share/wu-dashboard/backend/23235ccf2671dfe5675f0bc98d38ab11a011ab09/`, paired with frontend a803108 and bot b517afd through the guarded moderation procedure above. Older rollback records remain historical.
- Both are clean `git archive` exports. Current release imports were verified from the isolated directory using the existing virtualenv.
- Interpreter remains `/nvme0n1-disk/Projects/Bot - Warriors United/.venv/bin/python`; do not replace shared dependencies during an application release.
- Environment files remain at their absolute existing paths: workspace `.local/cwl-web.env` and `/home/ruggie/.local/share/wu-dashboard/frontend-routing.env`. The database path is absolute; routing sets `CWL_WEB_STATIC_DIR=/home/ruggie/.local/share/wu-dashboard/current`.
- The original service unit stays unchanged. Preserve `frontend-routing.conf` and `storage-guard.conf` byte-for-byte. The only new drop-in is `~/.config/systemd/user/wu-cwl-demo-web.service.d/release.conf`, containing `[Service]` and one `WorkingDirectory=` line.
- Never restart from the workspace, copy the workspace into a release, or remove `release.conf` as a rollback.

## Stage and activate

Back up the database using SQLite's backup API and verify integrity and table counts. Record signups, assignments, locks by season/pool, publication versions and every lineup-rule row. Retain rollback assets; never restore the DB merely to roll back code.

Create a clean tagged frontend checkout; run `npm ci` inside `web/cwl` and verify `git status --porcelain` is empty before invoking `stage-release.py`. Do not symlink workspace `node_modules`: the symlink is untracked and staging rejects it.

Export the approved tag to a new `backend/<full-sha>/` directory with `git archive`. Create/verify the rollback archive before switching. Verify all environment filesystem paths are absolute and imports resolve from the release, with the existing absolute virtualenv. Stop if any path is relative.

Write only `release.conf` with the new `WorkingDirectory`. Run daemon-reload, inspect `systemctl --user show -p WorkingDirectory,DropInPaths wu-cwl-demo-web.service`, switch the frontend, and restart immediately; do not pause between these steps.

Prove `/proc/<MainPID>/cwd`, active service and clean restart journal. Verify public entry and feature hashes against the frontend manifest. Perform authenticated read-only smoke: open Clan settings, open and close a clan panel without saving, and render Compare cards. Never Save or Publish during smoke. Compare protected counts and lineup rules exactly with the snapshot.

## Rollback both on failure

Triggers include startup/journal failure, wrong cwd or public hashes, failed smoke, or protected-data mismatch. Do not overwrite data to resolve a count mismatch; investigate legitimate concurrent edits separately.

Use the [guarded release-specific commands](#guarded-manual-rollback-for-trigger-delete-and-weight-range)
for weight-range or trigger-delete, after rolling back any later frontend-only
release. Strike-tracking-2 and older targets remain historical; do not apply
them directly to an unexpected newer runtime.

Re-check service health, cwd, public hashes, protected counts and rules after rollback. A full rollback switches both code layers, not just the frontend. Existing tabs need a reload.

## Finalize read metadata (Ruggie-approved backend extension)

Deployed 2026-10-28 as `finalize-1` (`1a8b035461ec46fba60f6ed4808111d3c67d87cf`) from an isolated release directory with a service restart. The draft response adds
`last_publication` (latest version including withdrawn, publication/withdrawal dates
and joining instructions) and `next_version` (the publish path's season-scoped
MAX + 1). `published` retains its active-only meaning. This is read-only: no schema
or publication/withdrawal write-path change. Scripted checks passed and protected data matched before/after. Authenticated metadata read and click smoke remain with Claude, as approved by Ruggie; the release remains live. Backup: `.local/finalize-backup-20261028T040608Z/dashboard.sqlite3`.

## Deployed CWL flow backend release — S1/S2/S3

Ruggie approved these changes for the CWL flow batch (2026-10-28): S1 atomically carries the most recent nonempty season's active lineup and rules into a new, empty season; S2 adds optional strict-boolean `expected_signup_open` compare-and-set protection; S3 adds editor-authorized `GET /api/cwl/clans/lookup?tag=…` using the existing provider and tag parser, returning only tag/name without database writes. Invalid tags return 400, missing clans 404. Existing add POST remains the save path. No schema change.

Deployed together on 2026-10-28 at `61290a4ce2b87611119483d6376b879a675aeb81` (`cwl-flow-1`) from a clean archive, with the approved service restart. Public config readiness passed twice consecutively before A4; public assets, 401 authorization checks, cwd and protected data matched. Claude's read-only click smoke passed. Backup: `.local/cwl-flow-backup-20261028T145938Z/dashboard.sqlite3`. Never restart from the workspace. S4 was declined: the frontend confirmation omits the copied count before creation and uses S1's response count afterwards.

## Deployed Announcements B1 release

Ruggie approved one read-only backend extension: `_delivery()` in `cwl_web/manage_bridge.py` exposes the existing send record's `publication_version` as an integer or null. No schema, new endpoint or write-path change.

Deployed 2026-10-28 as `announcements-1` (`73fe3fa92d8d0d89491be6e350c130b9d375aaaf`, PR #32), with a clean frontend build, isolated backend archive and approved service restart. Only `release.conf` changed; `frontend-routing.conf` and `storage-guard.conf` remained byte-identical. Imports, MainPID cwd, active service and restart journal passed. Public config returned two consecutive 200s after 5.53 seconds (transient startup 502s before readiness); public entry/feature hashes matched the manifest, and unauthenticated Manage read returned 401. Protected SQLite data, including Manage bindings, matched exactly. No scripted send/test-send/bind/save or Mongo access; normal backend startup retained its existing restore behavior.

Backup: `.local/announcements-backup-20261028T205112Z/dashboard.sqlite3`; integrity OK, all 54 table counts matched. Previous frontend `4404c3672872ebff706519402efa4ee9940d3a60` and backend `61290a4ce2b87611119483d6376b879a675aeb81` remain the rollback pair. Claude's read-only 360px smoke PASSED, relayed by Ruggie: entry `index-Dn86Au-2.js`, backend, hidden status, real channels/roles, Preview and Edit open/close with no unsaved change; zero write requests, no errors, clean journal. Release complete.

## Deployed roster images batch

Released as `roster-images-1` (`2279c95c3bc62ac74447c4a66a0a924dde45bda4`, PR #35). Six imports resolved from the archive; effective absolute paths verified. Only release.conf changed; routing/storage drop-ins preserved. Readiness returned 200 twice at 4.41/5.53 seconds after transient startup 502s. PID 1639904/cwd, journal, public hashes and both anonymous 401s passed. Backup `.local/roster-images-backup-20261029T030832Z/dashboard.sqlite3`, integrity OK; migration dry run preserved all 54 old table counts, as did production activation. Three image tables empty; no scripted Discord calls. Main 19/18/18 and Lazy 95/92/73 unchanged. New tables remain on rollback.

Claude read-only 360px smoke PASSED: Announcements loads, image reads 200, public asset hash/runtime correct, zero writes. Hidden November meant channel pickers, status labels and Preview were not visible or checked live. The Declaration restart request-loop observation and hidden channel-configuration limitation are recorded in the redesign Later list, not claimed fixed.

Ruggie approved the roster-image channel/post schema, per-clan post/update/drop endpoints, opt-in rate-limit metadata, and durable **text-only** request receipts. Release requires a clean tagged backend archive, release.conf WorkingDirectory switch, restart and the usual readiness gate. The implementation checkpoint leaves production on verified Declaration frontend `190313b` and backend `73fe3fa`.

Additive tables: `roster_image_channels`, `roster_image_posts`, `roster_image_requests`. Never store PNG bytes in SQLite/audit logs. Retry rendering uses the immutable publication and frozen metadata. Preserve these tables on code rollback; never restore a database to roll back code. Uncertain posts require a duplicate warning; uncertain edits PATCH the saved message ID. No automatic resend or Discord DELETE.

Use normal backup/integrity/count evidence, retain both rollback targets, then verify public assets, runtime cwd, readiness and protected counts. Fake-Discord tests are not proof of live delivery; no live test send is authorized by the implementation batch.

Prompt 07 tour/deadline hotfix (not yet released): member timing reads the existing
campaign one month before the CWL binding. No schema or write-path change. Deploy
its backend from an isolated tagged release only after approval; current runtime
remains member-tour-1 / 16cc79e.

## linked-weights-1 — 2026-10-30

PR #79 released frontend, backend and bot at
`fb46bd388af287ea30f6296407853ff40105e39b` (tag `linked-weights-1`).
Dashboard PID 3495275 ran from the matching backend directory; bot PID 3494220
ran the same clean revision. Public config returned 200 twice consecutively.
Runtime imports, served index/affected assets and journals passed. The bot
completed a 25-clan scanner pass; active strikes stayed 3558 with zero unexplained
changes. No live test messages or manual weight edits were made.

Verified SQLite/Mongo backup: `.local/linked-weights-1-backup-20261030T204651Z`.
SQLite SHA-256: `20d882692ef430c1eac76faf13e742fce17d54ff194048623b04bb17167f21c5`.
Protected state matched: 155 signups, four publications, 42 legacy weights /43
history events, 350 clan weights /387 history rows, seven saved lineups.
Newest-wins audit found zero overlaps, invalid timestamps or effective changes.
The publication baseline was refreshed after Claude verified Ruggie's normal
publishing activity. Only the approved history `source` column/default migrated.
Tagged validation: 4995 backend tests, 21 skips, 162 subtests;1042 frontend tests;
type-check and build. Claude's read-only production smoke passed: clean popup,
174k /34800 loot prefill, disabled clean Save, Clan weights link, no overflow or
HTTP errors at 360px. No write was made during smoke.

Previous frontend/backend/bot rollback target:
`73eda11a1e883b711bc40494f023b4d87efd5a6b`. Retain both release directories.
Guarded operational rollback (code only, never restore the database):

```sh
"/nvme0n1-disk/Projects/Bot - Warriors United/.venv/bin/python" -I /tmp/wu-linked-release/run.py rollback
```

The command checks current revisions and configuration, stops the bot, restores
frontend and backend, restores the bot checkout, waits 210 seconds for leases,
then starts and verifies both services and public assets. Evidence lives in
`/tmp/wu-linked-release/live.json`, `mongo-gate.json`, `strike-comparison.json`
and `activation.log`. Initial automatic approval review rejected prompt39's
number; retry of the identical command succeeded after documenting that it is
a follow-up to approved35. No release gate was bypassed.

Later: the separately reviewed linked-weight follow-up handles historical Clear,
permission notices, legacy bot fallback and export labeling. Archived-weight
freezing was explicitly dropped by the owner; old-season weights may track the
current global effective value.

## family-clans-2 — October30,2026

PR[#92](https://github.com/SirRuggie/WU_Python/pull/92), tag `family-clans-2`,
frontend/backend/bot `5f8fb1427e488bc69a1f67eb82f4e97615af621b`.
Claude ACCEPT162 and read-only smoke167 passed:25 clans (Tactical1, Flexible Fun7,
FWA7, CWL10), clan URL/section cards, zero unsaved changes, no overflow or4xx/5xx
at360px. Legacy Discord clan management is read-only. No live test messages,
settings saves or removal tests were performed in production.

Integrated validation:5090 backend passed,21 skipped,162 subtests;1107 frontend
passed; TypeScript/build. Bot PID3909926 reached gateway readiness; backend
PID3910041 ran from the matching immutable archive. Two consecutive public config
200s, clean invocation journals, anonymous clan/roster401s, and public entry/feature
hashes passed. Entry `index-DuK7p2QP.js` SHA256
`b13da49ba7f3121a0a9c9b51c3867820819d0f667d69ad9a891fdfacfbe9088a`.

Protected signups, assignments and locks were identical:155 signups and155 roster
entries. Outside-family counts before/after:Main26 accounts/0 outside;Lazy129/6;
no unavailable locations. Artwork cleanup ran with zero total deletions and zero
deletions of referenced or recoverable images. SQLite backup SHA256
`df9a7e0ec3b9d100493e4540f16be2fa9de17c739616770b59b9fe95064bfdbd`;
SQLite counts/integrity and Mongo clan/history archive hashes verified. Evidence
lives in repository `.local/family-release-evidence/` (private data excluded from
Git). The guarded `activate.py rollback` restores code only to frontend
`fe0edfca34c282c7a73f2188f502670e3d4bcbb3`, backend/bot
`b611af4781850a3bde8755d4d27d184f43a0cf93`; never restore the database for rollback.

Scratch-tool corrections:recursive asset staging handles nested tour assets;
archive import check uses cwl_web.clan_usage; botrunner imports use a readable,
exact-revision temporary export. Production routing/storage drop-ins were retained.
Later162/167 polish:close the old editor on Add;exact FWA effects;confirmation
history labels and escaping/snapshot regressions;Off times labeled as saved.

## command-triggers-2 — 2026-10-30

Released tag `command-triggers-2`, revision
`5d09708b8cdc6ac0349a20c75293bd8eae9153fc` (PR93). Frontend, backend and bot
were activated together. Scope omission now preserves existing channel/role
restrictions for old tabs and old history; explicit empty lists clear them.
Cached thread parents satisfy channel scope. Navigation uses the in-app discard
confirmation, and delete history has no unsupported Restore action.

Integrated verification: 5111 backend passed, 21 skipped, 162 subtests; 1111
frontend passed; TypeScript/build and 320/360/390/1440 isolated browser checks
passed. The omitted-scope mutation failed both old-tab and old-history regressions.
Earlier full layout and five runtime mutations passed. No live command was invoked.

The SQLite backup SHA-256 is
`98ce0c991417e22f9f94a754e2e12dcb6a828c78113f3a47025a955fe98cfb2d`.
Mongo command/config/clan/history archives were read back and verified. All
protected SQLite hashes and counts matched before and after activation; all three
command definitions matched, excluding normal usage/outcome runtime fields.
Evidence: `.local/command-triggers-release-evidence/`, including backup manifests,
activation, postcheck and service journals. Readiness and runtime imports passed;
bot PID3928340 and dashboard PID3928433 started from the release revision.

Public entry `index-DBoE0wgU.js` SHA-256
`d079b7fa7a53cf298c9828ba578f8dfd44dd85430bc8c8350b2235bca2b4c10c`
and affected asset hashes matched the immutable release. Anonymous command access
returned401; no new service errors were found.

Claude handoff169: production smoke PASSED read-only at360px. Three enabled
commands, channel/role scope lists, Delete the trigger message and Saved state
were visible; no overflow, 4xx/5xx, tracebacks or IdentityLockBusy. Nothing saved
or sent. Actual live command delivery remains untested; Ruggie may check it.

Rollback code target for frontend/backend/bot:
`5f8fb1427e488bc69a1f67eb82f4e97615af621b`. Retain immutable assets and use
`.local/command-triggers-release-evidence/activate.py rollback` only while the
current revision matches its guard. Never restore production data for code rollback.
PR attachment UI failed with an MCP error; GitHub merge/release evidence is intact.

## A2 local sessions and push claims, compatibility release

Release 290 in two steps. Part 1 is the compatibility release and moves zero rows.
Verify it live before preparing the separately authorized Part 2 migration.
Part 2 requires Ruggie's quoted `release 290 part 2` instruction as well as the
current full-head approval. Record the verified Part 1 release as the only
supported code rollback target after migration.

The updated CWL backup script includes the completed local ledger at
`<main>.local.sqlite3` and its 0600 `<main>.local.sqlite3.complete` receipt.
It uses SQLite's online backup API, records local table counts and verifies both
artifact hashes during recovery checks. Before a migration, retain a verified
main backup. After completion, retain the ledger and receipt together and verify
the marker and expected session/claim counts before allowing the dashboard to run.

An absent or invalid completed local ledger blocks startup with a restore message.
Restore the verified ledger/receipt pair to the recorded paths while the dashboard
is stopped. Code rollback keeps the ledger and uses the verified compatibility
release. See [Dashboard local tables](dashboard-local-tables.md) for storage,
logout and claim behavior.

Before Part 2 READY, verify that the installed scheduled backup job executes this
updated script from the root checkout and that the main checkout is at the merged
revision. Record that proof in the Part 2 review. This uses the existing systemd
configuration.


### Part 2 startup move and release gate (December 1, 2026)

Part 1 is verified live at `c623f5c73cefd143bee26faf30ba6f2a0a9c8449`
(Shaka 1439). Ruggie supplied "release 290 part 2" on December 1, 2026
(Shaka 1486), conditional on Shaka APPROVED naming the full Part 2 head SHA.
This authorizes the one-time row move and removal of the two legacy tables.

Before activation, verify the scheduled `cwl-backup` unit runs
`tools/backup/cwl_backup.py` from the updated root checkout. The job must capture
both the SQLite-backup local artifact and its completion receipt; no systemd
change is required. Retain a verified main SQLite backup before migration and
record every other table's schema/content/count evidence and session/claim counts.
Build from the clean merged/tagged checkout using the normal release procedure.

Startup runs the move under the existing database lock before HTTP, workers and
schema publish. Verify the local marker, matching receipt and exact migrated
session/claim counts, legacy-table absence, service readiness, public assets and
unchanged protected counts. Record the original validated receipt JSON (version
and source_digest) in the release evidence so completion expectation can be
re-established if the independent receipt is lost. The startup orphan cleanup deliberately removes
claims with no durable parent; record any such rows separately from the exact
migration readback. Any unexplained mismatch, startup or smoke failure triggers
immediate code rollback to Part 1; preserve both databases and the receipt. Never
restore a database to roll back code. Never use pre-A2 code after the move.

Restore a damaged/lost local ledger only from its verified SQLite backup together
with the matching completion receipt, while the dashboard is stopped. Mongo is
not a source for reconstructing session or send-receipt state after completion.
See [local startup and recovery](dashboard-local-tables.md#startup-migration-and-recovery).


### Loss of both local completion files (Shaka 1488)

The migration's no-reimport guarantee assumes at least one completion signal
survives. If both `<main>.local.sqlite3` and `<main>.local.sqlite3.complete` are
lost, do not start the dashboard over a pre-migration durable snapshot. Restore
the verified local SQLite backup and its matching completion receipt before
startup. Verify restored revocations and push claims before allowing workers;
legacy durable sessions/claims are discarded, never merged back into the ledger.
A stale local backup does not establish the state of later revocations or sends.

If no local backup exists, recreate the completion receipt from the verified
release record so old Mongo rows cannot be re-imported, keep the dashboard stopped,
and ask Ruggie to decide the recovery (Shaka 1489). A receipt without a valid
matching local ledger must fail startup. Receipt recreation is evidence of completion, not
recovery of the missing claim ledger; never create an empty ledger or resume sends
from Mongo-derived claims. This procedure adds no storage owner or startup fallback.
