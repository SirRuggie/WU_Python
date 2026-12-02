# Home roster snapshots

Dashboard staff can use the FWA clan Details tab to see which players should
come home after CWL. The card shows players from the current or latest season's
saved snapshot who are currently outside their home clan. It shows five
players initially and can expand the rest. The copy action copies mentions
only for players linked to one Discord member.

## Storage and scheduling

`utils/home_roster_snapshots.py` owns the dashboard SQLite tables
`home_roster_snapshots` and `home_roster_snapshot_players`. Each season has one
snapshot. A player row is keyed by season, home clan and player tag. The
snapshot records the triggering publication version, request and save times,
status, attempts and next retry time. The store commits the player rows and
the saved status together.

The first publish records a pending request in the same transaction as the
existing publication. After that transaction commits, the dashboard wakes
its background job. Later publishes and withdrawals leave the request or
saved snapshot in place. The worker also polls for due jobs and resumes
pending requests after a restart. It retries the whole snapshot on an upstream
failure, using exponential backoff beginning at one minute and a six-hour
deadline from the request. The season shows the saved date or failed status
to staff. The job logs exception classes.

## Collection and display

For each FWA clan, keep the full official Clash member list, including tag,
name, Town Hall and role. The worker checks the clan's most recent regular war
whose preparation began before the publication time. It adds a player who is
missing from the home list only when the player's current roster places them
in a family CWL clan or a Main or Lazy host in the season’s lineup. The
worker and staff view read those hosts even when the family directory omits
them. Players present in the home clan at collection time take precedence
over any war record. If an upstream read fails, the worker does not save
an incomplete result.

Staff with editor access can read a clan's snapshot at
`GET /api/cwl/seasons/{season_id}/home-roster?clan=%23TAG`. The dashboard
compares saved players to current family rosters and resolves account links
for the resulting list. The response distinguishes unavailable links,
disputed links and accounts without links. Discord display names come from
the last stored member identity observation and can lag nickname changes.
If there is no stored name, the card displays “Linked member”. The feature
makes no Discord calls.

## December 2026 backfill

Run `python -m tools.backfill_home_roster_snapshot --season <id> --db <path>`
for a dry run. It reports per-clan counts and a digest of the proposed player
list. It uses each clan's last regular war with preparation before
2026-12-02 00:00 UTC and keeps only players who are in family CWL clans when
the command runs, including season hosts. Every backfilled player has the
war source. For the D6 December run, add `--all-war-players` to the dry run
and the authorized apply. The flag keeps every member of each FWA clan’s
retained regular war roster, regardless of current clan. It defaults off
and does not affect automatic publish snapshots.

`--apply` is the one-time December-only write during the approved release,
after verified backup and protected counts. Confirm the authorized December
season ID and compare the dry run with the expected roster evidence. The CLI
refuses to replace an existing snapshot and verifies the saved player digest.
Use the documented dashboard writer lock and recovery checkpoint procedure.
Record the applied counts and digest in the release evidence.
