# Strike notices

Strike DMs are separate from clan notices. A DM with an uncertain delivery
result is never retried automatically.

Strike notices are optional per-clan posts after an automatically captured regular
war. They start off for every clan. Open **Clan logs → Strike notices**, choose a
text or announcement channel in Warriors United, save it, then turn notices on.
The switch saves immediately; changing a channel requires Save. Settings use a
monotonic revision; a stale save returns 409 and requires a reload.

A gold Components V2 card lists only accounts first given a new automatic strike
by that war, including strikes inserted during earlier partial processing attempts.
Each row shows its account, Town Hall, zero attacks used, and active strike total
when finalization prepared the notice. Linked members can be mentioned once across
all parts. Unlinked accounts display **Not linked · no ping**. A resolved link conflict shows **Link conflict · used <owner>**. Only the chosen owner can be mentioned. External names are
escaped. Roles and everyone are never mentioned. The link opens the member's
**My strikes** card on Home. Parts are measured against Discord's component and
UTF-16 text limits; every part carries the gold footer.

One-missed-attack history, exemptions, neutral wars, deferred accounts, manual
strikes, imported rows and existing un-attributed duplicates are excluded. A war
with zero eligible new strikes posts nothing and still updates the last check.
CWL league wars never post. Removing a strike later does not edit or delete a post.
A war finalized more than six hours after its end records a skipped notice with
the reason **Finalized late**. Clan logs shows that outcome in history without
raising a problem. No notice is sent.

A row at one below the saved strike limit ends with **⚠️** after its active
strike total. Each part containing a marked row shows one
**⚠️ 1 more strike = removal.** line after all its rows, before **My strikes**.
The warning line is included in that part's Discord text budget. If the Warrior
Help Desk has a saved posted panel binding in this server, the line adds
**Appeal in #channel** using that binding's channel. A selected but unposted
channel supplies no link. The sample uses the same saved limit and panel binding.
The warning is informational and does not remove a member. Notices remain Off
until explicitly enabled.

## Finalization and restart contract

`StrikeService.process_war(..., official_capture=True)` adds an
`official_capture_token` only to newly inserted automatic strike rows. The public
`official_strike_cohort()` query recovers that exact cohort over partial attempts;
it never tags or rewrites an existing row. Imported and manual rows cannot enter
that cohort.

Only after processing reports zero deferrals does tracking atomically finalize
and enroll that fresh regular war with `strike_notice_enrolled`. The marker is
part of the same Mongo update as the finalized state, independently of settings,
cohort reads, envelope preparation and Discord availability. An optional prepared
envelope freezes the account set and settings; its totals are validated against
the finalization interval before the first delivery claim. Recovery reads only
explicitly enrolled finalized snapshots. A pre-feature final, import, manual
strike or unenrolled snapshot can never be enrolled by recovery.

Finalization records a lower bound before its write and a guarded acknowledgement
upper bound afterward. Settings saves clear `confirmed_at`, then stamp it only
after their exact version CAS has been acknowledged. Recovery can establish an
unchanged settings decision only when that version was confirmed before the
finalization lower bound. A later enable or replacement epoch cannot create a
historical notice. A configuration change overlapping the finalization interval,
a missing confirmation, or unknown original totals creates a permanent **Needs
review** receipt without posting. Ordinary changes known to occur after finalization
skip an old envelope. Ordinary channel saves preserve the enable epoch; turning
off and on creates a new one. Transport rechecks the frozen version, channel and
epoch before each part. These ordering bounds use the existing shared-host UTC
clock assumption. Comparisons are normalized to BSON milliseconds: equal actor
boundaries prove no order and require review. Short, bounded real scheduling
fences separate acknowledged operations from fresh finalization bounds; they
never fabricate a timestamp. Frozen/reversed/missing clock bounds remain unknown.

### Intake metadata and retained-history boundary

Only newly inserted `kind: strike` rows from manual add, automatic regular-war
processing and explicit imports carry
`recorded_version`, `recording_started_at` and post-insert-acknowledgement
`recorded_at`. A missing acknowledgement remains explicitly unknown; a duplicate
never stamps a previously stored row. Normal future manual and streak removals
similarly carry `revocation_version`, `revocation_started_at` and
`revocation_recorded_at`. They retain the existing removal behavior; only its
acknowledgement bounds are added. There is no deployment-time migration,
backfill, relabel or rewrite of stored strike rows.

The exact additive write footprint is:

- `strike_records`: an existing new-strike insert gains intake metadata and one
  guarded acknowledgement update. Neutral, exempt, completed, one-miss and CWL
  history inserts receive neither intake metadata nor that additional update.
  Existing manual-remove and automatic streak-remove operations gain revocation
  metadata and one guarded acknowledgement update only when they actually remove
  a strike. Duplicate inserts and already-removed rows are not stamped.
- `strike_war_snapshots`: a winning fresh regular finalization gains the atomic
  enrollment marker and one acknowledgement-bound update; its notice envelope
  receives a guarded final-count validation before any send claim.
- `strike_notice_settings`: a normal settings CAS clears its confirmation and one
  exact-version acknowledgement update confirms it; health checks remain separate
  fields without changing the settings version.
- `strike_notice_deliveries`: permanent claims, ordered per-part progress and
  terminal/review receipts remain the new feature's delivery writes.

Optional acknowledgement-only updates have a one-second timeout. After the first
failed ledger timing update, that service instance skips further timing waits
for the scan. The primary strike, removal, settings or finalization result remains
committed; absent proof leads to review rather than a retry.

These are future application operations, not a deployment script. They require
review as part of the release's real write footprint; naming only the two new
collections does not describe the additive metadata on existing collections.

Recovery counts retained strikes using occurrence, expiry, intake and removal
bounds at finalization. Later manual strikes and backdated imports are excluded;
removals definitely after finalization do not change the original total. Changes
whose intervals cross finalization are not guessed. Malformed or missing required
timestamps on stamped records produce **Needs review**, with no invented count.
Unstamped pre-335 rows retain their legacy meaning as the historical baseline.
That boundary cannot identify an out-of-band write made to look exactly like a
legacy row, or complete erasure of every intake marker. Recovery older than the
30-day snapshot horizon is not represented as an exact reconstruction. These
limits must be reviewed with the additive metadata before the release gate.

Strike rows and finalization remain committed when notice preparation or delivery
fails. An enrolled event is retried only while no transport claim exists; permanent
claim and uncertainty rules below still govern all Discord attempts.

`strike_notice_deliveries` uses a permanent unique guild + war-key claim before
transport. Each part has a deterministic nonce, and accepted message IDs are
persisted in order after every part. Timeout, cancellation, unknown response or a
crash after claiming remains **Needs review** (`uncertain` or an unfinished
`claimed` receipt). No automatic retry reclaims that occurrence. A Discord nonce
is an additional duplicate guard, never permission to resend. Scheduled notice
POSTs use a feature-owned single-attempt HTTP adapter with redirects disabled
and explicit `enforce_nonce`, bypassing GatewayBot REST retries. A confirmed rejection
is `failed`. There is no edit/delete/repost workflow. Check the channel after an
unconfirmed attempt.

Claims do not expire and no startup TTL/index creation is performed. Explicitly
enrolled snapshots retain at least the existing 30-day recovery window from
finalization (the later of the existing end-based expiry and finalized time plus
30 days), so an older deferred war cannot immediately lose its marker. Historical
non-enrolled retention remains unchanged; this scoped extension needs release
review. Pending envelopes are not a second delivery receipt. If a timely finalization outlives
the retained ledger cohort during recovery, recovery records Needs review rather than
misreporting missing rows as zero strikes. Unresolved deliveries remain visible in Clan logs even
if a later war posts successfully.

Pre-claim renderer, destination and claim-preparation failures keep a safe,
per-event problem in settings, without creating a Discord attempt. A healthy scan
or a later successful event cannot erase an older unresolved event's problem.
A valid preflight/claim clears only its own problem. Settings saves preserve unresolved per-event problems. Each occurrence clears
its own problem only when handled or explicitly skipped; durable uncertain
receipts remain independently actionable.
Recovery isolates event failures and propagates cancellation. Each clan pass
processes at most 20 events with a five-second work budget (plus bounded status/
cursor writes). A durable stable-ID continuation cursor rotates beyond failed
entries across scans; reaching the end resets it for the next cycle. Thus old
problems cannot starve later enrolled events or indefinitely delay fresh monitoring. A timeout
that may interrupt a POST is described as unknown and retains the permanent claim;
it never claims that no message was attempted.

## Send test and storage

**Send test** uses the selected, possibly unsaved channel and a synthetic sample
card labeled **Test**. Its allowed mentions are empty. It changes neither settings
nor strike data. Tests have separate `test:<UUID>` claims and separate history;
reusing the same request cannot post twice.

`utils/strike_notice_store.py` owns both new collections:

- `strike_notice_settings`: clan `_id`, enabled/channel, version, enable epoch,
  editor/time, latest check and latest scheduled post time.
- `strike_notice_deliveries`: unique event or test claim, saved event/rows,
  listed tags, destination, ordered message IDs, attempt/finish time and
  `claimed` / `sent` / `uncertain` / `failed` state.

The shared renderer and finalization handoff live in `utils/`; Discord transport
and its injected HTTP transport adapter live in `extensions/`. HTTP permission,
body, channel and revision checks remain in `cwl_web/`.

Release is held until the owner explicitly approves both new Mongo collections
`strike_notice_settings` and `strike_notice_deliveries`. Live test posts require
separate explicit authorization. Isolated mocks and sample screenshots do not
prove live Discord delivery or recipient push notifications.

Recovery checks whether a clan was enabled for the finalization before checking
its timing or rebuilding strike totals. Off clans, clans without a channel or
enable timestamp, and clans enabled after finalization finish with
“Strike notices are off.” and create no delivery receipt. Equal enable and
finalization timestamps still require review at database precision. The dashboard
sample formats the war-end date for the viewer while the Discord payload keeps
its native timestamp.
