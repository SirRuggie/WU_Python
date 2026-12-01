# FWA points monitor

`extensions/tasks/fwa_points_monitor.py` scrapes points.fwafarm.com for each
watched clan's Win Calculator verdict — who is predicted to win the current
FWA war and whether the opponent is itself an FWA clan — and stores the
result in `mongo.fwa_points` so `/todo`'s War view can show it next to a
clan's header (see [todo-dashboard.md](todo-dashboard.md)).

The monitor maintains one blue Components V2 **FWA Points live board** in the
same `LOG_CHANNEL_ID` channel that formerly received plain outcome-event
messages. Each watched clan has one compact, clan-first bullet with its current
**WIN**, **LOSE**, or **BLACKLISTED** result. The board is edited in place,
rather than posting a new message for each scrape outcome.

A detector observation of a new CoC war immediately replaces that clan's old
result with **WAITING** until the new points verdict arrives. A confirmed
`notInWar` state waits for the next war. Transient CoC/API errors do not treat
the war as gone or clear a confirmed state. The durable config binding
(`board_channel_id`, `board_message_id`) lets startup reuse the message and
recreate it after a 404. Publication refreshes at startup, after detector
observations, and after a new points result.

The board stores a semantic signature and skips edits when the watched-clan
rows are unchanged; only the cosmetic **Updated** clock is excluded. On startup,
the monitor checks that the bound Discord message still exists before trusting
an unchanged signature, and recreates the board if it was deleted. An unchanged
board can therefore keep an older **Updated** time while detector and points
checks continue. Changes to a clan's war state or verdict still update its row.

`/fwa war-plans`' `opponent` option (`extensions/commands/fwa/war_plans.py`)
autocompletes from these same records via `war_plan_opponents` in
`extensions/autocomplete.py`, which reuses `_board_snapshot()` instead of
querying `mongo.fwa_points` itself. Which name applies to a record is decided
by the shared `current_opponent_name_for()` helper in `fwa_points_monitor.py`

- the same rule the board renders from: a caught-up verdict for the current
  war (or no new war noted yet) wins with `coc_opponent_name`/`opponent_name`;
  a merely-noted new war that hasn't caught up yet falls back to
  `current_opponent_name`; otherwise there is no current opponent to offer.
  This keeps the autocomplete from surfacing a previous war's opponent while
  catch-up is still pending. The clan already chosen in the `clan` option is
  listed first; the option stays free text, so a rep can still type a name the
  monitor hasn't recorded yet.

## Deploy history: why this shipped disabled, and isn't any more

points.fwafarm.com sits behind Cloudflare, which hard-blocks requests from
datacenter IPs. Confirmed from the Hetzner box on 2026-07-11: curl returned
HTTP 403 on all three attempts, and because curl has a completely different
TLS fingerprint than aiohttp yet was blocked identically, the block was on the
datacenter IP itself, not the client or the request headers (the exact same
headers returned HTTP 200 from a non-datacenter IP). The feature shipped with
`DEFAULT_ENABLED = False` so `/fwa points` degraded to showing the link — the
pre-existing behavior — rather than silently never populating.

Since 2026-09-08 the bot runs on **Ruggie's Zone**, a residential machine, and
the site answers normally from it with the same headers. `DEFAULT_ENABLED` is
now `True`, but the Mongo `fwa_points` config doc is only seeded with the
default on first boot — an existing database that was seeded while this
shipped disabled needs **Enable** in `/manage` → **FWA** → **Points Monitor** selected once.

Do not reach for a Cloudflare-bypass library if this ever regresses: those
defeat TLS/JS challenges, not IP-reputation blocks, so they would not help
with this specific block.

## The watch list

The **effective watch list** on every detector tick is:

1. Every clan of type `FWA` in `mongo.clans` (tag sanitized, name from the
   document) — the source of truth for FWA membership. Clan-type membership
   can change at any time without anyone changing the monitor settings, so this is
   resolved fresh on every tick rather than cached.
2. Plus the config doc's `watch_list` array, as **extras** — clans outside
   `mongo.clans` type FWA that should still be watched (added via
   **Add extra clan** in Points Monitor, removed via **Remove extra clan** in Points Monitor).

The two are merged and de-duplicated by tag; a clan-type entry wins over an
extra with the same tag. **Points Monitor** shows the effective list and
marks each entry `[FWA clan]` or `[extra]`.

## How catch-up works

Unchanged from the original design: a cheap **detector loop** (every 10
minutes) asks the CoC API whether a watched clan has an active/preparing war
and, if so, whether it is a war we have not already stored a verdict for. If
so, it starts a **catch-up task** that polls the points site every 2 minutes
(up to 45 minutes) until the page shows that war's opponent and a readable
war number newer than the one on file — the hard gate against writing a
stale verdict for a same-opponent rematch.

Once caught up, the catch-up task also fetches the **opponent's** points page
(same URL pattern, same headers, same timeout) and reads its `Active FWA`
field. A failure there (timeout, non-200, missing field) stores
`opponent_active_fwa: None` and logs once — it never fails the catch-up
itself, since the opponent's FWA status is supplementary to our own verdict.

A stored verdict for the current war calls the war-plan auto-post service; a catch-up that ends failed, gave_up or error adds a "Page not updated" row to the FWA rep alert. See [fwa-war-plans-automation.md](fwa-war-plans-automation.md).

## Stored record (`mongo.fwa_points`, `_id` = our sanitized clan tag)

| Field                                                | Meaning                                                                                                                                                                            |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `clan_name`, `our_clan_tag`                          | Our clan.                                                                                                                                                                          |
| `scraped_opponent_tag`, `coc_opponent_tag`           | Opponent tag as scraped vs. as reported by the CoC API (should match — this is the hard gate).                                                                                     |
| `opponent_name`, `opponent_name_scraped`             | The opponent's scraped name with HTML entities decoded (both keys carry the same value). `/todo` prefers `coc_opponent_name` from the Clash API and falls back to `opponent_name`. |
| `opponent_active_fwa`                                | `True`/`False` from the opponent's own page, or `None` if that fetch or field failed.                                                                                              |
| `war_number`, `sync_number`                          | From the Win Calculator block.                                                                                                                                                     |
| `point_balance`, `active_fwa`                        | Our clan's own Point Balance / Active FWA fields.                                                                                                                                  |
| `raw_verdict`                                        | The full text of the verdict line, e.g. "Edrag Rush should win by points (10 > 9)".                                                                                                |
| `predicted_winner_name`                              | The clan name bolded in the verdict.                                                                                                                                               |
| `our_outcome`                                        | `"win"` if the bolded name matches our clan, `"lose"` if it matches the opponent, else `"unknown"`.                                                                                |
| `last_war_state`                                     | The site's own "Last Known War State" field.                                                                                                                                       |
| `coc_war_key`                                        | `f"{opponent_tag}:{preparation_start_time.raw_time}"` — identifies the CoC war this record is for.                                                                                 |
| `coc_war_end_time`                                   | ISO string of that same war's `end_time`, from the CoC API. This is what `/todo` compares against `Row.ends_at` to decide whether the record still matches the war being rendered. |
| `scraped_at`, `attempts`, `status`, `last_attempt_*` | Bookkeeping — see the retry/cooldown logic in the module itself.                                                                                                                   |

## Administration (Administrator-only)

Open `/manage` → **FWA** → **Points Monitor**. This replaces the five old
`/fwapoints` admin commands and the separate `/fwa points` results command,
while retaining the same MongoDB configuration. This private panel requires
Administrator permission.

- **Enable / Disable** changes the saved monitor flag; Disable also stops
  in-progress catch-up retries.
- **Add extra clan / Remove extra clan** manages manually watched extras.
  Clans marked FWA in clan data are automatically included and cannot be
  removed through the extras control.
- The panel shows detector/startup state, active retries, and paginated watched
  clans with their latest verdict, war and sync numbers, point balance, update
  time, and an **Open Page** link. **Refresh** reloads this information.
- **Back to FWA** returns to the FWA submenu. The live board, `/todo` data, and
  war-plan opponent autocomplete remain active.

## What is NOT available

- **No blacklist marker.** The site carries no "this clan is blacklisted"
  field before a war starts, and this monitor does not attempt to infer one.
- **No ChocolateClash (cc.fwafarm.com) association.** That site is
  Cloudflare-blocked with no API and is not fetched by this monitor or by
  anything else in the bot (see the FWA-sites-access memory note).

## Shared Clash tag formatting

`utils.clash_tags.normalize` owns strip/uppercase/O-to-zero/leading-`#`
formatting. Feature validators retain their alphabet and length checks. FWA
points and blacklist keys still omit `#`; parser token extraction and Chocolate
URL helpers retain their lenient input rules. Clan discovery preserves the
existing hash-prefix shape of each stored player/clan component, including
`player:clan` IDs, and never normalizes a composite as one tag. No rows or
identifiers are migrated.

The member signup service also reuses this formatter after its existing string type check; its Clash alphabet, length, ownership and revision validation remain unchanged.
