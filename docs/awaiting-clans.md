# Awaiting clans

Awaiting marks a kept clan that the family does not currently use. Select another
clan type to bring it back; no previous type is stored. Existing edit history
records both values. No migration, backfill or automated settings change is needed.

Current dropdowns, filters, clan directories, auto-place destinations and background
collection loops exclude these clans. Staff can still open them in the Clans editor.
Stored clan logs, strike history, past wars, edit history and season records remain
available, as do exact clan-tag lookups. These exceptions must not become current
choice lists.

The Active scope (default) excludes Awaiting; Awaiting is its own scope. The scope
control shows the Awaiting count. Moving a clan to Awaiting uses the existing confirmation pattern:
“Move to Awaiting?”, “This clan is hidden from lists, auto-place, reminders and posts.
Its history stays.” Select Move to Awaiting or Cancel. Cancel saves nothing; bringing
a clan back needs no confirmation. The existing revision check still protects saves.
Enabled per-clan settings remain enabled and display “Paused: Awaiting” in the editor.

Previous/Next on an open clan walk the list as it was when the clan opened; a clan that
changes type stays in that walk until staff return to the list.

## Shared rule and reader exceptions

`utils/clan_directory.py` owns `AWAITING`, `active_clan_query` and `is_active_clan`.
The Mongo helper composes caller conditions without allowing them to override the
Awaiting, archived or removed exclusions. Exact FWA queries use the same helper.
The architecture regression inspects direct collection reads and collection aliases;
staff editor and stored-history exceptions carry an `Awaiting allowlist:` comment.
`cwl_web/providers.py` is a separate family-membership exception. Maintenance tools
are outside the application-reader scan and do not run as background jobs.

Family membership includes Awaiting clans. Signup family status, roster outside-family
status and location rules continue using the complete membership directory. Public
active-directory methods filter that result for choices. CWL SQLite clans and archived
flags remain unchanged. Planner inputs exclude current Awaiting host tags for both
normal and leader placement, and assignment validation rejects new destinations there.
Existing assignments and season history remain; staff can move accounts out.

## Timing and safety

Lazy CWL reminders exclude a clan only when its Family clans row is Awaiting,
archived or removed. A missing row does not exclude it.

Autocomplete caches expire after 300 seconds. Clan choices exclude Awaiting; the
staff type-setting autocomplete includes it. A cache already loaded before a type
change can remain visible until its ordinary expiry.

Scheduled workers re-read clan eligibility at cycle/send boundaries. Player activity
reconciliation only infers departures for clans whose roster was observed in the
complete sweep; a paused clan does not advance saved membership or raid evidence. Awaiting pauses
war feed, war reminders, strike notices, TH upgrade alerts, FWA plan automation,
Lazy CWL reminders and return reminders without changing their stored settings.
Selecting an active type permits the next eligible cycle. Ordinary settings, time
windows, permissions and durable claims still apply; missed sends are not promised
as catch-up deliveries. A delivery already claimed can finish. Unknown Discord
outcomes are not cancelled or retried because of a type change.

Validation uses isolated fixtures. No production database, live Clash request or live
Discord send is authorized by these development checks. UI checks cover only the
recorded narrow/wide fixtures; notification doubles do not prove live delivery.
