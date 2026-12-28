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
