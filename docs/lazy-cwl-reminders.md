# Lazy CWL war reminders

Under **CWL → Lazy war reminders**, staff can set one text or announcement
channel and one schedule for the member season's Lazy clans. The schedule starts
disabled, with reminders at 240 and 60 minutes before war end. War-start notices
are off by default. The CWL reminders grant controls access. Saving settings and
sending tests require write access.

The worker reads the published dashboard snapshot at majority read concern. It
uses the member season's Lazy hosting rules and excludes archived clans.
A Lazy host does not need a Family clans row. A host that is Awaiting, archived
or removed in Family clans gets no reminders.
It checks up to four clans concurrently every 60 seconds. A clan must have an
active CWL war with a war tag. A clan with its own War reminders enabled is
skipped. Before claiming a send, the worker checks that the clan still belongs
to the same Lazy member season and that the settings and maintenance state
still permit delivery.

The existing War reminders renderer groups accounts, allows only explicit user
mentions, and adds the same buttons and footer. Scheduled Lazy and per-clan
reminders share a process-local lock for each channel. Test sends use sample
data for the selected Lazy clan. If requested, the test can use the signed-in
user's linked accounts in that clan and mention only that user. Dashboard tests
are outside the scheduled worker's channel lock.

`utils/lazy_cwl_reminder_store.py` owns these bot-config collections and uses
majority writes:

| Collection                     | Identity and indexes                                                                                                                                                        |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `lazy_cwl_reminder_settings`   | Singleton `_id: "lazy-cwl"`, with an optimistic version check                                                                                                               |
| `lazy_cwl_reminder_status`     | One document per clan tag, using settings identity and a 120-second liveness refresh                                                                                        |
| `lazy_cwl_reminder_deliveries` | Durable unique occurrence ID, plus `clan_delivery_history` on clan tag ascending and time descending and `test_delivery_history` on test flag ascending and time descending |

Scheduled keys use `lazy:{clan_tag}:{war_start_ts}:{event}`. Claims and partial
receipts survive restarts. If Discord doesn't confirm the full send, check the
channel before manually sending another test. The worker does not retry an
uncertain send or catch up reminders missed during maintenance. A clan status
check records tracking state. Delivery history records send outcomes.

The release registers the new web routes and bot task and creates the delivery
indexes idempotently. It requires no migration or backfill. Validate with
`./.venv/bin/python tools/check_war_reminders.py` and the full backend suite
against isolated fixtures.

Hosting clans also exposes reminder status and setup in the roster workflow. See
[Hosting clan war reminders](cwl-roster-redesign.md#hosting-clan-war-reminders-387-approved-december-28-2026)
for the approved placement and shared Lazy schedule behavior.

## Dashboard read and missed-reminder review, January 2, 2027

Ruggie's decision, approved through Shaka on January 2, 2027, updates the Lazy
war reminder page. Its initial load, automatic refresh and response after a
settings save read the member season's hosts from the dashboard's query-only
local store. Preview and test clan selection use the same local read path.
The same `lazy_hosting_clans` query interprets both the local store
and a decoded recovery image. These page reads require no Mongo recovery-image
read. Reminder settings and durable delivery receipts still come from their
existing collections.

A recorded missed reminder shows its scheduled time and a safe reason in the
clan row and delivery history. An active war's miss stays in the page's needs
attention list until a later successful scheduled reminder for that clan and
war, including a successful scheduled send from that clan's own War reminders,
or that war's end. This clearing remains effective if the clan later switches
back to the Lazy schedule. Test sends and receipts for another clan or war do not
clear it. Enabling a clan's own reminders also preserves an existing active
miss warning. Failed or uncertain later attempts leave the miss visible.
A missed receipt carries `war_start` and `war_end`, so its warning survives a
later scan clearing the current war fields, including a scan after the clan
switches to its own reminders. Older receipts without those dates can use the
current status identity. When neither source has a known war end, the page does
not infer one. The latest known war supplies one active warning per clan.
Existing receipt history remains available after that active attention ends.

The page adopts remote settings during automatic refresh when the form has no
local changes. With local changes, it preserves the draft and offers Load
latest after another staff member changes the saved settings. Saving retains
button focus and announces its outcome. The narrow page hides its refresh
pause icon while retaining hidden-tab refresh suspension.

This dashboard change reads persisted misses. The WU Wizard changes that
produce missed receipts and keep a last good host list for six hours are a
separate release under the same decision.

## WU Wizard host reads and missed receipts, January 2, 2027

Ruggie's decision, approved through Shaka on January 2, 2027, keeps the
last successfully decoded Lazy host list in the WU Wizard process. The
minute check and the check before a send read the dashboard revision, owner
and lease without fetching the recovery image. A new readable revision
loads its head once. The cache uses the revision of the image it actually
decoded, including when a newer save occurs between reads. An inline image
is read in full for each new revision. For a manifest image, the worker
fetches only parts it does not already hold, verifies the complete set
against the new head, and discards parts that the new head does not use.

The worker may fall back to the last good list for up to six hours from
the last successful check, measured with a monotonic clock, when a dashboard
read fails or the lease is old. A healthy metadata read confirming the same
revision renews that time without another image read. A failed read or
old lease does not renew it. It sends nothing once the fallback expires,
when a restart leaves it without a list, or when the list belongs to a
different known season or month. The worker checks the league group's
season when the provider includes it.

A reminder can be recorded as missed after its five-minute window has
closed. It must have been due under the settings at that time, with no
existing claim or delivery receipt. Each clan and war uses the same
occurrence key for a missed receipt and a send claim, so a late result for
an accepted send cannot become a miss. The worker never sends an overdue
reminder. Each missed receipt records the due time, the known war start
and end, and one reason from Maintenance, Account links, Channel, Clash,
Dashboard data, and Not running.

The first completed check after release sets a persistent tracking start
once for each clan. Later restarts preserve it. Times before that start,
times added to the schedule afterward, clans using independent reminders
or outside the hosting list, and wars with no pending attacks are
excluded. A known scan failure during a window supplies the reason.
Without a recorded check in a proven war window, the reason is Not
running. If Clash no longer returns the war, the worker needs its saved
start and end before it can record a miss. When Clash already shows a new
war, the worker checks the saved previous war for missed windows before
replacing its identity. If the host check or the receipt write fails during
that transition, the worker keeps the previous war's evidence for the next
check.

If a reminder collection rejects a write under its existing validator,
the Lazy job stops with a BLOCKED log entry. A claim already accepted for
delivery remains recorded. The validator is not modified.
