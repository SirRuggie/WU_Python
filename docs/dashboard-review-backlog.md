# Dashboard workflow review coverage

Updated 2026-10-23. These are review priorities, not confirmed defect severities.
The owner asked to finish the member journey first, explain the staff areas, and
return to the remaining list later. Do not silently mark deferred items complete
because a shared CSS change or unit test covers part of them.

## Current member-journey pass

Scope: Discord sign-in destinations (existing backend regressions), external
account-linking handoff, Home to signup, account selection, review/submission,
saved signups, changing pools, withdrawal enforcement, and published assignments.

- Existing provider combines ClashKing and ClashPerk lookup results; no new link
  store or account-ownership authority was added.
- Clear Discord linking instructions and return/refresh actions are shared by
  Home and signup, with hidden links, identity mismatch, and propagation guidance.
- Refresh preserves selections, with changed ownership/pool consent reconciled
  before another review. Filters and pagination retain selection across pages.
- Page/season changes and sign-out protect unsubmitted selections. Pending signup
  submissions block navigation and repeated local submission. Native beforeunload
  protects tab closing/reloading; it cannot preserve a draft after a confirmed exit.
- Season-list failure has its own Retry. Saved-signup failure is not presented as
  an empty signup list. Closed seasons explain the available next steps.
- Saved accounts have an explicit pool-change review, existing withdrawal, and
  confirmation links to signups/assignments. Existing backend transactions enforce
  ownership, source-pool consent, closed seasons, and assigned-account restrictions.
- Published joining instructions are displayed as escaped text. Assignment pages
  no longer promise a notification that this read-only page cannot guarantee.

## Account linking research

[ClashKing live API contract](https://api.clashk.ing/openapi.json), checked October 21:
POST `/v2/links/shared` uses DeveloperToken for visible-link lookup. Creating a link
uses POST `/v2/links/{userId}` with UserToken or BotToken, player_tag and optional
api_token. Our existing management adapter distinguishes CLASHKING_BOT_TOKEN from
the lookup token. The management credential was not present in the workspace
configuration checked for this pass. Do not treat our Discord OAuth session as a
ClashKing user token, or claim access to their write API from lookup access.

[ClashPerk linking guide](https://docs.clashperk.com/overview/link-account) documents
`/link create` and `/verify`. The WU adapter reads single Discord users through `GET /links/users/{userId}` and uses read-only `QUERY /links/query` for batches and player-tag owner checks.
No supported third-party account-creation API for ClashPerk was established in this
research. This does not prove no such API exists. Direct writes to either provider
were not attempted and no real accounts were linked or transferred during tests.

## Deferred list — return to these when requested

1. **Strikes and replacements: scoped cleanup completed October 23.** Account
   selection, manual-strike review, history return, leave confirmation, replacement
   editing and failed-save recovery were reviewed. See `strike-system.md` for
   evidence and remaining concurrency, device and live-integration limits.
2. **Permissions and member administration: scoped cleanup completed October 23.**
   Protected owner identities, permission disclosures, draft/change review, conflict
   recovery and member-role selection were reviewed. See `dashboard-access-review.md`
   for evidence and remaining live-integration/device limits.
3. **Tickets and applications: scoped workflow cleanup completed October 23.**
   Ticket index/reader, application settings discovery, editing, recovery and
   publishing draft protection were reviewed. Replies and decisions remain in
   Discord. See `ticket-dashboard-viewer.md` for tests and live-integration limits.
4. **Commands and image tools: scoped cleanup completed October 23.** Create/edit,
   preview, explicit tests, saved commands, image selection and gallery maintenance
   were reviewed. See `commands-images-review.md` for evidence and limits.
5. **Server settings, FWA, and integrations: implemented, reviewed and deployed October 23.**
   Compact settings discovery, runtime status, explicit previews, save conflicts,
   input validation and queued-action recovery covered. See
   `server-settings-integrations-review.md` for evidence and the credential gate.
6. **Cross-cutting: Sign-in and staff deep links: reviewed October 23.** Existing
   staff destination routing was confirmed; failed-login query preservation and
   the destination label were fixed. See `staff-signin-review.md`.
7. **Cross-cutting: Accessibility and devices: scoped browser pass completed October 23.**
   Keyboard, focus, landmarks, 320px reflow and short landscape improvements reviewed;
   see `dashboard-accessibility-review.md`. Native zoom, screen-reader speech and
   real-device keyboard/OS text-scaling checks remain outstanding.
8. **Cross-cutting: Performance: roster blocking fixed October 23.** Saved roster
   data is returned ahead of optional live metadata; shared league lookups no longer
   hold a global lock. See `roster-loading-review.md` for tests and browser limits.
   Progressive account reads for Home, Search and Signups now show completed
   players without waiting for the slowest lookup; see `account-loading-review.md`.
   Cold link discovery and slower-device/network startup still need separate
   measurement; bundle size alone is not evidence of their bottleneck.
9. **Cross-cutting: Live integrations audited October 23.** Owner confirmed phone
   notification delivery. Live Discord identity/directory, BAND, database, worker
   health and real account/war reads checked; full regressions and isolated database
   recovery passed. Scheduled push now isolates unavailable war/CWL views. See
   `live-integrations-review.md` for evidence and remaining device/upstream limits.
   Simulated writes are not live Discord delivery verification.

Clan management, CWL staff workflows, and Activity/navigation already have substantial
scoped coverage recorded in `dashboard-interaction-standard.md`. The event calendar
is recurring reference data, not a live special-event feed. Search remains scoped
to the user's accounts/current clans and the authorized family directory.

Return reminders received a focused follow-up: FWA/Main separation, visible batch
controls, shared dates with per-clan overrides, and scheduling/restart safeguards.
See `dashboard-interaction-standard.md` for tests and browser limitations. This does
not complete the other deferred journeys.
