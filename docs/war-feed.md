# War feed

War feed keeps a live Discord war board for each enabled family clan. It posts
preparation details, our attacks in order, and the final result with missed
attacks. It never mentions players, roles, or everyone. War-start and war-end
pings remain in [War reminders](war-reminders.md).

## Dashboard

Open **Family clans → War feed** for the family overview, or select a clan and
open **War feed**, immediately after **War reminders**, to edit that clan.

The overview follows the War reminders workflow: Find a clan, Type and Status
filters, attention-first ordering, an On/Off switch, Edit, and a 30-second refresh
while active. Rows show the regular destination, optional CWL destination, health,
and last board. An in-flight row is protected from background refreshes.

The editor has an On/Off switch, **War feed channel**, **CWL channel**, and Save.
Enabling requires a saved regular channel. The switch saves only its explicit
On/Off change; editing destinations requires Save. A version conflict returns
409 and requires reviewing the current settings before saving again. Destination
selectors use channel names. Both destinations must be text or announcement
channels in the Warriors United server.

**Test & history** starts closed. Its preview and explicit test use synthetic
war data rendered by the delivery renderer; previews do not fetch a real war.
An explicit test uses the selected form destination without saving it. The CWL
sample requires a selected CWL channel. Scheduled board history excludes sample
tests. **Copy settings** copies only On/Off to selected clans, preserves each
clan's destinations, and checks each target revision. A target without a regular
channel stays Off. Results are reported per clan; a copy is not a transaction
across clans.

## Board content and paging

Every part uses the shared gold Components V2 container. The final part carries
`Gold_Footer.png`; part 1 carries the **Wars** dashboard link.

- Preparation: clan versus opponent, war size and type, battle-day start time,
  and the available opponent clan level, war wins, win streak, location, war
  league, and public-war-log status.
- Battle day: both sides' stars and destruction percentage, attacks used and
  available, and relative end time. Defenses are not listed individually.
- Attack rows: our attacks only, sorted by official attack order. Each row has
  the attacker's map position, Town Hall and escaped name; target position and
  Town Hall; stars; destruction percentage; and a triple marker. Both map
  positions use `#` (for example, `#8 … → #1 …`) so Discord preserves the real
  positions across repeated attacks and continued parts. Stars appear in this
  order: `◈` already earned against that target, `★` new, then `☆` not earned.
  New stars are calculated against the best earlier hit on that target. The
  legend remains `Stars: ★ new · ◈ already earned · ☆ not earned`.
- End: the first header becomes Win, Loss, or Tie with final stars and
  destruction, followed by escaped names and unused attack counts. A confirmed
  final board is frozen against later upstream changes.

A part holds at most 25 complete attack rows. With ordinary rows, attacks 1–25,
26–50, 51–75, and 76–100 occupy four parts. A part also fills when adding the next
row would exceed the measured Discord budget, so long escaped names or emoji
markup can produce additional parts. No attack rows are dropped to keep four parts.
The footer is reserved while measuring each candidate and attached only to the
last part. An oversized header or individual row fails instead of sending an
invalid payload.

Discord permits **40 total components per message** and **4,000 characters across
Text Display components**. The renderer measures the built, nested payload,
including nested components and UTF-16 text units, rather than counting only
attack rows. See the official [Discord Component Reference](https://discord.com/developers/components/reference)
and [Components Overview](https://discord.com/developers/docs/components/overview).

Edits do not send a new notification. A changed score, attack, footer placement,
or final result edits only parts whose serialized content hashes changed.

## CWL and official data

Regular wars use **War feed channel**. CWL has one board per round war, labeled
**CWL · Round N of 7**, and uses **CWL channel**. An empty CWL destination means
**CWL not posted**; it never falls back to the regular channel.

The worker uses public `get_current_war` for the fighting or final war. For a
CWL or absent result it also requests `coc.WarRound.current_preparation`, covering
first-round preparation and the next preparation war while the current round is
still fighting or final. Identical war identities are processed once per scan;
a regular active war uses only one public current-war call. A non-maintenance
preparation lookup failure does not discard a valid current war: that board
still updates, while status separately reports that preparation could not be
checked. A preparation maintenance response stops delivery of both results.
Complete rosters,
attack ownership and order, counts, percentages, timings, and CWL attack allowance
are validated before rendering. Missing or inconsistent required data causes a
visible check failure rather than an invented empty war. No ClashKing or
ClashPerk data or owner-link lookups are used.

Map positions are shown as their order on the war map (1 to war size), sorted by
the official `mapPosition`. A missing, duplicate or non-positive position still
fails the check. A preparation snapshot failure is recorded as a preparation
error and never blocks the current war board.

A CWL round is verified by matching the current war tag in public
`get_league_group(...).rounds` and then stored on the board. The round is never
inferred from wall-clock time. Optional opponent details use public `get_clan`
and a durable once-per-board lookup claim. Missing, failed, or interrupted
optional details render as unavailable; they do not trigger repeated opponent
lookups. A maintenance response pauses delivery.

## Runtime and delivery integrity

`extensions.tasks.war_feed` is registered in `main.py`. It runs an immediate scan,
then waits 60 seconds after each completed scan, with at most four clan checks
at once. It reuses `run_periodic`, `log_failure`, and `cancel_and_wait`. A
process-local lock keeps scheduled parts in the same channel together; HTTP
sample sends run in another process and do not share that lock.

Scheduled War feed delivery owns a separate public Hikari `RESTApp` with
`max_retries=0`, acquired as a Bot REST client from the existing `DISCORD_TOKEN`
environment source. Its lifecycle is bound to the worker task and it closes on
shutdown or failure. `HTTPSettings(max_redirects=None)` disables redirects.
Creates and edits both use this client, so a timeout, connection error, or
500/502/503/504 response reaches the durable uncertain-delivery path after one
HTTP attempt. GatewayBot's REST configuration and other workers are unchanged.
Confirmed Discord rate-limit handling remains the SDK's responsibility; it is
separate from retrying an ambiguous delivery.

Before creating a part or editing a message, the worker verifies the clan still
exists and the enabled settings identity and selected destination still match.
The destination's guild and text/news type are checked before board delivery.
Turning a clan Off or changing settings stops subsequent updates from the old
scan. Maintenance is checked again at delivery boundaries.

Before provider I/O, a majority-written per-clan sequence orders observations
across independent workers. The storage owner inserts a unique board before any
part is sent. Publication then acquires a persistent board guard through CAS.
Its token fences every part claim, transport admission, receipt, and completion.
An older observation or a backward phase/order transition is rejected, including
preparation arriving after battle day with the same attack order.

The guard has a 45-second lease only while planning. An expired planning guard
can be replaced, recovering only its durably unattempted claims. Immediately
before REST, one atomic update marks both the part as attempted and the guard as
`attempting`. An attempting guard never expires or permits a concurrent sender:
Discord cannot enforce a Mongo fencing token on an already in-flight request.
Confirmed receipts return the guard to planning; normal cleanup releases it.
An interrupted attempting guard stays actionable until the channel is checked.

Each new part gets a durable `sending` claim before Discord is called. A later part is claimed
only after all existing parts have confirmed delivery. Content edits use a
revision-checked claim and a stored hash. Older attack-order snapshots cannot
regress a completed scan's `last_order`; final boards cannot be reopened.

A settings change, maintenance, or cancellation before any REST invocation
releases only that owner's known-unsent claim: a new part is removed, an edit
restores the confirmed hash, and a replacement remains known missing without
spending its once-only replacement allowance. The next valid scan can continue
without manual repair. An uncertain Mongo attempt-marker acknowledgement is
also recoverable when the still-running caller knows it never invoked REST.
A process death cannot supply that proof.

If a send may have reached Discord, a timeout or other ambiguous failure leaves
it `unconfirmed`. A stopped process can leave it `sending` or `editing`. None of
these states authorizes an automatic second create. A definite rejected create
is recorded as `failed` and also requires attention. Check the channel before
any manual recovery; do not delete claims to force a retry.

A 404 from editing a confirmed message permits one replacement create for that
part. Its repost count is durable. A second 404 puts the part in `attention`
instead of posting again. Partial delivery preserves ordered confirmed message
IDs; it does not imply that unconfirmed parts were not accepted by Discord.

An explicit sample test permanently claims its UUID before transport. Confirmed
part IDs are saved as progress. Timeout, cancellation, or an unconfirmed receipt
ends the request as `unconfirmed`; the same UUID cannot send again. This is an
idempotency guard, not a time-based test cooldown. A different UUID represents
a new explicit test, so a user must inspect the channel before submitting one
after ambiguous delivery. Samples never become scheduled boards or influence
scheduled health.

## Storage and health

`utils/war_feed_store.py` alone selects collections, creates indexes, performs
compare-and-swap updates, and records claims and receipts. The three collections
follow the configured `bot_config` database through `utils/mongo_routes.py`,
with majority writes. They add no changes to existing reminder collections.

| Collection | Stored data |
| --- | --- |
| `war_feed_settings` | Clan-tag `_id`; `enabled`, `channel_id`, `cwl_channel_id`, monotonic `version`, `updated_at`, and `updated_by`. Missing settings normalize to Off with empty destinations. Saves compare the prior version. |
| `war_feed_boards` | Scheduled `_id` combines clan tag and UTC war-start milliseconds; CWL also includes war tag. Stores `clan_tag`, `war_start`, `war_tag`, `channel_id`, `round_number`, cached `opponent` and lookup state, ordered `message_ids`, `last_order`, timestamps, revision, and per-part hash, claim token, message ID, state, attempted marker, operation kind, owning guard, and repost count. The board also stores observed sequence, phase and order, and its guard token, phase and planning deadline. Active phases are `preparation` or `inWar`; `warEnded` may exist while final delivery is pending, and confirmed completion becomes `final`. |
| `war_feed_status` | Clan-tag `_id`; actual scanned `settings_updated_at` and `settings_version`, `checked_at`, error and short detail, applicable war start, a revision used to reject stale status writes, the separately incremented `scan_sequence` that orders provider observations, and `checked_sequence` for the persisted check. A separate `preparation_error` class records partial CWL preparation lookup failure without treating the current war as absent. |

Sample receipts also live in `war_feed_boards`, under `test:<UUID>` with
`test: true`, actor, destination, state, ordered message IDs, and timestamps.
They are excluded from scheduled overview, latest-board, and history queries.
Board and test identities are permanent; there is no TTL that could permit a
restart to replay an old notification. Startup idempotently creates the
`enabled_war_feed` settings index and `clan_board_history` index on clan tag and
descending creation time. Mongo's unique `_id` enforces board identity.

Health reuses the shared reminder timestamp and settings-identity helpers. A
current check must correspond to the actual saved settings. Unchanged checks
refresh at 120-second intervals; changed status or a new settings identity writes
immediately. The observation counter is incremented separately once per clan
scan; it does not advance the check's liveness timestamp. Status writes carry
their observation sequence and CAS the current counter as well as the status
revision. An older slow scan cannot replace a newer ambiguity or failure with a
late Monitoring result, even when an unchanged newer check was throttled. Late results for older settings or an older check cannot overwrite
a newer status. A check older than 180 seconds, or more than 60 seconds in the
future, needs attention. Newly changed settings can show **Awaiting check** for
up to 180 seconds. Off, Not set up, Monitoring, Clash maintenance, and check or
board failures are distinct states. An unresolved part claim shows **Check
board** even if the latest provider read succeeded. A processed current CWL
board's ambiguity is also persisted in clan status so a newer preparation board
cannot mask it in the overview. This status covers the current/final and current
preparation wars selected by the provider; it does not aggregate all historical
wars after they leave that selection. Older ambiguous claims remain permanent
and visible in scheduled board history. Known-unsent planning or missing-part recovery
shows **Awaiting update**, rather than requiring a manual retry.

## Rollout and verification

Release 308 starts every clan **Off** and posts nothing. Development previews,
renderer scenarios, transport tests, and screenshots use isolated synthetic
fixtures. They establish no live Discord delivery result. This document records
implementation and authorization; it records no completed release or pilot post.

Ruggie's `release 308` authorization, relayed by Shaka in handoff 1505, is
conditional on Shaka approving the current full head SHA. Release backend, bot,
and frontend together using [backend releases](dashboard-backend-releases.md)
and [frontend releases](dashboard-frontend-releases.md), with verified backups,
protected counts, rollback assets, startup checks, and read-only smoke. Shaka
owns the bot switch for this release.

Handoff 1506 relays Ruggie's separate authorization at 2026-12-01 22:46:10 UTC:
“You have my OK for the Edrag Rush pilot post of the war feed.” Only after release
308 is DONE and smoked, enable **Edrag Rush only**, through the normal dashboard
settings path, in its existing war-feed channel for one full war. All other
clans remain Off. Minion Bot stays during the pilot. Record the settings before
and after and the board message link in DONE. Stop and report a broken board or
any post elsewhere. This authorizes no other Discord post.

Focused regressions cover settings conflicts, status identity/liveness, permanent
claims, concurrent scans, changed parts, cancellation/restart, ambiguous transport,
once-only 404 replacement, destination checks, maintenance, CWL omission, and
final freezing. The integrated gate also requires full backend tests, the
[reminder quality gate](war-reminders.md#repeatable-quality-gate-and-adversarial-review),
frontend tests, TypeScript, Vite, scoped formatting, and fixture inspection at
360×800 and 1440×1000. Record actual results and unresolved limits in the batch
review artifact; mocked transport cannot prove live delivery.

## Boundaries and Later

Pure snapshots, samples, paging, and rendering live in `utils/war_feed.py`;
storage in `utils/war_feed_store.py`; lifecycle and Discord transport in
`extensions/tasks/war_feed.py`; authorization and HTTP adaptation in
`cwl_web/war_feed.py`. Shared services do not import dashboard or extension code.
The feed uses shared gold component, safe text, Town Hall, dashboard URL,
maintenance, time, and background-job helpers. Existing War reminders behavior
and its worker remain separate.

Edits do not notify; optional opponent details can remain unavailable for a war;
and paging can exceed four messages when the Discord budget requires it. The
separate feed worker adds a second current-war Clash read per enabled clan per
scan, roughly once a minute, alongside reminders. CWL selection can also need
the separate preparation lookup described above. **Later:** share the war fetch
between the two workers without merging their distinct scheduling and delivery
ownership. Clan-activity (`📈`) channels and other providers remain out of scope.
