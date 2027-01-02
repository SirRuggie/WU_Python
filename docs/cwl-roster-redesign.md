## Hosting clan war reminders (387, approved December 28, 2026)

Ruggie approved showing and setting up reminders beside Hosting clans. Each configured
pool row has a separate reminder status and action below its clan button. Main clans
are set up once through the existing Family clan lookup, add, type and reminder
settings endpoints. Shared Lazy settings are edited once for the current member CWL
month. Historical seasons show no reminder lines. Later months show the start month
for an enabled shared schedule. A disabled shared schedule stays off and a clan
with its own schedule keeps its individual status.

Settings reads start when Hosting clans opens and refresh after saves, without polling.
Permission guards run before requests. The setup flow retains completed steps and typed
values. After an uncertain add, a successful lookup confirming the clan is absent permits
one new explicit add. An existing clan continues without an add. If that clan already has
a different type, the panel shows and preserves the saved type for the next explicit
schedule save.
Switches immediately save only the saved schedule. A switch failure keeps the
schedule editor open and asks staff to select the switch again. After a lost
reply, the refreshed enabled value and clan list reflect the known saved state.
A changed revision with different settings requires staff to review the latest
settings before another write. Add and type conflicts retain the form and name
the step that failed. Set up turns reminders on using the displayed schedule and
retains the saved audience when one exists. A setup retry recognizes a previous
write when the refreshed settings match the requested schedule.
Channel and type setup remain explicit actions. The absence of a Family clan type
does not hide its saved reminder status, and the editor loads the existing
schedule before asking for a type. No test reminder is sent from this workflow.

Main and Lazy own rows share the saved reminder status rules. For an own schedule,
a successful overview shows its state and action, or reports an unavailable
individual row. Without the overview, an own-schedule row falls back to
“Reminders on” and “Own schedule” when eligibility is unknown. Inferring that an
own-schedule clan is missing or inactive requires successful Family and overview
reads. A removed own-schedule clan shows “Not in Family clans” and “No reminders
are sent.” A known Awaiting Family type shows “Reminders off” and “Awaiting in
Family clans” for shared and own schedules.

Shared Lazy hosts can receive reminders without a Family clan row. They show the
shared schedule state or the start month, without a Family-clan setup action.
A host with a known Family row omitted from a complete available active overview
shows “Reminders off” and “Not active in Family clans.” The shared worker allows
an absent Family row and checks whether a kept row is active
(`utils/clan_directory.py:47–55`). It also verifies current host membership and
skips clans with enabled own reminders. If the overview is unavailable or the
identity or clan is marked incomplete, omission cannot prove inactive status.
The Family response does not identify the archived or removed reason separately.

A failed Family read leaves the Lazy summaries and other Lazy rows available.
Delivery-count failures preserve known reminder statuses and actions. A malformed
summary affects only its own row. After adding a Lazy clan from Main, an authorized
read checks whether the add notice can mention the shared schedule. A failed read
leaves the plain add notice. The Lazy endpoint groups pending and maintenance as waiting on shared schedules.
Refreshes retain the currently visible statuses while same-season reads are in
flight. These rules follow Shaka 1938 and 1969–1972.

Status: frontend prepared for review. The review covers status, permission, month,
retry and stale-response behavior using isolated fixtures at narrow and wide widths.
The first commit includes the three 385 follow-ups requested in Shaka 1939.

A “No reminder channel” list state means the saved channel is empty. The Main list
uses overview health for a deleted saved channel after the first failed delivery.
The Lazy list loads channel names once for staff with access to that inventory. If
the name lookup fails, the summary keeps its schedule state and times. Editors
validate the saved destination after a complete successful channel inventory read,
show “No reminder channel. Select one.” for a missing destination, and require a
current selection before saving. Failed or pending inventory reads use loading or
error feedback.

Later: Typed reasons in the Lazy reminders endpoint (maintenance, excluded in Family clans).

Later: Shared schedule-editor heading levels, unifying the Hosting clan status
surface and fitting the shared edit action at 320 px (Shaka D17–D19).

Later: Overview health for a deleted reminder channel before the first send (backend).

When a complete editor inventory shows a deleted saved channel, the Hosting clans
switch stays disabled in its saved state and describes the channel alert. Staff
choose a replacement and save it together with the saved enabled value. The switch
resumes after that save. Empty-channel and failed-read behavior is unchanged.

Later: Let staff turn reminders off when the saved channel is deleted (backend validation).

## Clear assignment selection after save (391, approved December 28, 2026)

Ruggie reported that assigned accounts stayed selected after moving out of the
loaded rows, causing the next Assign to include an unseen account. A confirmed
Assign or Unassign now removes the tags sent in that request from the current
selection. Row-menu and Details actions keep other selected accounts. A failed
or unconfirmed write keeps the selection, while a confirmed write clears its
tags even when reloading fails. One result bar shows the assigned or unplaced
count with Undo when available and retains the publication reminder. Undo does
not select those accounts again. A bulk or row Assign that closes the selection bar focuses the list heading
without scrolling. Details stays open after its assignment; normal Close then
returns focus to the list. Undo from the global result bar also focuses the list
heading without scrolling.

Status: frontend implementation prepared for review. Regression coverage includes
hidden and unloaded selections, changes during a pending save, reload failures,
write failures, row-menu and Details actions, and Undo. Isolated narrow/wide
visual review remains part of the batch report. Later: none.

## Missing weights current clan, sort and search (389, approved December 28, 2026)

Ruggie asked to see each missing-weight account's current clan so staff can find
the player in the game. He approved “Clan line, sort and search” on December 28.
Each row uses the shared current-clan status and one queue-level age clock. A known
location shows its clan and age; a known clanless account shows “no clan”. An
unknown location shows “Checking…” during metadata reads, then “location not
checked yet”. Assignment and signup clans are never used as current locations.

Current clan A–Z sorts within the existing FWA and Non-FWA groups by clan name,
Town Hall descending, then player name; clanless and unknown rows follow known
clans. Search includes current clan names and tags. Metadata may update the clan
line while staff type, but the current-clan list order stays fixed while a weight
input is focused or any draft has text. An explicit sort, scope, search or Refresh
applies the newest order. Once drafts are clear and no weight input is focused,
metadata order updates automatically. Details follows the displayed list order.

Status: frontend implementation prepared for review. Existing explicit weight
saves, permissions, revision checks, FWA destination and stored roster data are
preserved. Scoped tests cover location states, live metadata updates with focused
drafts, sorting/search, Details ordering and save payloads. Isolated narrow/wide
visual review remains part of the batch report. Later: none.

## Auto-place fills unranked clans first (2026-12-28)

Auto-place uses four steps in each pool. Leaders and Co-leaders keep their existing own-clan priority. Unranked clans then fill one at a time in name and tag order, taking the heaviest fitting account and its fitting siblings while there is room. Ranked clans with a range fill next using member groups. All remaining clans, including Any weight clans, receive the remaining accounts last. Only the last step records a `full` reason.

An unranked clan without a minimum uses strict descending weight order, without pulling a member's lighter siblings forward. Unranked priority wins over an anchor in a ranked clan. An account anchored to a later eligible unranked clan is left for that clan's sibling pass. Capacity and both range bounds remain hard limits. Assigned, locked and held accounts stay in place, and Balance keeps its current behavior.

League data comes from the existing official Clash clan metadata cache. Auto-place preview and apply read eligible configured clans' leagues alongside the leader read within the same four-second limit. A successful official clan lookup with missing or null raw `warLeague` is known Unranked under the existing provider contract. A failed lookup, stale result, uncached result at the deadline, or empty normalized cached league returns 503 with the affected clan names and makes no roster write. GET roster uses cached leagues without waiting, and cannot claim a destination or league when that metadata is unknown. Apply recomputes the plan and rejects a changed league snapshot with 409.

Preview adds `unranked: [{tag, open}]` in fill order, with free seats after the plan. Balance supplies an empty list. Auto-place shows those cards first with a neutral Unranked pill, open places and range, and move weights. Moves are displayed by destination then descending weight while their submitted placement array keeps the received order. A 503 clears the old preview and leaves Try again available in the open panel.

Main Auto-place places accounts with no weight last, highest Town Hall first, only in clans with no weight range (approved 2026-12-28). Lazy keeps skipping them. After the existing weighted steps, Main’s deferred pass first places source-unavailable accounts with retained numeric weights in descending weight and tag order, then accounts with no effective weight in descending Town Hall and tag order (unknown Town Hall last). Member grouping stays inside each part. Both parts use only Main clans with no weight range. Retained weights still contribute to totals, weighed counts and Moves display (Shaka confirmed 2026-12-28).

Later: Auto-place does not replace accounts that already have a place, so a late high-weight signup does not move a lower one.

## Automatic Lazy hosting reminders (386, approved December 28, 2026)

Ruggie selected “Yes, automatic for Lazy hosts.” The member season's Lazy hosting
list determines the shared schedule's clans, including hosts absent from Family
clans. An existing Awaiting, archived or removed Family clans row excludes its
host and records “Awaiting in Family clans. No reminders are sent.” Eligibility
is read again before delivery. Failed directory reads suppress delivery and use
the existing failure status. The next scan follows a changed member season and
its copied hosts using the same saved schedule. Existing own-reminder precedence,
CWL-only checks, transport, receipts and delivery timing remain in force.

Status: bot implementation prepared for review. Merge requires Shaka's approval
of the current head. Shaka owns release after Ruggie says “release 386.”
Later: none.

## Strikes clan and Town Hall filters, December 15, 2026

Status: implemented for review in batch 338. Merge remains held until Shaka's
APPROVED verdict and a NEXT quoting Ruggie's “release 338”. Shaka owns release.
Later: none added by this batch. D2/D4 panel layouts are superseded by D5.

- D1. Town Hall uses always-visible, wrapping multi-select filter chips in Filters.
- D1b. Activity accounts adds read-only `town_hall_levels` from the shared registry,
  newest first, or `[]` when missing or unreadable. Chips include loaded and selected levels.
- D3. Clan and Town Hall counts use the current tab and every other active filter.
- D5. Clans moves after All/Main/FWA in the toolbar, before Sort and Filters.
  Its searchable picker is a phone sheet and anchored desktop panel, retains hidden
  selections visibly, and clears only clans. Filters count and Clear exclude clans.
  Shaka ANSWER 1672 accepts a third toolbar row at 320/360 px, with search first,
  All/Main/FWA and Clans second, then grouped Sort/Filters/actions. Controls keep
  44 px targets and visible Clans text. At 390 px and wider the toolbar uses two rows.

## Strikes and My strikes layout, December 14, 2026

Status: implemented for review in batch 336, pending isolated layout review and exact-head approval. Merge and frontend release remain held until Ruggie says “release 336”. Later: cross-page layout rules are a separate prompt.

- D1. Replace the four activity view pills and phone select with underline buttons, preserving counts and the existing view URL key.
- D2. Order the unfilled toolbar as search, Clan type scope, Filters, Sort and the actions menu.
- D3. Keep the full search field visible with query, clear and input behavior, and put Refresh in the page header.
- D4. Place the existing status summary directly below section tabs, then view tabs, toolbar and removable filter chips.
- D5. Put Clan and Town Hall controls in Replacements Filters and keep automatic Find slots below the toolbar.
- D6. Use All/Main/FWA segmented scope, retain clan_type URL and clan combinations, and omit its filter count and chip.
- D7. Remove the My strikes eyebrow while retaining its title and gold help banner.
- D8. Show active-strike accounts first by count and name, collapse zero accounts behind one Show/Hide control, use muted zero counts, and preserve unavailable errors.

## Manual overfill and leader Auto-place, December 1, 2026

Manual Assign, Details, Swap and Undo allow overfill with a red count warning.
Auto-place places eligible Leader and Co-leader accounts in their same-pool
hosting clan first, within clan size. Status: implementation for review, PR
#456. Later: none.

## Clan card row on desktop, December 1, 2026

Bug: on desktop the Build clan card row hid its scrollbar and had no arrows, so mouse users could not reach clans past the right edge. Decision (Ruggie): D1 = A, keep one row; on desktop with a mouse show a thin scrollbar and Previous/Next clan buttons only on overflow, like Compare clans (rejected: scrollbar only; wrap onto more lines). Phone unchanged. Frontend only. Later: none.

Fix (2026-12-02): 303 gated the scrollbar and arrows on `(hover: hover) and (pointer: fine)`. Ruggie's Chrome on Linux reports `pointer: none` / `hover: none` with a mouse, so they never showed. The gate is now `(min-width: 651px)` only.

## Details and view changes, November 30, 2026

Bug: with Details open on desktop, selecting another Build roster tab left the Missing weights list on screen, because WeightQueue and RosterPlayerDialog shared `key={seasonId}`. Decisions (Ruggie): D1 a view change closes Details (rejected: keep open, keep only if listed, keep with label); D2 the Details discard prompt runs first, Cancel changes nothing, focus goes to the selected tab, `?account=` is cleared; D3 the Back label names the opener view. Frontend only.

Later: Signup Activity Fill spot: keep the tray open when a discard prompt is cancelled.

## Missing weights by pool and in-place FWA saves (2026-11-30)

- D1 (Ruggie 2026-11-30 17:45 UTC, "approve option 1"): Missing weights saves every account's weight, FWA players included; the roster save writes the shared Clan weights ledger and the server records the player's FWA clan (live FWA clan → newest saved war lineup among current-family clans (newest overall only when family lookup fails) → previous saved clan → none). This supersedes "FWA players · set in Clan weights" and the Clan weights hand-off in the queue.
- D2: tab label `Missing weights · Lazy N · Main N`, Lazy first and bold, Main muted, 0 hidden.
- D3: Missing weights segments show counts and open on Lazy when Lazy has missing weights, else All. Only this tab. This supersedes the batch 262 "local All/Main/Lazy" default of All. RosterHeader "no weight" unchanged.
- D4: groups `FWA players` / `Non-FWA accounts`; FWA rows show "Saves to <clan> in Clan weights".

## Backend audit Part L, batch 3 — pure content media helpers (239L)

Status: bounded implementation for review, stacked on L2 head
`7158895542bcb8a30c6203e10dcb8be3694d46e0`; each batch requires its own approval.
Five unchanged gallery/media helpers move from the native content editor into
`utils/content_media.py`; native names remain compatibility reexports and the
publisher imports the pure owner directly. No editor state, transport, storage,
authorization or rendering policy changes. Existing hosted-image URL transforms
and upload-state modules remain separate, as does the HTTP delivery snapshot.

The exact boundary allowlist shrinks 53 → 49 by removing only four publisher
helper edges. Gallery order, one-image-slot errors, media member shapes and
attachment IDs remain unchanged. Discord attachment canonicalization keeps its
existing three-host/path rule and strips only `ex`, `is` and `hm`, preserving
other query pairs, order and blank values; external URLs are unchanged.
Preview: N/A (backend). Focused media, publisher/native compatibility, worker and
architecture checks passed: 127 tests. Three changed modules imported in the
isolated fixture; config returned 200 and all 76 SQLite fixture table counts
remained unchanged. Full backend passed 9,352 tests and 577 subtests (134 skips);
full frontend passed 2,750 tests. Type/build, scoped formatting, diff and the
war-reminder gate passed. Independent source, focused and full checks passed.
These are isolated fixture results, not live-delivery or production evidence.
The urgent picker text follow-up retains release priority under Shaka 1195;
this batch does not touch its files or authorize production. Shaka 1196 approves
L1/L2 separately; unapproved L3 is excluded from their combined release.
Later Part L batches retain API content, fingerprint and history dependencies.

## Backend audit Part L, batch 2 — ticket-settings contract (239L)

Status: bounded implementation for review, stacked on L1 head
`b382e3db02d44dff467e4c2772c870271621598a`; L1 approval does not approve L2.
The existing ticket setting field set, validator and history projection move
unchanged into `utils/ticket_settings.py`. The HTTP adapter reexports the same
objects; native and worker consumers import the pure owner directly. Storage,
auditing, authorization, routing and Discord behavior stay with existing owners.

This removes three exact forbidden import edges (56 → 53), with none added.
Timer bounds, string snowflake conversion, viewer order/duplicates, errors and
history defaults—including the existing unknown-part projection—are preserved.
Preview: N/A (backend). Focused contract, ticket-save/history/worker and generic
boundary checks passed: 75 tests and 38 subtests. Four changed modules imported
in isolation; explicit fixture startup returned config 200 with all 76 SQLite
fixture table counts unchanged. Full backend passed 9,326 tests and 577 subtests
(134 skips); full frontend passed 2,750 tests. Type/build, scoped formatting,
diff and the war-reminder gate passed. Independent source/focused review passed.
These are isolated fixture results, not live-delivery or production evidence.
Later Part L batches retain the content fingerprint and history-storage edges;
this batch does not move those owners or expand its scope.

## Backend audit Part L, batch 1 — role authorization boundaries (239L)

Status: bounded implementation for review; no merge or release claim. The pure
cached/interaction guild-permission and actor hierarchy helpers move unchanged
from recruiter transport into `utils/role_permissions.py`. Recruiter policy stays
in the extension; compatibility exports and the HTTP `perms` patch seam remain.
Role HTTP adapters and the management worker now use the shared owner directly.
No authorization, storage, route, provider or Discord behavior changes.

A generic Git-tracked Python AST regression scans all depths and deferred imports
in utils, HTTP and extensions. Every remaining legacy violation is an exact
source/target edge; adding an edge fails, and removing one requires shrinking the
allowlist. This batch removes the role-authorization edges only. Later Part L
batches move the remaining content, ticket, worker and history dependencies.
Preview: N/A (backend). Focused authorization/HTTP/worker/architecture checks:
141 passed plus 3 subtests; seven changed modules import in the isolated fixture.
Explicit fixture app startup/config returns 200, with all 76 fixture SQLite table
counts unchanged. Full backend: 9,320 passed, 134 skipped, 539 subtests; full frontend: 2,750
passed. Type/build, scoped formatting, diff and the war-reminder gate passed.
Independent review accepted the source and repeated the focused checks. These
are isolated fixture results, not live-delivery or production evidence. The generic
AST inventory shrinks from 64 to 56 exact alias-target edges; none are added.
No production data or providers are used for development.

## Town Hall bases (245), November 19, 2026

P0 stacked after 244 (1179–1184): shared war/active images per level; Merged and
Non-merged keep separate links, instructions and upgrade notes. Saved links gate
member visibility. Four labelled sections stack below 900px and pair images and
variants above it. Existing base/admin permissions apply per section; restricted
values are text. Upload changes a draft URL only; explicit Save commits it.

The registry owner uses per-field base CAS and a last-admin global revision marker;
mixed saves are one atomic write. The `--bases` migration preserves legacy maps,
reports image differences and is separately authorized by “release245” (1182),
after 244 is live and Shaka approves the current full head. Discord edits/uploads
become dashboard links; member menus and the base bank read linked registry data.
Status: implementation/checks in progress; no production migration by this batch.
Minimum P0 review: focused tests, one full backend/frontend run, type/build, scoped
format/diff, 26/65/125 dry runs and two narrow/wide fixture screenshots. No large
HTML or screenshot matrix. Later: 246 family roles; 249/239 L remain separate.

# CWL roster redesign — spec and status

251 B5 status: Build roster D6 fixture checks pass: 125-account 360×800 first row improves from 699.140625px to 507.1875px published / 555.1875px with Draft/Review, across All/Main/Lazy; 220 UI cells preserve protected state, and 2,803 frontend tests plus type/build/format/diff pass. Source and the self-contained report await Shaka review.

## Town Halls registry (244), November 19, 2026

Status: source prepared for Shaka review; no release claim. One guild-owned
registry replaces code emoji maps and the legacy weight editor. Town Halls has
a grouped list, Add, Lowest FWA setting and one level editor with an emoji picker
and optional weight pair. Other levels remain behind a disclosure; saved unknown
clan levels remain selectable without inventing new values. Discord editors link
to the dashboard; readers use the last-good registry snapshot and plain TH text
when unavailable. Saves use revision CAS, then deterministic history and the
existing durable refresh queue. Per 1178, a crash between CAS and history can
lose that one history entry; registry data remains safe. Add is `create` and its
before-side cannot restore or delete a level (1180).

Ruggie's P0 direction (1179) moves 244 ahead of 249/239 L and permits 245 to
stack in its own worktree. Validation uses the full backend run already recorded,
focused corrections, one integrated frontend run with focused correction,
type/build, scoped formatting, 26/65/125-account migration dry-run counts and two
local screenshots. No repeated refuter suites, visual matrix or large HTML
report is required. Later: 245 moves bases into the registry; 246 remains separate.
Release and migration wait for Shaka's approval naming the final full head SHA;
1181 records Ruggie's scoped one-time migration authorization.

## UI audit 3 B2 — page frame and one primary (248), November 19, 2026

Status: implementation under review; no release claim. Ruggie accepted D1/D2 in
the 248 prompt. The batch is frontend layout, header order and button styling
only, based on the released 241/242/247 integration. Shared content widths are
1200px and the named 1440px wide opt-in, aligned to the sidebar. One shared
header replaces legacy wrappers, descriptions sit below titles, tabs and steps
follow the title, and the repeated eyebrow/equal breadcrumb are removed. On
phones the topbar title appears after the page h1 leaves view, using
IntersectionObserver.

Each page or task panel has at most one gold-filled next action; messages and
status have no gold fill. Directory Add/New and dirty-editor Save are separate
states. Build highlights Add signup, Finalize retains Publish and its unchanged
acknowledgement/permission/revision/confirmation gates, and Seasons highlights
Finish when available or Create otherwise. The released 241 replacements flow
is an automatic inline search with no Find button; 248 preserves it. Gold titles,
Home accents, selected-item text/edges, key links and danger actions remain.

Validation and limits: focused component checks cover primary counts and
directory/editor transitions without writes, and existing publication failure
and confirmation regressions remain in scope. Full integrated checks and the
isolated 360×800/1440×1000 all-sidebar review are recorded with the 248 report;
they are not a physical-phone, complete assistive-technology or live Discord
delivery claim. The external handoff DESIGN.md stays unedited; proposed lines
are listed in READY. Later: any optional gold-outline secondary style requires a
separate decision; its screenshots are report-only.

## Color tokens 1a — decisions, 2026-11-04

Status: **1a in review**. Global `--wu-*` colors live in
`web/cwl/src/tokens.css`, with existing roster color names retained as aliases.
The accent family uses `#f4cd64`; gold means action or selection. Blue is reserved
for informational notices. The foundation (1a) precedes navy retirement (1b),
which is a separate review and release decision. Task 165's broad CSS sweep and
complete fixture pixel proof follow task 157 integration; the independent
foundation work does not claim those checks are complete.

Later:

- 1b navy retirement: Strikes, Home, Server management, signup pool cards, Bonus,
  Participation, Member assignments, and Server management's blue focus ring.
- Warning amber `#efc867` and accent `#f4cd64` have near-identical hues, so warning
  can read like selected.
- Roster `--roster-selection-surface: #493f24` and global
  `--wu-accent-soft: #30291a` retain two selected tints.
- Gold eyebrows and count pills belong to the page-header batch.
- Typography tokens and loading Inter: `@font-face` is missing, and the production
  page loads no font faces in the reference observation.

## Linked weights — review pending, October 30, 2026

Batch 286: Clan weights maximum warnings read the highest FWA Town Hall registry maximum; the 42,000 minimum and advisory Save behavior remain unchanged (implementation ready for review).

Prompt 39 reverses the FWA popup link-only rule: roster Details and Clan weights
share explicit Save/Clear, parsing, history and revision checks. See
[the weight contract](clan-weight-trial.md). Backend release required for shared
write handling and the history source column; no production activation yet.
Read-only backup audit: 42 legacy / 350 clan rows, zero overlaps or changed
values, all timestamps reliable. Source and history rows are retained.

Staff-facing CWL roster page (Roster → Accounts & signups). Staff assign signed-up Clash of Clans accounts to hosting clans in two pools (Main CWL, Lazy CWL), balance the clans by count and weight, manage signups, and publish from the Finalize roster tab. Placements are a private draft until published. Signup changes save immediately and members can see them.

## Back to top and empty quick selection — October 30 release

`back-to-top-1`, PR #65/tag `a8031084eed09ee89b8063828d4bc2c5d40cc628`, released frontend only. Claude read-only smoke 93 passed at 360px: hidden at the top, shown after three viewports down and 200px up at (205, 740), 139×44px; tapping returned to scrollY 0 and focused Build roster. Backend `23235cc` and bot `b517afd` were unchanged, with no restart. See [release evidence and guarded rollback](dashboard-frontend-releases.md).

Prompt 28 adds a view-only `↑ Back to top` button only to Build roster → Accounts & signups on phones (≤800px). Reveal requires more than two viewport heights of scroll and 40px of upward travel, with an 80ms debounce. Downward travel hides it; reaching one viewport from the top hides it immediately. The stationary lower-right pill stays above the measured selection action bar, and bottom spacing keeps the final account's actions reachable. Details, dialogs and local panels suppress it; other roster tabs and desktop do not render it.

An explicit tap focuses Build roster without an incidental focus scroll and scrolls to zero smoothly, or instantly for reduced motion. Filters, selection, tab, URL and persistent data stay unchanged. The native button has an accessible label, visible keyboard focus, a 44px minimum target, gold text/boundary contrast and safe-area spacing.

The authorized prompt 32 follow-up preserves the current selection when Select 15 or Select 30 finds zero unlocked matches, including selections hidden by filters, and displays `Only 0 unlocked accounts match`. Nonempty quick selections retain their existing replacement behavior and order; save and permission contracts are unchanged.

Validation scope: 924 frontend tests, TypeScript/build and isolated layout passed. Focused component tests cover scroll thresholds, hysteresis, pending callbacks, desktop resizing, panel/dialog gating, bar offsets, focus and reduced motion. Workspace tests cover tab gating and preserving an existing selection when both quick-select controls encounter only locked matches. Fixture browser checks at 360×800 and 1440×1000 cover offsets, last-card hit testing and overflow; review 91 confirmed three required and five extra mutations killed, and measured 20px selection-bar clearance. These checks do not constitute a full assistive-technology or real-phone audit.

Later from review 91: hide Back to top while an undo toast is visible (about 12px overlap); confirm on a real phone whether browser-toolbar resize requires extra upward travel; add workspace-level vitest coverage for bar-height and open-panel hide gates. Passing smoke does not close these items.

## Weight-range release status — October 30, 2026

`weight-range-1`, PR #64/tag `23235ccf2671dfe5675f0bc98d38ab11a011ab09`, released frontend and backend with the bot unchanged at `b517afd`. Both range endpoints are inclusive (Ruggie, October 30), while validation still requires minimum < maximum. Compare defaults to Weight: high to low; Select 15/30 skips locked accounts in visible order and the selection cap blocks the 51st account. Claude's read-only 360px smoke (handoff 92) confirmed Jujupon at 179k no longer showed Outside weight range for Lazy.128's 172–179 range, quick picks were visible, and Compare used the new default.

Tagged checks passed: 4,844 backend tests / 21 skipped / 153 subtests, 914 frontend tests and TypeScript/build; fourteen accepted mutations were killed. Protected pre/post data matched; no assignments or locks were written by the evaluation change. Public hash/backup evidence and frontend/backend-only rollback to b517afd are in [backend releases](dashboard-backend-releases.md#weight-range-1--october-30-2026). Later frontend releases are recorded independently.

Later from review 87: remove the now-unreachable Max-50 action branch and reconcile older select-all/Max-50 prose; the shared-boundary `find` reports only one matching note when several boundaries overlap. The zero-unlocked selection-preservation correction belongs to the separate accepted back-to-top change, not the weight-range release.

## Earlier status (2026-10-29)

`weight-totals-1` released at `4f57d6e73941d3adc3b3223611927081bf794df9` (PR #59), frontend only. Assign and Balance now show totals of known effective weights; Avg TH remains. Empty clans say `Total: no weights yet`, and the duplicate Fill spot / Signup Details dirty dialog is fixed. 901 frontend tests, TypeScript/build and full isolated layout passed. Public `index-5dIAUgQj.js` SHA256 `b3f78cd7daba401cd67513e69fced2d6bf989e8a0b44b9e7f840d28a742d5c12` matched; backend `f95830b`/PID 2249061 stayed unchanged without restart. Backup integrity and counts matched (Main 22/18/18, Lazy 118/89/71); frontend rollback is `8c7b5a8c29c6dab65801879cf20226f94e7efc7c`. Claude's read-only owner 360px smoke PASSED (handoff 65): Assign current total 2,652k and no-weights state, Balance totals and no overflow; GETs only, no console errors. Detailed evidence is in docs/release-history.md.

Previous `roster-hotfix-1` released at `8c7b5a8c29c6dab65801879cf20226f94e7efc7c` (PR #57), frontend only. The capacity warning is one line for hosting clans with assigned accounts, dirty roster exits use an in-app Discard dialog, and Missing weights uses one top Loot/Full switch. The pool-filter selection regression in the first hotfix candidate was corrected before release. 899 frontend tests, TypeScript/build and isolated layout passed. Public `index-DKL_Envz.js` SHA256 `e077320fdc59a84311fba3c28069e3ea60f7b633fff9999063f8595164165b20` matched; backend `f95830b`/PID 2249061 was unchanged without restart. Backup integrity/counts matched (Main 22/18/18, Lazy 118/89/71); rollback frontend is `30676446e559cab33d108aeb68711e74c8b98a33`. Claude's read-only owner 360px smoke PASSED (handoff 62): one capacity warning, one unit switch, and the dirty-weight Discard path; no application writes or console errors. Detailed evidence and rollback command are in docs/release-history.md.

The preceding `roster-readability-1` release at `30676446e559cab33d108aeb68711e74c8b98a33` (PR #56) passed fixture review but **failed its initial real-phone smoke** (handoffs 55–56). Its 23 capacity-warning rows and the pre-existing native weight confirmation trap led directly to this hotfix; the per-row Loot/Full toggles were also replaced. Do not treat the initial readability smoke as passed. Readability backup integrity/counts matched its own release (Main 22/18/18, Lazy 118/92/74); these are deployment-local snapshots and differ from the later hotfix counts. Its public `index-DWX3fCZu.js` and asset hashes matched, with the same backend/PID and no restart. See docs/release-history.md for proof.

Previous `staff-nav-1` released at `95808221f85200c3f51a9a036a6fbb266b2eda57` (PR #54), frontend only. 865 tests, TypeScript/build and full isolated layout passed. Public index-Dd77bclu.js and 47 asset hashes match; backend/PID unchanged without restart; protected counts unchanged (Main22/18/18, Lazy118/92/73). Backup and rollback evidence are in docs/release-history.md. Claude read-only owner smoke PASSED (handoff52): correct flat menu and saved preferences, no dialogs or errors.

Previous `owner-prank-3` released at `ae511de81bde1a2220fa51f604125099a9caecee` (PR #52). Immediate optimistic cards with serialized confirmed writes and private-art preload; uncertain failures never automatically retry notifications. 865 frontend tests, TypeScript/build, and isolated layout passed. Claude infrastructure smoke PASSED (handoff 49); Ruggie will check replay speed separately. Public entry and 47 assets match; backend remains `f95830b`/PID 2249061 without restart. Backup integrity/all 58 table counts and protected records match (Main 22/18/18, Lazy 118/92/73). Frontend rollback: `b200c77d67f525a4a1afed515e2baed34dc31dd2`; evidence in docs/release-history.md. Moderation prompt 14 still requires direct approval before its backend/bot release.

Previous `tour-copy-1` released at `b200c77d67f525a4a1afed515e2baed34dc31dd2` (PR #50). Tour 5d has the requested two-line practice copy, and review actions visibly say “Change CWL” and “Change accounts”. 850 frontend tests, TypeScript/build, and full isolated layout passed; Claude's read-only smoke PASSED (handoff 47). Public entry and affected asset hashes matched. Backend remains `owner-prank-1` (`f95830b5b774ba34b29f4756a1cc9e3747148f1b`) at PID 2249061 without restart. Backup integrity and all 58 table counts matched; protected signups/assigned/locks stayed Main 22/18/18 and Lazy 118/92/73. Frontend rollback is `567cd2d37acdff6d27be62e42dfe8ceebb9df789`. The installed staging helper's nested-assets error was worked around in a scratch copy before production activation; the helper still needs repair. Release evidence and rollback command are in docs/release-history.md.

Previous `owner-prank-2` frontend (`567cd2d37acdff6d27be62e42dfe8ceebb9df789`) starts the prank on the first dashboard page, including Tasks, and defers for dirty editors or open dialogs. Claude's read-only infrastructure smoke passed (handoff 44); Ruggie reported that the prank looks good but pauses between cards; entry 45 tracks the speed fix, and live DM delivery has not been verified by Codex. Its release evidence is in docs/release-history.md.

- **Tour/deadline hotfix complete:** `tour-deadline-1`, `8e0ee01337db50da8f2f289d257449c46440a440`, PR #40. Frontend and isolated backend released; bot unchanged. Claude smoke PASSED (handoff 17), Ruggie verified the real-page tour. November uses the stored October campaign close, **Oct 30, 5 PM ET**, with placements by Oct 31, 5 PM ET. Wrong-month defect fixed. 782 frontend / 4,799 backend tests, typecheck/build and layout passed; 24 cleanup cases and seven mutations verified. Backup integrity/57 table counts and protected records unchanged (Main 21/18/18, Lazy 114/92/73). Runtime, public hashes and five-minute timing refresh verified. Next: prompt 11 red signup card and tour refinements, then prompt 10 signup polish; each requires review before release.

- `member-tour-1` released at `16cc79e7db39e3aaadf99c99117994b9103a47e8` (PRs #38/#39), frontend/backend/bot. 774 frontend / 4,797 backend checks passed. Claude smoke PASSED WITH DEFECTS; keep live. Missing-date timeout fixed; campaign-month and real-page tour corrections completed in tour-deadline-1; remaining refinements are queued under prompt 11. Ruggie confirmed Discord dates appear but show the wrong month.

- Member signup flow released as `member-signup-1`, `5539cba3c800d91372fd5c6adc62564a758ddff4` (PR #37, moderation PR #36 first). Frontend, isolated backend and bot verified; 761 frontend / 4,792 backend tests, typecheck/build/layout passed. Claude web smoke and Ruggie's private Discord check passed. The missing-date timeout was fixed in member-tour-1; wrong-month correction completed in tour-deadline-1.

## Decisions — Member signup flow (2026-10-28)

Hotfix review (handoff prompts 01/03): deadline reads are cache-only. A nonblocking startup task refreshes eligible seasons immediately and every five minutes, with one Mongo context, a separate 30-second timeout per season and a 120-second whole-pass cap. Eligibility additionally requires the current/next UTC cycle or the selected member season. Per-season errors preserve the last good value for six hours; changed bindings and closed published seasons cannot reuse inappropriate dates. A failed eligibility read or unexpected pass error is logged without terminating the worker; the next interval retries. Shutdown cancels cleanly after failures. Mutable lifecycle state is registered before startup. Each refresh logs counts and elapsed time; failed passes have exception diagnostics. Unsigned-account summaries show six names plus the remaining count on web and Discord; signup actions retain the full count.

From Luke's feedback; Ruggie approved items 1–5:

1. Home and My clan assignments share a green signup confirmation naming signed accounts and pools. Hidden rosters use unpublished wording. Partial published placements retain their clan sections. Remaining accounts are muted, with signup links only while open.
2. Approved read-only backend fields: linked campaign deadline and deadline plus 24 elapsed hours, converted to aware UTC ISO strings. Null/unavailable campaign data yields null fields. Five-minute per-season cache; local dates and minute-updated relative time in the browser. No schema or signup writes.
3. Approved bot change: Check my signups opens a private member panel through the existing loopback bridge. No shared-post edits or signup writes. The supported campaign UI has no active edit-existing-signup-post action; legacy update handlers are retired. Existing posts stay unchanged; the button appears on the next post.
4. Signup/reminder bodies add “Already signed up? Tap **Check my signups** anytime to see your accounts.” Exactly two buttons, including the website link.
5. My CWL starts expanded and remembers collapse. Sign up, My signups and My clan assignments have separate sidebar entries and a shared step strip. `/my-signups` and legacy `signupPanel=saved` work. Closed signup navigation remains available.

Member signup review fixes: signup and reminder posts 1–5 carry the same button and optional guidance sentence (skip the sentence when it would exceed the message limit). Navigation migrates other section preferences from `wu-navigation-v2:<user>` to `wu-navigation-v3:<user>`; My CWL defaults open and is saved only after an explicit toggle. The original request-bound timing budget was superseded by the background hotfix above. Closed published seasons skip the lookup. Discord published/partial confirmation matches the website. Ruggie dropped preselection: “Sign up the other N” still lists accounts with nothing ticked.

## Released batches

- **Roster images released:** `roster-images-1`, `2279c95c3bc62ac74447c4a66a0a924dde45bda4`, PR #35, frontend + isolated backend restart. Additive migration verified on backup copy; all 54 pre-existing counts unchanged after activation, three image tables empty. Main 19/18/18, Lazy 95/92/73. 753 frontend / 4,775 backend passed (21 skipped), M16 killed. Claude read-only 360px smoke PASSED: entry `index-DuQyJREr.js`, backend PID 1639904/cwd, Announcements and image reads verified; zero writes. Hidden November prevented live checks of channel pickers, statuses and Preview; those remain fixture-tested only. Rollback pair: frontend `190313b`, backend `73fe3fa`. Batch complete.

- **Declaration frontend released:** `declaration-1`, `190313b81f4c8373dc08f5a63fca966c6caffab2`, PR #34. Backend remains `73fe3fa` with no restart; rollback frontend `c767b55`. Public `index-B4f6VDw2.js` and 16 hashes verified. Backup `.local/declaration-backup-20261029T003303Z/dashboard.sqlite3`: integrity OK, all 54 tables matched. Main 19/18/18 and Lazy 93/92/73 protected counts/checksums unchanged. 736 frontend tests, TypeScript/build and layout passed. Claude read-only 360px smoke PASSED: hidden version 1 on Oct 15, 7:58 PM, Finalize link, no clan list and no errors; clans verified on preview. Batch complete.

- **Details frontend released:** `details-1`, `c767b55c010dd0de82416301a2c60057775a3662`, PR #33. Backend unchanged on `73fe3fa` without restart; previous frontend/rollback `73fe3fa`. Public `index-CsYgjk4R.js` and 15 asset hashes verified. Backup `.local/details-backup-20261028T232301Z/dashboard.sqlite3`: integrity OK, all 54 table counts matched. Protected counts and weight checksums identical. 719 tests, TypeScript/build and layout passed. Claude read-only 360px smoke PASSED: open/Next/focus/Back preserve account URLs, direct link opens Ace, clean Save disabled, no errors or writes. Batch complete; the pre-existing season Back mismatch remains in Later.

- **Announcements frontend + B1 backend released:** `announcements-1`, `73fe3fa92d8d0d89491be6e350c130b9d375aaaf`, PR #32. Clean tagged frontend and isolated backend deployed; previous rollback frontend `4404c3672872ebff706519402efa4ee9940d3a60`, backend `61290a4ce2b87611119483d6376b879a675aeb81`. Public `index-Dn86Au-2.js` and feature hashes, backend cwd, readiness and 401 checks passed. Protected counts/publication/member season/Manage bindings unchanged; backup `.local/announcements-backup-20261028T205112Z/dashboard.sqlite3`. 681 frontend tests, 4,702 backend tests (21 skipped), TypeScript/build, layout and four guard mutations passed. Claude read-only 360px smoke PASSED: hidden status line, real channels/roles, Preview, Edit opened/closed with no unsaved change; zero write requests, no errors, clean journal. Batch complete.

- **Signup changes frontend released:** `signup-changes-1`, `4404c3672872ebff706519402efa4ee9940d3a60`, PR #31. Backend remains `61290a4` without restart; previous frontend/rollback `0017006`. Public `index-DptKfiRQ.js` and roster hashes match the manifest; protected deployment counts, publication/member season, and unreviewed signup changes (1) are unchanged. 657 frontend tests, TypeScript/build and layout 10/10 passed. Claude read-only 360px smoke passed: alert fits, panel opens/closes without review, “+21 clans with no players”, inline 22px emoji, 74px cards, no errors. Backup `.local/signup-changes-backup-20261028T191131Z/`. Batch complete; Announcements has since released as recorded above.

- **Player card 3 frontend released:** `player-card-3`, `00170063e15b7df43bd769f2c97b0a69bd0ebdf5`, PR #30. Backend remains `61290a4` without restart; previous frontend `374e099`. Scripted hashes/counts passed; Claude read-only smoke passed (release, entry, all 19 Main cards have single-line metadata, no errors). Signup changes has since released as recorded above.

- **CWL flow + shared player card released:** `cwl-flow-1`, `61290a4ce2b87611119483d6376b879a675aeb81`, PRs #27/#28. Frontend and isolated backend deployed; scripted hashes/cwd/counts and Claude read-only click smoke passed. Both rollback targets are `1a8b035`; verified backup `.local/cwl-flow-backup-20261028T145938Z/`.

- **Weights frontend released:** PR #25, `e6353fb9ef77244a6b366550f030d7fd8e75daf7`, tag `weights-1`. Public entry/roster hashes verified; backend stays `c19db57`. Rollback frontend with `switch-release.py c19db57523928f6fee9d6bc93d95d83fa5814bb0`. Backup `.local/weights-backup-20261028T022902Z/`; protected counts, publication and weights unchanged.

- **Release 1: previous production / rollback** as `fea7e66` (roster `a72939f` + preserved moderation fixes). Branch `codex/roster-release-1` and tag `release-1` are pushed to `origin` (`https://github.com/SirRuggie/WU_Python.git`), verified on 2026-10-27. The release tag remains on `fea7e66`; later docs-only commits advance the branch only.
- Release 1 commit trail: `856b9f0` (panels + visual refresh) → `76fe46c` (header, chips, cards, filters) → `b0fd451` (Load more, select-all-matching, max-50, preferences, mobile polish) → `a68b386` (final polish) → `356d563` (wider clan cards, total weight) → `9dceb81` (chip/card states) → `a72939f` (state rules unified in primitives.css).
- Dirty-editor guard (Clan settings / Weights → leave → Cancel keeps the edit, Leave discards it): manually verified by Ruggie.
- Deploy pipeline rebuilt: `current` symlink → `releases/<sha>`; workspace builds isolated from production (tested); rollback tested.
- **Compare clans batch:** decisions 1–16 confirmed 2026-10-27 (see "Decisions — Compare clans"). Initially released at `a65b98ecc5c8d58601ec69d3efd184419b649e73` (tag `compare-clans-1`, PR #23). A–B2 accepted; final polish verified with 498 frontend tests. Public hashes and read-only smoke passed; protected counts unchanged. Rollback: `/home/ruggie/.local/share/wu-dashboard/switch-release.py fea7e668b21823d9e31943867e25654ce0d60bf8`.

- Clan settings released via PR #24: `c19db57523928f6fee9d6bc93d95d83fa5814bb0`, tag `clan-settings-1`. Frontend and isolated backend deployed; public hashes, read-only smoke, protected counts and lineup rules verified. CS2/X3/CS3 and final visible age-separator polish included. Backend rollback uses clean `2f7ae7a`, never the workspace.

## Decisions — Weights tab (2026-10-27)

Released frontend-only via PR #25 at `e6353fb9ef77244a6b366550f030d7fd8e75daf7`, tag `weights-1`. Backend remains the isolated `c19db57` release; no restart. 542 frontend tests, typecheck/build, three guard mutations and read-only live smoke passed; protected counts and weights unchanged.

- **1. Compact rows:** TownHallIcon and 15px bold name (opens Details), then 12px TH/tag/pool/source metadata. Desktop identity and controls share a row; phone rows target roughly 110px.
- **2. Loot-first field:** one input with Loot / Full switch, Loot default. Switching units retains typed text and re-evaluates through `parseManualWeight`.
- **3. Header:** Needs weight count, primitive Refresh weights button with Lucide icon, full-width account search, one muted preservation note.
- **4. Progressive rendering:** 50 rows plus Load more; search covers the whole queue. Hidden drafts remain dirty and survive filtering.
- **5. Concise copy:** remove the instructional paragraphs; retain “Saving doesn't move anyone. Refresh keeps manual weights.”
- **6. Navigation:** remove Back to roster; existing section tabs and unsaved-input guard remain.
- **7. Explicit Save:** decimal input mode and matching placeholder; valid full integer weight 1–500,000 only; successful save removes the row and focuses the next editable input. The existing revision-checked endpoint also saves the weight for future seasons.
- **8. Live feedback:** typed loot previews full weight ×5; Full previews the entered full weight. Inline validation replaces conversion text and disables Save. Details now reuses CompactWeightField (superseded by the Details panel decisions below).
- **9. Missing weights:** the tab stays focused on missing weights; correcting existing weights stays in Details. Later: a Manual / Source weight filter on Accounts & signups.
- **10. Clan-managed accounts:** no manual weight input or Save. Queue and Details share the permission-gated “Open Clan weights →” link through normal guarded app navigation; users without `clan_weights` see the access guidance.
- **11. Responsibilities:** WeightQueue owns filtering/drafts/progressive rendering, WeightQueueRow owns identity/source, CompactWeightField owns conversion feedback; formatted CSS and shared parser.
- **12. Readability:** 15px/700 primary names; 12px/400 secondary metadata, helper and preview; explicit currentColor text-fill reset. Gold indicates the selected unit and enabled primary Save.

## Terminology

- **Pool** = Main CWL / Lazy CWL. Never call these "league".
- **League** = CWL league tier (Master II, Crystal, …). The League filter was removed from the roster.
- **Assign** (not "Move"): covers first placement, reassignment and Unassign.
- **Assigned clan** = an account's placement field. **Hosting clan** = the configured clan itself.
- **Not in assigned clan** (Release 4): replaces "Not moved".

## Behavior contracts (apply to all releases)

- **Balance algorithm:** KEEP the current `cwl_balance.py` behavior (spreads identical weights across clans, then evens out lower total weight). Release 3 only adds an opt-in overflow step. Auto-place keeps `_auto_plan` (unassigned only, heaviest first, eligible non-full clan with the lowest assigned count, then lowest total weight, then tag) and keeps one member's accounts (same `signups.user_id` and pool) in one clan where capacity and weight rules allow: anchor on the clan with the most locked, then assigned, accounts of that member; otherwise fewest clans. Preview lists splits (`full`, `weight_rule`, `locked_split`). Approved 2026-11-28. Order (approved 2026-12-28): unranked clans fill first, one at a time by name, highest weights first, with the member's other accounts that fit the range; then ranked clans with a range; then Any weight clans. Weight ranges stay hard limits. Leader rule (approved 2026-12-01): an unassigned, unlocked account that is Leader or Co-leader of a same-pool hosting clan goes to that clan first, ignoring its weight range and missing weight, never over clan size (`leader_clan_full`). It anchors the member's group. Role comes from the official clan member list, read in parallel with a 4-second cap and a 2-minute cache; GET roster never waits. Assigned or locked leaders never move; preview lists them. Leader roles update every 2 minutes. GET uses cached roles and may start one shared background read before the response completes; it never awaits that read. Preview and Apply share the cache. A changed observed plan returns 409. Pending role checks refresh display hints through same-revision metadata polling; failed checks are unavailable and retry after a 30-second cooldown.
- **Overfill (Release 3):**
  - Manual Assign, Details, Swap and Undo may overfill, with a red `(+N over)` count. Built 2026-12-01.
  - Balance and Auto-place fill to capacity first; leftovers appear in the preview with an opt-in "Allow overfill".
  - Finalize may publish over-capacity clans with a warning only, never a block.
- **Locks** protect only against automatic moves (Auto-place; Balance unless "Include locked"). Manual Assign sets a lock; Unassign clears it. Pool switch and signup removal ignore locks, but their confirmations list any locked accounts affected.
- **Missing weights:** excluded from Balance and Lazy Auto-place with a stated reason. Main Auto-place places them last, highest Town Hall first, only in clans with no weight range (approved 2026-12-28). Manual assignment is allowed. Never treated as 0. Totals and averages use known weights only, with an "N of M weighed" note.
- **Confirm vs. Undo:**
  - Assign/Unassign: instant + Undo toast. Undo is server revision-checked, so it can be invalidated by another staff edit → show "Undo no longer available".
  - Balance/Auto-place: preview → Apply.
  - Pool switch: confirm. Remove signup: red confirm.
  - "Include N locked" re-previews the WHOLE original selection, with an "Exclude locked" toggle.
- **Not in assigned clan:** Release 4's roster tag and filter, and any DM reminders, compare the current in-game clan to the **published** assignment only, using location data checked within 2 minutes; otherwise "Location unknown". **Exception — Compare clans** keeps red/green against the **draft** column (staff request), shows the published context on the card ("Moved since publish · members still see X", "Not published yet"), always shows the last known location with its age (never "Location unknown"; "Checking…" only before the first result), and re-checks every 5 minutes while visible.
- **Weight editing** in Details keeps an explicit Save (validated; affects saved weights beyond this season).
- **Weight ranges:** minimum and maximum inclusive (Ruggie, 2026-10-30): “maximum and minimum should INCLUDE those, not excluded.” Known 179,000 is inside 172,000–179,000; missing weights remain excluded. Validation still requires minimum < maximum. A shared maximum/minimum boundary within a pool produces a non-blocking Clan settings note, never a save block. This supersedes the earlier exclusive-maximum decision.

- **Publish awareness:** while unpublished changes exist, every roster tab shows "Members still see roster version N (published …). Placement changes made since then are draft only." Placement-edit toasts say "Draft only, not published". Finalize lists the placement changes publishing will make. Signup changes are live and never labelled draft. Publishing always requires explicit confirmation.

## Decisions as implemented (Release 1)

1. **Sticky selection bar** at the bottom: `N selected · Assign · Balance · Signup · ✕`. Two rows below 400px; floating at bottom-center on desktop. Back closes panels but never clears the selection; ✕ clears it. The inline bulk panel was removed.
2. **Action panels** (shared `ActionPanel`): bottom sheet on mobile, centered dialog on desktop. Initial focus on Close. Sticky footer above the safe area.
   - Assign: clan search, clan rows as tap targets with a chevron, `before → after / cap`, and Unassign as the last row.
   - Signup: inapplicable options are disabled with a reason.
   - Balance: clan picker (none preselected, ≥2 targets, works with 1 account) → preview with moves, skipped and unchanged → `Apply N move(s)`.
3. **Clan capacity cards:** a horizontal row under the pool tabs, grouped Main/Lazy.
   - Full clan name (wraps, never truncated), `assigned / capacity`, **Total weight** (known weights only, `Total 2,579k`, `Total —` when empty), "N of M weighed" when incomplete, and a capacity bar pinned to the bottom.
   - Mobile width 78vw with the next card peeking in; desktop 240–360px. Scroll-snap. All cards share one height.
   - Tapping a card filters by that assigned clan.
4. **Cards and Details:**
   - Mobile: a 3-line card of about 94px (name with ellipsis + weight; tag · TH · pool; lock + assigned clan · current clan dimmed, "—" when unknown).
   - Desktop: a single row with labelled columns.
   - Left strip toggles selection; the body opens Details; in selection mode, a tap toggles. A `⋯` menu holds Assign, Change signup, DM (opens the Discord profile), Details. No swipe actions.
   - Release 1 kept the modal; the approved Release 2 replacement is the linked hybrid panel described below.
5. **Status visuals:** green background = assigned (keep). Selected = green + gold border + check. Red "No weight" tag. Lock icon + full clan name. The outside-family warning is a small amber badge that keeps the green.
6. **Header:**
   - Mobile: `Nov 2026 ▾ · Draft · Finalize · ⋯` on one line. Desktop: season box plus the Draft/Published status pill.
   - Stats are tappable filter chips in one scrolling row (signed, unplaced, Auto-place, no weight; "(all pools)" only on a pool tab).
   - Signups shown as `Signups open · Add signup · ⚙` (the gear holds window settings and Close signups). Refresh roster is in `⋯`.
   - The Weights count is global. Section tabs use a pill; pool tabs use an underline.
7. **Filters:** `[Search] [Filters (n)] [Sort]`. Filter sheet (side panel on desktop):
   - Status: Assigned / Unassigned / Missing weight / Over capacity / Locked / Outside family. This merged the old "Show" and "Readiness check".
   - Weight min–max (missing weights never match), Town Hall, Assigned clan (searchable, multi-select).
   - Per-option counts, `Show N accounts`, Reset. OR within a section, AND across sections.
   - Active filters show as removable chips with Clear all. Stats, clan cards and the panel all share one filter state.
8. **List and selection:**
   - Renders 50, then Load more. Prompt 32 replaces select-all with Select 15 / Select 30: replace selection with the first unlocked matching accounts in the current filter/search/sort order, including rows not yet rendered. All N appears only for at most 50 matching accounts; Clear appears when selected.
   - Selection persists across filter changes (`N selected · X hidden by filters · Y not shown yet`). Actions list hidden selections.
   - The 50-per-action cap is enforced while selecting. A 51st selection is rejected with “50 is the most per action”; quick picks with fewer available accounts announce “Only N unlocked accounts match”. Hidden selections still count toward the cap.
9. **Sort:** default "Unassigned first" (then weight high → low). Also Weight, Name, TH, Assigned clan, Signup time, and a Group by Discord user toggle. Persisted in localStorage (validated, try/catch).
10. **Auto-place** is a stat chip (and in `⋯`), not a main button. Same preview flow; asks Main or Lazy on the All tab.

## Decisions — Compare clans (2026-10-27)

- **B2 fixes:** full-width publication banner with retained status during refresh and short local dates; Finalize comparison loads only on Review. Changed publications always disclose “Also included: any weight or signup-detail changes not listed above.” because the published export omits some server comparison fields. Confirmation readiness, revision and toast/tab behavior have regression coverage.

1. Re-check cached locations every 5 minutes only while Compare and the document are visible with at least one clan chosen; poll updating results every 2 seconds, capped at 90 seconds. Keep last-known per-tag results and age.
2. Show `Now in: <clan> · <age>` or `No clan · <age>`; `Checking…` only before the first result. Show an amber Outside family tag from the last verified result.
3. Clan tallies count all assigned accounts, ignoring TH filters: in clan, elsewhere, checking when nonzero, and amber outside family when nonzero.
4. Opening, season and pool changes use cache; only Refresh locations forces a lookup. Errors retain results with one quiet toolbar note.
5. Town Hall options come only from accounts assigned to the current pool's hosting clans; retain selected zero-match options, high-to-low order and Unknown TH.
6. Show configured weight ranges and an amber Outside weight range tag (minimum and maximum inclusive (Ruggie, 2026-10-30)); exclude missing weights from range checks.
7. Red/green compares last-known location to the draft column in both pools. Fetch published context on open and roster refresh/revision change, not the timer; show Moved since publish or Not published yet where applicable.
8. Phones use page scrolling; desktop column height follows the viewport instead of a fixed 520px limit.
9. Compact Filters / Sort / Refresh-age toolbar; reuse ActionPanel and roster filter pieces with counts. Choose clans includes search, max-10 selection and ordering. Phones use swipeable clan cards, selected players and fallback arrows; column replacement moves to the header menu.
10. Compact player cards retain red/green backgrounds, name and weight, tag/TH/lock, current location, outlined readable tags and published context.
11. Clan headers use capacity-card styling: full name, count, league/tag/range, shared Total formatter, incomplete-weight note, location tally, average TH and a capacity bar.
12. Desktop navigation appears only on horizontal overflow, checked on resize/clan changes: arrows, Jump to clan, edge fades, scroll-snap and a visible scrollbar.
13. Publish awareness adds permission-aware pending-placement banners, draft-only placement toasts (never signup toasts), Finalize's placement change list, first-publish wording and retained explicit confirmation; no automatic publication.
14. Card body opens the existing Details modal; extract the roster menu without behavior changes. Compare offers only DM ↗ and Details; Escape restores focus and targets remain at least 44px.

15. Replace all roster and Compare ⋯ action menus with a shared React Aria popover: only one open, closing on outside tap, Escape, action selection, focus out, tab/pool/season changes and detached phone scrolling. Preserve items, permissions and Discord link behavior.
16. Compare defaults to Weight: high to low, including on pool changes (Ruggie, 2026-10-30); known weights descend and missing weights come last in stable name order. Explicit choices persist until the pool changes. Accounts & signups and Compare Sort triggers show the ArrowDownWideNarrow icon and active option label, retaining “ · Grouped” where applicable. Accessible labels name the active sort and grouping. Labels stay single-line with ellipsis; toolbars fit 320, 360 and 1440 px. Options, persistence and sort panels stay unchanged.

Compare stays read-only; Details and DM only.

### Checkpoint A review fixes

A2 (F1–F10): viewport-stable desktop columns and three-line compact player cards on both devices; location records and per-pool check deadlines owned by the season's roster workspace; no-clan accounts excluded from Outside family, with flags cleared on clan changes; chosen-clan sorting preserves hidden choices. React Aria handles outside interaction for the shared non-modal action menus, covered by per-file happy-dom interaction tests. Phone headers include Avg TH and player menus name the player; Sort uses available width. Shared Discord contact metadata, one Checking pill, destination focus after column replacement, and safe-read transport complete the cleanup. C4/item 13 remains on hold pending A2 approval.

A3 readability + fixes: three text levels with a 12px minimum, softened location fills and 4px edges, primary clan headings/Total, and colored tally numbers. Completed reads alone advance Compare freshness; cancellation/reactivation immediately reissues an unfinished first read, with bounded follow-ups on initial failure. Published context is shared across pools. Action-menu outside interaction uses the whole sheet boundary. The league-filter regression now renders Compare and sorts while a chosen clan is hidden. Unknown Avg TH is omitted; safe-read authorization handling is shared. C4/item 13 remains on hold pending A3 approval.

A4 fixes: reset selected Compare rail text-fill to currentColor; queue one forced Refresh during an in-flight read; time out location reads after 20 seconds without advancing freshness. Hidden pages pause scheduling but allow pending reads to complete; dispose/season/pool changes still abort. Re-check 5 minutes after the last completed read (about 6.5 minutes between starts after a full follow-up cycle). Tally labels include accessible separators and red fills use a softer tint. C4 remains on hold.

C4 publish awareness: reuse the header publication response for a persistent placement-only banner with permission-based review actions. Placement-edit messages identify draft-only changes; signup messages remain unchanged. Finalize fetches the existing published account export only while its review is open, compares assignments/pools and available saved account fields, and includes Other changes for weight/details differences or otherwise unexplained changed status. A version mismatch requires refresh; publishing remains revision-checked and always requires an explicit confirmation.

- X3 (2026-10-27) supersedes the A3 R1 Compare player row layout: name/weight/menu; TownHallIcon + TH/tag/lock; location + age; location pill + other tags; optional publication note. Keep cards ≤86px without a note and use a 16px TH icon. Accepted density (CS3): phone ≥7 full cards with the list at the top / ≥4 with Compare at the top; desktop ≥8 per column with the list in view. Keep the existing headers and all rows.

## Decisions — Clan settings (2026-10-27)

1. Main/Lazy overview lists use the existing clan-card primitives; no-pool clans appear under Needs a pool in both tabs. Rows open ActionPanel, preserve dirty/stale guards, and pool changes offer a moved-to-pool toast with View.
2. The other pool is disabled with an assigned-player explanation while any players are assigned. No-pool setup remains allowed. This is a UI guard; the API still permits pool changes.
3. CWL war size is 15v15 or 30v30. Over-full counts show red +N over, full bars amber, room neutral. **B1, Ruggie-approved:** remove the capacity-below-assigned 409; existing assignments never move when rules save.
4. No Not set menu option. Incomplete clans start both fields empty and require pool + war size before Set up clan.
5. Minimum/Maximum weight inputs use an inline k suffix, digits and one decimal point, with 0.001k precision. Values must be above zero; blank means no limit. Zero disables Save with the approved inline explanation.
6. Live range preview shares Compare wording; minimum and maximum inclusive (Ruggie, 2026-10-30). No instructional paragraphs.
7. Clan name/count 15px bold; values 14–15px regular; supporting labels 12px muted. Check color and text-fill. Gold identifies selection/active state.
8. Archived settings remain visible as read-only text with no Save.
9. **B2, Ruggie-approved:** remove lower_league from application reads, responses, validation, writes and the frontend type. Requests containing it are rejected as unknown fields. Keep the database column and existing values untouched; no migration.
10. Changed settings show a live, expandable outside-range impact list (known weights only, minimum and maximum inclusive (Ruggie, 2026-10-30)) and over-capacity count. Save changes rules only and its toast is not labelled Draft only.

Compare additions X1/X2: phone rail selection follows the snapped card only after scrolling settles, with reverse synchronization for arrows/taps/player swipes, reduced-motion support and a polite clan announcement. League/tag/range appears on each phone card; the duplicate subtitle below navigation is removed. No additional location requests.

## Backend facts (from code discovery)

- Endpoints (prefix `/api/cwl`):
  - `PATCH /seasons/{id}/roster/{tag}` and `PATCH /seasons/{id}/roster/assignments` (both allow manual over-capacity placements)
  - `POST /seasons/{id}/staff-signup-changes`
  - `POST /seasons/{id}/roster/auto-preview` and `/auto-apply` (apply recomputes and rejects a changed preview)
  - `POST /seasons/{id}/roster/undo`
  - `GET /seasons/{id}/publication` (has `draft_changed`, no change count)
- Data:
  - Working: `signups`, `roster_entries`, `lineup_rules`
  - Published: versioned `roster_publications` + `publication_accounts`
  - Undo: `roster_undo` (placement + lock only; per acting user; requires the original revision still current). Pool changes are not undoable yet.
- Capacity: per season, per hosting clan, in `lineup_rules` (15 or 30). An unconfigured clan has an effective manual capacity of 50 and is excluded from automatic placement.
- Pool switch clears the working assignment, the lock, and `prefer_crystal_1_or_lower`.
- 50-account limit: application-enforced on the server (bulk assign, balance selection/targets, bulk signup changes) and duplicated in the UI. No external reason.
- Current clan: official player API via `providers.player`; `roster_locations.py` uses a 120s freshness window and bounded background lookups. The frontend polls enrichment for up to 90s.
- Refresh roster: reloads the roster, rules, revision and Undo; continues the location enrichment. Does not refresh weights.
- Permissions (`cwl_permissions.py`): `cwl_roster`, `cwl_signups`, `cwl_settings`, `cwl_publish`, plus send permissions. Keep these capabilities separate in the UI.
- Archived seasons are read-only; draft seasons are editable regardless of date.

- Compare clans loads locations from the cache (no forced lookup), re-checks 5 minutes after the last completed read while visible with ≥1 clan chosen, and forces only via Refresh. Stale server entries still carry current_clan_checked_at; outside_family is only sent while current.

## Release plan

- **Release 2 — Details as a linked hybrid panel:** desktop right-side panel / phone full-screen sheet, `?account=<encodedTag>` on the existing route. This replaces the own-page plan by Ruggie's choice, for fewer taps per player. Back closes; list, scroll, filters and selection stay mounted. Placement uses instant revision-checked saves + Undo; weight keeps its own Save; Remove signup stays confirmed.
- **Release 3 — backend:**
  - Manual Assign, Details, Swap and Undo may overfill. Destination, revision and undo ownership checks still apply. Built 2026-12-01.
  - B1 (war size below assigned count) brought forward into Clan settings, Ruggie-approved and released in `clan-settings-1`. B2 removes the unused lower_league application field while retaining its stored column.
  - Atomic larger selections: raise the 50 limit in one transaction; never sequential batches.
  - Overfill policy (contracts above), the Balance opt-in overflow step, and a Finalize publish warning.
- **Release 4:**
  - Pool-switch Undo (restore pool, league preference, assignment and lock atomically).
  - "Not in assigned clan" tag + filter (published-vs-fresh-location).
  - Exact per-field unpublished change list/count (placement list shipped in the Compare batch).
  - Review the Declaration readiness check (defaults to source=draft, ArrivalCheck.tsx:29) against the Not in assigned clan contract.

## Later

- Keep a member's accounts together in Balance.

- Linked-account request cadence predates Member signup: `accountDisplay.ts` already polls every 750 ms while updating (up to 135 seconds), with separate loads for each page visit. Home and Signup retained their original calls; MemberAssignments adds one necessary load for its new remaining-account summary. MemberSignupStatus makes zero fetches, and App's signup load is gated to the signup view, so there is no summary/page duplicate to combine. Consider shared page-transition snapshots separately.

- Wire `web/cwl/tests/member-signup.browser.cjs` into `npm run test:layout`; its member-specific checks currently run manually.
- Restore the closed-state helper: "Select another season or ask staff for help."
- Discord partial My signups pages count all signed accounts but list only waiting accounts, allowing empty final pages at 16+ accounts.
- Consolidate the campaign embed length rule; use a process-owned timing client rather than one per batch; strengthen surviving M3d/M4b mutation gaps.

- Resolved in Member signup polish: member pages use one local season/status/deadline line and omit the internal Draft chip; staff presentation is unchanged.

- Roster images: after Mark as checked, a returning clan gets a new post without a reminder; an accepted original post remains an orphan in Discord.
- Roster images: duplicate consent is checked in both `roster_image_posts.py` and storage `claim`; either check alone survives M11/M13. Keep both covered.
- Roster images: dismiss's “still published” check (any account) and `groups_for` (first account) can drift.
- Staff must select each pool's image channel before its first post.
- Investigate whether a reload loop can run uncapped: a Declaration readiness tab left open across the backend restart logged hundreds of repeated auth/me + seasons requests and four 502s; requests stopped after navigating away. Weight-totals-1 owner 360px smoke also logged about 25 back-to-back auth/me + seasons GET pairs, with no writes or console errors. Cause not yet established.
- Hidden roster limitation: the image section only shows the hidden line, so staff cannot pick an image channel until publication.

- Pre-existing roster season-menu history issue: without Details, Back can show
  `season=1` in the URL while the page still displays the newer season.
- Screen-reader browse mode may skip the MapPin's non-focusable `role="note"` accessible name; consider real visually hidden text with only the pin hidden.
- Add mutation coverage for clearing roster state on season change; the targeted mutation survived readability review.
- Unobserve removed horizontal-fade children before the ResizeObserver disconnects.
- Done 2026-11-13 (UI audit Phase 3): no native `window.confirm` remains; access and settings-page exits use the in-app dialog.
- Details: a successful save followed by a failed reload drops the Undo toast.
- `RosterWorkspace.tsx` restates the weight dirty rule separately from `dirty`;
  consolidate these rules in a later cleanup.
- Signup guard tests do not yet pin `signupDirty` or `selectedTags`: removing either still passes those tests.
- The older layout runner can treat a child process killed by a signal as success (`run-layout.cjs:158,219,275`); make signal exits fail explicitly.

- Announcements review preview shows raw role IDs (`@role 3333…`) instead of role names.
- Announcements: opening Edit on an empty link marks the pool unsaved at once on HTTPS (by design); revisit if staff find it confusing.

- Player card CSS guards untested: Compare line-3 margin-top that clears the ⋯ menu (PlayerCard.css:258), glow stop at 44px, green token; the 360px test checks padding only (needs a real-browser layout test).

- Manual / Source weight filter on Accounts & signups to spot hand-entered weights.

- Optionally drop the unused lineup_rules.lower_league column (no longer read or written).
- Server-side guard against changing a hosting clan's pool while players are assigned (UI guard exists).

- FilterPicker (ClanFilters.tsx, still used by App.tsx) is also a native <details> dropdown and likely shares the stays-open bug; review it outside the roster scope.
- Optional clan filter on arrival-check (visible clans only) — trigger: signups grow a lot or the API rate-limits.
- Tappable Compare tally counts to filter a column (pairs with the Release 4 filter).
- "N outside range" count in Compare clan headers.
- Revisit Lazy red in Compare if staff report false alarms from players returning home.
- Assign / Change signup from Compare (deferred to the board view).
- Bulk bot DM reminder to "Not in assigned clan" accounts (needs deduplication, rate limits, delivery receipts, opt-outs, failed-DM handling).
- Desktop board view (a column per clan, drag to assign, with a keyboard/tap alternative, same APIs).

## Next stages

- **Compare clans:** decisions confirmed (see above); implementation and review in progress. Board view still deferred.

## Finalize read metadata (Ruggie-approved backend extension)

See the [approved Finalize read metadata extension](dashboard-backend-releases.md#finalize-read-metadata-ruggie-approved-backend-extension).

## Decisions — Finalize roster (2026-10-27)

Status: deployed as `finalize-1` (`1a8b035461ec46fba60f6ed4808111d3c67d87cf`), PR #26, 2026-10-28. Scripted release checks passed; authenticated read and click smoke remain with Claude.

1. Review order: status/Refresh draft, publishing changes (first four, expandable),
   checks, joining instructions and explicit Publish, collapsed full roster preview,
   then Hide roster. No sticky Publish.
2. Joining instructions are local edits, prefilled from the active publication or
   latest withdrawn publication; saved only with confirmed Publish. Limit 2,000,
   counter from 1,800, dirty navigation guard, shared member-card preview.
3. Informational check chips target roster mode `weights`, unassigned accounts,
   and Compare clans. Over-capacity counts clans and excess players, never blocks.
   Only unassigned accounts require acknowledgement.
4. Hide roster is permission-gated at the bottom. Existing ConfirmDialog starts
   on Cancel, with red Hide roster action; revision/version checked again. Working
   roster and signups remain; previously sent Discord messages remain.
5. Shared roster season menu and Button primitives; compact Finalize title.
   Announcements content and workflow remain out of scope.
6. Status distinguishes never published, current, changed and withdrawn. Reuses
   the banner's short local date formatter. Server `next_version` supplies version
   headings and confirmation, including after withdrawal.
7. Full preview starts collapsed, contains Main/Lazy tabs and searchable clan
   groups. Clan count/capacity and excess, TH icon, player identity, roster-styled
   Details; searching opens matching groups.
8. Three text levels: 15px bold primary, 13–14px regular values, 12px muted metadata.
   Gold for primary/active controls, red danger/errors, amber warnings. Inspect
   actual text-fill as well as color; minimum 12px.
9. One Refresh draft action; errors point to it. Change comparison is fetched only
   while Review is shown; `changesReady`, explicit confirmation and revision checks
   remain. No automatic publication or notification.

Later: Version history on Finalize (number, time, who, counts, hidden) via a new
read-only endpoint. The separate flow batch (step strip/sidebar/renames) is not
part of this implementation.

## Decisions — CWL flow (2026-10-27)

Released as `cwl-flow-1` on 2026-10-28; S1/S2/S3 and shared player cards included.

- S1 carries active hosting lineup rows and their pool/capacity/weight rules from the latest season with lineup rows, atomically. No signups, placements, locks or publications are copied.
- Create-season confirmation (Ruggie correction, 2026-10-28): before saving, “<Label> will start with the hosting clans and their settings from the previous season. Signups start empty.” For the first season: “<Label> will start with no hosting clans. Signups start empty.” After creation, use S1's actual response count: “<Label> created with N hosting clans and their settings. Signups start empty.” Do not add an inheritance-preview endpoint (S4 was declined).
- S2 (approved 2026-10-28): optional strict-boolean `expected_signup_open` compare-and-set; a mismatch returns 409 without writes. Show and open sets member visibility first, then opens signups. A second-call failure reports partial success without retry or rollback. Fix for an already-open hidden season only changes member visibility; no signup PATCH.
- S3 (approved 2026-10-28): `cwl_settings`-authorized read-only clan lookup validates with `tag()`, returns `{tag, name}`, 400 for invalid tags and 404 for missing clans. No database writes. Confirm still uses the existing add POST. S1/S2/S3 require one isolated backend release when approved for deployment.
- CWL sidebar order: Seasons, Signup reminders, Build roster, Finalize roster, Announcements, Declaration check, Return reminders, Results & bonuses, Exports & history. Other staff destinations use the flat Clans, Members, Bot and Admin groups.
- Build / Finalize / Announce use a numbered step strip, existing routes and permission-gated destinations. Missing weights replaces Weights. Declaration remains a post-publish, read-only check against the published roster; rebuilding it is a later batch.

- N4 option B (approved 2026-10-28): Add hosting clan and Archive require Build roster access; settings-only staff see neither control and receive no partial roster access. Existing `cwl_settings` mutation authorization remains required by the unchanged backend. Seasons retains its own settings permissions.
- F5: Seasons keeps creation, member-season visibility, the direct signup link and guarded signup opening/closing; host/family directory sections move out. A per-user dismissible note links to Clan settings. Hosting clans may be outside the family directory. Add uses family selection or S3 lookup; Archive uses the existing global archive operation and preserves this season's assignments and history.
- F6/F7: Missing weights uses a global missing count. Pool tabs belong to Accounts & signups, Compare clans and Clan settings, not Finalize. Build sidebar entry resets to Accounts & signups; in-visit tabs retain their state. The header's redundant Finalize button is removed; the publication-awareness banner remains.
- F4/F9: “Readiness” names only the Declaration readiness check. The isolated member journey checks Home → CWL signups → My clan assignments before/after a deliberate fixture publication. No real Discord sends or production writes are part of the checkpoint.

### Later — CWL flow

- Seasons don't load when the dashboard opens in a background tab (document.hidden skip in App.tsx loadSeasons); loads on focus.
- Player card tests: prove the Accounts card uses the shared now prop; add a test for Compare's 30 s age tick.

- Regroup the rest of the staff sidebar (Ruggie dislikes everything under “Staff tools”).

### CWL flow review polish (2026-10-28)

- Build’s shared header keeps signup status and Fix available on every tab. Add signup still requires `cwl_signups`, matching the backend; hosting settings retain the separately approved gates.
- The Finalize step marks unpublished changes or a never-published draft with placements. A current publication has a checkmark. Desktop steps are compact; mobile layout is retained.
- A stale Fix re-reads visibility and writes nothing when already visible. Failed reads expose Retry; a lost signup PATCH response is uncertain and followed by read-only refresh, never a write retry.
- S3 lookup enforces `cwl_settings` on its GET, matching the add POST. S1 duplicate labels return 409; transactional carry-forward failures return a clear 500 after rollback.

## Shared player card (2026-10-27)

Accounts & signups / Compare: one shared rounded card shape, 4px colored left edge, small card gap and lighter tokenized fills. Row 1 starts with TownHallIcon, then bold name (ellipsis), bold weight right and the existing menu; row 2 is muted TH/tag and lock (plus Accounts' existing pool). Compare retains its location line, chips and publication note. Accounts row 3 uses bold assigned clan or `Not assigned`, followed by muted `· now in X`; existing warning/note lines remain below. Accounts keeps its checkbox and green-for-assigned meaning; Compare keeps green-in-clan/red-elsewhere/neutral-checking. Gold selection outline remains.

Frontend styling/markup only; behavior and location freshness rules unchanged. Shared source: `web/cwl/src/PlayerCard.css`; fills: `rosterUi/tokens.css`. Text levels retain the 12px minimum and measured 4.5:1 contrast, including text-fill colors. Accounts readability continues in a later audit. Branch checkpoint pending review; no merge, tag or deployment for this batch.

## Player card v2 (2026-10-28)

Branch `codex/player-card-v2` from `bf4cfe704747061aca1c3afecef76be374998c49`, following accepted cwl-flow-1 smoke. Preview-only checkpoint; release remains a separate approval.

1. State meaning retained: Accounts assigned green / unassigned neutral; Compare in-clan green / elsewhere red / checking neutral.
2. **Superseded by Signup-change alert Item 8 (inline 22/26px TH icon; no icon column).** Compact (≤700px Accounts and all Compare): 40px emoji, 16px bold name/weight, 13px metadata; lower rows span under the name. Wide Accounts: centered 56px emoji, 18px name, 22px centered right weight. Checkbox/menu remain 44px. Approximate 76px compact target is measured, with extra rows for tags/notes.
3. Shared lighter fills plus tokenized internal top-edge gradient and brighter rounded 5px left bar; no outer glow. Gold selection/focus and existing card gaps remain. Card text meets 4.5:1 on its rendered background including hover; the final polish below measures clan text on line 3 after the glow fades.
4. Accounts row 3 distinguishes assigned-in-clan, assigned-elsewhere, unassigned/clanless and not-checked states; full words in the accessible description. Current-clan suffix ellipsizes first. Ruggie's approved exception: an assigned name longer than the entire line ellipsizes too, hiding the suffix; full line in title and accessible description. No wrapping. **Superseded for Compare by the refinement below:** both pages now use the shared assigned-clan status line and inline In clan pill; redundant location chips are removed.
5. Existing checkbox, menu, lock, chips, real warning/note rules, ticking ages, actions and selection behavior retained; emoji size param unchanged by Ruggie's choice (`size=64`), current source unchanged.
6. Live follow-ups (separate commit): withdrawn roster with placements gets the step dot; withdrawn banner uses Finalize wording; background roster enrichment copies current_clan_checked_at with the other location fields. Frontend-only; no changed write endpoints or backend behavior.

### Player card v2 refinement (2026-10-28)

Ruggie approved one shared line 3 on Accounts and Compare: assigned clan first; inline nonshrinking In clan pill when checked in place; otherwise arrow to current clan, with only the current name red. Compare uses its column clan and removes redundant location chips; only range/family warnings retain a chip row. Tags determine equality, with name fallback when missing. The one-line long-name exception remains; full title and accessible hours/minutes remain available. Green/red top glow is 20%, neutral 8%; menu space is reserved. Hidden-publication wording has one shared formatter. No write behavior or backend change.

### Player card v2 final polish (2026-10-28)

Compact line 3 is below the 44px menu hit area and uses the full available width; common names Emerald Watch and W. U. Lazy .125 retain the inline age at 360px. Glow fades out at 44px, before line 3, so saturated clan text is measured against its actual lower-card background including hover. Assigned clanless players say red No clan; unassigned retain muted in no clan. Compare tint, header tally and line 3 share tag-first/name-fallback matching and require a completed location read. Checking is described as Checking location. No backend or write-path change.

## Decisions — Signup-change alert (2026-10-28)

Preview branch `codex/signup-changes` starts from origin/main `3168f68061cdcb8f395700d19e4217a59c07047d`, after the accepted player-card-3 smoke. Frontend only; no deployment, merge, tag, schema or endpoint changes.

1. Replace the inline signup-activity card with a single header alert below the summary chips on every Build tab. It opens a side ActionPanel on desktop and a full-screen phone sheet; the last review closes it. Loading is silent, failure has Retry, and 30-second polling pauses while hidden.
2. Amber is the default. Red requires the previous clan’s known 15/30 capacity and current assigned count below that capacity; unknown capacity stays amber.
3. Distinguish withdrawals, pool switches and mixed changes with singular/plural and 100+ wording. The panel says spots are open in the draft; only an active publication adds the version members still see.
4. Rows show the name/action, short local Finalize date with full timestamp title, player tag and previous clan/pool (no clan tag). Only a pool-switch account still on the roster opens Details. Message reuses DiscordContact; controls retain 44px targets.
5. Fill spot navigates through dirty/busy guards to Compare with the prior pool/clan selected through its existing preference state. Mark reviewed writes immediately with a synchronous duplicate guard and inline errors. Mark all confirms the names, calls existing review POSTs sequentially, stops on the first failure, and reports partial progress without retry. The cwl_signups visibility permission is unchanged.
6. Summary cards hide clans with no assigned accounts, recounted from this season’s roster. Each pool has a +N clans with no players reveal and an empty-pool message. Reveal state survives Build tab switches, and resets on season/page leave. Assignment/hosting settings, Compare choices and other counts remain unchanged.
7. Realistic player/clan names in card fixtures are at most 15 characters, with 8–9-character player tags. Ellipsis remains a safety net for untrusted input.
8. TownHallIcon is inline before the name: 22px compact / 26px wide, centered without increasing the name row’s height. Lines 2 and 3 start at the left content edge; checkbox, weight and menu behavior stays. `npm run test:layout` starts the repository fixture and runs the Chrome metadata/indent/long-clan checks; see `web/cwl/tests/README.md` for the installed Playwright runtime.

Signup-change review follow-up: preserve the saved Compare clan set when filling
a spot (prepend/dedupe, cap at the existing maximum, null tag leaves it alone);
lead red alerts with the shortage; uniform 44px row actions; unclipped inline TH
images. Layout tests use locked Playwright and frontend/backend from the same
checkout, with locally fulfilled images and an explicit skip when Chrome is absent.

## Decisions — Announcements (2026-10-27)

Released frontend + approved B1 backend as `announcements-1` at `73fe3fa92d8d0d89491be6e350c130b9d375aaaf` via PR #32 on 2026-10-28. Scripted verification and Claude read-only click smoke passed; see Status and rollback docs.

1. Derive an unlinked CWL month from the season label. Show the named month, Change, and an explicit Load button; never bind automatically. Unparseable labels show the picker. Changing a linked month has one Cancel-first confirmation, including any unsaved-edit warning.
2. Show Main CWL then Lazy CWL as compact pool cards, with status, destination, roles, roster-link description, Preview and Edit. Edit uses ActionPanel. Preserve template-disabled and delivery-lock rules.
3. One muted sending explanation, one Refresh status control, shared Cancel-first confirmations, and roster controls/text levels. Clan roster images are restyled only: select → preview → download → test; no production image posting was added.
4. Use plain queued/sending/sent/failed/stale/uncertain wording. Bot availability is shown only when unavailable. The existing declaration-readiness cue remains after confirmed delivery. The loading message explains that campaign settings can take up to 20 seconds; publication status renders independently.
5. Show announced versus current publication version, short local dates, and the shared hidden-publication wording. Republishing never resends an announcement; clan images follow automatically.
6. One Review and send includes all currently ready pools; per-pool results remain separate. A lone eligible pool can show Send or Retry. Only failed/stale deliveries retry. Generation, version, destination, duplicate-submit and once-per-pool/month checks remain; polling is every five seconds only for pending/sending. Publication refreshes retain unsaved drafts.
7. On an HTTPS origin, opening an editable message with an empty saved link prefills My clan assignments for that season. It is an unsaved edit until Save. Custom saved links are retained; server HTTPS validation is unchanged.

**B1 (Ruggie approved):** the existing manage-bridge delivery response adds nullable `publication_version` from the existing send record. No schema, write path or endpoint changes. Deployed with the isolated backend restart in `announcements-1`; see `dashboard-backend-releases.md`.

### Next — Roster images (approved design; not implemented here)

Main/Lazy image channels are saved server-side and carried over. Post per pool sends one message per clan, with no pings, idempotent receipts and retry of failed messages only. Republish updates existing messages in place; a new clan gets a new post, and a dropped clan's post is edited to “<Clan> is no longer hosting · Roster vN”, never deleted. Test all sends to a chosen channel with production-identical content and no TEST label and is never recorded as production delivery. Preview and download remain. Ruggie approved the backend and schema work for that separate batch.

## Decisions — Details panel (2026-10-27)

Frontend-only implementation released as `details-1`; see Status for deployment and passed smoke evidence.

- **1. Linked hybrid panel:** every staff opener uses the same Details surface. At 768px and above the right panel leaves the list usable; below 768px it is a full-screen sheet. Previous/Next follow the current opener list, with disabled ends. Opening pushes an encoded `account` query; switching replaces it; direct links establish a list entry and Back closes through `actionPanelHistory`. Only unsaved weight text triggers the named ConfirmDialog discard prompt. Add signup's nested surface stays within its modal's active subtree.
- **2. Section order and saving:** header (TH/name, shared metadata, Discord/DM), At a glance, Placement, Weight, Source & history, Signup, Danger, signup timestamp. Change clan reuses RosterAssignPanel and the current manual-placement lock behavior. Lock saves independently. Placement changes offer the existing revision-checked Undo; Unassign, pool switch and Remove retain explicit confirmations. Weight has its own Save; there is no shared Save changes form. Pool changes are immediately visible to members; placement changes remain draft until publication.
- **3. Existing weight/location rules:** CompactWeightField defaults to Loot, uses parseManualWeight, previews full weight and validates inline. Details alone allows blank Save to clear the override to its source. Clan-managed weights use ClanWeightSource without an input. Effective weight appears at a glance; source/first saved values and short timestamps are under Source & history. PlayerClanStatus and the shared location records preserve the last result and age; opening Details does not force a refresh. A refresh cannot erase unsaved weight text.
- **4. View-only:** archived seasons, Declaration and missing roster access show their approved reason and hide placement/weight editing. Archived and Declaration also hide Signup and Danger. Signup-only staff keep Signup/Remove controls, without roster or weight editing. Server permissions and endpoints are unchanged.

Details rework: direct-link requests register with their hosting page before opening; same-page route refreshes preserve the account and overlay history marker, while season changes close Details. Finalize preview and Add-signup Details deliberately include the same confirmed pool-switch action as other Details openers.

## Decisions — Declaration readiness check (2026-10-27/28)

Frontend-only on `codex/declaration`, based on Details docs `e7254f2`; pending checkpoint review. No release, merge or tag.

1. **Published roster only:** arrival reads always request published source. Never-published and hidden seasons show no player list and link to Finalize; hidden copy uses `hiddenPublicationStatus`. Draft differences are a muted version notice and do not block readiness. Publication and arrival versions must agree before replacing the current results.
2. **No editing:** player names open view-only Details with the Build roster navigation reason; no Details button, mutation controls or Declaration dirty/busy guards. Ruggie-approved extension: the panel uses the published snapshot, including Previous/Next in the open clan's red-first/name order. Removed signups still open, with “No longer signed up · removed after version N”. The existing published accounts export supplies saved weights and locks; draft accounts are used only to identify removals, not to replace published placements. Panel write callbacks reject view-only requests.
3. **Shared cards and location engine:** reuse Compare's transport, scheduling/cancellation engine, location records, PlayerCard surface, TownHallIcon, PlayerCardMeta and PlayerClanStatus. Compare's defaults and tests remain unchanged. Declaration has only green (in assigned clan) and red (everything else, including before a result), DM links only on red, no weight/menu, no pool word, and Outside family only for a non-null current clan. Preserve last results and their age; failures say “Couldn't update · showing last results”. Non-forced checks run every five minutes while visible, forced checks only via Refresh; Declaration follows updating responses every two seconds only after first load or Refresh, for at most 60 seconds; routine five-minute reads never start that loop. Hiding pauses it; disposal cancels it. Last checked uses the newest displayed location timestamp, not request time.
4. **War-size readiness:** read capacity from existing roster clans. Ready means at least 15/30 fresh arrivals (checked within five minutes), not every assigned player. Overfilled ready clans retain late players. Old arrivals keep their location color/count and add Refresh to confirm when insufficient fresh arrivals remain. Null capacity is never ready and links to Clan settings. Awaiting placement stays separate and is excluded from ready-clan totals.
5. **Collapsed sections:** all clans start closed. Phones allow one open clan and scroll its header into view; desktop allows several. Open groups show all players, red first then name. Search opens and highlights the first matching clan. Summary, last check/Refresh, one help line, counted pool tabs and full-width search precede clans. The 360px fixture first-header offset improved 762→402px and total collapsed height 13,021→887px, but the ~250px target remains unmet; report this explicitly for review rather than claiming compliance.
6. **Copy mentions:** only an open, not-ready assigned clan offers Copy mentions. Deduplicate linked Discord IDs, omit and name unlinked players, show Copied N mentions, and expose selectable text if clipboard access fails. Copying never sends a Discord message.

Validation: 728 frontend tests, TypeScript/build and layout checks; 4,702 backend tests passed, 21 skipped, 116 subtests (isolated archive, no backend changes). Three mutations caught (war-size threshold, clanless Outside family, published-only source). Read-only fixture browser checks at 360×800 and 1440×1000 plus 320px overflow; counts/weights/publications unchanged, no application writes/errors. Text-fill and sampled contrast checked (minimum 4.95:1, 12px). External Discord images blocked in the browser fixture, exercising TownHallIcon fallback; this does not prove live CDN delivery or a full assistive-technology audit.

Declaration review fix: title/season share a phone row, readiness help is collapsed behind ⓘ, and DM hit areas do not enlarge card rows. Awaiting placement is neutral and excluded from late totals. First-load failures offer Retry without claiming previous results.

Declaration mobile target accepted in practice by Ruggie/Claude: 384px first header with fixture banner, approximately 335px without, all six Main headers on one screen. The original ~250px target is relaxed; 80px cards (103px with chip), 57×44 DM hit area accepted.

## Decisions — Roster images (2026-10-27/28)

Implementation checkpoint on `codex/roster-images`, based on Declaration docs `dd7b00c`. No merge, tag or deployment; production was verified on Declaration frontend `190313b` and backend `73fe3fa`.

- Global image channel per Main/Lazy pool, explicitly saved and audited; destinations must be text/announcement channels in this server.
- One durable post per season/pool/clan, tied to the immutable published version. Hidden/never-published rosters cannot post.
- Confirmation lists every clan and destination. Client runs sequentially, waits only on known 429 responses, stops on the first other error, and stops after the current request when closed. Both pools share a synchronous run guard.
- Resume selects missing current-version posts; Retry failed selects failed entries only. Failed edits retry the existing message except a confirmed 404, which offers Post again.
- Update PATCH replaces attachments and retains the clan link. Drop PATCH removes attachments/buttons and says the clan is no longer hosting. Never DELETE.
- Uncertain NEW posts require the duplicate-warning Post again anyway confirmation. Uncertain UPDATE/DROP requires “Retry the edit on the same message? This won't create a new message.” Retry PATCHes the same message; update 404 offers Post again, drop 404 is treated as dropped.
- Ruggie approved durable text-only request receipts: operation, season/pool/clan, target version, channel/message IDs, request ID and frozen payload/render metadata. PNGs regenerate from the immutable publication and frozen metadata after restart; no PNG bytes or base64 enter SQLite or audit logs. Regression compares decoded pixels.
- Test all uses the shared saved test channel, supports a per-send override and explicit confirmation. Saving a new shared default is opt-in. Main and Lazy copies use the existing test endpoint, production-identical content without a TEST prefix and no mentions; they never become image-post records. Single-clan testing remains available.
- Without cwl_send the card exposes statuses only. Preview images mount only while their disclosure is open.
- Backend and schema approved. Release requires an isolated backend directory, restart and readiness gate; development/review use temporary SQLite plus fake Discord only.

Roster images review fix: explicit uncertain recovery always targets the current published version. New-post recovery retains the duplicate warning; update/drop retry PATCHes the same message with newly frozen metadata for the new version. A previously dropped clan returning in a newer publication recovers with update. Pool status includes the number needing checking. Older recovery versions still return 409.

A new POST cannot replace an existing active message, including a failed update. A confirmed update 404 clears only the active message reference (the durable receipt/audit retain the old ID), enabling the approved Post again path. Cancellation records uncertainty then propagates; post 404 describes the missing channel/message, and opt-in 5xx is uncertain. Individually tested replay/acquisition/wrong-action guards protect delivery.

Roster images fix 2: a removed clan's uncertain update recovers as a drop edit on the same message at the current version. A removed clan's uncertain new post has a confirmed “Mark as checked” action: only its local post row becomes `dismissed`, with an audit entry and no Discord call; the original uncertain receipt is retained. A checked row can be posted normally if the clan later returns. Server-side duplicate consent (`confirm_duplicate: true`) is required for a new POST over uncertainty, both before rendering and in the atomic claim; only the explicit duplicate-warning recovery sends it. Known-message protection uses one shared predicate at both boundaries.

The storage owner migrates the existing `roster_image_posts` CHECK constraint to allow `dismissed`, transactionally copying every existing row and preserving IDs, receipts and audit history. No additional permanent table or image bytes are introduced. Initialization is idempotent; migration/reopen integrity and foreign-key checks are covered by isolated tests. Release still requires the already-approved backend/schema rollout, not a frontend-only deployment.

## Decisions — New-member tour (2026-10-28)

1. Signed-in members and staff are invited on Home. Browser-only localStorage (not account-specific) caps automatic Skip at three browser sessions; sessionStorage prevents reloads or in-app navigation from asking again in the same session, including after X. Finish or Don't show again persists dismissal. Help & tour always replays and its Skip does not consume the automatic limit. Storage failures are harmless.
2. Eight numbered steps include the six practice substeps. Demo Barbarian and Demo Warriors are pure presentation, never API submissions. Targets advance without navigating the underlying page. Exit restores the original menu, scroll and focus.
3. A modal spotlight uses a gold ring, white SVG glove and two ripples; phones open the menu for navigation steps and reserve space above the bottom card. Focus is trapped, Escape exits, motion reduces to fades, and all controls have 44px targets. Confetti appears only in practice success and is hidden for reduced motion.
4. Ruggie's Fan Kit selections are cropped at alpha >60 and exported as 340px WebP assets, loaded per step from `/assets/tour/`. Non-wide art renders at 140px phone / 160px desktop height, with maximum width equal to that height (Claude handoff entry 7 clarification); padding follows the art width. Wide art sits across the top at 220px width and at least 90px height. Desktop placement tries right, left, below and above without clamping into a target. Phone menu follows breakpoint changes. SOURCES.md records provenance and the exact notice on Welcome/Help and Finish. No backend or dependency change.

## Later — Member tour release review

- Below roughly 450px viewport height, placement.ts can place Next off-screen; spotlight tap/Escape still work.
- Test gaps recorded at release: no art-height cap, no text/art overlap assertion, and no chevron assertion.

### Tour/deadline hotfix (prompts 07/08; released as tour-deadline-1)

Ruggie removed the Fan Content Policy notice from the tour on 2026-10-29;
Claude noted the policy asks for it where Supercell art is used.

The tour follows real Home, Tasks, Sign up, My signups and Assignments pages.
Practice drives only the form's existing React pool/account/review state. Sign up
is inert, and the API boundary rejects non-GET calls while the tour is open.
Exit restores the original page and signup draft in a finally-protected session.
Tour page moves replace history; Back closes the tour and restores the draft.
Only the target sidebar section is temporarily expanded. Account-load failures
remain visible and allow continuing; dirty staff editors show an explanation.
Navigation and Tasks preference
persistence are paused. Normal display-cache refreshes after returning to a page
are not signup drafts. Phone targets follow drawer transitions and remain above
the tour card. U35/U13/U18/U15 replace the mock practice art and controls.

Campaign timing research: `utils/cwl_campaign.py` `signup_deadline` resolves the
campaign's literal cycle month; `extensions/tasks/cwl_reminder.py` schedules the
current/following signup cycles and its legacy close is month-end minus two days.
`cwl_web/manage_bridge.py` stores the selected binding verbatim, while
`web/cwl/src/announcementMonth.ts` derives that selection from the CWL season
label. Member timing therefore loads the preceding signup cycle: November CWL
uses October, January uses December of the prior year. A missing earlier campaign
uses the bot's merged guild defaults for that signup month (prompt 08); unavailable
Mongo retains the existing last-good/null cache behavior. Eligibility, refresh interval,
timeout and last-good cache rules are unchanged. This requires a backend release
alongside the tour frontend; both shipped in tour-deadline-1. Live stored campaign overrides yield October 30, not the built-in October 29 default.

### Later — tour-deadline-1 smoke follow-ups

- Prompt 11: Back during the tour must preserve the previous history entry; clear the staff Save/discard notice when the editor becomes clean.
- Prompt 11: step 5b highlights the entire selectable account card; keep the glove off its text. Apply whole-block targets to all practice steps and restore the approved playful copy.
- Prompt 11: separate red remaining-signup card below the green confirmation, no account-name list; then prompt 10 signup polish, including Help/account-menu changes.

### Signup card + tour refinements (prompt 11; released)

Separate red remaining-account card immediately below the green confirmation on Home and Assignments. No remaining-account names; singular/plural action opens the existing unselected signup flow. Closed/all-signed states have no red card. The red card repeats the signup deadline even when the placement estimate is unavailable; the green card keeps its previous behavior.

Tour Back restores the original history entry before restoring its URL/draft; the previous Home entry and forward stack remain intact. The staff blocked-start notice clears as soon as the editor is clean. Practice highlights the whole pool card, account card and review block, with the glove below their text, and uses the approved playful copy. No backend, signup-write or Discord changes.

### Signup card release — 2026-10-29

Released `signup-card-1` (`539853e`, PR #42), frontend only. Separate red remaining-account card; zero signups keep the grey card action. Exact approved 13-step tour copy, whole-block highlight, Back history restoration and clean-editor notice clearing verified. Claude smoke passed (handoff 23); 788 frontend tests, build and full layout checks passed. Production counts and protected records unchanged; backend remains `8e0ee01`, no restart. Rollback and backup evidence are in docs/release-history.md. Signup-polish items 1–10 are the next approved batch, not yet implemented by this release.

### Member signup polish — released 2026-10-29

Items 1–10 implemented frontend-only: unique member/staff-CWL menu icons; bold current signup step with Fan Kit Villager 52545/52538/52543 art and compact other steps; unnumbered member strip; one local season/deadline line without Draft; Main CWL naming and whole-card pool selection; review Change links retaining eligible selections and listing removed accounts; "your CWL clans" copy; pinned Help menu row and profile/avatar account menu. Internal staff season state is unchanged. No backend, schema, endpoint, bot or signup-save contract changes. The duplicate member season/Draft Later item is resolved by this batch. Release docs for preceding signup-card-1 were merged through PR #43.

Released `signup-polish-1` (`ef90834`, PR #44), frontend only. Claude smoke passed (handoff 30): 360px signup steps, approved Villager art, copy, unique menu icons and account menu; GET only, no overflow. 804 frontend tests, TypeScript/build and isolated layout passed. Protected counts unchanged; backend `8e0ee01` unchanged with no restarts. Backup, public hashes and rollback targets are in docs/release-history.md.

## Decisions — Staff navigation (2026-10-29)

Approved prompt 13: keep member navigation, all routes/view IDs and item permissions unchanged. Replace the staff fold-out with a STAFF TOOLS label, direct Staff overview and Moderation links, and top-level CWL, Clans, Members, Bot and owner-only Admin groups. CWL results and Replacements are flat items. Empty groups and unauthorized direct links remain hidden.

Use unique Lucide meaning icons across rendered menu items and groups; TicketCheck is available, so no fallback is needed. Labels are Declaration check, Image gallery, Tickets and Ticket settings, including page titles. The current group opens on navigation/remount, while manual collapse works on the current page; other staff groups default closed; only explicit toggles persist validated booleans in wu-navigation-v3. Obsolete keys are discarded. My CWL and the tour's temporary expansion/restoration behavior stay unchanged.

Released as staff-nav-1 after Claude ACCEPT (handoff51); read-only owner click smoke PASSED (handoff52). No backend, route or permission changes. Role-based fixture checks cover member, cwl_roster-only staff, multi-permission staff and owner at 360×800 and 1440×1000. Four mutation checks cover nested groups, duplicate icons, missing current-group auto-open and bypassed permission filtering.

## Decisions — Build roster readability (approved 2026-10-29)

This frontend-only Accounts & signups presentation pass supersedes the older card, Draft pill, total-weight and combined signup-alert descriptions above. The shared current-clan line uses an outline `MapPin` with accessible “Now in” labeling across Accounts, Compare, Declaration and dialogs. Desktop Accounts rows at about 900px and above use aligned Name, Pool, Assigned clan, Now in, Weight and menu columns; phone cards keep their existing layout and actions.

The Build header retains its season and signup controls. A single slim gold-accent line reports Draft, Hidden or Published state and version/date, with Review navigation only where authorized. If draft placements differ from a published roster, it says members still see the previous version. Under it, the amber signup-change count opens review; a separate red line for an affected clan below its known war size names the worst shortage, adds `+N more` when needed and opens Compare. A clan card without known weights reads `Total: no weights yet`; other totals remain as before. The summary-chip and main-tab rows show edge fades only when content overflows. Existing permission checks, publication reads, saves, Undo, review behavior and HTTP contracts remain unchanged.

The card capacity-note suppression is coupled to the existing reason string in `cwl_web/placement_status.py:17`; update the match if that server wording changes.

## Decisions — Roster hotfix (approved 2026-10-29)

The first readability phone smoke failed: 23 per-clan missing-capacity warnings pushed the workspace down, and a pre-existing native confirmation silently trapped unsaved weights on Android. The hotfix shows **at most one** warning line, counting only non-archived hosting clans with at least one account assigned in the current season and no configured 15/30 capacity. The link focuses the first affected clan in list order. Zero affected clans show no line; one names the clan; two or more show the count. No assignment, capacity rule or API behavior changed.

Dirty roster tab, season, rules/Compare pool, sidebar and capacity-link navigation stores the requested action and opens the in-app dialog: `Unsaved changes`, `You have N unsaved weight(s).` when only weight drafts are dirty, otherwise `You have unsaved roster changes.`, with Discard and Keep editing. Keep editing, Escape and backdrop retain drafts and focus; Discard clears them and runs only the requested action. Saves in flight show `Wait for the save to finish.` with OK and refuse navigation. **Accounts & signups All/Main/Lazy pool filters keep selections without a discard prompt**, including hidden selections, as before. Native confirmations elsewhere are deferred to Later.

Missing weights has one `Enter weights as: Loot | Full` control above the queue, default Loot. Rows have only their input and Save; changing the unit reinterprets unsaved text and updates each full-weight hint, never saved weights. Explicit saves, units, conversion and API payloads remain unchanged. The hotfix is frontend only. Claude accepted the corrected pool-filter behavior (handoff61) and the read-only owner 360px release smoke passed (handoff62); the initial readability smoke remains recorded as failed.

## Decisions — Weight totals (approved 2026-10-29)

Ruggie decided that a clan weight is always a total. Assign current/projected and Balance current/preview display the sum of known effective weights, grouped in `k` (for example `4,512.5k`); no known weights displays `Total: no weights yet`. Keep the weighed-count hint when the total is partial and retain `Avg TH`, which measures Town Hall level rather than weight. Balance math, sorting, ties, API payloads and save behavior are unchanged. The frontend-only release also fixed the second `playerDirty` dialog after roster Discard on Fill spot / Signup Details. Claude accepted the fixture review (handoff 63) and the read-only owner 360px release smoke passed (handoff 65).

## Decisions — Clan average weight (approved 2026-12-29)

Build clan cards and Compare clans headers show the average of known effective weights beside the Total, as `Avg 172k` in whole k. This changes the October 29 rule that a clan weight is always a total. The Total stays. Missing weights never count as 0, the weighed count stays visible, and a clan with no known weights shows no average. Total and Avg are smaller and softer than the clan name. Assign and Balance stay total only. Display only: sorting, balancing and saves do not change.

## Weight range and quick selection — prompt 32 (released October 30)

Both endpoints of a configured range are inclusive throughout status, impact, eligibility and automatic planning. Wording uses “Range: 172k–179k” and “Includes 172k to 179k.” No assignments or locks are changed by evaluation. Compare defaults to descending weight; quick picks and the selection cap follow the updated contracts above. Frontend/backend release and read-only smoke passed as recorded in the October 30 status above.

## Decisions — Announcement followed by roster images (prompt 45)

A reviewed pool send posts the existing role-pinging announcement, then one full-resolution
attachment message per hosting clan, then a closing note, all in the announcement
channel. Images and closing never allow mentions. Clan messages contain only the
bold clan name and an Open clan link; the closing says “Can't find your name? Check
My assignments.” and links to My assignments. Multi-page rosters stay in one message.

One shared order applies to review, delivery, image lists, tests and the carousel:
Lazy trailing clan numbers descend, then unnumbered names alphabetically; Main
capacity 30 first, then 15, then other/unset, alphabetically within each group.
Capacity and accounts come from the immutable published version. Review names the
channel, announcement pings, ordered clans and closing before staff confirms.

The durable server sequence starts images only after its matching announcement
receipt is confirmed, stops on the first failure, and resumes in order. Unknown
outcomes require explicit check-first recovery; they never trigger automatic retry.
Resume names the next clan and does not repeat the announcement. Tests use separate
receipts and the shared saved test channel (or local override), omit TEST labels and suppress all mentions.

Republishing never resends the announcement. Each Publish automatically updates
clan images for announced pools: existing messages update in place, the old
closing note becomes the first new clan and a new closing note posts last, and
dropped clans are edited as no longer hosting. Existing legacy image posts
retain their saved channels. New sequence images use the announcement channel;
no separate image-channel choice.

Addendum 1: only Discord 404/code 10008 proves an image or closing message was
deleted. Such updates repost once without pings, retain the old receipt and show
“Reposted (old message was deleted)”. Unknown Channel, forbidden access and uncertain
outcomes stop. An update confirmation includes the closing-note check.

Addendum 2 supersedes the announcement exclusion: a deleted announcement may be
sent again only after an explicit staff review warning that its roles ping again.
A read-only check runs on the sent pool's Announcements view, with a rate-limited
manual fallback. Confirm rechecks deletion, archives the old receipt and uses the
current publication for the new announcement/images/closing sequence. Merely opening
the page never posts. November is not automatically resent or migrated.

Recovery clarification (Claude entry 164): a native sent occurrence with an unknown
announcement message can be continued only through staff's explicit “Post clan
images now” review. It lists the saved channel and clans and says no pings. A
separate durable assumption receipt records the actor/time/native receipt; the
announcement message ID remains unknown. The guarded continuation permits only
images and closing, never queues another announcement, and rejects a second
confirmation. The assumption receipt is retained on rollback with other additive
sequence tables.

## Decisions — Images follow Publish (2026-12-01)

1. Publish queues an image update for each pool with a confirmed announcement for the matching season and CWL month. Existing clan messages update in place. New clans receive image messages, and removed clans get “is no longer hosting” with the new roster version. Announcements keep their original messages. Image updates never ping or delete messages. Withdrawn rosters, archived seasons and November 2026 or earlier are excluded.
   An automatic image update looks up the CWL league. If the lookup fails, it uses the last league shown on that clan's image in the same season.
2. Editors can queue automatic updates by publishing. The run records the publisher and rechecks their editor access before every Discord call. Manual retry and recovery require `cwl_send`.
3. The old closing note becomes the first new clan's image. After Discord confirms the edit, the clan receipt and closing archive are saved in one transaction. Any remaining new clans follow, and the new closing note comes last. Discord 404 with code 10008 permits one fallback when the old message is gone. Legacy pools without a closing note use their existing image destination.
4. Process one Discord request at a time. Respect confirmed rate-limit retry intervals and stop on the first other error. A timeout, 5xx or restart during an unconfirmed request requires staff to check Discord before recovery. A later Publish supersedes older queued work. Any in-flight request finishes before the newest run sends its first update.
5. Announcements show one image-delivery line per pool with the sent time and confirmed version, progress, a stopped step with authorized Retry, or a check-first message for uncertain delivery. The manual Update posted images action is removed. Publish explains the image update when an announced pool is eligible and reports when an update is queued. Edit post remains available for announcement text changes.

### Announcement rework47 verification

Current-publication review, automatic deleted-message detection and locked-channel
ambiguous full-test retry were inspected on the fake-Discord preview at360px;
normal review and the resulting fake sequence were also checked at1440px. Twelve
fake posts followed announcement → ordered clan images → closing for both pools,
with no mentions in image/closing payloads and no browser errors. Intercepted
10008-equivalent reads showed Send again automatically without opening a send
confirmation; intercepted500 tests kept the channel disabled and reused identical
request bodies. These are isolated transport/UI checks, not live delivery proof.
Backend5210 passed,21 skipped,221 subtests; frontend1084 passed; TypeScript/build
passed. Thirteen backend mutations and a current-clan-list UI mutation were killed.

## 2026-10-31 · Member signup status cards

Member signup status cards (signed up, not signed up yet) live on My signups,
not My clan assignments. Before publishing, My clan assignments shows a compact
Not published yet card. Home is unchanged. My signups lists every signed-up
account, keeps its green card when closed, and offers remaining accounts only
while signups are open. Existing withdrawal and pool-change rules are unchanged.

## Manual Declaration pings

Declaration check has one shared posting channel per Main/Lazy pool. Staff with
`cwl_send` save the searchable text/announcement channel with a revision check;
other staff see the saved destination and delivery state. A failed save preserves
the draft channel. Navigation asks before discarding it, and short mutations block
conflicting local actions.

`Ping N missing` performs a fresh check of the current published lineup and opens
a review by assigned clan. Confirming performs another fresh check; changed
recipients, pool assignments or channel require a new review. The lineup guard
compares only this pool’s account tag, owner and assigned clan; weight changes and
other-pool edits do not invalidate it. Exact changed accounts appear before Ping. Unknown
locations and Awaiting placement are excluded. Linked members are mentioned once
per clan; unlinked accounts appear by name. External names cannot introduce
Discord mentions. Components V2 payloads split only between whole tokens, within
3,800 aggregate UTF-16 units including button labels, 100 allowed users, 40 nested
components and five buttons per row. Chunks contain at most 30 clan buttons. `allowed_mentions` explicitly contains
only reviewed user IDs, never roles or everyone.

The send is manual: there is no scheduled send, restart resume or automatic POST
retry. The pool has one active durable claim, per-chunk in-flight and accepted
message IDs, a five-minute cooldown after accepted/uncertain delivery, a deliberate
Send again review and the latest 20 receipts. Permissions and channel ownership are
rechecked before each chunk. Once confirmed, the immutable reviewed list finishes
even if the lineup changes concurrently. A refused
later chunk leaves an exact partial receipt. A timeout or missing receipt is
uncertain: inspect the channel before any new review. Closing an interrupted
receipt sends nothing and never replays a chunk.

The storage owner is `utils/declaration_ping_store.py`. Lane and five-minute
preview records use the existing routed `bot_config` collection and its unique
`_id`; no collection migration or TTL index is added. Claim/in-flight/receipt writes
use majority+journal acknowledgement. Lane records are guild/pool scoped; previews
are also bound to actor, season, destination, mode and a recipient fingerprint.
Expired previews are pruned by the owner on review creation. There is one dashboard
process; shutdown cancels and joins its delivery tasks before the Mongo pool closes.
An interrupted job is never resumed by a new process.

The collapsed no-ping test tool uses the existing shared Test channel from
Announcements. It requires its own fresh review and confirmation and has empty
parse/users/roles mention lists. It holds an in-flight pool lock, but writes no
real ping receipt, last-ping time or cooldown. Test progress is ephemeral. No
production Send or test-send is part of agent validation; Ruggie performs the first
real test after the accepted release.

Validation evidence is recorded with the batch READY entry. Fixture notification
tests and approximate rendered posts do not prove live Discord delivery.

### Announcements and Declaration check (approved 2027-01-01)

Part A excludes hosting clans with saved CWL state `PREPARATION`, `INWAR`,
`WAR` or `ENDED` from manual ping recipients and unknown-location totals. The
pool's ping count follows the same rule. A clan without saved state stays
eligible. The state is as fresh as the saved participation sync. If a clan
starts after review and the recipients change, staff must review again. When
every hosting clan has started, the page displays `CWL started` and keeps the
last ping and its links visible.

Lazy shows missing players and `Checking fillers…` until the first filler
read finishes. A failed clan read shows `Fillers not checked` and offers the
existing retry. Needs, Ready and in-clan totals require a successful filler
result. A refresh keeps the last good numbers while it runs. Main readiness
uses arrival data immediately.

Part B searches both pools by player or clan name and tag, including rostered
players, fillers, low Town Hall accounts, accounts outside the roster,
unpublished accounts, Didn't join and Unplaced. A matching clan shows its
full list. Player matches filter the list while the clan totals stay whole.
Matches in the other pool offer a button to switch pools. Clearing search
restores the open clans and scroll position. While fillers load, the page
shows `Checking fillers…` before concluding that there are no matches.

At phone widths the closed row shows the full clan name above its state and
counts. The open clan puts `Open in game` beside `Copy mentions`. A pool
with every clan started displays `CWL started` in its tab. `Not ready only`
uses the shared applied filter and offers Clear when no clans match. The
header keeps `Updated` and each clan shows its check time only after five
minutes. A failed Didn't join save identifies the player in the top message
and offers `Show`.

Declaration pings keep their place after the list. The closed line shows the
last ping and offers the named review action or its unavailable reason.
Sending still requires `Send pings`. Posted receipts link to their Discord
messages. After checking Discord, staff can close an interrupted receipt
through a confirmation that explains the action sends nothing.

**Part C — Announcements.** After both pools' announcements, clan images and
closing notes are confirmed, show `Main and Lazy sent` and offer Declaration check
as the primary action. A failed, stopped, uncertain or deleted delivery does not
complete the month. When only one pool is complete, name the pool still pending.

Keep the pool cards and their actions in place during later status reads. Disable
actions while their status is unknown and keep the last status if a read fails.
Each card presents the applicable status and next action, Preview, and one Edit.
Before sending, Edit opens the message draft. After sending, it opens the post
editor. Tests start closed and stay open for an active or failed test.

One page-level review offers all ready pools selected by default. Staff can
deselect a pool; at least one must remain selected to send. Show each destination,
notified roles and post count, with the first line beside the closed preview and
the image order closed. Keep Cancel and Send visible. Revalidate the selected
pools at confirmation, and show one result for the selected pools. Recovery and
repeat sends still require explicit confirmation.

**Part D — Shared header and focus.** Build, Finalize, Announcements and
Declaration check share the title, Season and Refresh layout. At 360 px they
use one control row with Updated below it. At 320 px the title can use a
separate row and the steps fit or scroll inside their own rail. Staff with
Declaration access see step 4. A check marks both announcement groups sent or
every hosting clan started, from data the current page already reads. Each
check has an accessible text label.

Declaration help defines Ready as all rostered players present and a complete
15- or 30-player clan. Announcements and Finalize have separate help. A dialog
returns focus to its opener, or to the page title when the opener is gone.
The ping review focuses Cancel, clan disclosures use their full summary as
their accessible name, and preview and clan-image controls use 44 px targets.

## Read-only not-on-roster flags

Declaration check separately reads the current official member list for Lazy
hosting clans and compares account tags with assignments in the shown source.
Published checks use the shown publication's account assignments; draft checks
use the draft. Hosting scope and signup context use current rules and signups, so
a signup after publication is never mislabeled as not signed up. A player
assigned elsewhere is labeled with the other clan,
an unassigned signup as `Signed up, unplaced`, and other accounts as `Not signed up`.
Sharing an owner with a rostered account does not make an alt rostered.

The amber clan disclosure lists name, TH, tag and context. The summary counts
confirmed extras, marks incomplete checks, and a Lazy-only filter narrows the clan
cards. Empty hosting clans have a separate member-flags section and never seed
readiness groups or alter their capacity, denominator, pool or ping count. A
completed response missing a clan row is unavailable, never stuck checking.
This flag never changes placements,
blocks declaration, pings or kicks. The existing pool-wide ping count and fresh
confirmation path continue to consider missing assigned accounts only, regardless
of the extra-member filter.

Rows load first; a separate read fills member flags afterward. This feature reads
only on page load, roster-source/version changes and explicit Refresh, with no
periodic or visibility polling. It reuses the public shared official roster cache
(`WeightObservations`, ten-minute successful TTL); manual Refresh requests a fresh
read. At most two queued clan reads run per request, paced by 150ms, within the
shared observation concurrency bound and a 30-second request budget. Upstream
timeouts, malformed lists or stale observations show `Couldn't check`, with the
last successful check time (or `Never checked`), never a zero count. A roster change
while the request runs rejects its results; the UI also ignores abandoned replies.

Main is deliberately excluded because regular members are expected there. Enabling
Main later requires an explicit policy change to the server's Lazy hosting filter,
the UI scope label and Main-exclusion tests, followed by review; there is no hidden
client switch. No new persistent collection or production write is introduced.

### Persistent roster filler marks — prompt 89 (development)

Staff explicitly mark a player tag as Filler; TH never creates a mark. A separate
SQLite roster-player mark owner retains the mark across seasons, audits who/when
and on/off, and uses both the season revision and a per-tag revision. Marking and
undo invalidate plans in all seasons. This does not reuse or change Strikes filler
settings. Migration adds two empty tables; existing player/season rows are intact.

Fillers occupy clan seats but manual assignment can exceed 15/30 capacity. Mixed
assignment checks regular incoming accounts against all existing occupants before
adding fillers. Balance and Auto-place never place or move fillers. Unmark never
moves an account; normal capacity warnings may return. Publication remains a
placement snapshot; current player marks are independently overlaid for staff.

Declaration extras remain scoped to Lazy hosting clans. Marked fillers in an
observed clan count once toward the 15/30 in-clan count, but a clan is Ready only
when every rostered account is also in the clan (2026-12-02);
assigned fillers outside their destination remain missing and pingable. Unmarked
TH 9 and below are not intruders and do not count as fillers. Unknown TH retains
the prior not-on-roster flag. Low TH and filler rows use collapsed neutral lists;
explicit checkbox writes patch the view in place without a new live check. Open
lists, publication basis, check time and readiness remain stable through mark/Undo.

Rename screen: reconnect to an active run on page load, preserving Stop; Past runs
has a loading label and summaries omit full member manifests. Existing production
logs (read only) showed 256 profile saves with median 89 ms, authorization median
288 ms, finished worker actions median 2.12 s, but median claim-to-claim gap 11.42 s
(max 20.35 s), filtering to the 256 Standardize actions. No NetworkTimeout line appeared in the sampled bot invocation. Those
logs do not instrument every query/scheduler boundary, so the residual gap cannot
be attributed to Atlas or Discord with confidence. No production timing probe or
rename was run. Do not claim the history projection proves the measured 3 s root
cause. No risky worker optimization is included; live pace remains an explicit
review limitation. No activation while any Standardize run remains queued.

Validation: full guarded backend 5,700 passed / 58 skipped / 224 subtests; final
focused backend 43 passed after the mark receipt/published-account audit. Full
frontend 1,376 passed / 246 files, TypeScript and build passed. Sixteen real Mongo
fixture tests passed, including large-manifest summary projection. The repository
war-reminder check passed: 213 backend / 1 skip, 35 frontend, TypeScript/build.
Twelve required UI states use 26/65/125 sample accounts at 320/360/390/1440; narrow
and wide screenshots are inspected. Seven requested filler mutations, the prompt
90 per-row lookup mutation and four audit mutations were caught. Owned Mongo and
mutation exports were removed after preserving evidence. No live delivery, real
DM click, production mark or rename is tested or claimed.

End-to-end audit covered authorization and CSRF, malformed booleans/revisions,
concurrent staff edits and double taps, additive migration with existing rows
preserved, season carryover, mixed/manual/swap/undo capacity at 15 and 30, publish,
unknown TH, off-roster readiness/deduplication, failed/stale identity reads,
permission loss, external text/ID labels, and cached versus newer player locations.
Mark Undo is exposed through the existing roster Undo control, including inline
Declaration marks and published-only Details. Published placements stay immutable
when current player marks change, including withdrawn signup tags. Low TH counts
remain literal even after marking; a marked low-TH member keeps its checkbox in
that list. A separate neutral disclosure retains other off-roster marked fillers.
The Filler label appears in both responsive account card layouts.

This is development/review evidence. Release requires Claude ACCEPT plus fresh
backup/restore, protected counts, readiness, rollback and public hashes. Check for
queued Standardize work immediately before activation and wait if any exists.
One bot restart is required to load the new worker timing instrumentation, with
a 210-second drain. Backend and frontend also change. Worker pacing, transport
and storage contracts remain unchanged. Rollback can retain
the two additive SQLite tables and their data; never restore a database blindly.

Prompt 90 adds the shared compact DiscordIdentity and its staff-operated DM link
on linked extra/low-TH rows. One optional ownership batch and one cached member
directory read serve the entire check. Missing, conflicting or unavailable links
never become an ID label or a guessed DM target. Optional lookup failures retain
all member comparison rows. The bot sends nothing; no new polling is added.

Prompt 91 rework uses one filler-aware capacity helper for Compare, Settings,
chips, assignment, readiness and finalize. Filler overflow is neutral with an
explicit count; true regular overflow stays red. Backend clan rules expose
assigned filler counts. Seat-neutral swaps remain possible in filler overflow.
Planners include immovable fillers in weight totals while excluding them from
move candidates. Failed mark receipts cannot produce a saved-success message.
Archived Declaration controls are hidden and writes still reject with 423.
Observed location evidence drives both Ping counts and extra filler readiness.

New timing logs cover ready lookup, scheduler wake, claim query, parent lookup,
prune, child lookup/materialization, cursor CAS and history queries. HTTP history
logs separate authorization, Mongo open/query/close, encoding and total time.
These are diagnostics for the next owner-operated run, not a measured pacing fix.

Rework validation: 82 focused backend tests, 1,385 frontend tests in 249 files,
TypeScript/build, 16 real Mongo fixtures, all 15 targeted rework mutations, and
the required war-reminder check (213 backend / 1 skip, 35 frontend/build) pass.
Full guarded backend passed 5,705 tests / 58 skipped / 224 subtests. The final
fixture checks cover 12 states at four widths and three account counts.
Narrow/wide overview, Details and marked-state screenshots were inspected.
The failed-save case exercises RosterWorkspace itself; five successive marks and
Undo retain an open Declaration list with no recheck. Regression cases include
season revision, archived writes, eight-second optional identity lookup, planner
weight, swaps, actual over-capacity chip state and newer location evidence.

Prompt 94 closes the Undo difference: both swap and move Undo restore the prior
placement when overflow is filler-only, accounting for regular leaving/restored
seats. Revision and true new regular-overflow guards remain. Swap is API-only;
the dashboard has no swap control. Filler-only overflow uses normal room styling,
while a clan full of regulars stays amber. If a confirmed filler save is followed
by a failed roster read, retain its receipt/Undo and say “Saved. Refresh to see
the latest.” The fallback overlays the confirmed mark and revision locally.
Regression checks cover rapid receipt updates, actual hook state, permission
controls, revision-aware writes, mark revision, optional fallback callbacks,
archived arrival response, filler readiness and publication labels/weight bands.
No real DM link click or production rollback has been tested.

Prompt 94 validation: 84 focused backend tests; 1,392 frontend tests in 249 files;
TypeScript/build; 16 owned real Mongo fixtures; 11 targeted mutations killed;
war-reminder check 213 backend / 1 skip plus 35 frontend/build; Prettier on all
50 changed UI files. Twelve layouts cover 26/65/125 accounts at four widths.
Screenshots inspected: 26-account overview at 360/1440, 65-account Details at 360
and 125-account marked state at 1440. Full guarded backend passed 5,707 tests /
58 skipped / 224 subtests. No production action was used for these checks.

## CWL pool roles (prompt92, development)

Seasons provides optional Main and Lazy role settings, initially blank. A blank
setting creates no role job and makes no Discord call on signup, cancellation,
staff edits, expiry or bot startup. An explicit Save confirms the distinct member
count and checks both the setting revision and membership fingerprint. It queues
current signups; changing or clearing a role never removes the previous role.

The shared SQLite owner uses signup triggers in the same durable transaction, so
dashboard, Discord and staff paths cannot diverge. Discord failures cannot affect
the committed signup. Membership means signed-up accounts in the selected member-facing draft season;
cancelling one account preserves the role while another remains. If both pools
use the same physical role, it remains while either pool has an active signup.

The bot uses the authenticated loopback bridge and the shared serialized
management lane. Jobs, generations, lease tokens, pacing and receipts are durable.
A restarted/uncertain operation reads actual member roles before another write.
The web process never performs a role write. Both server and bot reject everyone,
managed, administrator and above-bot roles; Seasons rights, CSRF, revisions and
setting audit apply.

On the 16th at midnight UTC, the saved-list expiry calculation schedules a durable
paged scan of every role holder, including people without signups. Removal runs
once per due cycle and catches up after downtime. Signups and settings remain.
No automatic startup backfill re-adds old signups after expiry; only a signup/re-signup or a changed role Save does that. A cancellation never adds a role; an unchanged Save is a no-op. Progress and failure stay in one short line per pool.

This feature requires a bot restart when released after review. No real role is
configured or changed by the agent. Validation uses isolated fixtures and fake
Discord transport; live delivery remains untested.

Expiry supersedes queued signup intents recorded before the due cutoff, while
retaining signup changes made afterward. Saving an unchanged role preserves an
overdue cleanup. Expired leases cannot acknowledge work. Completed work and
operation receipts retain 90 days; setting audit and unfinished work remain.
The off/unavailable bridge path does not hold the shared management lock.
Progress excludes internal scans and superseded work; scanning is labeled
separately. Clearing remains available when Discord role choices are unavailable.

Prompt 92 recovery and review checks include a real owned Mongo checkpoint with
fake Discord transport: an accepted role change followed by a lost receipt, and
an accepted checkpoint followed by a lost acknowledgement, both recover without
another role write. Eighteen Mongo cases pass. Five requested behavioural
mutants fail genuine assertions: coupling signup to role failure, a Discord read
while off, removing with an account remaining, repeating expiry removal, and
accepting administrator roles. No result proves live Discord delivery.

Release tooling now has a pure, fail-closed protected-state comparator. It accepts
only an exact roster-sync departure proven by contemporaneous raw profiles and an
observation timestamp inside the activation window. All other protected metrics,
replacement membership/priority/listed state and profile fields stay strict. The prepared PR140 coordinator captures matching raw profile evidence and invokes the comparator at every protected Mongo gate. Equal empty or incomplete snapshots fail closed; it never ignores departure flags generally or restores over legitimate activity. Nineteen synthetic cases cover the comparator and file-capture gate. The coordinator has not been activated; fresh tagged artifacts, backups, restore/rehearsal evidence and Claude ACCEPT remain required.

Claude smoke 296's first Declaration extras failure had no captured status and
has not been reproduced. The existing read helper already retries network errors
and HTTP 500/502/503/504. A 409 means the roster basis changed during a read and
requires fresh roster context; retrying that same stale basis is inappropriate.
No extra retry or unproven cache/provider diagnosis was added.

Prompt 92 final validation: full guarded backend 5,753 passed / 60 skipped /
224 subtests; full frontend 1,400 tests in 250 files; TypeScript and production
build; 35 focused backend and 11 focused frontend cases; 18 owned real Mongo
fixtures; 11 release-guard cases; five requested behavioural mutants; required
war-reminder check 213 backend / 1 skip plus 35 frontend and build. Twenty read-only
layout states cover blank, pending, failure, scan and role-choice outage at
320/360/390/1440. Four more disconnected confirmation cases check count text,
Cancel/escape focus return, focus containment and exactly one in-memory save.
Blank 360, failure 1440 and confirmation 360/1440 screenshots were inspected.
The keyboard check found and fixed focus loss after the fresh count read.
External text is React-rendered; authorization/revocation, stale replies,
double submissions, membership/configuration CAS, cancellation, pagination,
lease recovery and uncertain delivery have explicit regression coverage.
No live role, message, nickname, mark or provider timing probe was used.
No assistive-technology certification or live all-holder expiry is claimed.
The release must preserve both blank settings and all existing SQLite rows;
new settings/jobs/clock/audit tables are additive. A bot restart is required,
with a 210-second drain and no queued Standardize run before activation.

### Prompt95 rework in progress

Role progress now uses FULL-synchronous local SQLite commits and an independent
compressed Mongo recovery document, coalesced to at most one attempted backup per
minute off the HTTP event loop. Its authorizer permits only role job, clock and
audit changes, plus the next-expiry cursor; signup intents and role settings
retain the ordinary majority-protected dashboard transaction. Failure of the
role-only backup does not poison the dashboard head or block a later signup.

Normal restart merges the actual local copy preserved by that startup's Mongo
restore, accepting only matching current role configuration, season and intent
generation. A remote-only recovery with unfinished work pauses automatic roles
rather than blindly replaying an ambiguous operation. Staff see a persistent
warning and can turn both settings off, check Discord, then configure again.
Completed/failed progress never regresses to pending. No notification is retried.
Role backup failure can lose recent remote progress if the local disk is lost;
the recovery pause is deliberate, not a claim of lossless cross-host delivery.

Never drop the new role tables while their signup triggers remain. A rollback
keeps additive tables and all old rows; disable both role settings before an
older worker is restored. Configuration changes never remove the old role.

Automatic choices reject roles that confer dashboard access, including for an
owner. Server Save repeats that policy and bot execution requires a fresh
authenticated policy result before the actual write. Blank/status loads fetch no
Discord role choices; picker focus loads them lazily and 403/404/unavailable
choices preserve the section. The existing RoleSelect exposes separate search
and selection controls, so no new parallel combobox was introduced.

A 91-job protocol fixture records 182 local role transactions, zero role-initiated
full dashboard publishes, five independent backups during 270 virtual seconds
and a final backup at 300 seconds. Owned real Mongo protocol time was 0.909s,
with a final 4,901-byte compressed recovery image. This excludes Discord and
production network latency. Recovery/protocol Mongo tests passed; final rework checks are recorded below.

M12's removed Save supersede UPDATE is redundant with claim-time invalidation
for changed settings; unchanged Save no longer enters either replacement path.
Preserving both pending expiry and cancel work is tested directly. No artificial
mutation-kill claim is made for an equivalent implementation.

Prompt95 final checks: full guarded backend 5,779 passed / 64 skipped / 227
subtests; full frontend 1,402 in 250 files; TypeScript and production build;
46 focused service/HTTP transport cases plus three subtests, seven progress
coalescing/failure/concurrency cases and nineteen protected-capture guard cases;
22 owned Mongo fixtures; nine new behavioural mutants killed (including M4, M8,
M11 and M15); required war-reminder check 213 backend / one skip and 35 frontend
plus build. Twenty disconnected layout states at 320/360/390/1440 include proof
that choices are absent until picker focus; four confirmation/cancel/focus cases
perform exactly one in-memory save. Blank 360 and outage 1440 were visually
reviewed. An initial full frontend command used the wrong working directory and
failed relative-file fixtures; the corrected complete run passes. The initial
backend full run passed before two final progress regressions; the final full run
includes them. No live Discord, configured production role or activation occurred.

A serialization/SQLite failure before the durable backup-attempt stamp now also
sets the staff warning and is throttled in memory. Concurrent backups are
coalesced; progress committed during an in-flight copy remains dirty for the next
copy. An owned empty-schema migration/reopen rehearsal preserves all old table
counts and rows and accepts only the exact additive default role rows. This is
not a production-copy rehearsal; fresh backup/restore, current runtime boundaries
and no queued Standardize remain activation requirements after Claude ACCEPT.

### Prompt98 recovery and intent corrections (development; not live)

A cancellation with another signed-up account never replaces a pending add intent.
Switching the member-facing draft season queues that season's existing members
once, within the existing durable settings transaction. Re-saving an unchanged
role remains a no-op. Blank roles still cause no Discord lookup; configured roles
load their saved names on the initial read. Progress polls remain local. A busy
shared management lane sends only authenticated liveness, without claiming work.

Recovery pause is a durable SQLite flag, included in the independent role image;
restarting the process does not clear it. Staff use Restart role work on Seasons
after reviewing the existing pool settings. The restart keeps saved role IDs,
revisions, expiry dates and unfinished cancel/removal work. Turning both roles off
and configuring them again remains a second manual option. Restore retains an unconsumed `.before-mongo` proof across an interrupted
startup and saves the interrupted working copy separately. A hash receipt is
fsynced only after the role merge commits. Ambiguous/older/incomplete progress
pauses role work; core signups/settings keep their existing protection. Legacy
unconsumed proofs are treated conservatively. These private recovery files stay
for investigation and are not served by the dashboard.

An obsolete higher-revision role image can be replaced automatically only by the
actual current dashboard-head owner, after a projected head check and an exact
metadata compare-and-swap. This never updates or poisons the core head. Release
capture comparison now rejects thin equal snapshots with empty active/replacement
state, even when a streak row and profile proof are present.

Latest prompt99 checks passed: full guarded backend 5826 / 71 skipped / 227 subtests;
120 focused backend cases / 1 skip / 3 subtests, plus the additional timestamp
parameter cases included in the full run; 12 owned-Mongo role cases and an
authenticated local Mongo recovery drill; full frontend 1405 tests in 250 files; TypeScript and production/preview builds;
the eight prompt98 survivor mutants and eleven new prompt99 gap mutants;
required war-reminder 213 backend / 1 skipped plus 35 frontend tests and build.
The full prompt99 backend run covers the final operational guards and all new
regression cases. No extra production role/nickname/message tests were run.

The disconnected preview passed 24 read-only states at 320/360/390/1440 and
four confirmation/cancel/focus/in-memory-save cases. Narrow outage/ineligible
and wide pending screenshots were visually reviewed. The earlier preview
server had exited; a persistent foreground server was restored before the
successful browser run. Evidence is in `.local/p98-*`. No real Discord role
grant, removal, nickname change or notification has been tested. A real campaign
edit after PR142 remains an unverified live observation, not a role-test claim.

The reviewable pre-switch gate entry is
`python tools/release_protected_state.py <private-evidence-directory> <before-name> <after-name>`.
It calls `compare_capture_files` then `compare_protected`, and exits nonzero
without a success receipt for empty, thin, incomplete or unproven captures.
A release coordinator must require that success before any switch; the gate
itself cannot switch services or restore data. Tests cover this public entry,
not only a private `.local` coordinator.

### Prompt99 small corrections

Save returns fresh name/safety metadata, so an eligible replacement cannot retain
the previous role's warning. Saved eligibility describes bot/role safety, not the
viewer's rank; role choices and Save still enforce the viewer's permissions.
A blank configuration clears recovery pause in SQL and memory before later
configuration. A rejected independent-copy CAS stays dirty, reports unpublished,
and retains the backup warning rather than claiming success.

The public release gate requires different capture files, validates every proof
interval even without a departure, and validates replacement row structure before
comparing unchanged values. It rejects the reported same-capture, junk-map and
invalid-time cases, as well as independently empty active/replacement state.
The actual completed PR142 capture pair also passed the strengthened gate.

Season backfill stays pool-scoped. On returning to a previously active season it
keeps the original intent time; work from before the last expiry is not requeued.
Actual new signups retain their separate current-time behavior. Recovery removes
owned pending copies only after the recovered SQL state and consumed receipt are
committed, retaining the base investigation proof. Tests cover pause persistence,
both-off reset, owned leases, older/uncovered proof, pool scope, season round-trip,
CAS race and head revision. All eleven new behavioral mutants were killed.

### Saved-war weight eligibility — prompt 131

Clan weights keeps the two latest usable war lineups, defaulting to the most
recent. Staff can save a departed player who is in either retained lineup.
Weights remain the shared per-player ledger: working Roster, Compare and exports
read the saved result, while publication snapshots remain unchanged. An unsaved
lineup participant has a separate saved-war clan link, never a false current
membership label. The server rechecks family ownership, fresh members and saved
lineup eligibility; a third war can invalidate a stale creation attempt without
removing an older saved weight.

Missing weights labels the manual group `Non-FWA accounts`, uses compact
TH/tag/pool metadata and shows a differing source failure only when present.
`Saving doesn't move players.` replaces the repeated refresh explanation;
refresh still preserves manual weights through the existing ledger resolver.
Column F in Clan weights now includes departed slots in the selected saved war.
The selected-war view and unknown Town Hall/storage handling are documented in
`docs/clan-weight-trial.md`. No assignment, lock, publication or delivery rule
changes.

## Member trust — audit batch 118 (review)

The first season read runs even when the dashboard opens in a hidden/background
tab. Later automatic reads remain visibility-gated; becoming visible refreshes
the season. Home waits for a successful season read before showing season
absence or signup status. The earlier redirect/login explanation was superseded
by Claude's correction 406: the shared cause was the initial hidden guard. The
auth initial read, assignment initial read and saved-publication initial read
already run independently of visibility; their repeat policies are preserved.

Assignments and Home retain successful data after ordinary refresh errors and
show `Couldn't refresh. Showing last update.` with Retry. First-load failures
remain distinct; 401/403 clear protected rows/details. Recovery is read-only.
Assignments name accounts under `Waiting for a clan`, label known missing
arrivals `Not in clan yet`, and explain `✅ = in the right clan`; unknown arrival
stays unlabelled. `May change` uses the same `memberPlacementStatus` as Home.

My signups shows publication loading until its own request finishes, including
when the season or saved signup set changes. A published response always links
to My clan assignments, including partial placement. Closed, unsigned members
see `Ask staff for help.` Account-link help precedes the pool choice after a
completed empty linked-account read. Empty assignments provide signup navigation
without assuming linked-account absence.
`memberSignupsOpen` is shared by App, Home and member status components: only
a draft season with signup_open is open. Main/Lazy rule text, the FWA line and
the member tour wording are unchanged.

Validation: full frontend, TypeScript/build, focused failure/recovery and hidden
first-load regressions, and the failed-refresh-hides-list mutant. Isolated
before/after screenshots cover 320/360/390/1440; narrow/wide review checks
retained errors, waiting names, missing arrival, 44px actions, keyboard-readable
recovery, no horizontal overflow and unchanged signup/assignment/lock counts.
The HTML review embeds screenshots and records exact final counts. No backend,
API contract, stored signup, assignment, publication or notification policy
changed. No production calls, live Discord delivery or real-phone assistive
technology testing was performed. Release is subject to Claude ACCEPT and
root-coordinated fresh gates under approval 395.

### Review137 corrections

`MemberSeasonLine` now shares the same draft/open rule as the signup flow. A
published or archived season cannot show an Open line merely because its raw
signup_open flag remains true. A failed season refresh after a successful read
uses the compact, shared muted retry style on Signup and other member pages;
the urgent availability block is reserved for a season that has never loaded.
An explicit signup remains subject to the server's fresh policy: the existing
isolated HTTP regression returns 423 after staff close signups, and the frontend
keeps the failed explicit submission as an error rather than showing success.

Link help requires a completed account read for this member and season, remains
hidden during rechecks and appears once after an empty result, including the
account-selection step. The existing tour target moves to that one helper;
no tour text changes. Empty assignments do not fetch linked accounts or infer
that a member has none: they offer signup navigation. Published accounts all
waiting for a clan now say `Your accounts`; partial waiting still says `Some`.

Regressions distinguish unknown arrival from known missing arrival, assert
`May change` on the actual clan row, verify Home's hidden first read directly,
exercise App visibilitychange without Home masking its listener, observe the
initial help render with React Profiler, and hold a read during recheck. They
also keep assignments unmounted until seasons are known. Nine behavioral
mutants, including all six review survivors, are covered in the full frontend
suite. Fresh disposable before/after browser fixtures cover 320/360/390/1440,
keyboard recovery, no overflow, one helper and unchanged domain counts. Browser
mutation observation reproduces the linked-member helper flash before and not
after. All preserved review previews remain untouched.

## Discord member links and new default copy (127)

Discord member messages share **My clan assignments**, **My tasks** and **Wars** destinations. New CWL default copy is explicitly versioned; saved, partial, legacy and custom campaigns retain their prior normalization without a production rewrite. The native Discord editor supports text and buttons; web signup buttons remain locked. The read-only comparison from November 2 at 16:14 UTC is historical evidence, not a current production claim. See [Discord dashboard links review](discord-dashboard-links-review.md) for the message inventory, new-default provenance, local checks and limits.

### Audit 119: one name for each thing

Frontend presentation only: use My clan assignments, Waiting for a clan on
member views, Unplaced on staff views, Bonus medals, Clan size, Hosting clans,
Signup reminders, and the complete workflow destination names. Existing staff
CWL eyebrows say CWL; member-page eyebrows are removed. Display cycle values in
Results and Bonus as month/year using the existing presentation formatter;
month inputs, API arguments and persisted values retain their original forms.

Home's ordinary members no longer see staff weight values or the refresh-period
copy/pause control; background refresh and the visible manual Refresh action are
unchanged. Member assignments omit publication-version detail. Linking help has
one label where it exists; empty assignments still follow review 137, item 6's
Signup-only policy, with no added account read or inference of missing links.

Owner 378 supplies the exact Main/Lazy rules and protects the FWA line verbatim.
All tour narrative is protected; only the repeated numbering bug is fixed across
its 13 cards and counter/ARIA total. Existing eight decorative progress groups
retain their original layout and stage advances. No Discord text, layout CSS, API route/payload,
notification, destination, selection, save, permission or delivery policy changes
are part of 119. Short strip labels are the 320-width exception, with full
accessible names. See the kept-term/scope checklist in
[cwl-plain-words-review.md](cwl-plain-words-review.md).

### Later — browser error-report noise observed during 120

The isolated navigation matrix sometimes emitted `POST /api/cwl/issues/browser`
with kind `network_error` while every domain-write count stayed zero. Passive
traces observed `TypeError: Failed to fetch`; rejected GETs also occur on the
accepted 147 baseline. A GET cut off by navigation is suspected, but the cause of
these diagnostic posts is **unproven**: their payload omits the original error.
Investigate expected navigation failures and reporter noise separately. PR120
changes no API/telemetry handling; review 475's exact diagnostic-route test
exception applies only to that batch, and all earlier red traces are retained.

### Filler queue delta (prompt148)

Details Undo belongs to the current account and panel session, with a named saved
notice and dismissible receipt. Background comparison reads do not disable filler
ticks. Explicit Refresh locks marks and requires both matching reads to succeed
before clearing a halted queue. Regression evidence, mutation checks and retained
SQLite preview details are in `docs/filler-background-saves-review.md`.

## 121 — Less on top

Base: main `440c2204` plus accepted PR188 `177e2f3`, locally integrated as
`65043174`. The only integration conflict was this document's append: all main
bytes and the exact accepted PR188 append were retained after independent
review. No runtime adaptation was needed. This branch remains stacked on PR188
and needs current-main integration after that dependency lands.

Build's title/season row and compact summary reached the mandatory checkpoint;
Claude reviewed the narrow/wide screenshots and approved continuing in 493.
The requested label corrections are included: phones show the current view,
for example **Accounts & signups ▾**, with **Missing weights · N** kept among
the view buttons. At desktop width those views remain directly visible, and
**Signup & status** accurately names the other disclosure's contents: staff
signup controls, publication status and count-filter actions. Closed summary
height stays 46 px at 360 and 1440. Filters, sort, Refresh and pool choices remain direct;
headers scroll away rather than sticking.

Declaration puts its clan list immediately after the compact overview and its
controls. Declaration pings is closed after the list, with **Last pinged …** in
its summary. A test receipt is labelled as a no-ping test, not a real ping.
Ping history and the "again" label are per season. The channel, the cooldown
and the one-send lock are per pool.
Errors, active work and an open send review keep the section visible. Settings
and history retain their existing mount-time read; opening the section performs
no preview request. Checking counts explicitly show partial confirmed results,
including **Checking… 3 of 10 clans confirmed ready**; incomplete settled data
remains unavailable rather than a final ready fraction.

My signups keeps the editable saved list and removes the repeated names from
the status summary, preserving its totals, assignment links, dates and errors.
The clan-assignment warning appears once only while changes are allowed.
Closed Sign up has one **Signups closed** heading; the season line keeps its
name. Finalize and Announcements match the title/season row without the eyebrow.
The accepted Next destinations and permission/dirty guards are unchanged.

### Validation and limits

- Full frontend: 1,635 passed in 273 files; TypeScript and frontend build pass.
- Seven genuine mutants killed: repeated saved list, closed-season change
  guidance, repeated closed status, forced-open pings, test receipt called a
  live ping, an in-progress final readiness fraction, and lost signup attention.
  Original files were restored and their hashes checked.
- 66 local browser scenarios: 12 Build count/width cases, 36 Declaration/Finalize/
  Announcements cases, 12 open/closed member cases, two explicit partial-check
  cases and four browser Back/refresh cases. The final disclosure affordance was
  rechecked in all 12 Declaration cases. Widths 320/360/390/1440 and 26/65/125
  accounts are covered. The partial fixture has 125 accounts across ten clans,
  three confirmed ready and seven checking; browser time is paused to retain
  that synthetic pending state.
- Build's actual first clan card is at 301 px at 360×800, and its first player
  is at 497 px at 1440×1000, for all three account counts. These are
  **production-shaped local samples**, never live measurements. Only the
  development fixture banner is excluded using an explicit fixture config
  flag; no production control, style or permission is hidden. With the normal
  fixture banner, the corresponding coordinates are 360 px and 556 px. Warning
  states intentionally push content lower rather than being suppressed.
- Keyboard checks cover Filters, sort, pool, view/status summaries, season,
  Refresh, Compare/Accounts, ping disclosure and member selection. Browser Back
  and refresh retain Build's pool and active filter; deep links render each
  page. Narrow/wide screenshots were visually inspected. Filter/sort/Refresh
  targets stay at least 44 px and layouts have no horizontal overflow.
- Browser runs record zero non-GET requests after fixture login, zero page
  errors and unchanged checked fixture state. Ping/bridge/extras GET responses
  in the layout fixture are synthetic; no live send, role, Discord delivery or
  provider behavior is claimed. All 33 API-call ASTs across the ten affected
  runtime modules match the integration base; no API method, payload, polling,
  authorization or delivery rule was changed.

Earlier failures are retained honestly in `.local` logs: an obsolete refresh
selector, the test-only missing SSR import, four old assertions expecting the
intentionally removed duplicate list, and browser harness path/summary scoping
and readiness errors. Those saved-page tests now use the actual summary plus
saved-list composition, preserving member/pool, stale-response, read-failure
and remaining-action checks. One intermediate restricted browser runner
accidentally executed zero cases; explicit 12/4-case assertions were added and
the final required matrices pass. The first sandbox fixture startup and long
Chrome UNIX socket path failures remain recorded; final fixtures are isolated
loopback servers and temp/cache storage belongs to this workspace.

Completion review retained the existing closed-season, permission, unsaved-edit
and stale-response guards. Publication regressions exercise Cancel and stale
revisions; saved-signup tests retain missing-link/read-failure and old-response
checks; ping regressions distinguish review from send and protect unknown
locations. New regressions cover disclosure errors, partial counts, duplicate
lists and attention visibility. Dynamic names remain React text; no HTML or
mention construction changed. Browser tests are read-only and mocked delivery
tests are not evidence of a real Discord delivery.

Release remains held for owner approval. No production read/write, provider
probe, role action, merge, tag, restart or activation was performed by this task.
122 has not started.

## 151 review corrections

The first unchanged-artifact reproduction confirmed that a publication read
failure displayed its alert while Retry remained inaccessible inside the closed
status disclosure. Retry status now sits beside the visible alert. Archived
seasons say Archived, and the compact roster status again exposes role=status.

Declaration keeps the complete month visible at 360 px. A uniform unavailable
location result appears once in the summary; rows retain distinct known results.
Failed ping settings stop the Checking caption and add a summary-level View error
action that scrolls and focuses the existing error. Uncertain receipts remain
open. These changes preserve read guards and all send rules.

The apparent “No campaign · Open” wording came from synthetic season 6 in
`tests/fixtures/tour_deadline.py`, not a real campaign-state field. The new local
sample has a truthful, unique season label and says Signups open. Closed saved
signups show Signups closed once. Placement guidance and withdrawal confirmation
name the affected accounts; the browser confirmation check cancels withdrawal.

Validation: 1,643 frontend tests across 274 files, TypeScript and Vite build pass.
Ten genuine assertion-killed mutants cover toolbar Refresh, visibility-only
attention, uncertain receipts, visible Retry, Archived, status semantics, failed
settings captions, unavailable deduplication, placement names and closed labels.
All originals were hash-verified after restoration. The initial malformed Retry
mutant was rejected and is not counted. API-call ASTs remain identical to f415055
for all 33 calls across the twelve reviewed runtime modules.

The checked-in `npm run test:less-on-top-layout` command builds and starts owned
SQLite/MemoryMongo loopback fixtures, then runs 52 asserted scenarios at
320/360/390/1440, including Build account counts 26/65/125, failure visibility,
month fit, pool keyboard use, uncertain receipts and member states. Final output
records zero non-GET requests after login and zero page errors. Its runner cleans
up only its own fixtures and stores artifacts in workspace .local. The local
production-shaped sample excludes only the development banner; it is not a live
measurement. Narrow and wide screenshots were visually reviewed.

Earlier failed runs remain recorded: an alert text locator included the adjacent
button, and a synthetic season label collided with an existing unique label. The
fixture now checks setup responses and uses a unique label. Earlier obsolete
pool/Open assertions and the removed unused location message were corrected;
the final full suite passes. The previous 121 browser matrix remains historical
evidence and is not represented as rerun by this 52-case command.

Both existing review previews retain their ports and processes, with old assets
preserved and the reviewed frontend updated in place. No production action or
real notification was performed. Release remains held for owner preview and
review; 122 has not started.

Four additional existing-preview Back/refresh checks pass at all four widths,
retaining pool/filter state with zero non-GET requests and zero page errors.

### Later: Declaration history selection

During PR192 review, Declaration Back restored `?season=1` in the URL while the
season menu retained the subsequently picked season. This may predate the shared
picker change; that attribution is unproven. Investigate with a bounded baseline
comparison in a separately approved change. No history/selection fix is bundled
into122/152.

### Update-post review corrections (146)

Only an actual whole-template save supersedes a saved future-month roster copy;
pause/resume and other metadata updates preserve it. Pending edits expire after
five minutes unless atomically claimed. Expiry says “Not updated. Preview again.”;
only a possibly applied Discord edit is uncertain. Native galleries retain their
original positions or the edit is refused. Role previews resolve names without
showing IDs. The backend compares native observed/proposed payloads and exposes
`has_changes`; the UI refuses Update unless it is explicitly true. Refresh status
preserves the staff member's future-month checkbox choice. Open post uses the
shared link style, with short month/status copy. This review uses fake Discord and
owned databases; it does not establish live delivery. Release remains held for the
owner's preview approval. Final gate evidence is recorded in the PR review notes.

### Did not join, Filler and Not assigned outcomes (2026-11-11)

Owner decisions, walked one at a time. An assigned account whose clan finished CWL
(league group `ENDED`) and that is in neither the league-group roster nor any
observed war roster shows a red "Did not join" outcome. The raw source status
`no_data` gives `source_no_show`; only the display layer adds `did_not_join`, and
only for an `ENDED` group, because members can still be added earlier. An
unassigned account shows a neutral "Filler" when it has a roster filler mark,
otherwise "Not assigned". Accounts no longer signed up stay hidden (current
Results lists current signups only). The three new outcome chips appear only when
counted. Did not join is a final result: it never counts as incomplete on Bonus
medals, it excludes the account from Main and Lazy draws without blocking the
draw, and a staff review reason cannot cover it. Strikes stay staff-reviewed: on a
Did not join card, staff with strike add access get an "Add strike" ⋯ item that
only opens Strikes on that player; the existing manual strike editor and its
confirmation write the strike. CWL is still never an automatic strike source. The
Main draw's "Resolve incomplete" blocker links to Results filtered by pool, clan
and, when all incomplete players share one, the outcome.

### Results & bonuses one flow (2026-11-11)

Prompt 229. Owner decisions D1-D10, accepted one at a time in the thread
"CWL staff flow audit". Frontend only.

- D1: The step bar drives the page. One step panel is open. A done step shows
  one summary line with Change. `step` stays in the URL.
- D2: Five steps: Results, Rules & count, Draw, Approve, Announce & award.
  "Review eligibility" is removed. The typed count is saved only with the draw.
- D3: Each blocker shows once, in the open step panel, beside its fix. One
  function (`bonusStepBlockers`) feeds the bar, the lines and `disabled`.
- D4: Main shows the same player list as Lazy. No chips until a minimum is
  saved. A typed minimum previews chips ("Preview · not saved"). No Review on
  Main.
- D5: After a draw, the clan card shows only "Draw saved", "Approved" or "Sent".
- D6: The bar uses the typed count. Results is done when every player has a
  result or a covering staff reason. Old results warn with "Check Clash now".
- D7: One sidebar item "Results & bonuses"; tabs "Results & bonuses · Exports".
  No clan: overview. Clan selected: the five steps. `/cwl/results` and
  `/cwl/bonuses` open this page; canonical path is `/cwl/results`.
- D8: Page ⋯ menu: Check Clash now, Refresh, Settings. The Settings sheet holds
  CWL capture and FWA Rep accounts (was the FWA Rep role; see below). Both saved histories moved to
  Exports. A missing CWL month blocks step 1 with a link to Settings.
- D9: One name per thing: Meets rule, Check Clash now, Refresh, Players,
  In the draw / Excluded.
- D10: Phone order: compact bar, pool tabs, clan cards, open step. Count box is
  full width. Compact bar toggle has `aria-controls`.

Accepted deviations:

- The "Finish X first" gate applies to Draw, Approve and Announce only. Rules &
  count stays usable while Results is not done, so Main can save a minimum with
  no results.
- The open panel stays where it landed; it does not jump to Draw while a count
  is typed. It follows the flow after Draw, Approve and Cancel.
- Draw and Approve buttons stay disabled while blocked. The line under them is
  "Finish X first" or the first blocker.
- The "N not checked · Review" link opens the first such player's Review for
  Lazy with access. Main shows "N not checked" and Check Clash now.
- Step 1 for a clan-selected user is the Bonus results list, not the Results
  overview list. The overview and the outcome-filtered list still use
  `ParticipationWorkspace`.
- Bonus-only users keep a Results panel (blockers and Check Clash now).
- A clan plus an outcome in the address opens the list. A clan plus a step, or
  a clan card or filter, opens the steps.
- No auto-selected clan: with no clan, the page shows cards only.
- First player card `top` at 360x800 was not measured in a browser.

Follow-up (2026-11-11): the clan cards and "Find a clan" search are replaced by
one "Hosting clan" dropdown under the pool tabs (overview and steps; options
"{name} · {state}"; `SearchPicker` above 20 clans). The old Results clan filter
is removed. "Find a player" and Sort share one row. The Results overview root
now carries `roster-ui`, so its controls get the shared tokens (the cards were
plain text without it). Backend: the three-month Lazy sit-out counts earlier
Lazy bonuses only; a Main bonus does not count. Phone order: Season, status,
Main/Lazy tabs, Hosting clan, search and Sort, list or steps. The overview
now uses the roster-ui focus ring (3px) like the steps view.

Follow-up (2026-11-12): FWA Rep accounts replace the FWA Rep role for the x2
Lazy draw odds. Decisions walked with Ruggie one at a time: D1 remove the role
rule and its Discord check; D2 one family-wide list, not saved per season,
approved draws keep their odds; D3 add by tag (official API check), Remove per
row, audit log, rows grouped by Discord user like Build roster; D4 Bonuses grant
edits, plus an optional 40-character note per row; D5 Lazy only; D6 the list
starts empty. Settings section "FWA Rep accounts" in `BonusRepAccounts.tsx`;
the "Discord roles unavailable" blocker is removed. Details:
`docs/cwl-lazy-bonuses.md`.

Follow-up 237 (2026-11-13, Ruggie; built by Shaka on "Approved 237 and Shaka
builds it"): D1 1 FWA Rep account per Discord member (existing duplicates kept
with a "Keep 1 account" warning); D2 a listed account skips the Lazy sit-out,
decided by the list at draw time; D3 wording in the "How bonuses work" help,
the Settings line and the chip "FWA Rep · no sit-out". Status: built, draft PR; not released.

Follow-up (2026-11-12): Lazy infractions (flags and staff reason) move into the
player Details sheet and the steps "Infractions" panel; ⋯ "Review" is renamed
"Infractions"; step cards show flag chips (overview cards do not). Frontend
only, no new endpoint: Details reads the existing `bonus-raffle` data when it
opens and has one Save for notes and infractions. Read only after the draw.
Details: `docs/cwl-lazy-bonuses.md`.

Later:

- (a) Winners count on the clan card ("3 winners · Approved"). Needs an additive
  bonus-status field.
- (b) "Awarded in Clash" tick. Needs a saved field.

## Exports & history D2–D5 (2026-11-12)

Prompt 230 implements the approved history prerequisites before 231/232:

- D2: one-time import creates missing archived YYYY-MM history seasons with
  closed signups, existing participation month binding, and only that month's
  TSV Lazy hosting clans. Existing clans keep their names; new directory clans
  are archived. Member season, signups, rosters and publications are unchanged.
- D3: additive `bonus_imported_winners`, unique by month/player tag, retains
  repeat wins across months and official API names. The dry-run-first import
  tool validates all inputs before one Store transaction. Mongo checkpoint and
  online backup cover winners and settings. No production import is authorized.
- D4: neutral shared Prior winner chip uses the latest non-voided Lazy win from
  either source, only during exclusion, on Results list/clan steps/Details.
  Details names the first eligible month. Staff reasons still override sit-out;
  Build roster has no chip.
- D5: per-season Lazy hosting-clan sit-out None/1–6 months, default 3, copied
  with lineup rules. Bonuses grant, archived fence and bonus revision protect
  Settings saves; changed values are audited. The new draw clan decides the
  length. Main is unaffected. Lazy v4 snapshots retain the length and revalidate
  before approval; pending v3 keeps its earlier confirmation-only rule.

Status: implementation prepared for independent refutation and native browser
fixture review. No production data import, code release or Discord message was
performed. Later: Exports & history 231 and 232 remain separate batches.

Prompt230 rework (Shaka1014): only seasons newly created by the importer receive
`seasons.history_only=1` (additive boolean, existing seasons default0). Reused
months are never marked. Normal new-season copies retain MAX-season ordering
among unmarked seasons, so importing August/September/October after November
does not replace November as December's source. The marker survives the same
whole-database checkpoint/backup as winners and sit-out settings. Repeat imports
filter already imported month/tag rows inside the transaction and make no
changes, including to hosting clans/rules removed or edited by staff. New import
rows preserve an existing Lazy season-clan rule and its other settings. Rules & count names the selected
clan's actual saved sit-out in CWL months, or “No sit-out after a win” for None.

Shaka1015 (reused-month pool conflicts): for NEW imported month/tag rows, an
existing non-Lazy `lineup_rule` blocks the entire import. Dry run lists every
conflicting month, clan name/tag and existing pool (including an unset pool).
Apply refuses all such conflicts and rechecks within its single transaction,
so a staff edit after asynchronous API preflight cannot slip through. Nothing
in any table changes on rejection. Staff must set the existing rule to Lazy and
rerun; the importer never rewrites it. Already imported rows remain strict
no-ops regardless of later edits. Player-provider awaits occur outside database
transactions. Production dry run/apply remain unapproved; state this conflict
rule and the `history_only` marker in READY.

## Exports & history D1 (2026-11-12, prompt231)

Exports becomes Exports & history on the existing route. Month-name seasons
sort newest first. Show offers Roster, Signups, Results history and Bonus winners
with unchanged API kinds. Clan groups show Main before Lazy; roster rows show
player/tag/TH/weight. Current non-archived seasons default Published and expose
Working; unpublished current seasons show Working/Not published yet. Archived
months without publication show no saved roster, never their working data.
Bonus winners includes230 imports, labels Imported and hides voided rows.
Search, paging, version select and duplicate histories are removed; CSV remains
until232. Loading/denied/retry/cancellation and existing OR grant behavior stay.
Status: implementation in isolated fixture review; no production action. Later:
232 Excel workbook remains a separate batch; merge231 only after230 integration.

Shaka1016: Bonus winners preview/CSV now enforce the existing Bonuses OR Send
grant on the server (owner allowed; missing both403). This is an explicit
permission tightening; other export kinds retain their checks.

Shaka1020: existing seasons JSON adds nullable cwl_month through the Results
settings owner, resolved in one query for the list. Exports names/sorts by bound
month, then an exact YYYY-MM label, else original free label unchanged. Months
sort newest first; unparsed labels last by descending season id. No invented
month. Selected Published/Working reactivation preserves records without reads.

## Exports & history D6/D7 (2026-11-12, prompt232)

Download season (Excel) replaces CSV. The read-only season workbook captures
one consistent store transaction and renders outside it: roster and bonus-winner
sheets, three clan blocks across, Main before Lazy, saved seasonal league only,
Clash links, full numeric weights and totals, gold current-month winners. Archived
or history-only months without a publication contain only bonus winners. Working
uses the existing non-archived roster switch. Every text cell uses formula
protection; Discord IDs are excluded.

Download a range… is a quiet closed disclosure. From/To span at most twelve
inclusive calendar months. All winners comes first with filters/frozen header,
then month sheets newest first. Shaka1026: duplicate bound months fail409 naming
the month and every matching season label; gaps fail404 naming every missing
month. No silent pick, skip or invented month. Shaka1025: both Excel routes and
controls require existing editor access AND owner, Bonuses or Send. Plain editors
retain other previews. CSV endpoint, UI and obsolete transport harness are removed
because ExportWorkspace was the only runtime caller; preview remains.

Status: isolated implementation and fixture review; no application writes,
schema migration, external provider calls or production action. Later: any range
skip policy requires a separate decision.

Shaka1027: a season without a bound CWL month or exact YYYY-MM label fails400
for its Excel download. The message names the season and asks staff to set its
CWL month first; preview labels remain unchanged. No month or winner scope is
invented. The error stays next to the download control.

## Shared season month labels (2026-11-12, prompt233)

Every listed season picker now shares seasonLabels.ts with Exports: resolved
cwl_month first, exact YYYY-MM label next, otherwise the original free label.
Months display Month YYYY and sort newest first; ties use higher season id;
free labels follow month seasons by descending id. No Archived suffix is added.
Roster selected-label accessibility text, staff overview, member season line and
signup completion use the same display helper. Range From/To options now run
newest first while retaining To=latest and From=earliest within twelve months.
No source array, stored label, selected id, URL, member default or write contract
changes. Exports-specific grouping remains in exportHistory.ts.

Status: isolated frontend implementation and before/after fixture review; no
backend, schema, endpoint or production action. Later: other nonpicker
confirmation/server-supplied season strings are outside233.

## Results & bonuses help (2026-11-12, prompt234)

D1: one 44×44 Lucide CircleHelp button, “How bonuses work”, directly after
the page h1 in its existing title area, on every step with or without a season.
The season control stays unchanged. It opens the shared side ActionPanel with
Close only and no footer; Close, Escape and Back restore trigger focus.

D2: exactly five heading/paragraph pairs: Bonus count, Who qualifies,
Infractions (Lazy), Sit-out after a win (Lazy), Draw. The accepted text covers
league plus war wins, Main Rules minimum, Lazy participation, one monthly bonus,
staff infraction exceptions, each clan's default-three-month sit-out (October
win → February eligibility), and Settings FWA Rep accounts' 2× Lazy chance.
Opening/closing is local read-only help: no fetch, write, workspace draft change
or discard prompt. Gold and existing history placement stay unchanged.

Status: implemented for independent refutation and isolated native review.
Shaka1044: the native Settings modal makes the one header trigger inert; open
help before or after Settings. No second trigger or shared-panel change. The
programmatic draft-retention regression does not claim native reachability. Later: rule changes
must update the help text; no backend, permissions or rule behavior change.

## Staff season default (236, 2026-11-12)

Staff season default (236): newest non-history month; selection not stored across
reopen; URL `?season=` wins. This replaces the233 API-order fallback. One shared
helper follows monthSeasons order, excluding history_only true/numeric1 while a
normal season exists; an unresolved normal label still wins over history months.
All-history lists use the first sorted season; empty lists use no season. Valid
current selections survive list reloads; unknown URL seasons keep the existing
notice before falling back. Member season, Back/navigation, labels/ids/API order
and Exports range defaults remain unchanged.

Status: frontend implementation prepared for isolated native and independent
review. No backend, persistence, permission or data change.

## Collapsible Results & bonuses Settings (2026-11-12, prompt235)

D1: all three authorized sections start as closed, mounted details. Summaries
show saved capture On/Off/month, Lazy clan count and saved sit-out range, and
Rep account count, plus Loading/Not loaded/Unsaved states. Errors with Retry or
Refresh, archived notice and save status stay above the disclosures. Native
exclusive details share a name only at ≤680px; closing a section retains drafts
and the sheet's discard guard. Opening sections makes no request or write.

D2: one primary Plus Add account control sits above the grouped Rep list. It
opens the existing finder then a closed Add by player tag disclosure, with Add
tag as submit. A selected Rep without linked accounts opens that disclosure.
Cancel clears the add form/finder and returns focus; success keeps the area open
and clears only the form used. Other dirty settings and inline notes survive.

D3: each Rep row keeps TH/name/tag/note and a 48px shared action-menu column.
Edit note focuses the inline input; Save/Cancel return to its menu; Remove uses
the existing confirmation and focuses next/previous/Add account after success.
Menus within ActionPanel portal into its mounted native dialog through the
installed public Popover container API; outside-panel menus retain their default.
First Escape closes the menu, then sheet Escape uses the existing discard guard.

The shared menu blocks an opening pointer release or compatibility click from
selecting an item until a separate item press. Since the 2026-11-13 UI audit
(D1, Phase 3) this applies to every ⋯ menu, inside or outside an ActionPanel;
outside-panel opening-drag selection is no longer kept. Keyboard and assistive virtual
activation remain available; closing, cancellation and unmount clear the guard.
The retry fixture reproduced a single opening mouse drag into Remove; the
previous production stationary-click cause remains unknown. Unit mouse/touch
sequences and native mouse checks are separate evidence. Physical touch is
skipped because the native tool has no touch input; Shaka1055 requires the
owner phone check after release, with rollback if it fails.

D5: keep “Sit-out after a win”. Request bodies, revision checks,409 reload and
rule behavior stay unchanged. Status: implemented for isolated native and
independent review; no backend, schema, permission, data or release change.

## UI audit Phase 4: navigation (2026-11-13)

Owner decisions from the 2026-11-13 UI audit walkthrough, built by Shaka.

D2: sidebar groups. Home: Home, Search. Activity: Tasks, Wars, Base bank,
Events (Base bank sits after Wars because members cannot see Clans). New group
"Members & moderation": Members, Moderation. Admin: Staff access, Band monitor,
Dashboard issues; each Admin item gates itself, so the group shows when any item
is allowed (a non-owner with `server_tools` sees Admin with Band monitor
only). Saved open/closed state for the retired "members" and "moderation"
group ids is dropped; the new group starts closed unless its page is open. All
old addresses keep working.

D3: Moderation tabs are Activity history, Invites and Log channels. Invites and
Log channels share one settings load and draft, but each tab's Save sends only
its own fields (invite names on Invites; routing, ignores and bots on Log
channels) on top of the saved settings, and the other tab's unsaved edits stay
in the draft; the heading says when the other tab has unsaved changes. Send
test is blocked only by Log channels edits, because a test posts the saved log
setup. The Invites log switch stays in Log channels. Known limit: an Invites
save can still be refused for a broken saved log channel, which is fixed on
Log channels.

D5: the Results & bonuses / Exports & history in-page tab bar is removed; the
sidebar has both. Results & bonuses ends with "Next: Exports & history" when the
viewer can open Exports.

D6 (Replacements tab) is rejected: the owner removed that tab on purpose.

D7: Integrations is renamed "Band monitor", moves to Admin and opens its one
section directly (no Back to an index of one); its heading uses the page
title, not the backend label. Permission is unchanged
(`server_tools`).

Status: frontend only, on a draft PR for review; no backend, schema, permission,
data or release change.

## Non-members can sign in (2026-11-13, prompt 238)

Ruggie: "Lets make it where anyone can login, but if they're not in the server
they can't sign up basically." D1–D3 accepted in thread "Let non-members sign in
to dashboard".

D1: sign-in no longer needs the Warriors United server. A CWL signup save checks
membership live with Discord each time; `/auth/me` adds `server_member` with a
60-second cache. Withdraw stays allowed.

D2: non-members keep Home, Tasks (their clans and wars), their accounts,
signups and assignments, push reminders and problem reports. Staff pages are
unchanged.

D3: the Signups register flow shows "Join the Warriors United Discord server to
sign up." and a "Join server" link to the permanent invite. Continue and Sign up
are disabled.

D4 (from the independent review, accepted by Ruggie): Base bank stays
members-only and shows the same kind of join line.

Details: `docs/dashboard-sign-in.md`. Status: built by Shaka on Ruggie's
instruction ("you build and release fully"); backend and frontend release, no
schema change.

## UI audit Phase 5: tokens and type (2026-11-13)

Visual-only pass over every stylesheet in `web/cwl/src`, built by Shaka with
six parallel workers. No markup, text, request or permission change.

- Colors use `--wu-*` tokens by role. A hex value stays only with a
  `/* keep: reason */` comment: shadows and scrims, Discord preview mimicry,
  art gradients, the selection surface `--roster-selection-surface`, and two
  values pinned by tests (`.primary` gold in `style.css`,
  `--roster-card-text-danger`). Gold is normal emphasis, red only errors,
  green only success; warning dots use `--wu-warning`.
  Error red (owner decision 2026-11-13): `--wu-danger` #ff5c5c (text, 5.8:1
  on the error surface), `--wu-danger-surface` #2a1215, `--wu-danger-border`
  = brand red #e00010. Brand red is never used as text (3.5:1).
  Roster card red text (`--roster-danger`) stays #f19999 so it still reaches
  4.5:1 on the gold selection surface.
- Font weights are only 400/600/700 (`--wu-weight-*`). Font sizes use the
  12–32px scale (`--wu-text-*`), nearest value, ties round up, never below
  12px. `DiscordPreview.css` keeps Discord's own sizes.
- New radius tokens in `tokens.css`: `--wu-radius-xs/sm/md/lg/pill` =
  4/8/12/16/999px. `--roster-radius-*` now point at them.
- Breakpoints: a rule moves to 480/650/900 (max) or 481/651/901 (min) only
  when the move is 60px or less. Larger moves (wide layouts at 1000–1200px,
  tiny-phone rules at 320–400px, the 760px Strikes phone rules) keep their
  width because moving them changed layouts at real widths. A rule tied to a
  TSX `matchMedia` keeps that width (680, 720, 760, 767/768, 800, and the 700
  rules beside SearchPicker); min 900 rules moved to 901 to line up with the
  sidebar's `matchMedia` at 900.
- Touch: `:where()` rules in `style.css` add `touch-action: manipulation` and
  a transparent `-webkit-tap-highlight-color` to controls (zero specificity).
  Nested `strong`/`b` stay at 700 (the browser's `bolder` gave 900 inside a
  bold parent). 44px minimum height added to the Tasks sort
  select, the Staff overview Pause label and the Seasons "Direct signup link".

Status: frontend only, draft PR for review; no backend, schema, permission,
data or release change.

## UI audit Phase 6: code health (2026-11-13)

Pure refactor, no rendered change (pixel comparison of 33 pages at 360 and
1440 against main: only random error reference ids differ).

- `App.tsx` signup view moved to `SignupPage.tsx` (rendering only).
- `StrikesWorkspace.tsx` split into `web/cwl/src/strikes/` (types, format,
  panels, tabs, and the hooks `useStrikeImport`, `useWarSearch`,
  `useLeaveApproval`).
- `ReminderWorkspace.tsx` split into `web/cwl/src/reminders/`.
- `ServerManagement.tsx` split into `managementRequests.ts`,
  `ManagementFieldInput.tsx`, `useManagementConfirmation.ts` and the
  `Management*` panels; parent hook order is unchanged for the index-mocked
  preview test. `activity/EventsWorkspace.tsx` reformatted.

Status: frontend only, draft PR for review.

## Decisions — UI audit 2 (2026-11-13)

Ruggie's decisions, taken in thread:

1. Dashboard success colour stays `--wu-success: #00d659`.
2. FWA tools "War weights" is renamed "TH weight ranges". Text only
   (`cwl_web/manage_operations.py`, `cwl_web/server_management.py`); no key,
   route, data or schema change.
3. Sidebar items and in-page "Open …" navigation are real `<a href>` links.
   Plain select uses the History API router; modified clicks use the browser.
4. Strikes page phone filter selects stay. Tabs stay Accounts / Leave /
   Settings; no Replacements tab.

Phases (each its own branch and draft PR): #352 A, #355 B, #354 C, #357 D,
#356 E, #353 F1; F2 adds URL state for page tabs and filters, LoadError for the
remaining channel retries, human-readable App.tsx and DiscordPreview source, and
the shared rules in `docs/roster-ui-patterns.md`. Frontend only, except decision 2.

## Backend audit 239 A2/D9 local tables, November 30, 2026

Ruggie approved the local session and push-claim design and its three remaining
choices. Logout revokes the local session first, then performs requested durable
subscription cleanup and local claim cleanup, with an explicit partial-failure
error. Release uses two PRs in order, with verified compatibility code live before
the one-time migration. Missing or invalid local storage after completion stops
startup pending verified local restore. The independent local completion receipt
preserves that expectation across an old Mongo restore.

Part 1 implements compatibility with completed local storage and moves zero rows.
Other dashboard tables remain durable. Part 2 implements the startup row move,
exact source-field verification and local marker/receipt commit before legacy-table
removal. Repeated startup and old Mongo restores never re-import completed rows.
Full local validation runs at open/backup; per-operation checks read only the marker.
Ruggie supplied `release 290 part 2` on December 1, 2026 (Shaka 1486); release
remains gated on full-head Shaka approval and verified backups/counts. Status:
Part 2 implementation prepared for independent review; no production action in
this implementation batch. Later E/L unchanged.

290 Part 1 review corrections (Shaka 1433): partial logout uses JSON 503 with a
`signed_out: true` marker, clears the cookie and reuses signed-out browser cleanup
while showing the notification cleanup message. A process-local subscription
generation captured inside the serialized writer rejects stale claim and expired
send cleanup after deletion/recreation, including identical same-second rows.
Before Part 2 READY, verify that the scheduled backup job runs the updated root
checkout script at the merged revision. Existing systemd configuration stays in
place.

## Backend audit239 Part M — background observation (2026-11-17)

Decisions D15/D16 and Shaka1075: named jobs retain successful completion times in
process memory, report one warning after three unsuccessful intervals and one
recovery message, and log bounded error signatures with stack frames and
redacted exception values. War scans retain immediate-first/completion-plus-60s
scheduling. CWL observes each existing 10s APS-owned in-flight roster iteration;
the 1s management fast poll, shared lock, claims and uncertain-delivery rules stay
unchanged. The 11 bare catches use expected operation-specific error families;
cancellation propagates and unexpected errors remain visible.

Status: implementation candidate for isolated validation and independent review;
no release or live delivery proof. See `background-jobs.md` for scope and limits.
Later: expose job health through an explicitly designed public health surface;
no endpoint, Mongo heartbeat, cross-process transport or moderation-health reuse
is included in this batch.

## Phone layout — Build roster and Clan weights (255, 2026-11-20)

Ruggie approved D1–D6 through Shaka1228. Frontend only; no backend, endpoint,
schema/data or permission change. D1 shows a short current-sort action in the
phone matching/selected line and preserves the existing Sort panel/state/focus
contract. Season values stay on one line; pool buttons share available toolbar
width with 44px minimums.

D2 moves Find any player into a title-row search icon and guarded ActionPanel,
including target-only link prefill, unsaved Discard/Keep editing, busy-save close
blocking and the combined page guard. D3 adds no row search. D4 uses segmented
All/Missing/Check plus the Next missing icon. D5 uses the shared War menu through
the same unsaved guard and selected-war/draft/filter setters. D6 puts the intro
and verbose clan/import details in help, keeps one muted Saved date/name line,
and puts the checked time in title-row RefreshControl. Errors, notices, outside-
family guidance and previous-war/loading notes remain visible. Save/revision
paths and sticky save behavior are unchanged.

Status: scoped implementation and focused verification in progress; not READY.
Before evidence is frozen from clean e79: ten canonical scenes, including six
corrected weight-fixture scenes where actual revision0 rows show Missing2. The
old six weight originals remain historical: their revision1 nulls represented
saved N/A and correctly showed Missing0 despite incorrect initial metadata.
Four roster originals are reused. All original bytes and closure records remain.
The accepted finite after review has fifteen scenes at320/360/1440, with one
consolidated fix/confirmation at most. Baseline first account is507.1875px
ungrouped and600.1875px grouped at360; first weight row is973.15625px.
Actual after geometry and final checks/limits will be recorded before READY.
No production/physical phone/AT or live Discord/provider claim is made here.
Existing Later items and previous decisions are unchanged.

255 first after review retained all 15 original cells: desktop rosters and all
Help scenes passed; phone roster toolbar/density failed, and two guard assertions
failed without pre/post value diagnostics (cause unresolved). The one consolidated
correction uses an explicit flexible pool basis/320gap budget, compact count-line
controls and existing phone Discord group header without hiding its name/DM/count.
No product guard changes follow from the unproven guard failures. The single
confirmation records the same tagged row’s numeric draft before and after Keep
editing, following normal focus settling; it must still fail on any changed draft.
Final density and guard acceptance await that confirmation. All initial source,
images, statuses and logs remain historical evidence, including the 70 focused and
2,872 full checks on the preceding freeze.

## List toolbar rollout — B-6 amendment (258, 2026-11-20)

Ruggie accepted R1–R4 through Shaka1239/1240 (`next and approve`); 257 is unused
and superseded by prompt258. Build only is authorized. Merge and release require
a later current-head Shaka approval and Ruggie's `release 258` words.

- R1 amends B-6 with pattern D: segmented list scope, Filters and optional Sort in
  the shared `ListToolbar`, reused by Build roster, Results, Strikes, Members,
  Declaration check and Tickets. Results pool tabs still switch whole content;
  its Hosting clan control stays. Build roster's existing row remains the visual
  and behavior reference.
- R2 reopens Prompt226 D3/D4: Membership, Clan and Town Hall move into the first
  Strikes Filters group. Options, counts, legacy multi-value labels, Find slots
  placement/results and search/history contracts remain. Clear and Reset include
  Clan and Town Hall.
- R3 makes Current members the Membership default. Absent `left` means current;
  explicit `left=all` includes current and recent leavers; `left=left`/`left=1`
  retain leavers. Old shared links and restored saved queries without `left`
  therefore change to current members only.
- R4 applies that default to every view, Replacements included. The 48-hour Left
  clan rows appear only after selecting Current and recent leavers or Left.

Members retains status pills and active chips; its roles/bots/selected-only
filters use ActionPanel and Name/Time zone uses SortTrigger. Declaration keeps
Main/Lazy ready counts, checking progress and unsaved ping-channel confirmation;
Not ready only and the Lazy not-on-roster control live in Filters. Tickets uses
All/Main/FWA scope with the existing `type` URL key; Open remains the status
default, Filters includes status/flag/dates/UTC hint, and the summary names status.
No new request body, backend, permission, schema or data write is included.

Status: scoped frontend implementation and isolated verification in progress;
not READY. The clean50e source snapshot is retained for before/after review.
Required review uses local declaration125/members fixtures, all six affected
surfaces at360x800/1440x1000 and open Filters panels at360x800, plus320/390 reflow.
Browser evidence is in-app only (Shaka fallback if needed), with no headless258,
real-phone, full assistive-technology or live Discord/provider proof inferred.

Later: sort on Declaration check; sort on Tickets (backend). Missing weights
and Return reminders toolbar work is implemented by batch 262 below. Other Later work remains unchanged.

## Signup reminders S1–S7 — 2026-11-20 (batch 260)

Status: implemented for isolated review; not merged or released by this record.
S1 merges Overview/Messages into a message list and editor using the merged B-6
ListToolbar. S2 resets scope to All on mount and opens the sole error pool, otherwise
Main. S3 uses All messages/Main CWL/Lazy CWL labels with phone extras visually hidden.
S4 records Ruggie's revision: “Nothing says they need editing really, we edit them
when we want to change them. BUT the error thing you show looks good.” Only send
errors have red marks; there is no needs-editing/difference state, amber, or header
count. Off/Unsaved are grey. Has error/Off filters preserve hidden draft edits.
S5 uses Messages/Schedule/History and read-only send times. S6 uses whole rows,
phone Back/Previous/Next and a desktop list/editor split, with explicit global and
per-pool switches. S7 compacts status, moves Refresh to the toolbar, hides Pause
when Off, explains its dirty restriction, removes repeated notes and raw role-ID
editing, and limits the save bar to unsaved work/save errors. Existing confirmed
Save/Pause bodies, generation, acting and dirty guards stay intact.

Verification status and actual frontend/checker/mutation/native results belong to
the review artifact; a mocked fixture is not proof of live Discord delivery.

Later: backend “bot” wording in reminder responses (`sync_note`); tab/pool/message
in the URL; rendered title line for custom emoji tokens in the Title field.

## Toolbar follow-up — 2026-11-20 (batch 262)

Ruggie at 21:57 UTC requested matching Build roster styling for Compare clans and
Hosting clans, and asked why signup counts differed. At 22:01 UTC he approved:
“I want the signup button same place like the accounts and signups page, that
looks really clean.” Add signup therefore occupies the end of the one-row toolbar
on every Build roster tab, once per page and with the existing permission rules.

The header now names the selected pool: `147 Lazy signups · 1 unplaced · 15 no
weight (all pools)`; All retains `170 signups · …`. The underlying counts do not
change. Compare/Hosting use segmented Main/Lazy, Missing weights uses local
All/Main/Lazy and sort, Results/Bonus retire underline Main/Lazy, and Return
reminders adopts pattern D with a Status panel. The member Sign up form is unchanged.

Status: implemented for isolated review; check and native evidence are recorded
in the short batch report. No merge, release or live delivery is asserted here.
Existing request bodies, pool discard guards, comparison swipe/rail behavior,
permission checks and URL contracts remain in scope for regression verification.

### 268 — warning fill and one success message

Ruggie requested removing the olive panels and duplicate Warrior Desk save/post
acknowledgements on 2026-11-21. Both display changes were accepted; the optional
Ticket settings hint response field was explicitly approved at 15:51 UTC. Advisory
Main/FWA/Desk copy is a hint; true warnings stay warnings. Shared warning fill now
uses the dark surface, with the owner-confirmed 3px edge (1307 overrides the prompt's
doc-only 4px typo). Success appears once. No schema, policy or request-body change.
Source implementation is pending review/release; Shaka 1308 accepts the owner's
phone screenshots as BEFORE and one reduced AFTER pass. Unused roster selection
fill remains for later cleanup; moderation source is protected in this batch.

## Decisions — Season lifecycle (2026-11-22)

Status: Season lifecycle 274 implementation for review; not released.

**D1 — Seasons page layout (step list replaced by January warnings, approved 2026-12-29).** One main card for the member season (the season in `member_season`), always,
whatever any menu selects. It shows the lifecycle steps in order: Shown to members → Signups open →
Signups closed → Published → Locked. Mark done / current / not reached. One gold primary button for the next
step. No season menu at the top of this page.

**D2 — Open / Close signups.** The main card's next-step button is "Open signups" or "Close signups" when that is
the next step. If the member season is not shown to members, the button is "Show and open signups". Reuse
`useSignupAction` / `signupPlan` / `applySignupPlan` and the existing confirm dialog — no new write path, same
revision checks (`expected_signup_open`, member-season revision). Keep the Build roster sliders icon as a
second path with the same dialog. Remove the dead `!onClans` condition so the control is no longer hidden.

**D3 — Finish becomes Start.** Rename "Finish <member month>" to "Start <next month>" (e.g. "Start January 2027").
One line under it: "Members see January 2027. December stays saved." It sits in a "Next month" section. It is the
gold primary only when the member season's roster is published (all pools that have signups); before that it is a
secondary button. The confirm dialog keeps the "Open January 2027 signups now" checkbox.

**D4 — Signup-open reminder while the season is closed (backend; Ruggie approved this backend change).**
Before the campaign's `signup` message delivers, read the member season. If `signup_open` is false or the season
is not `draft`:

- Do not post the message. Record a durable "held: signups closed" status for that occurrence (visible in the
  Signup Reminders schedule/history and the reminder status API).
- Alert staff once per held occurrence. Use an existing staff alert destination for CWL reminders if one exists.
  If none exists, show the alert on the dashboard only (Seasons card + Signup Reminders) and post a QUESTION
  entry naming the gap. Do not invent a channel.
- When staff open signups for that season, deliver the held message once, through the existing claim /
  receipt path (no duplicate if Discord may already have accepted it; never auto-retry an uncertain send).
- Never open signups automatically. Never write `signup_open` from the worker.
- Only the `signup` message is gated. Reminders 1–N and closing messages are unchanged.
- Seasons main card warns while a held or upcoming signup message exists and signups are closed:
  "Signups open message at <local time> will wait. Signups are closed." Use the reminder status the dashboard
  already reads (`manage_reminders` response); extend that response only as needed for this.
  Hook point to inspect first: `extensions/tasks/cwl_reminder.py` (`_deliver_campaign_message`,
  `_sequence_delivery_blocked`, claim/receipt helpers), `cwl_web/manage_reminders.py`.

**D5 — Home when signups are closed.** In My accounts, when `memberSignupsOpen(season)` is false: hide the
checkboxes, "Select accounts not signed up", Clear, and the Main/Lazy buttons. Show one line at the top:
"Signups are closed." Add "Opens <local date, time>" only when a future signup-open time is known from data the
page already has (do not add a new fetch for it). Accounts, saved signups and clan assignments stay visible.

**D6 — Lock is automatic.** "Start <next month>" also locks the old member month (existing
`PATCH /seasons/{id}` `{status: "archived"}`) as the last step of `finishMonth`, after create → show → optional
open succeed. Remove the separate "Lock <month>" button. Older seasons become a short read-only list under the
main card (month + Locked / Not locked). Before Start, if the old month's results or bonuses are not finished,
the dialog lists them, says "Finish these first", and the confirm button is disabled. Use status the frontend
already receives (e.g. the bonus workspace "waiting" state). **If no existing endpoint reports that status, STOP
and post BLOCKED — a new endpoint needs Ruggie's approval.** Partial-failure reporting keeps the current
"Done: … Not done: …" pattern, now including the lock step.

**D6 amendment (2026-12-22, Ruggie).** Only unfinished results block Start. Unrecorded bonuses show as a
"Bonuses not recorded" warning in the Start dialog and do not disable it. Reason: the shared Lazy bonus post
(`lazy_bonus_announcement`) writes no per-draw delivery, so Lazy draws stay "approved", and Main awards made
in game leave no draw. Both blocked "Start January 2027" although December bonuses were done.

**D4 amendment (2026-12-22, Ruggie, PR 548).** The signup-open message in campaign month X is for the
member season of month X+1. The gate compared X with the member month, so the Dec 22 January post waited
until Ruggie approved "The bot posts it" and the fix released it (Main 14:13:16, Lazy 14:13:39 UTC). Also:
the shared Lazy bonus post marks each named clan `sent`; Start readiness reads
`/publication?images=0` (skips a ~6 s Mongo read); after Start, staff pages move to the new month.

**D7 — Closed card style.** The Sign up page "Signups closed" card uses the shared `.card` (same as other
dashboard cards) with a gold title. Remove the grey raised surface, muted border and the olive left edge (trace
which rule draws it, including tour/`data-tour-target` styles). The D5 "Signups are closed" line on Home uses the
same style. Show any removal of gold in the report (none expected).

**D8 — Sign up account order.** On the Sign up page account list (`visibleAccounts` / `matchingAccounts`, built
from `unsignedAccounts` in `signup.ts`, used in `App.tsx` ~590), sort by Town Hall high → low, then name
(case-insensitive), accounts with no Town Hall last. Search and "Select all matching" keep this order. Sort in one
shared helper; do not change the API order elsewhere.

**D9 — Show more instead of pages.** On the Sign up page account list, remove "Previous accounts" / "Next accounts"
/ "Page N of M". Show the first 10. One button under the list: "Show 10 more · N remaining"; when fewer than 10
remain it reads "Show N more"; it goes away when all show. Search, pool change or account refresh reset to the
first 10. Selections (including ones not yet shown) stay, and "Selections across all pages" becomes
"Selections across the full list". After a press, focus moves to the first newly shown account. Reuse the pattern in
`BonusAccountList.tsx` ("Show 20 more · N remaining").

**D10 — Every page opens on the newest season.** Ruggie: "All pages that use seasons should open on newest season".
Cause: `monthSeasons` and `defaultStaffSeason` (`web/cwl/src/seasonLabels.ts`) sort by `seasonCycle`, which reads only
`cwl_month` or a `YYYY-MM` label. Production season 5 is labelled "December 2026" with no `cwl_month`, so it sorts
last and the default picks November. Fix:

- Sort with `seasonMonth` (which also parses "<Month name> YYYY"), newest first, ties by higher id. Seasons with no
  month go last.
- `defaultStaffSeason` returns the newest season by that order, skipping `history_only`. Use it on every page that
  has a Season menu or a default season (Build roster, Seasons older list, Results/bonus, Exports, Announcements,
  Participation, and any other caller of `defaultStaffSeason` / `monthSeasons`; scout them all).
- A season the user selects stays selected until reload; a deep link with `?season=` still wins.
- Tests: "December 2026" (no cwl_month) sorts above "2026-11"-bound November and is the default; history_only skipped;
  manual selection kept; deep link kept.

Implementation clarifications accepted by Shaka1343: only an explicit null member
pointer uses the newest non-history, non-archived month. A missing referenced ID
shows unavailable/Refresh without guessing; no eligible month keeps the existing
Create flow. The alert destination gap is accepted as dashboard only; no channel
or configuration is invented. Source tests and isolated fixture captures are
recorded in the review artifact; no live delivery or physical-device proof is
implied. Release status is updated only when this work actually ships.

D3 review clarification (Shaka1347): Start is gold when the member season has an
existing published version greater than zero; otherwise it is secondary. The
all-populated-pools-published refinement is not implemented because the existing
read has no per-pool publication coverage. There is no publication GET extension,
new endpoint, schema or additional publication policy; draft differences do not
by themselves unpublish the member roster.

Accepted review limits (Shaka1348): Start uses a fresh member-season read before
locking; the read and archive PATCH are not atomic, so two staff acting in the
same seconds can still archive the current member season. No backend archive
policy or endpoint was extended. Unknowable prior lifecycle steps say “Not
recorded”; known completed, current and future steps retain Done, Current and Not
reached. An unfinished Start retains only its explicit operation context in this
tab, scoped to the signed-in staff member, and offers a confirmed Retry Start;
refresh does not silently advance to another month or automatically retry a write.

D10 changes Season menus and defaults only. Existing date-range exports still
require a backend-resolved CWL month or ISO month label; the English month-name
default does not add date-range export availability.

## Auto-place member groups (2026-11-28)

D1: Member grouping takes priority over even counts and totals. Capacity and weight rules come first; Main and Lazy stay separate.
D2: Existing assignments anchor the member, ordered by most locked accounts, then most assigned accounts, then normal clan order. Assigned accounts and held unassigned accounts never move.
D3: Prefer one clan that fits the whole group; otherwise place as many accounts as possible in the best clan and use as few other clans as possible.
D4: Balance remains unchanged.
D5: Grouping is always on, with no schema, endpoint, or apply-contract change.

Auto-preview adds `split: [{tag, reason}]`, sorted by tag; Balance returns an empty list. Reasons are `locked_split`, `weight_rule`, or `full`, in that priority. The exact per-account split rule marks every newly placed account whose member also occupies another clan in that pool, including accounts in the first clan. Placements and apply payloads remain unchanged.

Validation scope: isolated backend grouping, anchors, capacity/weight splits, existing locks, pools, determinism, preview/apply revision checks and undo; frontend split labels and Build roster help. Narrow/wide fixture review and full regression evidence are recorded in the batch review artifact. No live notification delivery is tested.

## Assign panel weight ranges (2026-11-30)

D1: Each hosting clan card in Assign selected accounts shows "Range: <min>–<max>" (or "Any weight") first on the meta line. Ranges come from the season lineup rules Auto-place uses.
D2: The intro line shows the selected weight: one account "Assign <name> · 176k", several "Assign N accounts · <low>–<high>", plus "· N no weight".
D3: An amber "Outside weight range" / "N of M outside range" tag marks clans whose range excludes incoming selected accounts. Manual assignment stays allowed. Clan order does not change.
Fix: Assign panel warnings use the amber warning token, not gold.
Later: sort fitting clans first; confirm step for out-of-range manual assignment.

## Strikes full-card press correction (298)

Shaka1453: a tap near the bottom of a Strikes account card must open that account;
the centre must keep working, and other press styles must stay unchanged. The
card-only name overlay now opts out of the global active scale. No other product
logic, routing, permissions, persistence or press rule changes.

Review uses the actual App with isolated synthetic APIs at 360×800 and
1440×1000, including exact account routes and Back/Forward. The strikes-ux
fixture has an explicit actual-App mode; other preview consumers retain their
original mode. The preserved phone-detail density gate is reported separately
if it fails; this correction does not waive or change that requirement.
Implementation is frontend-only and pending review; no live-provider or
physical-device claim.

## Shared Replacements filters (2026-12-01)

D1. Find slots and the Accounts table share Town Hall and Clans filters. Find
slots supports multiple Town Halls and searches FWA clans. Legacy slot filter
links load into the shared filters.

D2. Filters in every Accounts view apply immediately. Weight filters apply
about 300 ms after typing stops and reject invalid input. Clear applies
immediately. Done closes the panel, and the matching account count stays live.

D3. The read-only Replacements endpoint accepts repeated Town Halls in slot
and browse modes. The response retains the first Town Hall for existing
callers and exposes the sorted distinct selection.

Later. A More filters disclosure on phones and counts scoped to other filters.

## FWA points settings (2026-12-01, batch 307)

D1. Show the saved monitoring status and one confirmed Pause or Resume action.

D2. Open Settings by default. The Clans tab remembers its selection in the
URL and loads results only while open. Individual failed results stay visible
as unavailable, and each clan row still opens its existing record.

D3. Give FWA points a dedicated page using the shared header, buttons, status
pill and section tabs. Keep the existing shared Manage header actions.

D4. Put Auto-post war plans and its Save and Cancel controls in one settings
card. Show Save and Cancel when there are edits and retain the closed History
disclosure and revision checks.

D5. Watch only family FWA clans. Leave old extra-clan values in MongoDB
untouched, mark them as removed in history, and prevent their restoration.
Removed Discord controls are read-only replies. Automatic war-plan delivery
keeps its existing behavior for eligible FWA clans.

D6. Use the title **FWA points** and explain that it watches every family
FWA clan. The empty Clans tab links staff to Family clans.

Later. Manage header Back/Refresh buttons to shared Button (all Manage pages).

## Declaration check loading and spin status (2026-12-02, batch 314)

D1. Use the lightweight background roster read on page open, season change,
Refresh and the existing periodic check. During the existing 60-second
location follow-up window, reload only Arrival Check. Reload the full
snapshot if the roster source or publication version changes.

D2. Show one spin status and check age per hosting clan at the top of each
pool. Keep checking, unavailable and Refresh to confirm states. Selecting
a status opens that clan’s existing player details.

D3. Show CWL started or CWL ended when the saved participation observation
has a started or ended state. Shade that clan’s status and details, leave
player rows and ping tools available, and exclude it from readiness and
away-player tallies. The Arrival Check field comes from the existing saved
participation sync and adds no live provider call.

Resolved by 407A. Declaration pings exclude clans whose saved CWL state shows
they have started.

## Declaration check one section per clan (2026-12-02, batch 315)

D1. Count Low TH and other fillers once by player tag. Put one fillers count
and any not-on-roster count on the clan row, with zero parts hidden.

D2. Ready requires a fresh in-clan check for every rostered account and at
least the configured 15 or 30 in-clan players. Needs uses the larger of the
rostered missing count and the capacity shortfall. Keep checking, unavailable
and refresh-to-confirm states. Started and ended shading takes precedence.

D3. Show one row per hosting clan with its status and check age. Keep pool
tabs as the readiness totals. Sort most missing first, then by name, with
ready and started clans last. Order refreshes on full reads and pool changes.

D4. Use neutral cards with green Ready and red Needs status text and edge.
Use the existing muted surface for started or ended clans. Keep title and
link gold and reserve red player edges for missing rostered accounts.

D5. Show missing rostered players and Copy mentions first, then fillers,
players not on the roster, and a closed in-clan list. Keep existing mark and
Undo behavior, with focus retained or the movement announced.

### Didn't join mark (2026-12-02)

Staff can mark an account as Didn't join for one season from the Declaration
check player row or profile popup. Marked accounts leave the missing list and
declaration pings. Ready skips the per-account in-clan check for those accounts
and still requires the clan's 15 or 30 players. The clan card lists marked
accounts under a closed Didn't join section.

This mark does not affect bonuses, raffles, infractions, participation results
or strikes. Saving it leaves the roster revision and publication unchanged.
The additive SQLite migration creates `declaration_absence_marks` and its audit
table. Existing tables and rows require no backfill.

## FWA home roster snapshot (2026-12-02)

D1. Save each FWA clan's full Clash member list with player tag, name, Town
Hall and clan role. Resolve Discord links when staff view the snapshot.

D2. The first season publish requests one snapshot in the publication
transaction. A dashboard background job collects it without delaying the
publish response. The request survives a restart. The job retries for up to
six hours, and the season shows staff when the snapshot was saved or failed.
Later publishes and withdrawals leave the snapshot in place.

D3. Keep every player returned by the home clan read. Add a player from that
clan's latest regular war that started preparation before publish only if the
player is in a family CWL clan or a host in the season’s Main or Lazy lineup
when the snapshot runs. The host can be absent from the family directory.
Label the sources “In clan at publish” and “In last war only”.

D4. Staff see the “Come home” card above the settings on the existing FWA clan
Details tab when the current or latest season has a snapshot. Once saved, it
lists players who are away, their current family clan and their link status.
Show up to five players first and keep the rest behind “Show all”. Copy
mentions for uniquely linked players to the clipboard.

The dashboard SQLite store owns the snapshot and its player records through
`utils/home_roster_snapshots.py`. The December 2026 backfill uses the regular
war preparation cutoff at 2026-12-02 00:00 UTC. D6 keeps every member of each
FWA clan’s retained war roster through the explicit `--all-war-players`
flag. The normal CWL membership rule still applies to future publish
snapshots. The one-time production backfill belongs to the separate batch
317 release window after backup and counts. See
[Home roster snapshots](home-roster-snapshots.md) for the job and CLI.

### D8 — Publish fills FWA return lists (2026-12-03)

Ruggie approved filling Return reminders saved lists after the first-publish
home snapshot is saved. The background fill creates disabled missing lists or
adds missing home players to active FWA lists, preserving schedules and Main
lists. Durable per-clan receipts and six-hour retry backoff resume after restart.
Release remains with Shaka after review.

Later. Staff Save/Replace union with home snapshot (needs a cross-process fence)

### Page header and toolbar rules — 2026-12-14 (337)

- D10 — Existing live reads use the shared Updated time and icon Refresh in the page header. The control retains the read's busy state, error recovery and discard confirmation. Completion times follow successful reads.
- D11 — Page titles use the existing question-mark help trigger and side panel. New page help uses three short labelled lines and returns focus to its trigger when closed.
- D12 — Existing list searches are the first toolbar item, use the free desktop width and occupy the first row at 650 px or less. They retain their accessible name, placeholder and query behavior.
- Status — Implemented for independent review. Release remains held for an owner approval naming batch 337.
- Scope — Frontend presentation and these design documents. Strikes and My strikes follow batch 336. The protected moderation settings source remains outside this batch.

## CWL quiet period (341, 2026-12-15)

- D1. Detect the end of CWL from saved official API group observations for the
  selected season's resolved CWL month. The seasons response returns
  `cwl_ended: true` when signups are closed and at least one observation
  exists for that season and month, with every state equal to `ENDED`
  case-insensitively. The seasons read stays within its existing transaction.
  A missing field is treated as false by the member pages.
- D2. Home replaces the signup summary with the existing next-step card during
  the quiet period. The card reads “<Month> CWL ended” and “Next signups open
  during Clan Games.” It has no action or signup account list. My accounts
  retains its closed-season view.
- D3. Sign up, My signups and My clan assignments show the same heading and line.
  Saved signups, published assignments and joining instructions remain available
  as history. Closed signups remain read-only. When staff start the next
  member season, its current state controls the member pages again.

Status. Approved for implementation. Release follows Shaka's exact-head review.

### Later

- Show the next signup date in the quiet-period line if the campaign schedule
  has it (not decided).

### CWL strikes and missed declarations (2026-12-22)

D1. Record missed League Declarations permanently. Main Missed attack and Lazy Missed sync and Lingering use the regular strike ledger with a CWL label.
D2. CWL strikes expire after 60 days and follow the regular four-strike limit, removal, streak clearing and retention rules.
D3. Show the active missed declaration count and months on future rosters.
D4. The roster warns only. Signup and Auto plan behavior stay the same.
D5. Save eligible missed attacks and declarations automatically. Use the existing staff Save for Lazy flags. Removal requires a reason and preserves history.
D6. Show Missed sync and Lingering for FWA members on the cycle's Return reminders list, with the recorded return status.
D7. Records belong to the player tag.
D8. Record one strike for each qualifying Main CWL war with zero attacks by a player in its lineup. Lazy CWL attacks stay history.
D9. Show the results in Strikes account Details, Build roster and roster Details, and My strikes.

Status: Batch 380 implementation. The release applies prospectively. There is
no import, backfill, or rewrite of prior records. Production activation is
subject to owner authorization for the new declaration table.

#### Later

- Ledger-only retry for a flag strike that failed before the draw was saved.

## CWL capture carries forward (2026-12-22)

- A new season copies CWL capture On/Off from the newest non-history season.
  The copy uses the new season's own CWL month (from its label) and status "never".
- Off carries forward as Off. History months never copy.
- No backfill: seasons created before this change keep their saved setting.
- Settings shows "New months keep this setting." under the capture switch.

## Hosting clan setup and archive fixes (385, approved 2026-12-28)

Ruggie selected “Fixes and one-step setup” for Hosting clans. New hosting clans set Pool, Clan size and optional weights in the Add panel using the same fields and validation as the existing settings editor. Explicit Add clan sends the existing add POST, refreshes the roster, then saves rules with the fresh revision. A failed rules save preserves the fields, reports partial success and retries only the rules save after a fresh read. Unconfirmed add responses require a read before continuing. Unresolved add attempts stay in memory for the signed-in app session through panel and route changes; sign-out, account changes and a full page reload end that memory. Fresh roster and directory reads remain the recovery boundary after a full reload because the existing add endpoint has no durable request identity. Concurrent rules changes require review.

Shaka clarified the returning-clan contract in handoff 1927. Existing APIs omit archived, empty clans' saved seasonal rules before an add. Returning clans and unknown directory state use an explicit Add clan first, then reveal saved settings. Save settings stays disabled until saved values change, or until a clan without saved rules has Pool and Clan size. Closing after the add keeps saved rules and opens the clan's saved pool with its row highlighted. This staged returning flow is the approved difference from one-step setup. Existing Add grantees without permission to save rules retain Add without setup fields.

Archive requires 0 assigned players and explains blocked assignments. Archive feedback returns focus to Hosting clans. An archived, Awaiting or removed editor no longer keeps Add disabled. Hosting list, clan-card and Assign capacity bars use the same state tokens. Signup, assignment and lock counts stay outside this workflow's writes. The existing POST's global directory update and other-season revision changes remain the backend contract.

Implementation and isolated fixture review are in progress. No release is recorded by this development decision.

Later: Return a season's saved rules for archived clans before the add, for one-step setup of returning clans (backend).

### Hosting clan retry review (385, Shaka 1929, 2026-12-28)

A successful check that finds no active host clears the pending add and preserves the selected clan and typed settings. Staff explicitly select Add clan to try the upsert again. Failed checks retain uncertainty. A confirmed add whose host was archived elsewhere returns to selection without a rules PATCH. Pending attempts belong only to their selected clan, so staff can close the panel and add a different clan.

The Add panel waits for the hosting-directory read before enabling Add clan. A failed directory read uses “Add it to see its saved settings.” Known returning clans retain “Hosted before.” Assigned-player guidance uses singular wording for one player in both archive and pool-change controls.

Shaka 1930: API status 0 and request timeouts retain the uncertain add until a read confirms active, absent, or unavailable. A lost settings response is reconciled against fresh saved values before any explicit retry; committed matching settings are never replayed. The archive dialog omits the obsolete current-season assignment promise and retains the global/history explanation. A late directory result also blocks a selected ordinary active host while retained attempts remain recoverable.

### Hosting clan interaction review (385, Shaka 1934, 2026-12-28)

Selecting a clan collapses the choice list to its identity and a guarded Change action. Hosting feedback appears once immediately above the hosting list; closing an unfinished setup says to set its size and weights. Returning clans with unchanged saved rules have an enabled Done action that closes without PATCH; edits use Save settings. In-flight operations say Saving…. Lookup and restored settings focus the selected clan, and failed saves focus a single styled error with the matching recovery action. Ambiguous settings outcomes remain unconfirmed through failed reads. Assigned-player archive guidance is linked to the blocked control. Shared weight-layout and footer clearance follow the accompanying F13 change.

### Hosting clan follow-ups (387 first commit, Shaka 1939, 2026-12-28)

Closing or discarding a failed or uncertain add performs one read-only roster refresh before the panel closes. The result reports the clan as added with setup still needed, not added, or still unconfirmed; it never repeats the add or settings write. Failed reads retain the pending attempt for later confirmation. The panel uses its local discard guard for this read so a workspace discard remount cannot lose the outcome.

While a newly added row is highlighted, its single list-adjacent message stays visible below the shared top bar, including long lists. Change restores keyboard focus to the current family search or clan-tag field, and a successful Check add focuses the selected clan. Scope: frontend hosting follow-ups only; reminder setup is a separate subsequent commit. Required usability checks cover these isolated states at narrow and wide widths; no live provider or Discord requests are part of development verification.

## Build roster small fixes (390, approved December 28, 2026)

Build keeps Next to Finalize available and shows the unplaced count beside it. The
Finalize confirmation stays in place. Leaving a view clears account selection.
Unsaved signup, rules and weight edits still prompt before leaving a view, season
or page. Assign offers explicit Main-only and Lazy-only choices and lists the
accounts each choice would remove from the selection.

Full weight accepts the short and whole-number forms. Saved player values and
Hosting clan range limits display in thousands with a k suffix. Loot interpretation stays tied to the current entry mode. Missing
weights delays a clan-sort move until the current interaction is complete and
longer while typed changes are pending. A refused save preserves and refocuses the
input with the error reason. No-clan search, location status and spoken ages match
the other roster views.

The hosting flow distinguishes search, list and save outcomes. Enter runs the
clan-tag lookup, Archive explains why it is unavailable, and ambiguous reminder
saves reconcile with a fresh list read or show that the state is unconfirmed. A new Assign attempt clears the previous Undo. The result bar keeps the outcome
after Undo, including when Details has focus. A completed Undo leaves a
display-only outcome. Save conflicts explain that the roster
refreshed and invite a fresh review before saving.

Ruggie approved this Build header on December 29, 2026 at 00:40 UTC.
Part E of the second CWL-pages batch replaces the phone header and Roster tools
arrangement described here.
Needs attention shows the issue count, warning icon and open or closed arrow.
It is red when any issue is red and is hidden at zero. On phones it shares a row
and text size with Roster tools. The first account should start within the
360 × 800 screen. On desktop, counts and both statuses share the first line and
the buttons sit below. The signup status describes signup visibility. A
withdrawn roster reads “Roster hidden” beside its version and date.

The review also covers the Build, Finalize and Announce header order, mobile
workflow tabs, narrow Details navigation, wording and single Add signup close
control. Capacity colors belong to 385 and are checked for parity. The Auto-place
help and result copy describe the existing no-weight rules. Planner, provider and
storage behavior are outside this frontend batch.

### Shaka rework of the Build roster refinements (December 29, 2026)

The earlier Roster tools arrangement below is superseded by Part E.

The first status line keeps Review beside roster visibility when they fit.
Show signups to members and signup settings share the next phone line. Opening
Roster tools or Needs attention leaves both controls in place, with content
below. Announce places Refresh beside the season on phones when space permits.

The open Hosting editor shows the approved conflict text after a 409 and keeps
the typed settings for an explicit retry. The reminder-channel error keeps
its compact message layout. Saving ends when the settings save finishes, even
if the roster still needs to refresh.

Focusing Loot or Full weight selects the displayed text without switching to
raw units before typing. Confirmed Undo keeps focus in native Details, where
Escape closes Details and the result dismissal shares its row on phones.
The Main and Lazy buttons show how many accounts each choice removes. A
collapsed disclosure lists their names. Keeping one pool focuses clan search
and announces the remaining selection count.

In the December 29 follow-up, the clan editor keeps its settings-specific
conflict message. Other roster conflicts keep the server reason and explain
that the roster refreshed. A failed clan lookup announces the error and returns
focus to the Clan tag field. After an uncertain reminder switch, Checking…
stays visible until the fresh read resolves. Closing Details returns focus to
the account row when other accounts remain selected.

Full-weight guidance uses 155k. A missing clan size reads “Not set up”,
including in Needs attention. That count is announced only when it changes.
Finalize and Announcements put the season and Refresh on the same phone line
when they fit.

## Clear selection after a roster move (393, requested December 29, 2026)

Ruggie asked Main and Lazy switches to clear the accounts they move, matching
Assign. The batch applies the same rule to Balance and Auto-place. A successful
switch or Balance clears the accounts in its request. Auto-place clears the
accounts it placed. Other selections stay. A failed or unconfirmed write keeps
the selection. A signup switch uses the assignment result bar without Undo.
Changing the All, Main or Lazy view keeps the selection.


## January warnings (approved 2026-12-29)

### Part A — Role work

Seasons shows role-work health directly under its header to staff with Seasons
access. A paused recovery reads “CWL role updates are stopped” and offers Restart
role work. Missing contact for more than 120 seconds reads “CWL role updates are
not running”. Both explain that new signups do not get their role and that signups
are safe. The warning stays until a healthy read. Known waiting work counts the complete current queue across expiry and signup
stages, and is shown only above zero. A backup warning remains separate from a stopped worker.

Restart requires the revisions and member bases shown for both pools and the
normal settings permission and CSRF guards. One confirmed request clears the
pause, queues eligible add checks and records one audit row in the durable
transaction. The local recovery error clears in the writer's after-commit callback, including
when the HTTP request was cancelled after commit. A queued request cancelled
before its transaction starts keeps the pause. Saved roles, setting
revisions and next expiry stay. Existing cancel, removal and scan intents keep
their cursor, cutoff and request time; old leases return to pending with a new
generation. The existing overdue expiry scan still runs before add work.

Each member and pool needs a current add intent or a matching original creation
or pool-move audit event after the applicable removal cutoff. An ordinary edit
does not establish signup age. Restart preserves an existing job's requested time
and gives a new job its proof time. New audit-proven add checks use the canonical
signup job key, so a later cancellation supersedes them. An occupied canonical
receipt is retained separately with its intent, cursor, cutoff and request time. An overdue next expiry uses the latest due
time. Old signups receive no new add check. Missing evidence leaves out only the
extra check and returns counts by pool plus a distinct member total without member
IDs, while existing pending work remains. A member in both pools counts once in
the result sentence. The count-only result says “1 member was not checked. Check their
role in Discord.” or “2 members were not checked. Check their roles in Discord.”
The current Seasons role view has no member-name display.

Staff overview reads the same role-work state without a writer transaction,
returns it only to owners and staff with cwl_settings, and places a red warning
with Open Seasons at the top. Its existing refresh updates the warning. The
restart dialog guards a double selection, preserves role drafts, and reconciles
with a read after a conflict or unconfirmed reply before another attempt.

Part A implementation is for isolated review. It requires a dashboard backend
release and restart after the owner's release instruction. No live role change
is part of development validation.

### Part B — Seasons and Finalize

Part B replaces the Seasons historical step list with four independent facts.
Members uses the member-season pointer, Signups uses its open flag, Roster uses
the current publication, and Season uses its lock status. The publication fact
shows Checking… during its read and Unavailable after a failed read. It does not
infer past transitions. A hidden month whose signups are already open offers
Show to members through the existing visibility confirmation. If its deadline
has passed or its roster is published, it also retains one Close signups action.
Opening signups requires a confirmed publication fact. A shown published
season has no Open action; a hidden season retains Show and open signups even
when published. Pending publication remains Checking… when a separate bonus
readiness read fails. Signup actions have an 8px gap. When a hidden unpublished
season is overdue, Close signups keeps gold and Show to members is secondary.

Seasons retains Close signups after publication while signups are open. It
becomes secondary beside the gold Start next month action. An unlocked season
whose signup deadline has passed shows the local date and time beside Signup
deadline passed. The existing Close signups action appears once. Staff overview
shows the same deadline for the member season to staff with season settings
permission, using the existing guarded signup confirmation. The deadline action
rechecks that this is still the member season before opening confirmation and
before applying the confirmed close. Deadline warnings
appear as time passes, without closing signups automatically.

Finalize rereads signup state on Refresh and before opening the publish window.
Open signups are the first warning, with a Seasons destination for settings
staff. Known signup state stays visible while Refresh or the pre-publish read
runs. Without a known state, the row reads Checking signups… until completion.
A failed read shows Signup state unavailable and suppresses Checks clear.
Warning chips share dimensions and an 8px icon-to-copy gap. Wrapped text stays
beside the icon. The confirmation includes its warning list in the accessible
description through a shared-dialog opt-in. After closing signups, one status
notice persists on Seasons and outside the removed Staff overview warning.
The shared warning list continues with unplaced accounts, missing weights,
clans over their size and occupied clans under their size. Fillers occupy seats
for the under-size count. Empty and unset clans are excluded. Under-size warnings
open Compare in an affected pool. These warnings do not add a publication block.

The publish window repeats the same applicable warning values in the same
order. Its existing unplaced acknowledgement and draft revision guard still
apply. Part B uses existing read and confirmation paths for all mutations.
Implementation checks and isolated phone and desktop review are in progress;
this decision records the approved behavior, with release tracked separately.

### Refused saves (395C)

A refused Assign keeps its review, selected accounts and clan search. A conflict
reads the roster again and removes only accounts that are no longer present.
The reason and the request to review the changed roster appear in the panel
footer. A failed or lost assignment reply reads the saved roster before another
explicit attempt. A matching saved destination and lock close the review with
“Assignment already saved.” A failed check keeps assignment disabled until
“Check saved assignment” completes. This check performs a read only.
Pending outcomes stay in the signed-in actor's in-memory session, scoped by
season, through page and season changes and keyed roster remounts. Signing out
or changing the signed-in account replaces that session. A superseded read
retains the pending outcome. A rejected conflict stays rejected through failed
reads and cannot become an already-saved result from a later matching state.
A successful check in Details closes its nested Assign sheet to reveal the
saved result. A pending network save retains its in-flight fence across a
remount. The page waits for that request to settle before showing Check or
accepting another assignment; settlement never automatically repeats the save.

The Details confirm step for Main/Lazy switches, Remove signup and Unassign
shows the failure in its own alert and accepts a fresh explicit confirmation.
Its opt-in retry fence keeps double selection to one request and preserves the
shared dialog's default one-submit behavior. Permission expiry still closes
and clears; a Details conflict still refreshes and closes.

Build mutation errors use the fixed result bar with Close, one announcement
and selection-bar clearance. They replace earlier results and their Undo.
After a successful Unassign retry, retained Details focuses Change clan.
After Remove closes Details, an absent opener falls back to the roster list
heading; an available opener keeps the ordinary return behavior.
Initial and ordinary refresh load errors retain the page-level Retry flow.

Development checks cover the real Assign panel's retained search and footer
focus, revision conflicts, failed reconciliation reads, stored assignments with
lost replies, permission expiry and Details confirmation retries. Isolated
phone and desktop browser checks and the complete regression gates are
recorded in the review artifact before READY. No release is recorded here.

## CWL pages, second batch (approved 2026-12-29)

### Part D — Seasons and Signup reminders

The Start next month review shows each clan on its own line with the readiness
reason. During the read, it shows only “Checking results and bonuses…”. Results
and failed reads still block starting. Bonuses remain warnings. Each list
shows five entries before offering to expand, and titles stay above their
details on phone and desktop. An eight-pixel gap separates the result list’s
expansion control from the bonus warning. An empty review has no readiness
lists. Older seasons sit in a separate read-only card.
The next-month summary names which month members will see and which remains
saved. The alternate month entry is “Create a different month” with an example
derived from the newest month.

A hidden published season with open signups gives gold to Show to members
before the deadline. Once the deadline passes, Close signups takes gold even
with a published roster. The secondary action never shares that emphasis.
After a refresh, Seasons and Staff overview clear an earlier signup success
notice if it no longer describes the saved signup state.

Signup reminders sits immediately before Return reminders. Seasons retains
Next: Build roster. Signup reminders has no monthly next step. The default
message list follows the current month’s delivery order and keeps the signup
post first. Sent rows show the actual recorded time, or just Sent when history
does not supply one. Main and Lazy use one line only when their states and
minutes match. Held, failed, skipped, waiting and Check Discord retain their
own states. Manual rows say Not scheduled and sit with unused clean rows in
a closed group. Elapsed rows stay visible and say No send recorded. The Next
marker follows the selected pool before filters are applied. Returning from
the phone editor opens the group if needed and restores focus to the selected
row. Errors and per-message edits stay visible. Schedule plan edits leave
unused messages grouped. Name sort and pool filters remain available. Desktop selection
starts on the next message when one exists.

The schedule and its preview flag planned sends from midnight through 6:59 AM
in America/New_York, using its seasonal clock rules. The warning does not alter
a schedule or apply to sent occurrences. The schedule’s first night list
combines Main and Lazy at the same time while preview markers stay on each
applicable row. Discard changes restores last loaded settings locally through
confirmation, clears errors and preview, and focuses the active tab. Cancel
and Escape restore focus to the Discard changes button. It is unavailable during a save. Delivery history defaults to
this month’s signup and reminder results. Matching Main and Lazy outcomes in
the same minute combine. Show all includes roster posts, settings edits and
unknown events with their original text.

### Part E — Build roster

The phone keeps signup visibility, roster status and Review on one line when
space permits. Short visible labels retain their full accessible wording.
Long roster and retry states use a full-width row.
The signup action and settings share the first action row. Auto-place and
Needs attention share the second row. The account list bar keeps the
matching count, sort and Select together and shows the selected count only
when it is positive. At 360 × 800, the first account moves up at least 40 px
against the same 125-account fixture with no development banner.

Auto-place is a direct action with the same unplaced count as the header.
It remains subject to the existing permission and eligibility rules, uses
the same preview and Apply flow, and disappears at zero. If it had keyboard
focus when it disappears, focus returns to the page title. The former
Roster tools disclosure is removed. Unplaced and missing-weight filters
remain in Filters.

Needs attention counts the rows inside its disclosure. Multiple signup
changes contribute one row. Configured clans above capacity contribute an
aggregate row with the number of clans and excess players across all pools.
Compare clans keeps the current pool when it has an over-size clan and
otherwise opens an affected pool. Under-capacity clans still appear on
Finalize. A signup read error or shortage uses the red treatment. Needs
attention stays closed while reading and hides at zero rows. Its text and
actions use 14 px with 8 px between rows.

Missing clan size reads “Not set up” in Assign, Balance, Auto-place,
Compare, clan cards, destination options and the Finalize preview. These
locations omit the capacity denominator and progress bar. A missing size
has its own warning row on Build and Finalize and never contributes to
configured over, full or under counts. The Finalize preview shows a dash for
a missing clan. The planner keeps its existing limit of 50.

### Part F — Finalize and keyboard follow-up

First publish shows draft account totals by clan in Main and Lazy, plus
Unplaced. Expand a clan to read its players. The counts include every draft
account. A withdrawn roster without a current published version uses this
same summary. Later publications retain their change list and offer Show all
and Show fewer.

When a window or panel closes, return focus to its opener or the relevant
title if the opener disappeared. Show all and Load more focus the first new
row when focus is still on the control. Keep Escape available in Details
after its result bar appears. Keep keyboard order aligned with the visible
header controls.

Use accessible contrast for the elsewhere pin and text. Keep phone search
text at 16 px, the Review all target at least 44 px, and Needs attention
within a 320 px viewport. Announce the number of attention items at load
and when it changes. Keep equal spacing after Build tabs, add list column
titles on desktop and leave 8 px above the page error. The phone list uses
a space before the separator dot, and location text can lead a line on its
own. Auto-place displays one result.

Use “selected” in Compare and “Signup” in dashboard page copy. Preserve
saved message labels and text. Use a neutral time zone fallback. Hosting
has one gold action, and its settings panel owns the focused conflict
message, including the archive case. Finalize and Announcements keep
Refresh with neighboring controls where it fits. At phone widths, keep
Balance actions to two rows and the Signup error fully visible above its
buttons. Compare performance uses the throttled fixture result to decide
whether a code change is warranted.

#### Part F phone and Finalize rework (December 29, 2026)

When the phone header displays Show signups to members, its settings control
stays beside that action. Otherwise settings shares the pill's status row.
Short publication status and Review fit on that same line, with Review last.
Long publication status keeps the full-width row. Keyboard order follows the
visible controls. At zero attention items the disclosure takes no space.
Wait for the roster and signup activity reads before announcing the count,
and announce again only when the count changes.

First-publish clan and Unplaced disclosures show a state arrow. An expanded
list shows every player with 8 px breathing room after the summary. A
successful Hide roster returns focus to the Finalize title. Cancel returns
focus to the opener when available.

Keep the current location separator between inline values and remove it
where the text starts its own cell or line. The compact accounts count has
a space on each side of the sort separator. Use the same gap below all four
Build tabs and leave space between Hosting controls and the clan list.

Review all selected accounts uses the disclosure arrow and singular wording
for one account. On short phones, scroll the Signup review error fully clear
of the action buttons. Use latest settings focuses the settings panel title.
An archived or removed clan displays read-only settings, with no archive
action. Escape closes that read-only panel without a discard prompt.

Later: reconcile the Schedule tab’s paused status with its night marks.
The last Compare clan on a phone still needs a separate keyboard review.


#### Roster announcement in-progress wait (December 31, 2026; batch 402)

A native roster announcement writes its uncertainty marker before calling Discord
for crash protection. That marker with the matching guild, CWL month and pool
request still pending or sending means in progress, not a confirmed failure.
A saved sent receipt always wins and is still required before clan images start.
The sequence waits for less than five minutes from the durable sending start
(or updated time when the start is absent); pending uses its durable updated time.
Reads never extend the deadline. Missing, malformed, expired or implausibly future
times stop the sequence with “The send did not finish. Check Discord.” Existing
claim metadata that clearly conflicts with the request also stays uncertain.
The wait is at occurrence level, including a competing Manage or scheduled send;
it does not establish which sender owns the marker and never authorizes a second
announcement. A stopped sequence stays stopped after a late receipt until staff
explicitly chooses Post clan images now. Stops log the sequence, pool, observed
bridge status and error on one physical line. No marker, receipt, retry, frozen
publication, destination or mention policy changes are part of this fix.

The web worker also treats a competing native marker as a receipt-only wait.
It claims provisionally in one conditional write using the existing status,
error and timestamp fields. The live claiming invocation alone may call the
sender; an interrupted claim is recovered without a sender call. A normal live
send uses its actual start. Receipt-only recovery preserves the original queue
time, including when the marker later clears. A definite rejection recorded
for the occurrence after that queue time permits an explicit staff retry;
otherwise the five-minute limit ends uncertain. Later passes do not sleep or
poll inside one request, and pending requests take priority over waiting rows
at the bounded poll limit. Conditional snapshot checks protect replacement
reviews and stale completions. The existing worker return count still counts
pending requests handled, not passive receipt reconciliation.

The supported runtime remains one active WU Wizard worker. A process-local guard
covers equivalent Mongo clients in that runtime, and durable snapshot checks
reject a claim converted before sender entry. This is not a distributed leader
election mechanism for intentionally running multiple active bot processes.
The complete fix needs both a dashboard backend restart and a WU Wizard restart.
Do not post rosters during a mixed-version interval; upgrade both while no roster
send is active before allowing another posting. No live delivery is proven by
the synthetic regression tests.

## 2026-12-31 — Saves upload only changed parts; roster reads do not wait for saves (404)

Ruggie approved the two-PR build in “Make Build roster moves faster”. PR 1 is in
implementation and review. It adds format 2 readers across web recovery, WU
Wizard snapshots and recovery/backup tools, while the writer still emits format
1. Pure season metadata, signup, roster, arrival, Auto-place preview, publication
preview and announcement status reads use query-only snapshots off the event
loop and outside the save queue. Checks that decide writes retain the existing
writer transaction.

The PR 2 candidate writes format 2 in the existing collection. Fixed rowid
ranges keep unchanged parts stable. It uploads missing parts and refreshes their
last-used timestamps before publishing the head. Recovery verifies the known
receipt and downloads only parts missing from its verified cache. The guarded
maintenance job removes old unused parts in a bounded transaction. The release
requires PR 1 live on both services and Ruggie's explicit “release part 2”.
Rollback uses PR 1 and its normal startup publish. The exact-head verification
and rehearsal accompany the PR 2 review.

#### Build roster saving status (December 31, 2026; batch 403)

Decision: “Each roster save shows Saving… immediately. No early result.”
Implementation status: implemented for review; frontend only. The selected
Assign/Unassign row and each open save panel use the shared indicator; the
existing result/Undo toast owns saving feedback outside a panel. Feedback
continues through the confirmed reload, changes to Still saving… at ten
seconds without a retry, and ends on success or error. Undo and Preview retain
their existing Undoing… and Preparing… wording. No request, revision check,
permission, undo policy, endpoint or schema change is part of this batch.

403 review rework (2048/2049): reserved Assign/Unassign arrow slot, front-modal
saving/error ownership and disabled Cancel, no check/plus action glyph beside a
running spinner, button-only Change signups progress, and removal-specific
result wording with unchanged server Undo eligibility. Final-head narrow/wide
fixture review covers all three confirmations, Balance and Add signup too.

## 2027-01-01 — Declaration check loading and member-check recovery (413)

Decision: Declaration check skips the announcement read, reads outside the
writer queue, and repeats the member check one time after a roster change.
Status: implemented for review. Dashboard backend and pages only.

Declaration asks for publication data with `images=0`. Publish still requests
the full publication response. Export previews and the Declaration member-check
basis use query-only committed snapshots. Filler marks and the revision used by
the member check come from the same snapshot, with the existing revision check
after member data returns. The member check repeats only after a 409, waits for
local mark saves, and omits the forced-refresh flag on the second read. Filler
saves keep their existing queue and are never repeated by this read.


## 2027-01-01 — Return reminder windows and send outcomes (421A)

Ruggie’s decision: FWA schedules can run until the saved list expires at
00:00 UTC on the 16th. The saved end of an existing schedule stays in effect
until staff edit it. Staff can set an earlier end or extend a running window
up to expiry. Start on an ended window uses the list expiry. Group Resume keeps
each clan’s saved frequency by default. Send now remains available until expiry.
A list saved for a later season uses that season’s expiry.

The dashboard shows the most recent send outcome and the reason and time of a
failure. The review of an immediate send names the reviewed count, clan and
destination when the return worker supports recipient review. The worker
checks the current list, channel and recipients again before delivery. Retry
of a failed send opens a fresh recipient review and queues the current saved
list revision after confirmation.

### 421B dashboard read performance, January 2, 2027

Ruggie's decision runs independent clan data and bonus-status reads together.
The Results page reuses a matching bonus-status result for 30 seconds. Staff
actions and an explicit refresh read current status again. Exports opens with
Published and falls back to Working when the Published roster is unavailable.
The Results and Exports headers reserve space while reads finish. Player cards
use browser content visibility with a remembered 96 px estimate.
