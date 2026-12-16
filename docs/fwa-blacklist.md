# FWA blacklist

An ongoing, staff-maintained list of opponent clans blacklisted from FWA wars
(clans that specifically target FWA clans for easy wins). There is no
complete automated feed. On 2026-12-16, `clanlist.php` answered HTTP 200
from Ruggie's Zone while individual `clan.php` pages answered HTTP 403.
The clan list exposes that day's war opponents. Staff additions and the
reviewed scan workflow below maintain the stored blacklist.

## What is stored

`utils/fwa_blacklist.py` owns the shape and every read/write. Documents live
in `mongo.fwa_blacklist`, keyed by the sanitized tag (`utils.fwa_points_parser
.sanitize_tag` — uppercase, no `#`):

```
{
    "_id": "ABC123",
    "name": "Some Clan",
    "added_at": "2026-09-08T12:00:00+00:00",   # ISO, set once, never overwritten
    "added_by_id": 123456789012345678,
    "added_by_name": "SomeStaffer",
    "source": "war-plans" | "manual",           # set once, never overwritten
    "last_seen_clan_tag": "ABCDE",                # our clan tag, most recent sighting
    "last_war_end_time": "2026-09-08T20:00:00",   # ISO, most recent sighting
}
```

`add_blacklisted(...)` upserts in one atomic `update_one`: `$setOnInsert` for
`added_at`/`added_by_id`/`added_by_name`/`source` (kept exactly as first
recorded), `$set` for `name`/`last_seen_clan_tag`/`last_war_end_time` (always
refreshed to the latest sighting). `remove_blacklisted`, `is_blacklisted`,
`blacklisted_tags` (batched `$in` check) and `list_blacklisted` (sorted by
name) round out the module.

## How entries get in

- **`/fwa war-plans`**, plan type **Blacklisted** — after the war-plan message
  posts, the command reads the clan's *current* war via the CoC API
  (`get_clan_war`) and, if it is in preparation or in war with a resolvable
  opponent, adds that opponent — tag and name **from the API**, not the
  free-text opponent name staff typed — with `source: "war-plans"`. If the
  war cannot be read (private log, no active war, any API error), the war
  plan still posts; the ephemeral confirmation says nothing was added and to
  use `/manage → FWA → Blacklist → Add clan` instead. This never fails the command.
- **`/manage → FWA → Blacklist`** replaces the old `/fwa blacklist` commands.
  The private dashboard lists the same MongoDB entries with a total count,
  pagination, search by name or tag, and Refresh. Server members can browse;
  additions and removals require the same FWA Clan Rep role as `/fwa war-plans`.
- **Add clan** accepts a tag and optional name. A blank name is looked up through
  the CoC API; manual additions use `source: "manual"`.
- Select an entry and choose **Remove selected** to review and confirm removal.
  Back to FWA and Management Home return through the shared management flow.


## How it shows up elsewhere

- **Automatic war plans** (`extensions/fwa_war_plan_delivery.py`) read the bound
  CoC opponent's current entry through `auto_post_policy`. A present entry with
  no `classification`, or exactly `FWA Blacklisted` or `Cross-League Blacklisted`,
  permits a positive blacklist verdict to auto-post Blacklisted even when the
  opponent is not an active FWA clan. Every other classification is reps-only
  and appears as **Blacklist: <classification>**. A missing entry or failed
  read routes to the reps. The other auto-post gates still apply.
- **`/todo` War view** (`extensions/commands/todo.py`): `_load_fwa_records`
  cross-checks each loaded `fwa_points` record's `scraped_opponent_tag`
  against the blacklist on every load (`blacklisted_tags`, one batched query)
  and sets `opponent_blacklisted: True` on the record in memory — so an
  opponent blacklisted *after* the points scrape still renders correctly, not
  just what was known at scrape time. `_fwa_suffix` then shows
  ` 🚫 BLACKLISTED` in place of `(FWA)`/`(not FWA)`; the WIN/LOSE verdict half
  of the line is unaffected. See [todo-dashboard.md](todo-dashboard.md).
- **FWA points monitor** (`extensions/tasks/fwa_points_monitor.py`):
  `store_record` sets `opponent_blacklisted` (bool) on the record itself via
  `is_blacklisted`, using the CoC-confirmed opponent tag. This is a point-in
  -time snapshot from when the war was caught up — `/todo`'s re-check above
  is what stays current if the blacklist changes afterward.

## Limitation

There is no ChocolateClash association check. This list only ever contains
what staff put on it, either by picking "Blacklisted" in `/fwa war-plans`
(which is only as good as the FWA rep's judgment call that war) or by adding
a clan by hand. Treat it as a staff record, not a verified database.

## Bulk import

`tools/import_fwa_blacklist.py` is a one-shot, idempotent importer for a
ChocolateClash blacklist export in markdown (a `Retrieved:`/`Source:` header
followed by a "## Clan list" table, one row per clan: name, backtick-quoted
tag, the site's classification, and a `[View]` link). Each row upserts
through `add_blacklisted` with `added_by_id=0`, `added_by_name="import"`,
`source="import"` (which only take effect on first insert -- an existing
entry's `added_at`/`added_by_id`/`added_by_name`/`source` are never
overwritten), then `$set`s `classification`, `imported_from` (the export's
Source url) and `retrieved_at` (the export's Retrieved date) on the same
document. Re-running the same file only refreshes those fields; it never
duplicates or re-attributes an entry.

```
venv/bin/python tools/import_fwa_blacklist.py path/to/blacklisted-clans.md --dry-run
venv/bin/python tools/import_fwa_blacklist.py path/to/blacklisted-clans.md
venv/bin/python tools/import_fwa_blacklist.py path/to/blacklisted-clans.md --only-fwa
```

`--dry-run` prints the same summary (rows parsed, inserted vs. updated,
per-classification counts, unparsed rows) without writing, using one `$in`
query to know which tags already exist. `--only-fwa` imports only rows whose
classification is exactly "FWA Blacklisted"; the default imports every
classification the export contains.


## Monthly clan list scan

Around the first of each month, run the scanner in dry-run mode and review its
NEW opponents, classifications, unmapped labels and parse failures.

```bash
.venv/bin/python tools/scan_fwa_clanlist.py
.venv/bin/python tools/scan_fwa_clanlist.py --save-html clanlist-review.html
.venv/bin/python tools/scan_fwa_clanlist.py --from-html clanlist-review.html
```

The page covers only the war opponents shown that day. It does not provide the
full ChocolateClash blacklist. Only red opponent labels are collected. Exact
short forms BL FWA, BL CL, BL OLCN, BL GFL, BL 1945 and BL BZLM map to their long
classification names. Other labels, including bare BL and BL OLFD, retain their
page text and appear under unmapped labels.

The default performs one existing-tag read and writes no blacklist entries.
`--save-html` is the only option that saves a page to disk. Fetching uses a
30-second timeout and at most one retry for a timeout or server error. HTTP 403
receives no retry. An unreadable or empty page exits with status 2.

After Ruggie says "apply the scan" for that month's reviewed scan, use the saved
page so the approved input is retained.

```bash
.venv/bin/python tools/scan_fwa_clanlist.py --from-html clanlist-review.html --apply
```

Production `--apply` is a data write and requires that explicit approval each
month. The scan adds only NEW tags with source clanlist-scan, the page URL and
UTC retrieval time. The owner helper writes all fields with one atomic
`$setOnInsert` and reports whether it inserted a row. A staff entry inserted
concurrently retains all of its values. Existing entries retain their stored
values, classification and provenance. Parse failures stop apply before writing.
If a later database operation fails, the command stops, exits with status 2,
and reports confirmed inserts, the failed attempt and the tags not attempted.
Each earlier entry is complete. A lost acknowledgment can leave the failed
attempt's outcome uncertain, so rerun the saved page to skip entries already
present and add the remaining entries. The apply is a sequence of atomic entry
inserts; it does not use a batch transaction.
