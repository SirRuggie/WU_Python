# Account strikes

## Strikes activity on slow reads (342)

Activity observations are usable for ten minutes from the start of their read.
A request starts one background refresh per guild after five minutes or when
the snapshot is missing. Expiration of the activity rows still uses the
existing ten-minute limit. Requests can show the last good activity and its
“Activity as of” timestamp while a refresh runs. A dashboard strike edit
clears cached observations and cancels the pending refresh on both sides of
the write. Observations from before an edit cannot be republished afterward.
The 12-second refresh budget and retry cooldown remain in effect.

Counts, profiles and strike settings are read for each request. If the clan
read fails or exceeds 0.75 seconds, the activity service can use clan metadata
successfully read in the previous ten minutes for the same data source and
guild. With no usable metadata, it reports the clan read failure.

The browser waits two, four, eight and then ten seconds between activity and
identity refresh requests while either result is updating. A new generation
starts the sequence again at two seconds. Hidden-tab, busy and unmount guards
keep their existing behavior.

### Later

- Trim the activity overview and observation payloads (532 KB and 430 KB on 2026-12-15).
- Measure total Atlas transfer of the bot and dashboard (Free tier throttle).

## Strikes clan and Town Hall filters (338)

Clans opens from the toolbar after All/Main/FWA. Its searchable picker applies
selections immediately and shows selected clans hidden by search or scope.
Town Hall chips stay visible in Filters. Filters count and Clear filters exclude
clans. Clan and Town Hall counts follow the current view and every other filter.
The read-only activity response includes `town_hall_levels` from the shared
Town Hall registry, newest first, with `[]` when the registry is missing or
unreadable. Loaded account levels and selected levels remain available.
Find slots keeps its FWA source and uses these shared list selections.

Strike notices: optional per-clan post after each war; see [strike-notices.md](strike-notices.md).

## Strike DMs (358)

Members get a DM for each new war or manual strike when **Strike DMs** is On.
Imports never send DMs. An official war groups all newly struck accounts for
the same linked member into one DM. A manual strike has its own delivery.
Expired and removed strikes, exemptions, single misses and neutral rows never
send. A DM result does not change a strike, streak or clan notice.

When a grouped DM exceeds Discord's message limit, it keeps the exact total
and uses one compact line per account. If those lines still exceed the limit,
the DM lists as many complete lines as fit and directs the member to
**My strikes** for the rest.

The switch is Off by default and applies across the guild. Staff with the
existing Strikes settings permission can save the switch and select **Send
test DM**. The test sends a sample to the signed-in staff member only and
creates no delivery receipt or strike. A member who has closed DMs or left the
server can have a strike without receiving the message. Staff can see the
delivery status in the strike details.

`utils/strike_dm_store.py` owns both Mongo collections:

- `strike_dm_settings` stores one current setting per guild, keyed by guild ID.
  It records the switch, revision and last editor and update time.
- `strike_dm_deliveries` stores one durable claim per guild, member and event.
  The event is the war key for an official war and the saved strike ID for a
  manual strike. The receipt associates the affected strikes with the delivery
  state. Receipts have no automatic expiry because removing a claim also
  removes the duplicate-send guard.

Delivery starts after the strike is saved. The war monitor records enrollment
and the settings revision on its existing observation before finalization.
The recovery worker reads only the exact official capture for an enrolled,
finalized observation and queues its member groups. It checks current account
ownership before sending. Dashboard manual requests save the delivery intent
and return without waiting for Discord.
A restart or an uncertain result never resends a claimed DM. The feature
does not migrate or backfill strike history. Release requires the owner to
name both collections. Turning the switch On and sending a production test
are separate owner actions.

## No-war-strikes-1 — released October 30, 2026

Tag `no-war-strikes-1` at `73eda11a1e883b711bc40494f023b4d87efd5a6b` is live across
bot/backend/frontend; Claude smoke 131 passed. The exact-tag NO WAR rule is neutral
for streaks. The reviewed correction retained all records and soft-revoked exactly
50 strikes (3,608 → 3,558), with two neutral miss relabels and no unrelated changes.
See [the backend release record](dashboard-backend-releases.md) for evidence and
code-only rollback. The strike-scan-1 incident closed at smoke 128.

Later: Find war should separate active/removed counts and label No-attack war;
bound pending private/deferred-clan staff retries and consume removed-clan retries.

## Rules

- Track registered family clans together. Strikes, streak and expiry belong to the player tag.
- Regular two-attack wars: both attacks missed = 1 strike; one missed = history only.
- FWA clans: only a war with a confirmed win plan gives strikes. Mismatch, lose, blacklisted and missing/unclear plans are neutral (no strike, no streak change).
- CWL: a Main clan missed attack is a strike (one per war). Lazy missed attacks stay history. Lazy Missed sync and Lingering flags add a strike. A missed League Declaration is a permanent record, not a strike.
- The FWA Rep role exempts only in FWA clans. In other clans a double miss is a strike. The FWA Rep account list is for bonuses only.
- Active strikes expire 60 days after the war ended or a manual strike was added.

## Strike rules 2026-12-14

D1 retains one shared ledger and streak per player tag across clans. D2 makes FWA
wars with lose, blacklisted or unavailable/unclear plans neutral. Their
`plan_neutral` rows retain the plan explanation and a `neutral_reason` of
`lose`, `blacklisted` or `no_plan`. Mismatch rows keep their existing kind.
D3 makes regular wars for registered CWL-type clans neutral with reason
`lazy_clan`. Neutral wars neither build nor break streaks and do not block later
eligible captures.

D4 scopes the default FWA Rep Discord role to FWA clans only, including when a
saved settings document lists it. The FWA Rep role exempts only in FWA clans.
In other clans a double miss is a strike. The FWA Rep account list is for bonuses
only. Staff can add or remove the role in Exempt roles. Other configured roles
retain their exemption in every clan. Unknown Discord roles defer processing.
Strike classification does not read the FWA Rep account list or SQLite. This release
performs no migration or backfill and does not rewrite existing settings or
strike rows. No additional collection or index is introduced.

Explicit historical staff imports use the new D2–D4 rules for rows they insert,
as authorized in Shaka1649 and revised by Shaka1652. Preview and apply retain
revision and deterministic duplicate safeguards. A changed neutral classification
or neutral reason requires a fresh preview. Existing ledger rows are never rewritten.
New official captures freeze clan type and plan decision in the existing tracking
snapshot before ledger insertion. Partial legacy captures without that context
retain the pre-334 classification for remaining accounts. Retries reuse the frozen
decision; no new index is required.

D5 adds the immediate All / Main / FWA Clan type filter, URL state and a removable
chip. Main includes every non-FWA clan and combines with the clan filter.
D6 adds signed-in `GET /api/cwl/me/strikes` for the requester's own linked
accounts, including partial/disputed link labels. It returns active strike
counts, dates, clans, reasons, expiry dates and streak milestones without staff
grants or writes. Unavailable data appears as an error. The member Home card and
staff help share the D7 help source, including FWA win-plan and Lazy CWL rules.
D8 reminds staff in Settings to edit the WU Strike System post in Manage.
D9 labels all four neutral reasons in history and Find war, with
`plan_neutral` accepted by history filters.

## Streaks and departure grace — prompt 25 implementation

Eligible captures start with the official-API monitor deployed with prompt 22
(2026-10-30 00:06), including captures made before the streak release that finalize
after it. Already-finalized and imported wars remain excluded. For a newly
finalized eligible capture, a played war means the account was
in an ended regular-war lineup and used both attacks. Every second consecutive
played war (2 and 4) clears the oldest active strike. At six played wars, all
active strikes clear and the streak resets to zero. Missing one or both attacks
breaks the streak; missing both still gives one strike. Not being in the lineup,
approved leave, exempt roles, CWL and incomplete final captures neither build nor
break the streak. Historical imports and previously finalized wars do not
retroactively build streaks.

Clearing retains the ledger record as removed, with system attribution and
`Cleared by streak (2 wars played)` or `Reset by streak (6 wars played)` as the
reason. The existing 60-day expiry remains: expiry or streak clearing can end an
active strike. Storage and finalization must preserve idempotence across retries
and restarts; the integrated backend review records that evidence separately.

The account detail shows its current streak and next milestone independently of
paginated or filtered history. Loading and unavailable streak data remain
distinct from a confirmed zero. Late responses for a previous account cannot
replace the current account's streak.

The top-of-page **How strikes work** button opens the shared ActionPanel, including
phone sheet layout, Close, Escape, Back and focus behavior. Canonical help wording
lives in `web/cwl/src/strikeHelp.ts`; `StrikeHelpText` and its plain-text helper
share it for future member-card/DM consumers. Body text is 16px and the Close
target is at least 44px. The current shared help default is **4 strikes**; prompt
23 will add the configurable setting and wire its value into the help. This
batch does not add a settings editor or automated replacement.

A move between family clans does not reset the streak or transfer a clan-specific
replacement mark. Exemptions remain neutral even when both attacks were used.
A confirmed departed account remains in Replacements during its 48-hour grace
period with an explicit **Left clan** label and its last-seen clan/time. A stale
roster alone is not labeled as a confirmed departure. After more than 48 hours
out of that clan, it no longer appears and its priority is cleared with
`Left clan (48h)`; strike history remains. A return during grace keeps the mark.
After cleanup, a returning account appears only if it qualifies again.

Frontend validation covers exact help copy and limit substitution, panel
Close/Escape/Back, streak milestones and unavailable data, late account responses,
and confirmed-departure versus stale-roster rendering. Changes add no client-side
writes. Narrow/wide browser screenshots, integrated backend failure-mode tests,
mutation checks and release verification remain integration gates; these unit
checks are not live delivery or a full assistive-technology audit.

## Staff workflow

The **Strikes** dashboard has Accounts, Leave, and Settings tabs. Exempt roles and Import past wars are in Settings. **Replacements** is a child page beneath Strikes in the sidebar.

The Accounts list uses Not attacking (default: no attacks in the last three or
more known wars), Inactive (quiet for fourteen or more days), Replacements and
All views. Ruggie removed At risk/Watch/Active badges on October 31, 2026. Each
row shows name, TH, clan, weight, a plain strike count and one compact activity
summary. Only Chopping Block gets a small red label; High is quiet amber and
Normal has no label. Desktop uses a semantic table. Open an account for full
activity evidence, strike dates, matchups, removal history and the existing
in-place priority editor. Find war and Leave/Settings actions are unchanged.

The sticky search/sort/filter toolbar keeps every predicate visible as a
removable applied chip. The filter panel includes searchable clans, known-war
thresholds, quiet days, raid misses, strike conditions, priorities, TH, weight,
left/current membership and no observations since tracking began. Unknown or
unusable samples do not become misses or numeric zero; unknown sort values stay
last in both directions. The last-attack sort uses the last attacking war's end,
not an exact attack timestamp. URL state preserves thresholds through Back and
sign-in. Copy list copies all matching accounts, rather than just the current
page. Manager-only Select all is bounded to fifty matching accounts and its
confirmation lists every selection, including accounts on another page.

The Replacements view retains the existing marked/eligible rules and optional
Include 1–2 strikes behavior. Marking or clearing a replacement never changes
strikes. Priorities and notes retain revision checks, conflict drafts and current
clan ownership. Unknown weights stay in the account list but are never matched.

**Find slots — D1–D5, accepted 2026-11-17.** Member means the recruit,
including a server member with no family account. Every linked account counts;
disputed links are retained and labeled. Saved account weights supply at most
five groups, newest saves first, with account labels such as **SHOGUN · 179k**.
More than five gives **Showing 5 of N accounts**. Accounts without a saved value
are listed once as **No saved weight: NAME #TAG**; no links gives **No linked
accounts**. Typed weights (`143, 173, 150`, also `143k` or `143000`) take precedence
and matching saved accounts label those groups. Link-provider partial results
remain labeled; both providers unavailable with no result gives **Account links
are unavailable. Try again.** Member never filters the candidate pool to their
own accounts. No live player lookup is performed for recruit weights.

The pool is manually marked accounts (including zero strikes) or accounts with
three or more active strikes, in FWA clans, restricted by selected clans and
optional Town Hall. Confirmed departures remain through 48 hours with **Left
clan · 6 h ago**. Beyond 48 hours they appear only in **Left** history, newest
first, with last clan/time and active strikes; they do not contribute to normal
clan counts, searches or slots. A newly observed rejoin to any family roster
returns the account to its current clan. A roster older than 24 hours shows
**Last seen 2 d ago**; every current snapshot ranks before every stale snapshot,
then smallest gap, priority, more active strikes and tag. Failed family-clan
reads fail the request rather than treating all stored profiles as family.
History and marks are not changed by these read paths; no migration is required.

Both transports use one weight resolution order: saved clan-player weight,
manual player weight, available FWA feed, then cached profile weight. Existing
explicit saved blanks remain unknown; missing rows allow fallback. Feed failure
keeps available weights and sets `weights_stale: true` (**Some weights may be
old**), not 503. SQLite reads run off the event loop. One projected profile read
and one clan snapshot feed the weight and ledger calculations.

`GET /api/cwl/strikes/replacements` accepts repeated `weight` (at most five),
optional recruit `member`, repeated FWA `clan`, repeated `town_hall` (1–99,
at most 19 values), and
`per_weight` (1–100, default three). Each `slots` group has `weight`,
`weight_label`, `label`, `source` (`typed`/`saved`), stable `account_tag` for saved
groups, `total`, and `candidates`. Top-level `unknown_weight` counts omitted
unknown-weight pool accounts; `member_accounts` lists tag, name, saved weight
or null and disputed status. `member_partial` retains its existing meaning.
The first group remains available as `candidates` for old single-weight callers.
The response includes `town_hall` (the first supplied value or null) and
`town_halls` (the sorted, distinct selected values).
`scope` is removed: browse remains across family clans; slots remain FWA only.
The dashboard can request more rows with `per_weight`; **Show more** adds ten
at a time while preserving totals. The activity list uses
`/api/cwl/strikes/accounts?activity=true&left=true` for Left history; its default
omits accounts beyond grace. Existing `slot_weight` and `slot_member` dashboard
links remain supported. Find slots is inline at the top of Replacements. Clans opens from the toolbar and Town Hall stays in Filters. Both list filters
filter
the accounts table at once and narrow slots (FWA clans only). Old
`slot_th`/`slot_clan` links map to `th`/`clans`. Select changes refresh results
immediately, and typing is debounced by about 300 ms. The selected recruit
supplies saved weights until the
Weights field is edited. Selecting a slot opens its account details while the
search and results stay mounted. Old responses cannot replace a newer search.

Dashboard expansion URLs retain repeated `slot_weight` and legacy
`slot_expanded=w<weight>:<count>` links. Typed groups additionally accept
`slot_expanded=w<weight>o<occurrence>:<count>` for the first through fifth
occurrence of that weight in input order. An occurrence override wins over the
legacy weight fallback, so Show more expands only its selected group. Saved
account keys remain `a<normalized-tag>`; counts clamp to 3–100 and malformed keys
are ignored. Slot-origin account details keep the search mounted across browser
Back/Forward within the signed-in app session; a full reload uses normal account
navigation because this origin memory is not persisted.

Leave starts when approved and resumes tracking at **00:00 UTC on the selected date**. All currently linked accounts are selected initially; staff can uncheck individual accounts.

The FWA Rep role `769130325460254740` exempts only in FWA clans. In other clans a double miss is a strike. The FWA Rep account list is for bonuses only. Staff can configure exempt roles in Exempt roles. Current role membership is used for imports; historical role membership cannot be reconstructed. Missed attacks for exempt accounts are recorded without adding a strike. Unknown roles or unavailable link providers defer processing. Once a conflict is resolved, the chosen owner receives the normal role exemption and leave checks.

Discord commands use Components V2 responses: `/strikes view`, `/strikes add`,
`/strikes remove`, and `/strikes replacements [member]`. The replacements reply
is **ephemeral**, controls belong to the opener, access is reread on every click,
and mentions never ping. The member option selects a recruit and uses the same
saved-account labels and slot rules as the dashboard. Links (tags, disputed and
partial status) are resolved once per selected member in the panel state;
paging and clan changes reuse them. Changing or clearing the member invalidates
that selection. Clan menus remain FWA-only (up to 25 busiest clans with a
truncation notice), and the member menu accepts any server member. Set weights,
Previous, Next, Clear and Open on dashboard remain available. Discord shows
three slots per weight; **More slots on the dashboard** leads to the same search.
Without a recruit or typed weights, it lists eligible slots five per page.
Saved rosters and background feed snapshots avoid waiting for live roster/feed
requests. Missing saved-weight notices remain visible with typed weights. Known
profile names reuse the projected snapshot; unknown names show the tag once.
Complete missing-account lines under one **No saved weight:** heading stay intact
when they fit. Otherwise the notice
is **No saved weight: N accounts. View all on the dashboard.**, with the last
phrase linked to the existing dashboard search (Shaka1157, 2026-11-18). The API
retains every member account. The text budget first shortens/drops notes, uses a
clan summary count and shortens other notices, then reduces lower ranked rows
(best per group retained), then shortens slot names. Each fitting stage tries
the whole missing-account list before its exact-count link. Weights and mentions
remain intact. Local fixture panels do not prove live Discord delivery.

## Import and monitoring

ClashPerk reads wait and retry when ClashPerk is busy (rate limit).
Imported wars retain preparation start so moved end times can use the existing opponent/preparation war-plan match while ledger identities continue to use the actual end time.

Check past wars to preview up to 60 days of available saved history. Preview and apply run as background jobs; the dashboard polls short status requests so large imports do not hit the web proxy timeout. Reloading the page resumes the same job. Jobs stop if the web service restarts; retrying is safe because ledger records are deduplicated. Select the wars to import; no war is selected by default. Each war lists every record it would write, including records with no missed attack. Unselected wars write nothing. Availability depends on the external archive. The interface reports coverage and unavailable clans; incomplete or ambiguous wars are skipped rather than guessed.

The bot starts a ten-minute monitor through its normal extension lifecycle. The
current-war monitor observes official Clash API wars; it does not silently
import old wars on startup. Historical imports require the preview/apply
workflow. Deterministic war/player IDs prevent a repeated scan or import from
adding duplicate strikes. Manual submissions use request IDs to protect retries.

Both interfaces use the same MongoDB ledger. Access has three independent options:

- **Strikes · Settings**: history, replacements, leave, role exemptions and filler preferences.
- **Strikes · Add**: manual strikes and reviewed imports; also authorizes `/strikes add`.
- **Strikes · Remove**: removing strikes; also authorizes `/strikes remove`.

Any of these options includes viewing history and replacements. Add does not grant removal; Settings does not grant either manual action. Select all three for full dashboard access. Discord Administrators retain access to all strike commands. Other users need the matching dashboard grant. Discord commands and account-selection buttons reread shared grants, so revoked access cannot authorize a later action. Dashboard writes also retain authentication and CSRF protections.

## Main files

- `utils/strike_store.py`: ledger, exemption rules, expiry, ranking, import preview/apply.
- `utils/strike_wars.py`: historical ClashKing import retrieval, pagination, coverage, validation.
- `utils/strike_official.py`: normalization of official current-war and CWL observations.
- `utils/strike_tracking.py`: durable official-war snapshots and per-clan tracking health.
- `extensions/commands/strikes.py`: Discord Components V2 commands and monitor lifecycle.
- `cwl_web/strikes.py`: dashboard API.
- `web/cwl/src/StrikesWorkspace.tsx`: dashboard interface.

## Operational limits

Deploy through the normal bot and dashboard services. Restart the existing bot service; do not start a second gateway process. Historical imports remain an explicit staff preview/apply action after deployment.

Archived wars are best effort, not a guaranteed 60-day history. A current roster refresh is required before replacement candidates appear. Discord display and live provider behavior still need a production smoke check after release; local UI checks use fixture data.

Import eligibility is account-based. Both ClashKing and ClashPerk are checked; an account with no owner in either successful result can receive a strike and displays Not linked. Conflicting owners never hold a war: the strike monitor uses the owner who is in the server, otherwise the ClashPerk owner. Failed role checks still defer that account. A confirmed Discord member-not-found response means no current server roles; other Discord errors remain unknown. Provider-wide link outages still defer affected wars, preserving role exclusions. Deferred accounts must be checked again in a fresh preview before import; applying an older preview never adds newly resolved accounts without review.

CWL war history remains visible through Find war and All records. A missed
attack in a Main hosting clan can add one regular strike per war when the
account was in the lineup and used zero attacks. The regular role, leave and
link review rules apply. CWL wars do not build or break a streak, and a
qualifying regular-war streak can clear an active CWL strike. Lazy, FWA and
unclassified clans keep history only. Regular wars still require an explicit
two-attack limit. CWL war records use deterministic IDs across repeated scans. The bot reads
the explicit clan pool from the existing published dashboard member season.
A missing snapshot, cycle mismatch or missing pool row creates history only.
A failed snapshot read defers missed-attack processing. The rollout's UTC activation instant is shared between backend and
bot via `CWL_STRIKES_EFFECTIVE_AT`. Missing or malformed configuration
keeps new CWL strike and declaration recording disabled.

A missed League Declaration is stored permanently per account and cycle
after the assigned clan's league group ends. Only a verified Did not join
result qualifies. Staff with Strikes · Remove can remove a record with a
reason, preserving the removal in history. The declaration record only
warns on future rosters and stays outside strike totals, limits, streaks,
Replacements and notices. The rollout applies prospectively. Old records
stay unchanged.

## Tracking health

The Accounts page has a compact Tracking status section. Each family clan shows
its last completed check, last successful check, last recorded war, current
official war state, and any current problem. A failed or partial check preserves
the previous successful timestamp. The visible health states are On track,
Idle, Behind, War log private, and Error. An absent war record and unconfirmed
current-war state must not produce a green On track summary. A confirmed
`notInWar` response can be on track without a new record; an unfinished final
check, stale active-war record, or missing observation is not silently healthy.
Saved error details use plain, safe messages instead of raw provider responses.

**Tracking status.** Idle: not in war and no problem. Need review counts behind, error, private and unverified clans only. Scanned late is shown separately.

Retry queues a durable clan check for the bot and requires Add strikes access, because checking a war can create strikes. Automatic checks continue normally. Tracking status is shared through MongoDB, so dashboard and bot restarts do not erase the previous result.

Import past wars is a collapsed section under Settings for occasional backfills. It requires Add strikes access; exempt-role settings still require Manage strikes access. Existing import jobs and previews can be resumed there. Choose how far back to check (default 7 days). Wars are grouped by clan; expand a clan and select its wars. No war is selected by default. Saving a large preview can take up to 90 seconds; if the save times out but the preview was stored, the preview still opens.
Import apply checks the preview first, then loads the full preview in the background job.

## October 23 dashboard workflow review

- Accounts is the default view. Manual strikes use a focused account/reason form,
  then explicit review and confirmation. Member lookup requires an account choice;
  late lookups cannot replace a newer selection. Failed saves retain the draft and
  request ID. Account history returns to the previous search.
- Approved leave remains visible; approval is disclosed on demand and ending leave
  has inline confirmation. Settings retains role exclusions and collapsed imports.
  No strike eligibility rules or data migrations changed.
- Replacements uses compact clan-grouped rows, Edit/Cancel controls and an optional
  Match recruit weight disclosure. Adding accounts is a focused flow; failed writes
  refresh eligibility while retaining valid selections and notes. Drafts participate
  in dashboard navigation and browser-exit protection.
- Replacement weights use the shared official Clan weights overlay: saved clan
  weights (including explicitly unknown values), then manual fallback, then the
  external feed. This corrects the former manual-first behavior.

Validation: production frontend build; 275 frontend tests; 178 strike/replacement
backend tests, including official/manual/unknown weight precedence. Isolated browser
checks at 320px, 390px and 1280px covered escaped player/reason text, delayed member
lookup, manual review before saving, failed saves with the same request ID, retained
replacement drafts, FWA weight matching, edit cancellation and mobile end-leave
confirmation. No live strikes, roster entries or Discord messages were created.

Limits: the browser tool stalled on the native discard confirmation, so its accept/
cancel behavior was not fully exercised. Full screen-reader and physical-device
testing remain outstanding. Existing simultaneous replacement edits and role-list
settings are last-write-wins; this UI pass adds no version-conflict protocol.
Notification/provider delivery was not verified by isolated fixture checks.

## Official war monitor — released October 30, 2026

`strike-tracking-2` (`6a2f8d735d1ee6e5ea912be10d3bba75a143ce09`, PR #61)
is live in the frontend, isolated backend, and bot. Claude's read-only smoke
passed. The first completed official pass checked 25 clans, finalized zero wars,
and found 13 Behind; the tracking card showed 12 On track / 13 Behind, with no
private or error states. The 13 Behind clans reflect current/incomplete wars and
older last-recorded wars; no historical-gap backfill ran. No live test strikes or
Discord messages were sent. See [backend release evidence](dashboard-backend-releases.md#strike-tracking-2--october-30-2026).

For automatic strike
tracking, the official Clash API is the source for data it exposes: the current
regular war and CWL league group/war tags. ClashKing remains a source for Discord
account links, the separate player battle-log history feature, and the explicit
**Import past wars** tool for historical wars. Routine `scan_once` does not read
ClashKing war history. Imported records are labeled `ClashKing (import)`; records
captured by this monitor are labeled `Clash API`. Older automatic ClashKing
records retain the honest `ClashKing (legacy)` label. The existing ledger's
`source` values (`war`, `cwl`, and manual) keep their original meaning.

A full pass limits each clan's catch-up to one older held war and
90 s, and runs due final checks between clans, so a recently ended war never waits behind another clan's backlog.
Member lookups are cached for 10 minutes. The due check reads only observing snapshots with a projection.

Each full poll checks every tracked clan's current war with the bot's existing
official API client. Preparation and in-war observations are stored in Mongo as
snapshots keyed by clan tag, opponent tag, and end time, matching the ledger war
identity. A snapshot contains war type and attack limit, timing, both clans,
and member positions, Town Halls, and observed attacks. CWL league-war
observations use the official league group and war tags; CWL remains
informational and cannot add strikes. Friendly and other ineligible wars are
observations only. The shared preparation-time classifier treats listed friendly
lengths, including 24 hours, as friendly within two minutes; only a 23-hour
preparation within 45 minutes is a regular war. Missing or other timing is
unknown and cannot create strikes. The explicit ClashKing import uses the same
rule even when stored wars omit a type field; rejected wars appear in skipped
coverage. Complete ended CWL responses are cached across checks to avoid
refetching stable war tags; active and incomplete responses are fetched again.

An observed active war receives a follow-up check about a minute after its end,
with bounded backoff when the official source or final payload is unavailable.
A persisted snapshot and due time survive bot restarts. Only an official
`warEnded` response with a complete roster and attack counts can reach the
existing `process_war` strike rules, and only a regular two-attack war can add
automatic strikes. Two missed attacks still yield one strike; one missed attack
is history only. Existing leave, exemption, account-link review, expiry, and
idempotent war/player keys continue to govern the ledger. A final response
first seen without an earlier active observation is not backfilled as a strike.
If a later war replaces an observed war before a usable final snapshot arrives,
that war is marked incomplete, appears in **Find war** with a review message and
zero automatic strikes, and makes tracking Behind. No historical-gap backfill
or missed-war report is part of this batch.
An older incomplete war remains visible in Find war but no longer keeps a clan
Behind after a newer completed war. Open snapshots for removed family clans are
abandoned once, without strikes or repeated due checks.

The API and tracking card show each clan's last recorded war date, current war
state (`notInWar`, preparation, in war, ended, private, or unknown), and health.
On track requires a confirmed not-in-war state or a completed latest-war path;
Behind includes a missed final check, for active clans only. Idle is a clan that
is not warring. A clan scanned late (last check older than 2 x the 10 min scan)
is flagged separately from Behind. An unknown state is never On track. Private war logs
and source errors remain distinct from success. Invalid Clash API key/IP reasons,
or 403 responses from every tracked clan in a full check, show an error rather
than War log private. The summary counts
these states rather than treating an empty war result as green. A staff Retry
queues a durable check and still requires Add strikes access, since a completed
check may create a strike. Each monitor pass logs a compact success line with
clan, finalization, and nonhealthy counts; source failures remain visible.

Release checks included 4,830 backend tests passed (21 skipped), 906 frontend
tests, TypeScript and the clean tagged frontend build, backend startup,
one completed official-API pass, public asset hashes, protected data comparison,
and Claude's read-only smoke. A durable SQLite and Mongo backup was verified
before activation. The release expired no import previews because none were
active. The earlier network-isolated fixture results remain separate from this
production evidence.

### Later — non-blocking review items

- Add tests that kill the surviving mutations: missing prep treated as regular,
  any other prep length treated as regular, removing `abandon_untracked` from
  `scan_once`, and caching ended but incomplete CWL wars.
- Deduplicate tracked clans, or use consistent cardinality in the all-403 guard,
  so duplicate clan documents cannot make a partial check look like every clan
  returned 403.
- In the all-403 case, align the displayed war state with Error; it currently
  still reads “War log private.”
- Review whether the three-day stale health rule should apply to idle clans.
  This affects health only, never strike creation.
- Repair the installed frontend staging helper for nested assets such as
  `assets/tour`; this release used a reviewed scratch helper after the standard
  helper failed during staging. The installed helper was not changed.
  Full integrated tests and deployment evidence will be recorded by the release
  review; none are claimed by this development section.

## Strikes UX backend contracts — prompt 23

These backend contracts and their frontend controls shipped in `strikes-ux-1`
(`cb0052d`). Claude verified the production UI at 360px with read-only checks.

- `GET /api/cwl/strikes/accounts` keeps `status=active|all`, `query`, `clan`,
  `limit` (1–100, default 25), and `offset`. The new `action` is `all`,
  `over_limit`, or `new_this_week`. `summary.over_limit` and
  `summary.new_this_week` count accounts after search/clan/status filters but
  before the action filter or paging. `strike_limit` is returned with the same
  calculation. At least that many active strikes means over limit. New this week
  means at least one currently active strike dated within the last seven days.
  Changing the limit never changes strikes, streaks, replacements or delivery.
- Account grouping has deterministic date/tag ties. Profiles are joined in
  batches of at most 200 through their routed collection, so different database
  routes do not require a cross-database aggregation join. Only the page is
  retained in application memory; totals and filters scan the full population.
  Case-insensitive substring searches can still require a full scan.
- History filters run before count/skip/limit, including expired/removed/exempt
  records. Equal incident dates use the record ID as a stable tie-breaker.
- `GET /api/cwl/strikes/wars` now returns `wars`, `total`, `limit`, `offset`, and
  `name_search_incomplete`; limits are 1–100, default 25. Search applies across
  the complete ledger and incomplete-capture population, before paging. Saved
  incidents take precedence over an incomplete placeholder for the same war.
  Remote opponent names remain searchable: the HTTP adapter enriches batches of
  at most 100 within the existing shared eight-second lookup budget (six
  concurrent requests, four seconds per request). A missing/unavailable name
  falls back to its tag and sets `name_search_incomplete`; callers should keep
  that limitation visible. With no search, only the returned page is enriched.
- Settings return `revision` (legacy/missing 0), `strike_limit` (default 4), and
  role `managed`, `position`, and `color` metadata, in descending server position
  order. The picker hides managed roles using that flag. Existing managed or
  unavailable exemptions remain visible/removable and may be retained; they are
  never silently dropped. A removed managed exemption cannot be newly selected.
  `PUT /settings/roles` requires `revision` and `role_ids`, and optionally accepts
  `strike_limit` (integer 1–20). It returns the new revision and effective limit.
  Concurrent saves return 409, including first writes against legacy documents.
  Monitoring activation fields are preserved.
- Leave save and delete require `revision`; active leave rows and successful
  writes return it. Before starting a new leave edit, fetch
  `GET /settings/leaves/{member_id}` for the current revision, including a cleared
  leave's tombstone. A successful transition atomically records its prior
  interval in `pending_history`, then archives it idempotently. Failed CAS writes
  do not archive or shorten anyone's interval. A restart can finish a pending
  archive on the next edit or exemption read; unavailable archival data fails
  closed. Clearing keeps an empty interval and revision tombstone, preventing
  delete/recreate ABA. Existing internal service callers may omit the expected
  revision; they still use a conditional write against their freshly read state.
  No transaction support or collection migration is assumed.
- `GET /targets?query=...` requires `strikes_add` and returns `accounts` and
  `members`. An empty query returns neither. Names search known saved profiles
  and ledger identities plus Discord member suggestions; tags use the public
  player provider and member IDs resolve linked accounts. Suggestions are capped
  at 25 per group, with at most six player lookups in flight. Account fields are
  `tag`, `name`, `town_hall`, `current_clan_tag`, `current_clan_name`. Selecting a
  member can use the existing member-accounts route, now including town hall;
  link sets over 100 or unavailable/conflicting links fail explicitly. This is
  not a global player-name search. Manual add still requires its existing review
  and idempotent request ID; the reason limit stays 500.
- Import preview returns `summary: {strikes, accounts, history_only}` over all
  unique proposed rows. The frontend recomputes those selected counts when the
  user excludes rows. Apply reports `added_strikes`, `history_only`, `duplicates`,
  and `excluded` separately, retaining legacy response fields. Revalidation can
  reduce strikes or encounter a concurrent duplicate; those actual results are
  reported, never forced to match a stale preview. Exempt rows cannot be promoted
  solely because an exemption disappeared after preview.

Backend checks use isolated sample collections with an outbound guard: revision
races and legacy creation, leave receipt crashes/recovery and tombstones,
300-account cross-page summary/search, more than 2,000 wars, history precedence,
managed-role retention, import races, permissions and unavailable providers.
Frontend keyboard/accessibility, phone/desktop density and confirmation checks
passed the isolated integration gates before the `strikes-ux-1` release. No live notification or API delivery is
inferred from these fixtures.

The prompt 23 browser fixture contains 300 accounts and a 28-record player.
`npm run test:layout` also runs the browser-only Strikes fixture at 360×800 and
1440×1000, with outbound requests blocked. Set `WU_TEST_PYTHON` to the backend
venv and `WU_LAYOUT_STAFF_PORT` to an unused loopback port when another staff
preview occupies 8981. `WU_LAYOUT_MODERATION_PORT` similarly overrides 8983;
both fixture ports must remain within 8900–8999. It checks paging, both Add entry points, dirty cancellation,
focus return to the player row, role eligibility, import counts and retained
settings edits after a simulated 409. Visible enabled controls are at least 44px,
text is at least 12px and measured text contrast is at least 4.5:1. Representative
phone history rows measure 53px versus 242px in the prior fixture (4.57× row
density); this comparison excludes the page's shared header and controls.

## Strike streaks release closure — 2026-10-30

`strike-streaks-1`, PR #71, shipped frontend, isolated dashboard backend and bot at
`1a4aae32eb5581162190fbc0954b9536bbc9187c`. Claude passed the read-only 360px
production smoke (handoff 107): all eight help lines, Close, tracking summary and
account list; no writes or test notifications. The public entry was
`index-B5C-PdiQ.js`, SHA-256
`e97e2bf2a4a7ef00bf75ad35016dc2f74bd800c97189aabd32b6dfe6aa9fcd44`.
All 34 checked owning/shared assets matched the manifest. Final verification:
4,903 backend tests, 21 skipped, 162 subtests; 957 frontend tests; TypeScript/build.

Backup: `.local/strike-streaks-1-backup-20261030T145631Z` (SQLite and 12 Mongo
archives). Protected state comparisons passed. Active strikes remained 3,607;
zero explained clears and zero unexplained changes. The first bot pass reported
25 clans, zero finalized wars and 10 behind. Backend startup, two consecutive
config 200s and current-invocation journals passed. This is release evidence,
not proof of live Discord delivery. The release's historical rollback target was
`c494022e924994435496c3e4f0722eb781460380`; later releases supersede that target.
Evidence is retained in `/tmp/wu-strike-streaks-release/` (`live.json`,
`mongo-postcheck.json`, `strike-comparison.json`, `activation-fresh.log`).

### Later — streak and departure display

- Discord `/strikes replacements` shows “Left clan” for departed accounts in grace (prompt 223).
- After 48 hours but before the next sync, a mover's mark disappears from lists;
  the next sync clears the stored mark. This display interval is accepted.
- Put departure age inline with the label, such as “Left clan · 6 h ago”.

### Saved-final scan recovery (2026-10-30)

Mongo's default BSON datetime decoder returns naive UTC values. The automatic
monitor normalizes a saved final's `next_check_at` and `end_time` through the
existing `utc()` helper before comparing them with an aware current time. This
applies both to the retry deadline and to the storage owner's next-check/backoff
calculation. It does not change war eligibility, strike counts, or streak rules.

A clan-level failure now records `War processing failed` on that clan's tracking
row and proceeds to the next clan. Cancellation still propagates. If the database
also refuses the tracking write, the failure is logged and the scan still proceeds;
no healthy result is invented. Diagnostics include the exception class and the
file/line/function traceback chain, without logging upstream exception bodies,
credentials, or player payloads.

Regression coverage round-trips deadlines and saved finals through BSON, checks
future deadlines remain deferred, retries a saved complete final exactly once,
and proves a broken first clan cannot block a later clan's still-visible ended
war. The isolated release-backup replay restores Mongo archives locally and uses
recorded official GET responses with fake roster/strike processing. It demonstrates
scan recovery, not live Discord delivery or the outcome of live strike processing.
Any ended war without a captured complete final still follows the existing review
path; this fix does not automatically import missing historical wars.

## Strikes UX polish — prompt 37

Name and Discord-linked Add-strike suggestions use saved profiles, latest ledger
names, and tracked clan membership; they do not fan out to live player lookups.
An exact player tag still uses the authorized public provider. Missing saved TH
or clan information stays unknown. Suggestions remain capped at 25.

Import results count each stored candidate once, including candidates that were
already present when the preview was made. This applies to regular and CWL
history, preserves the preview approval/exclusion rules, and retains the insert
race check. Removing a strike accepts a trimmed reason of 1–500 characters at
both the HTTP and storage boundaries.

At the configured limit the account says “Limit reached”; only higher counts say
“Over limit.” The account detail keeps Add strike, while Refresh records and Find
war remain on the account list. Row action names identify the date and opponent.
The isolated browser checks cover 360×800 and 1440×1000: import/result copy,
compact detail controls, row actions, focus return, discard confirmation, errors,
44px targets, minimum 12px text, contrast and horizontal overflow. No live
notifications or production writes are part of these checks.

Prompt 41 completes shared singular/plural count labels, including history-only
records and selected records. On phone account details the tracking box is hidden
and Players, Status and Add strike share one row; desktop remains unchanged.
The browser regression requires three complete visible rows and a first row at
or above 560px at 360×800.

Import counters retain one documented overlap: if another request inserts an
excluded candidate after preview, it counts as both submitted excluded and an
observed duplicate. No row is inserted by that excluded selection.

## No-attack opponents and reviewed correction (prompt 40)

The opponent exclusion was retired by prompt49. NO WAR now follows normal strike
rules. The old list is cleared during release; existing history and the50 removed
strikes remain untouched. FWA mismatch wars instead use confirmed war-plan receipts
scoped to the strike guild. Exact clan/opponent tags and war end identify the war;
only bound receipts participate when a matching bound receipt exists. Mismatch
wars are streak-neutral. Missing or ambiguous plans and non-FWA clans use normal
rules. The mismatch history filter is accepted by both the route and storage.

Scanner failures defer due work and queued staff retries for two minutes; failed
requests are retained, while successful scans consume only their matching
request timestamp. A failed begin records a safe error without overwriting a
newer scan token. Cancellation still propagates.

`StrikeService.no_attack_correction` is dry-run unless supplied its reviewed
fingerprint. Its fixed two war keys are in `utils/strike_no_attack.py`. The
review lists every target row and fingerprints all unrelated rows. Apply stops
on stale input or evidence of affected streak receipts/watermarks before any
write. It soft-revokes unremoved strikes and relabels one-missed rows as neutral,
with actor `Ruggie (approved 2026-10-30)` and reason `No-attack war (NO WAR)`.
No physical deletion or automatic historical backfill occurs. Re-running a
completed plan is a no-op. If a partial apply fails, review a fresh remaining
plan; do not automatically replay the old plan.

Release requires Claude acceptance, fresh verified backup, scanner stopped for
the correction, exactly the reviewed 50 strike revokes plus two neutral rows,
account-by-account active-count reconciliation and unchanged unrelated row
hashes. Affected streak state must be proven neutral or reviewed explicitly.
The correction has only been rehearsed against an isolated backup database;
production correction and release are pending. Runtime rollback restores old
bot/backend/frontend assets, never silently restores the database or reverses
approved audit removals.

### Replacements redesign verification (October 30, 2026)

The isolated 273-account / 816-strike fixture preserves the strike ledger across
navigation and draft cancellation. Checks cover 360×800 and 1440×1000, both
Strikes/Replacements Back directions, clan+tag and tag-only links, multiple open
clans, remembered filters/scroll, the in-place priority editor, recruit matching,
44px control targets and 12px minimum control text. The desktop recruit box stays
beside Top 10. A browser-found unmount scroll overwrite has a regression test.
The existing compact Strikes detail density check remains in force.

Backend regression coverage includes 48-hour removal/rejoin, authorization,
malformed filters, paging, unknown weights, stale add/edit/clear and unchanged
strike history. Six deliberate faults were caught: default one-strike inclusion,
priority-free Top 10, ignored tag links, lost Back state, native confirmation and
stale writes. Full suites passed 4,995 backend tests (21 skipped, 162 subtests)
and 1,046 frontend tests. These fixture checks do not prove live Discord delivery.

With provider weights restored in the review correction, the same fixture
returned 165,115 bytes before and 9,114 after. Warm in-memory API measurements
were about 19ms before and 16ms after; these are
not production latency measurements. The browser reached the new initial view
in about half a second on this host. The first response contains summary/Top 10
metadata; expanded clans fetch their own bounded pages. Unknown weight values
remain available in the ordinary list, but are excluded from recruit matching.

### Replacement review corrections

The list resolves provider weights even without a recruit filter, then applies
saved overrides; it does not assume strike profiles contain an upstream weight.
Deep links use exact tags. Town Hall choices combine the shared registry,
loaded accounts and current selections.
Recruit matching says “Within current filters” and places its live result count
and best-three cards directly under Match at narrow and wide widths.

After a stale edit, Reload retains the draft and displays the latest saved
priority/note alongside it. Explicit Save overwrites that visible revision;
Clear uses that same reloaded revision. Adding an already marked tag shows its
saved value and requires Edit instead, prefilled with the saved note. It cannot
silently replace the mark from an empty Add form. These paths use the existing
storage owner and authorization; no Discord writes or new storage are involved.

Review-correction verification: 4,996 backend tests passed (21 skipped, 162
subtests), 1,048 frontend tests, type-check/build and the complete layout suite.
Eight additional faults were killed: profile-only weights, missing revisions
on add/update/clear, stale edit/clear revisions, missing reloaded note, and
blanking an existing note. At 360/1440px, the first recruit result is less than
300px below Match; filters, scroll return, 44px controls, readable labels, no
horizontal overflow, and the fixture strike ledger remained verified.

### Replacements conflict after another staff member clears a mark

Reload after a revision conflict preserves the local priority/note draft and
shows `Saved by someone else: Not marked (cleared)` when the saved priority is
null. It never labels a removed mark as Normal. The existing explicit Save and
Clear actions still use the reloaded revision; Reload itself does not write.
The regression simulates the other staff member's clear, the 409 and Reload,
then verifies the saved-state message and retained draft. Restoring the old
`|| "normal"` fallback is killed by that regression.

### replacements-2 release and smoke (2026-10-30)

PR80 released as tag `replacements-2`, revision
`7b1429d68c7c99dee0db55bf36d336b877c007e9`, across frontend, backend and bot.
Public `index-NjsFCoY4.js` SHA-256 is
`c591a4658058d8d3dd2869483e86478a774d3dbfaaa82ea1229324a6828e9528`.
The backend cwd and bot HEAD matched; readiness required two consecutive public
config 200 responses. Protected anonymous endpoints denied access and both
journals were clean. The first scanner pass covered 25 clans, zero finalized
wars and eight behind.

Verified backup: `.local/replacements-2-backup-20261030T215222Z`.
Protected SQLite values, 155 signups, four publications and seven saved lineups
were unchanged; active strikes remained 3,558. Twelve Mongo collections and raw
moderation-settings parity passed. Rollback retains data and restores code to
`370797052fc0238632916af785174ff730292ef4`. Activation evidence is retained in
`/tmp/wu-replacements-release/live.json` and adjacent audit files.

Integrated verification passed 5,015 backend tests (21 skipped, 162 subtests),
1,060 frontend tests, TypeScript/build and all layout stages across split runs.
An obsolete browser assertion was updated to expect the already-approved full
weight validation; no application behavior changed in that correction.

Claude's read-only production smoke passed at 360px: 229 accounts with three or
more strikes, manual marks first in Top 10 with weights, collapsed summaries,
present-only Town Hall choices, no missing row weights, and recruit matches
below Match. No 4xx/5xx or horizontal overflow appeared. Nothing was marked,
edited or saved; this is not proof of live Discord delivery.

## Bounded activity and strike-history retention (prompt54 PR A)

Missed last war uses the saved war record. If that record is incomplete, it uses imported ClashKing records for the same war.

For incomplete or abandoned snapshots, this read-only fallback requires at least
one `capture_source='clashking_import'` row for the exact guild, clan and derived
war key. The import write path runs `validate_war` with `complete=True` before
saving these rows; this is evidence of accepted complete source data, not proof
of an atomic or exhaustive ledger import. Preview expiry does not affect it.
Regular win-plan wars save only missed rows; neutral plans can save every
member. Imports can save only a partial ledger, so the fallback never claims
that everyone attacked. If no imported row has two misses, it says
`No missed attacks in the imported records.` If all accounts with two misses
have left, it says
`No missed attacks for current clan members in the imported records.` Rows
with two misses count regardless of strike kind. Current clan members are
shown with current-war positions, followed by grey Discord subtext
`-# From imported records.` Without an imported
row, the result stays unavailable; an older war is never substituted and the
button never calls ClashKing. Finalized and observing snapshots retain the
saved-snapshot path. The query uses the existing `(guild_id, war_key)` index;
there is no new index, schema change, migration or write.

See [member activity](member-activity.md) for the official API signal list,
hourly rate, bounded player documents, raid evidence rules and rollout gate.
Strike records receive a dedicated `purge_after` 90 days after war end/manual
creation. Finalized snapshots retain 60 days; incomplete placeholders retain 90
days. Unresolved review wars never TTL, and resolved audit snapshots retain 60
days from staff resolution. Existing active expiry remains 60 days.
Current streak count and war watermark remain on strike_profiles, independently
of retained history. Replacement notes/marks, settings, leave and exempt roles
are never TTL collections. Imports remain restricted to 60 days; direct ingestion
rejects war data beyond 90 days so purged history cannot reappear.

TTL indexes are created only by the explicit backup-and-restore migration,
not startup. Before the approved production migration, stop the strike writers
for a consistent backup/restore and verification window, retain the local dump,
and record protected counts/streaks/eligibility and collStats before and after.
The maintenance command aborts if pending streak receipts remain. Resume the
writers only after verification, then inspect the first-hour activity logs.
These are release requirements; fixture tests are not production backup proof.

### Quarantined war resolution

`POST /api/cwl/strikes/tracking/resolve` requires the existing `strikes` manage
grant and CSRF protection. It takes `war_key`, displayed `review_revision` as
`revision`, and a nonempty reason of at most 500 characters. A CAS permits one
resolution and returns 409 for a stale/already-resolved request. The snapshot
records actor, reason, time and the new revision, clears the hold, and retains the
audit receipt for 60 days from resolution. It does not invent or import a missing
strike. PR A supplies the backend action; PR B adds the button to Find war.

## Unified family activity page (prompt 54 PR B)

`/strikes` and `/replacements` now use one Strikes & replacements page; the latter
starts with Marked for replacement selected. Legacy clan-prefixed URLs remain
aliases. One read supplies family activity and strike signals, then URL-backed
filters, sorts and pagination run locally. Existing history, add/remove, priority,
Leave and Settings flows keep their grants and revision checks. Recruit matching
is an explicit collapsed tool. Counts formerly described as lifetime now mean
last 90 days. See [member activity](member-activity.md) for capture/retention and
[page review](strikes-activity-page-review.md) for permissions, limits and checks.


Batch 367 uses local finalized strike war snapshots for the 60-day activity history. Individual incomplete observations remain unusable barriers. An incomplete copy of a war whose end time moved is ignored when the full copy exists. ClashPerk supplies import war summaries and complete war details, with a 7-day default and a 1–60 day range. New imports use `clashperk_import`; historical `clashking_import` rows remain imports and both sources are excluded from strike DMs. Last-seen start values use one ClashPerk clan lookup for eligible unobserved members, accept only the last 90 days, and never overwrite an existing observation. Only finalized snapshots expire after 60 days. Enabling or changing production TTL indexes requires separate authorization.

## December 2026 historical FWA cleanup (batch 369)

The one-time `tools/maintenance/fwa_non_win_strike_cleanup.py` tool applies the win-plan-only rule to active FWA war strikes: lose, blacklisted, mismatch and no-plan rows are revoked, never deleted, with reason `Rule update: FWA strikes only for win-plan wars (Dec 2026)`, maintenance actor `-369`, and `rule_cleanup=fwa-non-win-2026-12`. Official captures and every `IMPORT_CAPTURE_SOURCES` value are included. Captured row/snapshot clan type takes priority over current clan type; Main, manual, CWL, expired and previously removed rows remain untouched. Per Shaka's cutoff clarification, war end must be at or before **2026-12-14 19:03 UTC**; old undated rows qualify, while explicit insertion/creation metadata later than that cutoff excludes the row and is separately listed as `created after the rule change`. The shared war-plan lookup has a cleanup-only `ignore_late=True` option: provably late receipts are discarded; late-only/missing receipts mean `no_plan`; valid on-time win receipts protect the strikes. Ambiguous on-time or malformed receipts and lookup failures are skipped and listed. Default intake lookup behavior is unchanged. No notices, DMs, Discord posts, streak/profile changes, restart, index or schema migration is performed. Default dry run writes JSON and Markdown reports with full row IDs/digests, per-clan/outcome counts, configured-limit impact, top accounts and skipped evidence; it copies no display names or staff notes. The approval hash binds only cleanup, cutoff, target and the selected row IDs/before digests/outcomes/reasons. Counts, groups, skipped evidence and the historical unrelated digest remain informational. Apply reconciles the original writes with a fresh selection before backup checking, then revalidates immediately before writing; newly eligible candidates, changed active rows or changed outcomes stop with zero writes. Natural expiry with an unchanged row and ordinary staff revocation are listed as `expired_since_plan`/`revoked_since_plan` and skipped without writing. Staff revocation must have valid normal revocation metadata and reconstruct the original before digest after removing those fields; preexisting overwritten revocation metadata or any other row drift cannot be proved from a digest and requires review. A missing fallback clan type is listed as `Clan type unknown`. Every write still atomically compares the complete stored row and records bounded revocation timing plus a minimal durable undo receipt. Each row's expiry is checked again at the client immediately before submission and inside its full-row Mongo compare-and-set using the server query clock (`$$NOW`); legacy ISO expiry values are converted to dates. An unchanged row that expires during submission is confirmed with a server-time read predicate and skipped without retry; other failed comparisons remain conflicts. Explicit fixture `now` overrides use that fixed clock for both predicates. The post-audit checks that same-plan receipts exactly match confirmed changed IDs and that no row outside the original plan carries a `rule_cleanup` field, regardless of its value; normal concurrent intake, staff edits to unrelated rows and other unrelated ledger writes do not block the run. The backed subset can shrink after verification but can never expand. A zero-applicable invocation is an explicit no-op. A failure reports confirmed/remaining/uncertain IDs and is never automatically retried. Undo with the original report/hash restores only fields this tool changed, preserving prior presence/null values, leaves unchanged or verifiably externally staff-revoked never-applied rows alone, and refuses any intervening edit to a cleanup receipt; interrupted applies and pending timing confirmations are recoverable from their row receipts. JSON report outputs and Markdown companions are reserved before writes with mode 0600, and results are printed before saving. Review the counts before separately authorizing production `strike_records` writes; Shaka approval covers merging this tool only. No cleanup application has been performed by batch 369.

Operate from a clean checkout, with an explicitly supplied `MONGODB_URI` and existing collection routes, using `PYTHONPATH=. python tools/maintenance/fwa_non_win_strike_cleanup.py --dry-run --output /home/ruggie/wu-handoff/reports/fwa-cleanup-plan.json`. The normal backup/isolated-restore verification is run **externally** after that report. Apply requires `--apply --plan HASH --report PATH --backup-evidence PATH --output NEW.json`; undo requires `--undo --plan HASH --report PATH --output NEW.json`. Before production apply, Ruggie must write `apply FWA strike cleanup <hash>` explicitly naming the `strike_records` write in the Loop thread. Production dry run and apply are separate future operator steps, not part of tool publication. Record an actual application in `docs/release-history.md` only when it occurs.

The UTF-8 JSON backup evidence is an operator attestation binding the exact verified normal-backup snapshot and restored artifacts: `verified: true`, full 64-hex `snapshot_id`, `verified_at` UTC timestamp, exact report `target`, `plan_hash`, `report_sha256`, and path/SHA-256 pairs `backup_path`/`backup_sha256`, `metadata_path`/`metadata_sha256`, `manifest_path`/`manifest_sha256`, `verification_path`/`verification_sha256`. A nested `restore_verification` object must repeat `snapshot_id`, `target`, the four artifact SHA-256 values and `verified_at`, explicitly attributing the successful isolated restore to those exact artifacts. `backup_path` is the retained restored `DATABASE/COLLECTION.bson.gz` for the routed strike ledger; metadata is its adjacent `.metadata.json.gz`; manifest is the normal backup's `manifest.json`; verification is retained normal isolated-restore output containing `Mongo restore verified:`. The gate checks artifact hashes, namespace, manifest database/time, before hashes for every original plan row still applicable after reconciliation. Expired or externally revoked skipped rows need not match or appear in the dump, and unrelated live intake is not frozen. Artifact, namespace, manifest, restore-attribution and post-dry-run time checks always run even for an empty checked subset. It does not rerun backup/restore, contact production to verify a snapshot, or independently authenticate the operator's attribution of the verification output to that snapshot. Keep the exact snapshot/dump/metadata/manifest/log together, and obtain normal external restore verification; a fabricated attestation is outside this gate's trust boundary. Backup must follow the reviewed dry run and preserve every still-applicable selected row at its approved before hash. New unrelated intake and natural expiry do not invalidate approval; newly eligible rows, changed active candidates or uncertain evidence require a fresh reviewed plan rather than bypassing the gate.

A war keeps one saved record when its end time moves. War plans match by end time, else by opponent and preparation start. Previous end times remain in the saved record for audit. Existing strike records under an earlier end time stay intact and their accounts are excluded from a second strike or streak event for that war. The monitor logs the preserved record count. Existing historical duplicate snapshots are not backfilled.

Once final ledger processing starts, the saved final end is fenced until that pass completes, including after a restart. A later end-time observation cannot race it into a second player event; the monitor resumes the retained complete final.
