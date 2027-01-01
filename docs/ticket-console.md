# Ticket console — implemented design

Decided 2026-08-17, in mockup review. **Supersedes Part 2 of
[thread-ticketing-proposal.md](thread-ticketing-proposal.md)**. That proposal
is retained as research; its rollout and migration instructions are no longer
operator guidance. This file is the equivalent of
[todo-dashboard.md](todo-dashboard.md) for `/todo`: the "as decided"
description, not the research trail. For setup, daily operation, and recovery,
the [ticket console operations guide](ticket-console-operations.md) is the
operator source of truth.

During coexistence, `/ticket` and `button_store` remain the legacy authority;
the console and `/tickets` use the v2 `tickets` authority. Rollout changes
new intake routing without converting existing tickets.

The console queries only thread-v2 and completed-clone rows in `tickets`. It
does not count or search un-cloned legacy channel rows in `button_store`; use
the legacy `/ticket` workflow for those tickets.

Design reference: an interactive, clickable HTML mockup
([ticket-console-mockup.html](ticket-console/ticket-console-mockup.html), single self-contained file) was built and
iterated during implementation, including example ticket threads and bot
panel copy. It remains a visual reference, but the implemented Discord panels
and the operations guide take precedence wherever the mockup differs.

The implementation corrections in §4 and §5 are authoritative. In particular,
search filters do not live in a modal, and Chocolate is always a human-reviewed
link-out rather than an automatic verdict.

---

## 1. One console for both clan types

The staff console is "Ticket Command". It consists of two stacked, bot-owned
messages: a read-only statistics panel and an open-ticket action panel. All
four ticket types (Main, FWA, Add account, Staff) appear in the action panel.

## 2. Two persistent panels with private ticket actions

The first panel contains the current totals, Main/FWA breakdowns, charts, and
flag summaries. It has no buttons, dropdowns, or footer.

The second panel has an "Open tickets" header and three type dropdowns, one
row each:

| Dropdown     | Placeholder             | Tickets                |
| ------------ | ----------------------- | ---------------------- |
| New recruits | `New recruits (N open)` | types `main` and `fwa` |
| Add account  | `Add account (N open)`  | type `account`         |
| Staff        | `Staff (N open)`        | type `staff`           |

Each dropdown lists up to 25 open tickets, oldest first (`created_at`, then
`_id`), via `store.list_open_by_types`. An option shows the ticket's readable
label `Type #n · name`, the type emoji (🏆 main, 💎 fwa, ➕ account, 💬 staff),
and `type · opened YYYY-MM-DD UTC`. Labels use the stored display name rather
than making a per-row flag/name lookup. When more than 25
are open the placeholder adds ` · 25 shown`; the rest stay reachable through
Find and Browse. A type with no open tickets shows one "No open tickets"
option and the dropdown is disabled. N comes from `console_counts`.

Selecting an option opens the same private details panel that View Details
formerly opened (`ticket_v2_hub_open` delegates to `ticket_hub_details`). It
rechecks recruiter access, `perms.can_handle` for that ticket's type, and that
the ticket is still open; otherwise the clicker gets a private notice and
nothing is written. The details panel holds the thread links and the
Approve / Deny / Close (Done for staff) actions. The shared message never
changes for one person's selection.

Below the dropdowns: Console tools (Find Ticket, Browse Tickets, Member History,
Check flags, Refresh), then Create for Recruit and Admin Settings, then a footer
"**N open tickets** · Oldest first", the update time and the total-ticket
count. There is no paging. Old `ticket_v2_hub_page:previous` / `next` and the
old `ticket_v2_hub_details` / `ticket_v2_hub_closure` ids stay registered so
components on older messages still answer (page ids just refresh). The panel
uses 20 components, well under Discord's limit of 40.

Ticket decisions and details are private to the clicking recruiter. They never
replace the shared action panel with a personal result. Each private action gets
its own authorization and state checks. Concurrent decisions still use the normal
status/revision safeguards.

Both messages have durable bindings in the console's MongoDB state. Creation,
approval, denial, and flag changes refresh the shared panels automatically.
Interrupted publishing and missing messages are repaired without creating another
console. Private detail panels remain snapshots; select the ticket again in Ticket Command to see the
latest state.

## Staff-created tickets

**Console tools → Create for Recruit** opens a private form owned by the clicking
recruiter. Select a server member, choose Main or FWA, then select Create Ticket.
The button is disabled until both selections are made. Cancel closes the form
without creating a ticket.

Live creation uses the regular ticket workflow: the selected recruit owns the
candidate thread, receives the normal questions and access, and gets the usual
recruiter workspace and notifications. The recruiter who initiated creation is
recorded separately as `opened_by`. An existing open ticket is linked rather than
creating another. The completion panel links both the recruit and staff threads.

Isolated test creation requires an active testing window and permitted participants.
It uses separate test storage, numbering and guarded thread parents, keeping the
normal console counts and notifications unchanged. The form identifies its mode
before creation; being a tester does not silently convert a live request into a test.

## 3. Native overview with a readable status strip

The statistics message keeps its title and Main/FWA breakdown as
Components V2 text. Main/FWA retain their crest thumbnails. The supplied flag
artwork appears in four separate slim, full-width Pillow rows, with a real
native Separator after each row: this keeps each icon, label, and count large
on mobile without the oversized footprint Discord gives a Section thumbnail.
Gallery descriptions carry the flag counts for assistive technology. Only the
three Approved/Open/Denied totals are rendered as a compact 720×250 Pillow
strip; this prevents a full dashboard image from being shrunk until its labels
are unreadable on mobile. The statistics panel has no footer. The action panel carries the relative
update time and total ticket count below its controls. Each
current native clan-bar image scales its segments to that clan's own total, so
a nonempty bar reaches its rounded right edge.

The pragmatic/max-flash split in the original proposal (§2.4–2.5) is
resolved: **build max-flash.** Every "free" item in the old flash column
(state-driven accent color, `<t:…:R>` relative timestamps) ships. The one
item flagged as a real dependency — the server-rendered PNG chart — ships
too, as the header, not as an addition to a text Section: it _replaces_ the
Section+Thumbnail+stat-text block from §2.4 entirely. One Pillow image
(`ticket_overview.png`, redrawn by `refresh_hub()`, no Cloudinary needed —
it's a message attachment, not a stable-URL asset) carries the open/
approved/denied counts, the by-clan-type breakdown, and the flag counts in
one glance, at a fraction of the component cost of the equivalent Section
markup.

The ANSI-table option from §2.5 is still not built — still undocumented,
still mobile-hostile, still fought the select-as-list for the same screen
space. Nothing changed there.

### 3.1 The chart is a raster attachment — Discord's component rules don't apply

Worth stating plainly because it was a live source of confusion during
review: `ticket_overview.png` is a **PNG attachment**, not components. The
40-component / ~4000-character budget in §4 governs the message _around_ it
and nothing inside it. Layout, color, typography and iconography in the
chart are unconstrained — the only real limits are Pillow and the fonts
present on the deploy box.

### 3.2 Palette — vibrant, no colorblind constraint

| Role                | Hex                               | Notes                               |
| ------------------- | --------------------------------- | ----------------------------------- |
| Approved            | `#4bce7a`                         |                                     |
| New / open          | `#4a90f5`                         |                                     |
| Denied              | `#f0555a`                         |                                     |
| Blacklisted         | `#dd1c1d`                         | sampled from the supplied flag icon |
| Previously denied   | `#ffcc00`                         | sampled from the supplied flag icon |
| Not loyal to WU     | `#f17511`                         | sampled from the supplied flag icon |
| Ghosted             | `#08c3fa`                         | sampled from the supplied flag icon |
| Canvas / card       | `#0b1018` / `#111822`             |                                     |
| Ink / muted / faint | `#f2f3f5` / `#b5bac1` / `#80848e` |                                     |

Card fills are the accent blended toward the background (`tint()`, 16–18%)
with a 1px accent outline — not flat gray panels.

⚠️ **An earlier version of this file specified a different palette
(`#43a25a` / `#7b83f0` / `#e0656a`) validated with the `dataviz`
colorblind/CVD six-check battery. That is rescinded and must not be
reinstated.** Colorblind safety was never a requirement here — it was
self-imposed during design and explicitly struck: _"I don't like the
colorblind version and we don't have color blind and I never made that
something for you to follow. I just said Non Native English speakers."_
The four flag hexes above are sampled directly from the artwork rather
than chosen, so they match their icons exactly. The only standing
audience requirement is the plain-English copy rule in §8.

### 3.3 Chart layout, as decided

Top to bottom, full width (`1400×740`, 2× supersampled then downscaled):

1. **Header** — hand-drawn bar glyph, `Ticket Console — overview`, and a
   counts subtitle (`8 tickets · Main 3 · FWA 5`). `updated just now` with a
   refresh glyph sits **top-right**. No bot logo or emoji is drawn into the
   chart — the bot's own Discord avatar beside the message is the only
   branding needed, and duplicating it inside the image was rejected.
2. **Three status tiles** — Approved / New-open / Denied, **full width,
   equal thirds**. Tinted fill, accent outline, a circled icon badge in the
   top-right of each tile, oversized count, label beneath.
3. **By clan type** — one row per type. Real Main/FWA badge artwork, the
   type name, a plain-English breakdown line (`1 approved · 1 new/open · 1
denied`), a segmented bar, and `N total`. This retained full-overview
   reference uses its original shared comparison scale; the current native hub
   uses separate per-clan bar images described above.
4. **Flags** — directly _underneath_ by-clan-type (moved there deliberately),
   as four slim full-width artwork rows: icon, label, count.
5. **Footer** — one monospace line: `drawn by WU Wizard · attached to the
message · redrawn when a ticket changes`.

### 3.4 Icons: real PNG assets or hand-drawn shapes — never emoji glyphs

**No Unicode emoji is ever rendered through a font in this chart.** Color
emoji support across Pillow builds and server font setups is unreliable, so
an emoji that looks right locally can render as a box, a mono glyph, or
nothing at all on the Hetzner box. Two sanctioned approaches only:

- **Supplied artwork**, pasted with real alpha (`paste_icon()`, cropped to
  content via `getbbox()` and centered) — seven assets, all verified as
  genuine RGBA transparency, not white-matted:

  | Asset                    | Used for                                    |
  | ------------------------ | ------------------------------------------- |
  | `flag_blacklisted.png`   | Blacklisted — red slash over WU wings       |
  | `flag_denied_before.png` | Previously denied — yellow warning triangle |
  | `flag_not_loyal.png`     | Not loyal to WU — orange broken heart       |
  | `flag_ghosted.png`       | Ghosted — cyan supplied artwork             |
  | `flag_flew_the_coop.png` | Flew the Coop — purple supplied artwork     |
  | `clan_main.png`          | Main clan badge                             |
  | `clan_fwa.png`           | FWA clan badge                              |

- **Hand-drawn PIL primitives** for everything else — plain geometry, no
  font dependency, identical on any box. In use: check, plus and × (the
  three status-tile badges), the refresh arc, and the header bar glyph.

The production renderer and these seven production assets are listed in §10;
the similarly named renderer under `docs/ticket-console/` is a standalone
visual reference only.

### 3.5 Clan status bars

The live Components V2 hub keeps the Main and FWA names and counts as native
text. A compact, text-free PNG directly beneath each clan section restores the
colored distribution bar: approved is green, open is blue, denied is red, and
closed/no-decision is neutral. Both bars share one scale based on the larger
clan total, so their lengths compare volume as well as outcome mix. An all-zero
clan renders as a neutral track. The two small attachments are rendered in
worker threads with the existing overview image, never on the gateway loop.

## 4. Search — three input types, and a hikari correction

**Inputs, and only these three:** Discord ID, player tag, or username.
Nothing else. The bot validates the text after submit:

| Input         | Rule                               | Rejection copy                                                                                     |
| ------------- | ---------------------------------- | -------------------------------------------------------------------------------------------------- |
| Discord ID    | 17–20 digits, numeric only         | "That is not a Discord ID. A Discord ID has 17 to 20 numbers. Ticket numbers do not work here."    |
| Player tag    | starts `#`, then 3–9 alphanumerics | "That is not a player tag. A player tag is 3 to 9 letters and numbers after the #."                |
| Username      | 2–32 chars, `[\w .-]`              | falls through to username, no separate error                                                       |
| anything else | —                                  | "Use a Discord ID, a player tag (start it with #), or a username. Enter only one of these values." |

Entry points: the `🔍 Find a ticket` button on the console, and a
`/tickets find` slash command reachable from anywhere (not just the channel
the console lives in) — mirrors the original proposal's Archive row (§2.1),
whose entry points are `/tickets history member:@user` and
`/tickets find` (`/tickets console` is the Queue's entry, not the
Archive's).

### ⚠️ Correction: Status/Clan-type cannot live inside the modal

The mockup's "Find a ticket" modal shows a text field _and_ two select
dropdowns (Status, Clan type) in one submit. **That is not buildable on this
stack.** [`components-v2-in-hikari.md`](components-v2-in-hikari.md) already
established why, for a different feature, and it applies verbatim here:

> `ModalActionRowBuilderComponentsT = TextInputBuilder` — that is the entire
> allowed set, at 2.3.5 _and_ at 2.5.0. `LabelComponentBuilder` does not
> exist in any hikari version, and Discord requires selects in modals to be
> Label-wrapped. Multi-axis filtering must therefore use select menus on a
> message (one interaction per axis), with modals reserved for **free-text
> input only**.

Re-checked 2026-08-17 against hikari's current `latest` docs — still no
Label builder. This is not a stale finding.

**Corrected flow:** the modal carries the text field only (now genuinely
optional — a blank submit is "show everything"). Submitting opens the
ephemeral results panel, and Status/Clan-type live there as two ordinary
message string selects (`min_values: 0`, clearable), each re-rendering the
panel in place — the exact mechanism §2.4 already specified for the old
in-console filters, just relocated to the results panel instead of the
shared console or the modal. Search filtering stays in its private results
panel; the shared console now uses the two-message layout described above.

Budget check on the results panel, worst case (10 results, the existing cap
from §2.6, unchanged): container 1 + heading Text 1 + 2 filter-select rows
(2 each) 4 + separator 1 + 10 result rows (Section + Text + Button accessory,
3 each) 30 + New-search row 2 + footer Text 1 = **40 of 40.** The original
10-result cap (§2.6: "top 10 with jump links, never a browsable list") must
therefore hold.

## 4.1 Browse tickets — a paged list, no query

**Browse tickets** sits next to **Find a ticket** on the shared console. It
answers a different question than Search: not "find this one applicant" but
"show me what's queued" — so instead of a free-text query it is three single-
choice filters (Status, Type, Period) plus Prev/Next paging, 10 tickets per
page, newest first.

Entry point: the `📋 Browse tickets` button opens a fresh ephemeral panel with
every filter defaulted to "All" and page 1, the same `_execute_private_panel`
mechanism Find already uses. From there, the three selects
(`min_values: 1`, always one value chosen — never the clearable
`min_values: 0` selects Search uses, since Browse always shows _some_ list)
each re-render the panel in place and reset to page 1; Prev/Next re-render
one page over, clamped at the ends. Choosing a ticket from the **Open a
ticket** select opens the same ticket detail panel Search's View buttons and
the Ticket Command dropdowns open (`_ticket_detail_panel`).

Each row: `{TYPE} #{number} · {mention} · {status emoji + word} · <t:created:R>`,
one page per Text block (not a Section per row — Browse has no per-row
button, so it does not need one, and packing 10 rows into a single Text
keeps the panel to 9 components total against the 40 limit, well under
Search's worst case above).

**Index:** `store.browse`/`store.browse_count` build on `RUNTIME_FILTER`
(thread tickets only) the same way `store.search` does. A status-filtered
browse uses `thread_v2_status_created` — its `partialFilterExpression` is
just `RUNTIME_FILTER`, not a specific status, so any thread-ticket query
implies it regardless of which status is chosen. But ESR (§2 of
`docs/mongodb-refactor.md`) needs equality on that index's leading field
(`status`) for the trailing `created_at` sort to be servable from the index;
a bare "All status" browse has no equality on `status` at all, so it cannot
use that index for the sort without an in-memory fallback. `store.browse`
therefore omits the `status` key from the query entirely for "All" (rather
than an `$in` over every known status), and a second index,
`thread_v2_created` (`[("created_at", -1), ("_id", -1)]`, `partialFilterExpression:
RUNTIME_FILTER`), serves exactly that case.

**Custom range:** the Period select's fifth option, "Custom range…", swaps
the panel to a small four-select editor — From year, From month, To year,
To month, plus Apply/Cancel — instead of adding a free-text date field.
Years run from the oldest thread ticket's `created_at` year (`store.find(mongo,
{}, sort=[("created_at", 1)], limit=1)` under the default `RUNTIME_FILTER`,
falling back to the current year with no tickets yet) through the current
year; months are the 12 names. Apply validates From ≤ To as a "YYYY-MM"
string compare (zero-padded, so it sorts correctly) and, on failure, stays on
the editor with a red inline notice rather than losing the in-progress
selection. On success it commits `period: "custom"`,
`custom_from`/`custom_to: "YYYY-MM"`, and `page: 1` to the browse state row,
and returns to the list with the Period select showing `Custom: Jun 2025 –
Jun 2025` as its placeholder instead of a fixed label. The four in-progress
selections persist to the state row too, as `custom_from_year`/
`custom_from_month`/`custom_to_year`/`custom_to_month`, so paging between the
four selects (and reopening the editor to tweak an already-applied range)
survives each individual selection.

`_browse_since` returns a `(since, until)` pair: every preset keeps `until`
`None` (open-ended), while Custom range sets `since` to the first moment
(UTC) of the From month and `until` to the first moment of the month _after_
the To month — exclusive, so a December `custom_to` rolls into the following
January correctly. `store._browse_filter` takes `until` alongside `since` and
adds it to the same `created_at` sub-document as `$lt`; `store.browse`/
`store.browse_count` accept and forward it. This still lands on
`thread_v2_created`: a range on the sort key itself (`$gte`/`$lt` together,
or either alone) does not require equality the way the status index does, so
the "All status" Custom range case still sorts from the index rather than
falling back to memory.

## 5. Flags and FWA Chocolate — implemented staff flow

Four flag kinds are staff-authored and match a ticket by Discord ID **or** any
verified player tag — one confirmed by the linked-account sync or recorded by a
recruiter through **Manage flags**. A `#TAG`-shaped token an applicant merely
types in their thread is stored separately as a mentioned tag; it is a search
hint only and never joins this identity, so it cannot bind an applicant to
someone else's flag. Either identity match is sufficient, and only one kind
blocks approval:

| Kind              | Blocks Approve?   | Source                                           |
| ----------------- | ----------------- | ------------------------------------------------ |
| Blacklisted       | **Yes**           | FWA ban verified by a recruiter on FWA Chocolate |
| Previously denied | No — caution only | Warriors United ticket history                   |
| Not loyal to WU   | No — caution only | Warriors United recruiter note                   |
| Ghosted           | No — caution only | Warriors United recruiter ghosting report        |

The chart uses **PREVIOUSLY DENIED** for the
`Previously denied` count. **Blacklisted**, not “On blacklist,” is the
authoritative blacklist label. Blacklist state is binary, not tiered; the bot
never renders a “maybe” verdict.

### Check flags is a private read-only lookup

Ticket Command → **Check flags** opens a private panel with **Select a member**
and **Search by player tag**. The tag form asks only for **Player tag**, with
`#ABC123` as its example. It accepts the existing player-tag validation and
normalization; other input says “Use a player tag that starts with #.” Staff
never need to enter a raw Discord ID in this flow.

Both controls use the same recruiter-owned, guild-bound component session and
its existing fixed 24-hour expiry. Member selection, opening the tag form and
submitting it each recheck ownership, guild, expiry and recruiter access. Reads
retain the existing flag reasons and disable user, role and everyone mentions.
The shared no-match wording is “No flag matches that member or player tag.”
Invalid search guidance names members and player tags rather than requesting
an ID. No flag is added, updated or removed by a search. The existing
`/tickets flag-add` and `/tickets flag-remove` commands are unchanged.

Already-posted **Flags** buttons open the new panel through their existing
custom id. The hub layout version is bumped so an ordinary refresh redraws the
label. The old ID-entry modal and its submit handler are removed; a stale old
modal cannot perform a lookup. This change has no migration, backfill or new
storage owner. Component-state expiry is unchanged. Release 276 requires
Ruggie's own release words with Ruggie present.

### Manage Flags is the primary authoring path

Every ticket detail has **Manage flags**. A recruiter can add a flag, update its
reason, or remove an active flag after recording a permanent removal reason.
The manager binds the latest stored Discord ID and every permanently recorded
player tag; account names are display-only. Flag changes refresh matching open
staff panels and the shared console.

The recruiter-only slash commands remain fallback and audit tools when the
ticket-detail panel is unavailable:

```text
/tickets flags identity:<Discord ID or #player tag>
/tickets flag-add kind:<flag> reason:<reason> discord-ids:<IDs> player-tags:<tags>
/tickets flag-remove flag-id:<exact ID> reason:<reason>
```

### Automatic Chocolate checklist uses current accounts only

When an FWA ticket opens, its staff thread automatically receives a single
Chocolate checklist message containing one review link per **currently
linked** account, 20 accounts per page. Past 20 accounts, the message grows
**◀ Prev** / **Next ▶** buttons and a `Page X of Y` line that page it in
place — no new messages are posted, and any recruiter can click through the
list. A later successful account refresh updates that one message in place
and resets it to page 1 when the first page's contents changed; paging
through it does not count as a change and never triggers a redelivery.
Permanently recorded tags that are no longer linked still match search,
history, and flags, but do not stay on the current-account checklist. A
ticket opened before this pagination existed can still have several older
per-page messages in its thread; the next delivery keeps the oldest as the
single paginated message and retires the rest in place.

A failed lookup and a successful result with zero accounts are different states
in the staff copy. Before the first account result is persisted, the staff account
card says **Loading accounts**. Opening messages, member and staff notifications,
and the thread-link reply precede the first account lookup. The existing context
outbox updates the same card after the lookup; it does not create a second account
card. Contact staff tickets skip that open-time lookup. Chocolate can remain
absent until a result is stored. Recovery creates or updates the staff panels
after a result is stored. On a
later failure, the last confirmed current snapshot can remain visible while the
lookup retries. The checklist is staff only; no per-tag `/fwa chocolate`
command is required for the ticket workflow.

Every Chocolate item is only a link to the external review page. A recruiter
must open it, read the site, and use **Manage flags** to record a verified
concern. The bot does not fetch, infer, or save a Chocolate blacklist verdict.

### Newly linked FWA accounts pause approval for review

Approve and deny both force-refresh all linked accounts immediately before the
decision. Approval fails closed if that lookup fails or if it confirms zero
currently linked accounts. It also checks active blacklist flags against the
Discord ID and every verified player tag, including identities discovered by
that final refresh — a tag the applicant only mentioned in chat is never part
of this check.

If an FWA approval refresh discovers an account that was not in the preceding
current snapshot, the ticket remains open. The bot durably queues and attempts a
staff-context and Chocolate-page refresh, then tells the recruiter to review the
refreshed links and click **Approve** again. If delivery is not yet current, the
second attempt remains blocked while recovery retries it. Any still-new account
found on a later attempt repeats the same gate. This is a human-review gate, not
an automatic Chocolate verdict.

Denial does not use the approval gate: a failed or zero-account final lookup
does not prevent denial. A failed lookup is stored with the decision and retried
automatically so the durable staff context and Chocolate pages can catch up.

## 6. Applicant context and ticket history

The bot delivers an automatic applicant-context panel to the staff thread when
a ticket opens and refreshes it when account identity or matching flags change.
It distinguishes the latest current linked-account snapshot from the append-only
set of permanently observed tags. A failed lookup is never rendered as a
confirmed zero-account result.

When a Discord ID or any observed player tag matches an **earlier thread-v2 or
completed-clone** ticket in `tickets` (any status), that same staff context
includes prior-ticket links independently of the flag system. Un-cloned legacy
rows remain outside this console:

> ### This person has opened a ticket before.
>
> Open the earlier thread and read it before you answer here.
>
> **FWA #167** · ❌ Denied — Got his butt hurt and left
> Opened <t:1700000000:R>
> [Open FWA #167]

(`<t:1700000000:R>` is Discord's relative-timestamp markup; it renders
client-side as something like "5 months ago." The last line is a button, not
text — `build_staff_identity_context` in `console.py`.)

Opening-account failures and timeouts remain independent account recovery work.
They do not quarantine the committed thread pair or reset completed opening
delivery. New tickets carry a non-TTL generation-bound opening proof before creation
completion starts its short-lived retention. First-lookup recovery requires that
proof; older tickets without the additive marker retain their existing route.
A bounded process-local cursor advances past pending rows without changing their
receipts, and an open-time result durably queues its context refresh before
returning. No migration or backfill is performed.
Final decision-time account checks are unchanged. One `ticket_open` INFO line per
committed opening attempt records pair, row, delivery, account sync, DM and console
durations in milliseconds, with no identifying data beyond the ticket id.

This history is deliberately broader than flags: an unflagged returning
applicant still gets it. Delivery and later refreshes are durable retry work,
including a recovered account snapshot for a ticket already denied. The console
detail also shows matching flags, recorded tags, and earlier tickets whenever a
recruiter opens it.

## 7. Permanence — nothing is ever closed

**Tickets are permanently Approved or Denied. Nothing is ever "closed,"
archived-as-a-status, or removed.** This is the entire reason the migration
to threads exists in the first place — Part 1.1's honest justification
("discoverability and workflow," not capacity) is the same reasoning, just
carried one step further: a ticket you can't find again is as bad as a
ticket you deleted.

Console copy reflects this directly: after a decision completes, the
confirmation panel reads `Ticket approved` / `Ticket denied` and "The
decision was saved. The permanent thread remains available from the
console." (`_transition_result_panel` in `console.py`) — never "closed."

### Implemented Discord thread lifecycle

Two different concepts must not be called “closed”:

- **Ticket status** — `open` / `approved` / `denied`. This is the one that
  never means “gone.” It lives in Mongo, is what the console renders, and is
  terminal but permanent for approved/denied.
- **Discord's `archived` flag on the thread object** — a dormancy flag, not
  a deletion. The messages and thread ID remain intact.

After approve or deny, both the candidate and staff threads stay open and
writable — the bot never archives or locks a thread because of a decision.
If a Discord update fails after the decision is recorded, durable recovery
keeps retrying it. Console jump links open terminal threads read-only and
never unarchive them. Separately, the runtime does unarchive a terminal
thread whenever it needs to post in it — an overturn notice, a staff-context
retry, or "My ticket" re-access — in case Discord's own 7-day inactivity
auto-archive has since kicked in.

Staff-context recovery also unarchives an open ticket's staff thread when the
message needs an update. A pending refresh for a closed ticket is skipped until
the ticket is reopened. Staff-context failures keep retrying in the background
while intake remains available once ticket creation, migration and account
identity recovery are ready.

A decided ticket is not frozen, though: any recruiter can overturn it the
other way from the console's detail panel (a "already approved/denied by
X" confirm, then the normal approve/deny path). The candidate thread is
unarchived first if needed to deliver the new decision card, and
the overturn is logged on the ticket alongside the original decision — see
"Approve or deny" in `docs/ticket-console-operations.md`. There is still no
console "reopen to open" workflow; overturning only flips between approved
and denied.

## 8. Copy standard

New console, linked-account, Chocolate, flag, and decision guidance is written
for a non-native English speaker: short sentences, common words, no unexplained
jargon, and no new idioms. Some intentionally preserved legacy questionnaire
prompts predate this standard and are not templates for new copy. The FWA
capital gold question is the canonical example of getting new guidance precise
as well as simple: members raid **with their own clan only** and **donate**
Capital Gold to family clans that still need it — they never raid in another
family clan. Any new copy that says "raid the other clans" is wrong and reads as
a rules violation to anyone who takes it literally.

## 9. Implemented boundaries

- Recruiter workflow does not use claim, release, close, or reopen. The shared
  console exposes ticket detail, flags, approve, deny, search, and history.
- The v2 `tickets` authority stores only `open`, `approved`, or `denied`; there
  is no `abandoned` runtime state. The legacy `button_store` authority remains
  separate during rollout rather than being converted into v2.
- One console channel is bound once. Re-running `/tickets console` repairs or
  reuses that hub in its saved channel; it does not relocate it.

## 10. Where the reference artifacts live

The implemented runtime and its visual references are separate:

| Path                                             | What it is                                                                                                                        |
| ------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------- |
| `extensions/commands/tickets/console.py`         | Implemented console, ticket-detail, Manage Flags, staff-context, and automatic Chocolate flows.                                   |
| `extensions/commands/tickets/console_render.py`  | Implemented Pillow chart renderer used by the persistent hub.                                                                     |
| `docs/ticket-console/README.md`                  | Registered-command reference and post-legacy naming plan.                                                                         |
| `docs/ticket-console/render_overview.py`         | Standalone visual reference renderer. It is not imported by the runtime.                                                          |
| `docs/ticket-console/ticket-console-mockup.html` | Clickable pre-implementation visual reference. It is not runtime authority.                                                       |
| `assets/tickets/*.png`                           | The five icon assets from §3.4, at source resolution with real alpha. Production assets — the renderer loads them at these paths. |

The README under `docs/ticket-console/` is the command reference; the HTML and
standalone renderer there are reference artifacts. The runtime console imports
its implemented renderer and loads the production icon assets.

The mockup is a browser artifact and is **not** bound by §3.4's
no-emoji rule — that rule is specific to the Pillow-rendered PNG, where
font support is the risk. Emoji in Discord message copy and in the mockup's
own HTML render fine and are used deliberately.

## Related

- [thread-ticketing-proposal.md](thread-ticketing-proposal.md) — the historical
  research this design sits on top of; its rollout plan is superseded.
- [legacy-ticket-migration.md](legacy-ticket-migration.md) — the separate,
  implemented terminal-ticket clone into searchable threads.
- [ticket-console-operations.md](ticket-console-operations.md) — the operator
  authority, account, flag, decision, recovery, and thread-lifecycle contract.

## Prompt 261 completion review

Warrior Desk adds account approved/open/denied and staff done/open statistics,
with a separate bar drawn by the existing clan-bar renderer. Original chart,
clan thumbnails, five flag images, questionnaire images and footer assets are
retained; the cached PR307 chart-title alteration was removed. Dropdown labels
are bounded canonical type/number/name labels with absolute dates and no N+1
lookup. The old shared approve/deny/close controls are no longer rendered; their
registered aliases can only refresh or explain that an old modal expired.

Private account actions use per-type authority, including both recruiter roles;
Link account retains weight authorization. Contact staff has Done and no Ghosted
set control. The Done note is labelled “Note for the member (shown in their
thread)”. Manual Ghosted on an open non-staff ticket reuses the inactivity Close
receipt/CAS/effects with the same reason; terminal rows are not closed again.
Newer flag edits survive recovery. See [Warrior Desk](warrior-desk.md) for the
permission matrix, shared staff visibility, 60-day member-message reopening, guided
setup and exact evidence limits. Mocked notifications are not live delivery proof.

## Prompt 271 labels and access

Account options show 🏆 Main or 💎 FWA and `Account #12 · name · Main/FWA` when
`account_clan` is known. Older account rows keep their generic label. The new
account clan chooses the notification role, not narrower action authority: either
account handler role and either recruiter retain access. New staff threads use
role mentions without individual staff joins; historical pairs are retained.
See [Warrior Desk](warrior-desk.md) for notification receipt and release limits.
