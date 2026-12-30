# docs/

Durable project knowledge. One file per subject.

> **[editing-this-repo.md](editing-this-repo.md) — read before any bulk edit.**
> No `sed -i` / `awk` / `perl -pi` in this repo. Three incidents: twice an empty
> block that would not import, once 97 lines of double-encoded UTF-8. The two
> verification greps are there.

Written because it is fundamental, non-obvious, by-design, or was discovered
the hard way. Read this index and [editing-this-repo.md](editing-this-repo.md)
before changing durable documentation.

## Stack & environment

- [deployment.md](deployment.md) — the Hetzner box, venv path, systemd, remote
  Mongo, `.env`. None of it discoverable from the repo.
- [hikari-lightbulb-versions.md](hikari-lightbulb-versions.md) — which versions
  actually run, the unpinned-requirements problem, and the unresolved
  2.3.5 / 2.4.1 discrepancy.
- [hikari-logging-and-warnings.md](hikari-logging-and-warnings.md) —
  `GatewayBot.__init__` silently takes over `logging` and `warnings.filters`.
  Any warning filter installed before it is dead. Cost three attempts.
- [lightbulb-context-api.md](lightbulb-context-api.md) — what exists on
  `Context` in the pinned lightbulb (3.2.6), what does not, and the
  usage-count rule that came out of getting this wrong.

## Legal

- [terms-of-service.md](terms-of-service.md) — WU Wizard's Terms of Service,
  published for Discord app verification.
- [privacy-policy.md](privacy-policy.md) — WU Wizard's Privacy Policy,
  published for Discord app verification.

## Working with Claude

- [agent-orchestration.md](agent-orchestration.md) — the main session
  orchestrates and delegates to the agents in `.claude/agents/` (scout on
  Haiku, researcher and builder on Sonnet, refuter and debugger on Opus).
  Pricing, task-to-model reasoning, the orchestration kit's global core and
  task buckets, and the Claude Code mechanics behind the always-loaded rule
  in `.claude/rules/orchestration.md`.

## Features

- [clashperk-link-sync.md](clashperk-link-sync.md) — paced maintenance script with a supplied guild roster, resumable receipts and separate authorization for every production run.

- [awaiting-clans.md](awaiting-clans.md) — the Awaiting clan type: what hides it, what keeps it, the shared filter.

- [strike-notices.md](strike-notices.md) — optional per-clan strike posts, permanent delivery receipts and isolated tests.

- [lazy-cwl-reminders.md](lazy-cwl-reminders.md) — shared Lazy CWL schedule, delivery checks and receipts.

- [war-feed.md](war-feed.md) — live war boards, measured Components V2 paging,
  CWL destinations, durable delivery claims, health, and the scoped rollout.

- [town-halls-registry.md](town-halls-registry.md) — shared levels, emojis, FWA
  weights, snapshot refresh, migration and rollback limits.

- [th-upgrade-alerts.md](th-upgrade-alerts.md) — FWA Town Hall alerts, destinations,
  base selection, remaining upgrades and delivery receipts.

- [dashboard-sign-in.md](dashboard-sign-in.md) — who can sign in to the
  dashboard; only a CWL signup save needs the Warriors United server.

- [legacy-clan-commands.md](legacy-clan-commands.md) — disabled legacy clan info
  and list commands, including their old message controls.
- [clan-members-command.md](clan-members-command.md) — staff roster lookup with
  live clan roles, war weights, and Discord profile links.

- [manage-dashboard.md](manage-dashboard.md) — `/manage`, the private
  management home for Recruit Gauntlet, Recruitment Questions, FWA data,
  FWA War Messages, CWL campaigns, and CWL rosters.

- [profile.md](profile.md) — `/profile` and the staff New Warrior join alert:
  card layout, merged ClashKing + ClashPerk links, paging, Refresh, failure accounting.
- [member-roles-card.md](member-roles-card.md) — private member roles, registry groups and account links.

- [clash-of-cards.md](clash-of-cards.md) — `/cards`, the 60-card catalog,
  exception-only update flow, durable inventory shape, freshness rules,
  family matching, managed trade reservations, and the guarded scanner preview.

- [todo-dashboard.md](todo-dashboard.md) — `/todo`, as built. Data sources, the
  four views, layout rules and why, the freshness stamp, emoji slots, verified
  vs inferred. **Contains the `str()`-on-a-coc.py-enum trap — read it before
  touching any Clash state comparison anywhere in this repo; also the coc.py
  naive-UTC timestamp rule for every Clash deadline.**

- [recruitment-questions.md](recruitment-questions.md) — edit all four groups of reusable
  recruitment messages through `/manage`.

- [fwa-war-messages.md](fwa-war-messages.md) — edit and preview the four
  FWA war-plan templates through `/manage`, with server-scoped saves.
- [fwa-war-plans-automation.md](fwa-war-plans-automation.md) — auto-posted war
  plans, the one-per-cycle FWA rep alert, battle-day ping, repeat guard,
  `/fwa war-copy`, and the Auto-post switch.

- [fwa-points-monitor.md](fwa-points-monitor.md) — the points.fwafarm.com
  scraper that watches every FWA clan, the watch-list rule, stored record
  fields, `/fwapoints` commands, and the Hetzner-vs-residential-IP history.

- [fwa-blacklist.md](fwa-blacklist.md) — the staff-maintained FWA opponent
  blacklist: stored fields, how entries get in (`/fwa war-plans` Blacklisted,
  `/manage → FWA → Blacklist`), and how it shows up on `/todo` and in the points
  monitor's records.

- [lazycwl-dashboard.md](lazycwl-dashboard.md) — saved FWA rosters, player
  management, and return reminders. [lazycwl-autopings.md](lazycwl-autopings.md)
  redirects older scheduler documentation to the dashboard guide.

- [Ticket decision messages](ticket-staff-decisions.md#editable-decision-messages) — editor, delivery and recovery behavior for approvals and denials.
- [ticket-console-operations.md](ticket-console-operations.md) — the implemented
  (not yet deployed) ticket operator source of truth: safe `/ticket` + `/tickets`
  coexistence, channel setup, pilot, promotion, rollback, drain, daily
  recruiting, terminal legacy cloning, and legacy retirement.

- [ticket-console/README.md](ticket-console/README.md) — plain-English reference
  for all 22 registered v2 commands, permissions, examples, applicant actions,
  unbuilt candidate follow-up, and what changes when legacy is retired.

- [warrior-desk.md](warrior-desk.md) — the Warrior Desk panel: `account` and
  `staff` request types, config keys, routing, permissions, end states, copy.

- [ticket-console.md](ticket-console.md) — the implemented v2 console design.
  Architecture, search, the binary flag system, ticket-history auto-detect,
  the permanence model, the chart's palette and layout, and two corrections
  against a mockup that briefly assumed things this stack cannot do.
  **Reference artifacts live in
  `docs/ticket-console/`** (`render_overview.py`, the clickable mockup) with
  the five chart icons in `assets/tickets/`.

- [legacy-ticket-migration.md](legacy-ticket-migration.md) — the implemented,
  terminal-only legacy clone: read-only Discord sources, resumable destination
  writes, staff-thread parity, immediate archive, and a one-to-five-ticket
  pilot gate. Use the operations guide above for executable commands.

- [world-clocks.md](world-clocks.md) — voice channel names that show local
  times (replaces Statbot clocks): name rules, storage, the 6-minute rename
  task, own-channels-only ordering, the dashboard API and the rollout.

## Proposals

- [cwl-web-dashboard-plan.md](cwl-web-dashboard-plan.md) — approved CWL website
  direction, mobile requirements, roster workflow, production checklist, research,
  and artifact/hosting locations.

- [todo-dashboard-proposal.md](todo-dashboard-proposal.md) — the pre-build
  research and the layout options for `/todo` (2026-08-02). Superseded as a
  description of the feature by [todo-dashboard.md](todo-dashboard.md); kept
  for the reasoning behind the options that were not taken.

- [thread-ticketing-proposal.md](thread-ticketing-proposal.md) — research and
  historical design for thread-based ticketing + the console dashboard
  (2026-08-02). Kept for research and component-budget reasoning; its rollout,
  command, and migration plans are superseded by the
  [operations guide](ticket-console-operations.md).

- [media-hosting.md](media-hosting.md) — why `/todo` burned through
  Cloudinary's free bandwidth (hikari 2.3.5 downloaded every image URL on
  every render; full-size originals used as thumbnails), the free-hosting
  comparison — Discord-native, Cloudflare R2, object stores, Cloudinary-likes —
  and the migration (2026-09-02). **Decided: Cloudflare R2, implemented;
  the hikari double-fetch fix is closed by the 2026-09-08 upgrade to
  hikari 2.6.0.**

## Architecture

- [components-v2-in-hikari.md](components-v2-in-hikari.md) — what hikari can
  actually build vs. what Discord supports. **Modals are text-input only.**
- [component-dispatcher.md](component-dispatcher.md) — how every button, select
  and modal is routed, plus the dispatcher's known defects.
- [ticket-data-model.md](ticket-data-model.md) — historical pre-pilot store
  notes. For the implemented split (`button_store` legacy, `tickets` v2), use the
  ticket console operations guide.
- [ticket-status-lifecycle.md](ticket-status-lifecycle.md) — the real status
  values, and why `closed` has one document and open tickets accumulated.
- [ticket-channel-naming.md](ticket-channel-naming.md) — the ✅ → 🆕 prefix
  change, and why an old ✅ channel is open rather than closed.

## Incidents

- [discord-rate-limit-buckets.md](discord-rate-limit-buckets.md) — which REST
  routes share a bucket and which do not. FWA sync DMs and `/todo` competed for
  one; a deferral competes with nothing.
- [incident-2026-07-29-channel-rate-limit.md](incident-2026-07-29-channel-rate-limit.md)
  — 9 user-facing failures in 78 minutes. Capacity ruled out, root cause never
  established, mitigated. Recorded so nobody re-investigates from scratch.

## Integrations

- [clashking-war-endpoints.md](clashking-war-endpoints.md) — historical CWL, the
  real payload shape, and how ClashKingBot's own to-do command works.
- [clashking-discord-links.md](clashking-discord-links.md) — the Discord↔Clash
  link API. Bidirectional, unauthenticated, how to read its response, and the
  linked-account completeness policy.

- [coc-maintenance-detection.md](coc-maintenance-detection.md) — how coc.py
  signals Clash maintenance. **There is no flag and no end time — only a 503
  raised as `coc.Maintenance`.** Where it is raised, why our four existing
  handlers cannot tell it apart from any other HTTP error, and the sites that
  do not handle it at all.

- [band-ical-feeds.md](band-ical-feeds.md) — the per-calendar iCal feeds, why
  they are treated as credentials, and why the BAND Open API was not usable.

- [cwl-main-bonuses.md](cwl-main-bonuses.md) — Main bonus rules, draw cooldown, clan
  announcements, and the December 2026 rules preview.

- [exports-history.md](exports-history.md) — Exports & history231: grouped rosters,
  imported winners, publication/working behavior and read-only safeguards.

- [Member text style](member-text-style.md) — house style for member-facing Discord text.
