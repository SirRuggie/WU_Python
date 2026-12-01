# FWA war-plan automation

`/fwa war-plans`, the rep-alert picker, and automatic plans use one posting
service. It loads the existing guild template, captures the current war, allows
only the clan role mention, posts once, and records the confirmed message through
`WarPlanStore`. Blacklisted adds only the captured, bound CoC opponent through
the existing blacklist owner. Receipts affect strikes: the latest valid confirmed
receipt for that exact war wins. Older receipts and strike rows are not rewritten.

## Auto-post and switch (D1, D6)

`/manage` → FWA → Points Monitor has **Auto-post war plans**, On/Off, for
Administrators only. It defaults **Off**, independently of the monitoring flag.
The control rechecks Administrator permission, panel ownership and expected
config revision. Only the explicit setter changes the switch. Deployment does
not enable it; Ruggie enables it after reviewing one war cycle.

After catch-up stores a verdict, Blacklisted takes precedence, otherwise Win or
Lose is selected. Unknown and an explicitly non-FWA opponent (Mismatch) go to
the reps. The verdict must be `caught_up`, match the exact current CoC war key,
and the official war must be preparing or in battle. Existing receipts prevent
automatic posts. A failed blacklist read stores `opponent_blacklist_known: false`;
a negative or legacy negative without known provenance never enables automatic
Win/Lose. It routes to the rep alert as Unknown. A recorded positive blacklist
result remains authoritative. Missing clan role/channel and unavailable war data fail closed.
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

The first unresolved clan in a cycle creates one message in the FWA reps chat,
pinging the FWA Clan Rep role once. Later rows edit the same message without
mentions. Each open row contains clan, opponent, reason, points-page link and
**Post plan**. Nine rows fit one page; Previous/Next reuse the same message so
larger watch lists remain accessible within Discord's component limit. Handled
rows show outcome, rep name and relative time. When every row is handled the
title is **All plans posted**, across every page.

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

When the detector sees `inWar` with no receipt, it adds **Battle day started**
and sends **No war plan posted for <clan> vs <opponent>. Post it ASAP.** in the
reps chat. That observation never posts into a clan channel. The ping is claimed
before send using the war identity, independently of the alert cycle, so a
restart or a later sync number cannot ping the same clan/war again.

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
