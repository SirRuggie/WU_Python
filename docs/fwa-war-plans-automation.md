# FWA war-plan automation

`/fwa war-plans`, the rep-alert picker, and automatic plans use one posting
service. It loads the existing guild template, captures the current war, allows
only the clan role mention, posts once, and records the confirmed message through
`WarPlanStore`. Blacklisted adds only the captured, bound CoC opponent through
the existing blacklist owner. Receipts affect strikes: the latest valid confirmed
receipt for that exact war wins. A war is identified by clan, opponent and
preparation start time. The war end time is not part of the identity: Clash
maintenance can move a running war's start and end times, and a receipt posted
before maintenance still counts. Older receipts and strike rows are not rewritten.

## Auto-post and switch (D1, D6)

### Read-only clan overview (330a)

`GET /api/cwl/manage/fwa-war-plans/overview` uses the existing clan-management
permission and returns each active FWA clan's announcement channel and latest
automation state in the last 30 days. States are `idle`, `claimed`, `sent` and
`failed`, with the saved outcome and available update/sent timestamps. The
announcement channel comes from the same clan field the posting service uses.
An unavailable clan is listed in `unavailable` without hiding the other clans.
The global `auto_post` value is included only for administrators who can already
read the FWA points setting. This read uses the existing automation key prefix
and does not alter claims, receipts or delivery behavior.

`/manage` → FWA → Points Monitor has **Auto-post war plans**, On/Off, for
Administrators only. It defaults **Off**, independently of the monitoring flag.
The control rechecks Administrator permission, panel ownership and expected
config revision. Only the explicit setter changes the switch. Deployment does
not enable it; Ruggie enables it after reviewing one war cycle.

After catch-up stores a positive blacklist verdict, Blacklisted takes precedence
even when the opponent is not an active FWA clan. Automatic delivery reads the
bound CoC opponent's current blacklist entry once. A present entry is eligible
when `classification` is missing or is exactly `FWA Blacklisted` or
`Cross-League Blacklisted`. Other labels route to the reps with
**Blacklist: <classification>**. A missing entry or failed read also routes to
the reps. With Auto-post Off, an otherwise eligible Blacklisted verdict shows
**Auto-post is off**. Otherwise Win or Lose is selected, and an explicitly
non-FWA opponent without a positive blacklist verdict remains Mismatch.
Unknown and Mismatch go to the reps. The verdict must be `caught_up`, match the exact current CoC war key,
and the official war must be preparing or in battle. Existing receipts prevent
automatic posts. A failed blacklist read stores `opponent_blacklist_known: false`;
a negative or legacy negative without known provenance never enables automatic
Win/Lose. It routes to the rep alert as Unknown. A recorded positive blacklist
result remains authoritative for the verdict, while the current entry's label
still gates automatic delivery. Missing clan role/channel and unavailable war data fail closed.
The catch-up deadline remains 45 minutes. Terminal failed, gave_up or error
for the same current war adds **Page not updated**, without using an older
verdict's mismatch flag.

Automatic credit says **Warriors United**. Its receipt records the application
user ID and displays **Auto** in the repeat guard and handled alert row.

The dashboard has the same switch: Manage → FWA points → Monitoring settings → Auto-post war plans (Administrator only). It writes through `set_points_settings` with the same revision check, so Discord and the dashboard cannot overwrite each other.

## Durable claims and partial delivery

`utils/fwa_war_plan_auto.py` owns both new collections:

- `fwa_war_plan_auto`: `_id = <guild>:<clan_tag>:<coc_war_key>`, state
  `claimed`, `sent` or `failed`, claim token, outcome, actor, bound war,
  message ID and timestamps. A battle-day-only document initially has `idle`
  state and the same war identity.
- `fwa_war_plan_alerts`: `_id = <guild>:<sync_number>`, or preparation's UTC
  date when sync is missing; channel/message ID, rows keyed by sanitized clan
  tag, revision and publication ownership. Rows store opponent, binding/reason,
  open/claimed/handled/unknown state, claim token, handler and timestamps.

All three posting paths acquire the same insert-unique war claim **before**
sending. Each send also supplies a stable, purpose-scoped nonce through Hikari's
public API, which enables Discord nonce enforcement for SDK-level retries.
Explicit corrections and a confirmed 404 recreation use a fresh nonce.
A persisted claimed record after restart is uncertain and is not sent
again. It produces **Auto-post status unknown, check the clan channel**. A send
accepted before timeout, cancellation, or confirmed post whose receipt cannot
be saved is never automatically retried. A receipt/blacklist failure is reported
separately from a failed send. A confirmed receipt with failed blacklist update
allows an explicit reviewed correction, but never an automatic resend.

Only an explicit **Post again** for the latest confirmed message may CAS a
`sent` claim to a new claimed generation. Two confirmations cannot both win.
A known pre-send failure (`send_attempted: false`) can be claimed by an explicit
manual action; automatic paths never reclaim it. All callbacks recheck their
captured current war. Stale confirmations cannot bind to the next war.

## Rep alert and battle day (D3, D4)

Every active family FWA clan observed in preparation or battle day appears in
its cycle once the current war is bound to a sync number, or a confirmed receipt
exists for that bound war. A clan whose points record still belongs to an older
war appears as **waiting** in the newest existing numeric sync cycle with a row
whose preparation start is within 60 minutes (inclusive) of its war's preparation
start. The detector's active-war identity supplies an unbound placeholder; a
confirmed receipt prevents it. With no matching sync document it waits without
creating a message or date-keyed summary. Each publication and waiting observation
fills matching active FWA clans using the cycle CAS. Discovery batches the active
family and points records once; only new waiting insertions (including unfinished
insertions recovered after restart) receive a bounded
post-CAS directory/points revalidation before publication. New insertions persist
`waiting_verified: false` and a unique verification token until an exact
waiting/war/token CAS verifies eligibility;
publication pauses while such rows exist, including across observers/restarts.
If verification reads fail, only the exact still-unverified insertion is removed;
real or already-verified rows are preserved. This prevents a first
insert from resurrecting a clan that departed or whose war ended concurrently.
Inactive or non-FWA waiting rows are removed on the next fill. The additive `waiting_publish_pending` marker
survives a restart between a fill and publication; revision-checked publication
release clears it only after the current snapshot is published or deduplicated.
A real row for the same war replaces the placeholder in place, or removes it from the old cycle and republishes both
cycles when its actual sync/date differs. Waiting rows never overwrite real
rows, and late callbacks cannot overwrite a newer war. A failed check retains the
existing preparation-day fallback. Confirmed automatic and manual receipts add
or update the row directly as handled through the same cycle revision and
war-token guards. An older scrape key alone cannot hide a receipt for the
currently bound war, but a competing authoritative current-war key or newer
stored war blocks a late callback. A known receipt never creates an intermediate
open row or open-plan ping.

The first row creates one summary message in the FWA reps chat. Later changes
edit that message in place. The summary never mentions the rep role, including
its first publication and a confirmed 404 recreation. The title is **FWA war
plans · Sync N**, changing to **All plans posted · Sync N** only when every row
is handled, including every waiting clan assigned to that sync. Waiting rows
count in the total as not posted. Date fallback titles use the preparation day's Discord date. The
small count line shows **handled of total posted** across every page.

Each row starts with its status emoji and clan/opponent names. Handled rows use
✅ Win, ❌ Lose, 🛡️ Blacklisted or 🤦 Mismatch, then the outcome, rep name or
**Auto**, and relative posting time in small text. A review note remains visible.
Open rows use the animated hourglass application emoji
`<a:hourglass:1582594822458573001>` and **Not posted · reason**. Bound rows keep
the points-page link and **Post plan** accessory; unbound failure rows have no
post action. Claimed and unknown rows use ❔ and **Status unknown · Check the
clan channel.** Waiting rows use the hourglass and **Not posted · Waiting for
points**, with no points link or Post plan control. Open rows come first, then
claimed/unknown rows, then waiting rows, then handled
rows, keeping the prior order within each group. Nine rows fit each page;
Previous/Next edit the same summary.

When the first open row appears, a separate message mentions only the FWA Clan
Rep role and says **N plan(s) not posted.**, with correct singular/plural and a
**View summary** link when a confirmed summary message ID exists. A cycle CAS
claims `open_ping_claimed` and `open_ping_claimed_at` before send. The nonce is
stable for that guild and cycle. The claim survives restart and is retained after
a timeout or other uncertain send, so another row or concurrent observer cannot
send a second ping. If the summary send is uncertain, the ping can omit its link.
Waiting rows never trigger an open-plan ping; a cycle containing only waiting
rows and handled automatic posts sends none. At battle start the existing
**Battle day started** open row replaces a waiting row and can ping.
New cycles initialize the open-ping marker to false. Existing summaries whose
cycle document has no marker keep their earlier notification history and do not
send a second rep ping.

Post plan opens a private Win/Lose/Blacklisted/Mismatch picker. Every press
rechecks the FWA Clan Rep role and exact war. A durable row claim and the shared
war claim prevent simultaneous reps or a manual/automatic race from both posting.
Completion also matches the row's war and claim token; an old picker cannot mark
a newer war handled.

Publication has a durable, non-expiring owner across processes. It releases only
after a confirmed edit and a revision check; concurrent row changes require a
new edit before release. An ambiguous publication or edit retains ownership for
manual review, because a delayed request could still arrive. It is not retried
or stolen after restart. A confirmed 404 recreates the alert once without a new
role ping and stores its new message ID. Operational reconciliation of uncertain
publication is manual; this feature does not silently delete/reset claims.

Publication compares a persisted signature of the actual rendered page, title
and controls. Unchanged passes do not edit; changes on another page wait until
that page is displayed (unless they change the global title or posted count). A confirmed
"Maximum number of edits" refusal is logged once for that content and releases
the owner, but the same rendered content is not retried. Only a real rendered
change allows another attempt. Timeouts and other uncertain requests retain
ownership. Signatures belong to the snapshot actually sent, so an in-flight
row update still receives its own edit before publication releases ownership.

When the detector sees `inWar` with no receipt, it adds **Battle day started**
and sends **No war plan posted for <clan> vs <opponent>. Post it ASAP.** in the
reps chat. With auto-post On, battle day also posts a known Win/Lose/Blacklisted
verdict caught up for this exact war when no receipt exists, through the same
posting gates as preparation. Unknown/Mismatch never auto-post. The row stays
**Battle day started** until the plan posts. The guarded battle-day ping is
claimed before the automatic post when no receipt exists at observation time.
The ping is claimed
before send using the war identity, independently of the alert cycle, so a
restart or a later sync number cannot ping the same clan/war again.

If the check for a watched family FWA clan fails (clan record or current war unreadable), the cycle alert gets a "Check failed" row for that war, and the log names the clan and reason once per war.

Failure rows have no Post plan action until an authoritative binding recovers.
Watch-list extras without a family FWA record are skipped quietly. If neither
the current response nor the detector/current points record supplies a usable
war identity, no war row is invented; a bounded clan/reason diagnostic is logged
instead (that unidentified-war suppression is process-local). Known war/reason
log claims survive restarts in the existing automation collection. No collection,
schema migration, or production data repair is required. Internal observation
uses the official opponent tag to bind a war even when its display name starts
with `#`; manual input validation and exact-war revalidation still apply.
If database or alert publication failure also prevents reporting the original
error, the monitor emits a bounded process-local fallback diagnostic and keeps
the already stored catch-up verdict unchanged. Upstream diagnostics use stable
exception categories and known hints (for example, request timed out), without
copying arbitrary upstream exception messages, URLs or credentials.
Exact allowlisted application-owned `ValueError` literals retain their original
message (for example, **Current war data not available.**). Typed observation
failures contain only controlled descriptions. All other exception text is
untrusted: diagnostics retain the exception category and a stable hint, or
**observation failed; check upstream availability**, without copying its text.
An unavailable first detector lookup reports the stored active war identity
through that same guarded path, without a second provider request, a new stage
claim, an automatic plan or a battle-day ping. With no stored active identity it
does not invent a current war.

## Repeat guard and copy text (D2, D5)

A manual plan for an already recorded current war privately shows the outcome,
relative posting time and rep name (or Auto), with Post again and Cancel. Cancel
posts nothing. Post again records a new immutable receipt; newest valid wins.
The short-lived confirmation is persisted through the component-state owner and
is bound to its opening member, guild, war and latest receipt.

`/fwa war-copy clan:<clan> [result]` requires FWA Clan Rep and never posts.
Without result it uses the newest current-war receipt and current opponent.
With result it renders that outcome. Without a receipt it says **No plan saved
for this war yet.** and offers four private copy buttons. Stale buttons are
rejected. Copy replies, pickers and player lists use ephemeral follow-ups; none
replace the public message that supplied the button. Expired interaction tokens
never fall back to a public REST edit.

## Missed last war button (D7, D8)

Every outcome and posting path puts **Missed last war** first, before My tasks
and Wars, with the application star_empty emoji. Any member can select it. The
reply is private and lists only 0-attack players from the last ended regular
war for that clan, with the current war's base number or **not in this war**.
One attack excludes a player; CWL does not count. Empty means **Everyone
attacked last war.** Missing/unusable data means **Last war data not available.**

The saved strike-war snapshot owner supplies the last-war observation; no new
collection or external history provider is added. Official Clash current-war
positions are cached briefly by clan and captured war identity. Restart-safe
custom IDs bind the clan and war; stale or unavailable data does not fall back
to a different war. Player/clan text is escaped and all user/everyone mentions
are disabled. Long private lists use bounded Components V2 text blocks.

Bundled Win/Lose Option 2 waits until eight hours remain and points to this
button; bundled Win has no Option 3. Blacklisted/Mismatch text stays unchanged.
The footer image now supplies the bottom divider for every native and saved
layout. No saved production template content is changed. Whether guild
644963518025826315 has saved Win/Lose sections is **UNKNOWN** from code/fixtures.
Use `/manage` → FWA → War Message Templates to review/paste the approved text.

## Evidence limits

Tests use isolated fake Mongo/CoC/Discord dependencies, including concurrent
callbacks, restart claims, partial delivery, stale wars, revision conflicts,
private dispatcher behavior and before/after fixture counts. Payload previews
are drawn review mocks from actual builders at 360 and 1440 pixels, not a live
Discord rendering or delivery claim. Frontend: no change, not run.

## Per-clan automatic delivery (333)

`WarPlanAutomationStore` owns `fwa_war_plan_settings` in the bot-config database.
Each clan tag is its unique `_id`; settings use majority writes and version-checked
saves. A missing document or `enabled` field means On. No backfill or new index
is required. User saves record a before-image and confirmed change in clan history.

Automatic delivery requires both the clan setting and the existing family
`auto_post_enabled` master flag. Both are read before claiming and again before
transport. The explicit manual post flow and the missing-plan checks continue
using their existing behavior. The dashboard saves only an explicit per-clan
On/Off action through its revision-checked manage endpoint.

If a setting turns Off or becomes unavailable after a claim but before transport,
the token-guarded receipt returns to the existing idle state with
`send_attempted=False`. A later enabled cycle can safely claim that same war.
A claim whose Discord request may have started retains its original permanent
unknown-delivery guard.
