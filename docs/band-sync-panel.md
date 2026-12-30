# FWA sync panel

Replaces the old "DM a fixed list of user IDs" alert (`extensions/tasks/band_sync_ical.py`,
pre-panel design) with a self-service channel panel: members opt themselves in per
BAND sync event and choose their own reminders, instead of an admin maintaining a
recipient list. Fixed-recipient broadcasts are retired; old saved recipient fields
are ignored, even if their former enable flag is set.

Owning modules:

- `utils/band_ical_parser.py` - pure feed parsing and alert-timing math (`due_offsets`,
  `drop_past`), no Mongo, no Discord.
- `extensions/tasks/band_sync_schema.py` - `SCHEMA_VERSION`, constructors and
  `normalize_*` for the four `fwa_sync_*` collections, plus the pure recipient helpers.
- `extensions/tasks/band_sync_ical.py` - the poller: fetches feeds, tracks per-event
  state, queues and sends deliveries, exposes shared helpers for the Sync & Reminders management panel.
- `extensions/tasks/band_sync_panel.py` - the panel: every component builder and
  `register_action` handler a user clicks, plus `post_or_replace_panel`/`send_dm`,
  called by the poller.

## The panel

One message per event, posted to the channel selected in `/manage` → **FWA** → **Sync & Reminders**
(`fwa_sync_config.panel_channel_id`). `normalize_config` falls back to
`NOTIFICATION_CHANNEL_ID` whenever the stored value is `None` or the key is missing,
not only on a brand-new doc, so an existing config that predates this field still gets
a working panel channel without an admin having to select a channel first
(refuter-01 must-fix 3; `0` is the one value that stays "no panel"). Posted by the
poller the first poll it discovers a new event (`process_event`, when the event's
`panel_message_id` is still unset).
Only one panel exists at a time: posting a panel deletes whichever panel is currently
tracked in that channel first, unconditionally - not only when it belonged to a
different event. That panel comes from `fwa_sync_config.current_panel` (`{uid,
channel_id, message_id}`), not the old event's row - `purge_finished_events` deletes
that row long before the next event is discovered days later, so the config singleton
is the only place the id survives to (D013). `fwa_sync_config.current_panel` is
authoritative; the event row's `panel_channel_id`/`panel_message_id` are only a
mirror, kept for convenience on that event's own doc - nothing reads them as the
source of truth for what to delete next.

A BAND time change is handled like a brand new sync (DECISIONS.md D009), not an
in-place edit: `handle_reschedule` (`extensions/tasks/band_sync_ical.py`) keeps the
uid but deletes every DM tracked on its responses, clears `fwa_sync_responses` and
`fwa_sync_deliveries` for that uid, and resets the event row's `panel_message_id`/
`panel_version` to `None` alongside the new `start_at`/`event_version` - clearing
happens before the state write so a crash between the two just repeats the clearing
on the next poll instead of leaving stale answers pinned against the new time.
`process_event`'s "post when `panel_message_id` is unset" branch then posts a fresh
panel with the role ping, deleting the old message for that same uid via
`current_panel` above. No DM is ever sent for a reschedule; a rep who wants a
reminder has to opt back in against the reposted panel. A hand-deleted panel (outside
a reschedule) is reposted once, the next time anything tries to edit it and gets
`NotFoundError`; the new message id replaces the old one on both the event doc and
`current_panel`, and `panel_version` is set there too.

Content (band-sync-panel-restyle, DECISIONS.md D001): a Components V2 Container styled
like band_monitor's old post-monitor panel (now WU_GOLD accent, `## ⚔️ War Sync Event has been
posted.`), with a role ping (`create_message(role_mentions=[ALLOWED_ROLE_ID],
user_mentions=True)`, on both the initial post and the NotFound-repost path - same as
the old post-monitor panel), a **Sync Time** line (`<t:...:F>`/`<t:...:R>`), a "Check
FWA Sync Time" link button, the yes/maybe/no legend, and a "Rep Availability" list -
one line per responder, in → maybe → no order - built from `fwa_sync_responses` fresh
on every render (never from memory). The list's char budget is measured against every
other Text already in the container (not hardcoded at 4000 on its own), so a big
roster truncates with "+N more" instead of risking a whole-container 400 on edit; that
edit's BadRequestError/HTTPError is also caught so a button click never crashes.
Row 1: **Yes** / **Maybe** / **No** / **DM Me the Sync Time**
(no separate "Open BAND" button - the link button above already carries that URL).
Row 2: a reminder select, always present. It is rejected ephemerally ("Choose Yes or
Maybe first...") unless the clicker's own response status is in
`band_sync_schema.REMINDER_STATUSES` (`"in"` or `"maybe"`, D007) - components are
per-message, not per-user, so there is no way to hide it from anyone who has not
opted in; the handler is the only gate.

`extensions/tasks/band_monitor.py`'s old post-monitor panel (`send_war_sync_to_discord`)
no longer posts anything of its own - this Container is the only sync panel posted
per event. `band_monitor.on_war_response` and its Container builder are kept only to
keep already-posted legacy panels (posted before this restyle) working; they are not
reachable from any new post.

Every button/select uses a stateless custom_id, `fwa_sync_<action>:<uid>` (one colon,
the BAND event UID as the whole action_id) - no `component_state` row, so the panel
keeps working indefinitely, unlike the 24h-lifetime stateful panels elsewhere in the
bot. An unknown or already-purged uid answers "This sync has passed."

## The DM rule (D001)

One current DM is tracked per user and event. For `(uid, user)`, send the new DM,
store its ID and deletion deadline on that user's `fwa_sync_responses` row, then
delete the previous message recorded in `dm_channel_id`/`dm_message_id`. Discord's
`NotFoundError` counts as an already completed deletion. This applies to "DM me the
time" (one-time, no schedule, available without opting in) and opted-in reminders -
the only two DMs that exist. Anyone with a response row gets the interactive DM (the
same Container as the panel, minus the role ping and the Rep Availability list, with
a "**Your response:**" line and the same Yes/Maybe/No/DM Me the Sync Time/reminders
row in their place). Queued work without an eligible current response is abandoned;
there is no automatic plain-embed broadcast fallback. Administrator test DMs are
explicit diagnostics and do not create reminder subscriptions.

There is no reschedule "change" DM (DECISIONS.md D009 supersedes the old D003 change-
alert behaviour and the earlier restyle's D003 change-DM title): a time change deletes
the panel and every response/delivery for that uid instead, so nobody gets DMed about
it - see the reschedule paragraph above.

"DM Me the Sync Time" never sets a status: a first-time clicker with no response row yet
gets one created with `status: None` (`response.status` is one of `None`/`"in"`/
`"maybe"`/`"no"`) purely so the DM's message id has somewhere to live - it does not
mark them Not going, does not appear in the panel's Rep Availability list, and still
needs an explicit Yes/Maybe/No click to get one (refuter-03 must-fix 3).

Clicking a button inside a DM edits that DM in place and also re-renders the channel
panel (two different messages); a channel click only edits the panel.

### DM auto-delete (D006)

On 2026-12-30 Ruggie asked to keep the latest reminder until five or ten minutes
past the sync, replacing the previous reminder whenever another is sent. The
coordinator selected ten minutes. Every scheduled reminder and **DM Me the Sync
Time** message uses the later of ten minutes after the event's sync time and five
minutes after the message was created. `DM_AFTER_SYNC_SECONDS` and
`DM_MIN_VISIBLE_SECONDS` name those intervals. `dm_delete_time` accepts naive Mongo
UTC dates and aware dates. DMs sent before this release keep their stored deadlines.

`fwa_sync_responses.dm_delete_at`, alongside `dm_channel_id` and `dm_message_id`,
stores the deadline. The footer remains `-# This message will be deleted
<t:{epoch}:R>`. It is calculated immediately before the send. Cleanup uses Discord's
returned creation timestamp, or the response time if that timestamp is unavailable.
When the returned creation time changes the deadline second, one edit corrects the
new DM footer to the stored deadline. A failed edit is logged while the accepted
send and tracking remain successful. That failure can leave the initial footer
earlier than actual cleanup until an RSVP or reminder edit reloads the stored time.

A replacement sends the new DM, stores its ID and deadline, and then deletes the
previous DM. Failed sends preserve the previous DM and its tracking fields. A
transient old-message deletion gets one retry and then a log line, while the new DM
still counts as sent. A failed old-message deletion can leave that old DM visible.
An acknowledged send gets two attempts to store its tracking fields. If both fail,
it still counts as sent, logs both IDs, preserves the old tracking record, and keeps
its ID and deadline in one shared in-process cleanup worker. Restart recovery cannot find those
untracked IDs. No migration or new storage field is introduced.

Two mechanisms enforce the stored deadline.

- The in-process timer sleeps until `dm_delete_at`. Replacing a tracked DM cancels
  its previous timer, and shutdown cancels all remaining timers. The timer locks
  the response, reloads its current ID and deadline, and deletes only that message
  when due. RSVP writes and replacements use the same per-response lock.
- The restart sweep reloads each due response under that same lock and checks its
  current stored deadline. It does not recompute deadlines for existing messages.
  Cleanup clears tracking only while the ID still matches. Failed deletions keep
  tracking for the next sweep. Status and reminder selections remain intact.

Scheduled sends use a stable nonce, the first 24 SHA-256 hex characters of the
existing delivery ID. Hikari enforces the nonce. A replay that returns the currently
tracked ID leaves it visible. A replay with an older Discord snowflake cannot
replace or delete a newer tracked DM. Button clicks omit the nonce.

Nonce retention at Discord is short, with no verified duration here. The current
first retry is five minutes after failure and a pending lease expires after ten
minutes. Neither interval has proven nonce coverage. A timeout, a restart between
Discord acceptance and the Mongo receipt, or failure to store the delivery's sent
status can still lead to a duplicate after nonce retention expires. Existing retry
rules remain in place under Shaka's batch 400 direction. The nonce mitigates that
risk while Discord retains it and does not establish exactly-once delivery.

BAND time changes delete tracked old-time DMs and clear responses and reminders
(D009). Sending, response creation and time changes share one per-event lock, with
the event lock acquired before any response lock. A send reloads the authoritative
event time before contacting Discord, so a stale delivery cannot use responses from
a newer version. Scheduled sends also recheck the current status and selected
offset inside those locks. A withdrawn selection uses the existing
`opt_in_removed` abandonment path. The explicit one-time button remains available
without a reminder subscription. Reschedule also attempts immediate deletion of
accepted old-time IDs retained in the shared in-memory cleanup worker. Reschedule reloads its state under the same lock, preventing a
second stale poll from clearing fresh responses. Purge remains the final cleanup
one hour after the sync.

## The reminder rule (D002, superseded in part by D007)

Reminders are selectable once a response's status is `"in"` or `"maybe"`
(`band_sync_schema.REMINDER_STATUSES`) for THAT event - opting in never carries over to
the next sync, and a reschedule (D009) clears it too, so a rep re-opts in against the
reposted panel. Choosing "All" sets `[60, 10, 0]`. Switching between `"in"` and
`"maybe"` keeps the reminders list; only switching to `"no"` clears it. Times are
always Discord timestamps; no per-user timezone is stored anywhere.

Offset `0` ("at sync time", D011) is due only in the ten minutes starting at the
event's start - `due_offsets()` in `utils/band_ical_parser.py` now treats it specially
(never before start, never more than ten minutes late, never twice), and `drop_past()`
keeps an event visible to the poller for the same hour the purge below runs on, so a
poll landing right at start still has the event to act on.

## Management controls (Administrator only)

Open `/manage` → **FWA** → **Sync & Reminders**. The former `/fwasync`
commands are retired.

| Control | Effect |
|---|---|
| Enable / Disable | Turn the poller's delivery on/off within one polling interval |
| Channel dropdown | Select and validate the signup-panel channel |
| Set BAND fallback link | Set the link used when an event has no URL of its own |
| Refresh | Reload poller, feed-name, and recent-delivery status |
| Check feeds | Read upcoming events without posting or sending DMs |
| Send me test DM | Send an explicit preview only to the clicking administrator |

Member reminder choices remain one hour, ten minutes, and at sync time. The old
arbitrary offsets editor is omitted because the public panel offers those fixed
choices. The scheduler includes supported member-selected offsets even when an
older configuration omitted them. The legacy recipient and broadcast controls
are removed entirely.

## Collections and cleanup

Four collections, all declared in `utils/mongo.py`, owned by
`band_sync_schema.py`/`band_sync_ical.py`:

- `fwa_sync_config` - singleton, permanent. Carries `current_panel`
  (`{uid, channel_id, message_id}` or `None`), the durable record of which panel is
  posted - not an event row, since those get purged (D013).
- `fwa_sync_events` - one row per BAND event, now also carrying `panel_channel_id` /
  `panel_message_id`.
- `fwa_sync_responses` - one row per `(uid, user)`, replaced in place on every status
  or reminder change, carrying `dm_channel_id`/`dm_message_id` for the DM-replace rule
  and `dm_delete_at` for the auto-delete TTL (D006, see above).
- `fwa_sync_deliveries` - one row per queued/sent reminder or DM-once delivery.

`purge_finished_events` (in `band_sync_ical.py`, run at the end of every poll) deletes
an event's responses, deliveries, and each response's last DM one hour after the event
started, then the event row itself. **The panel message is never deleted by purge**
(D003) - only the next event's discovery replaces it.

## Legacy retirement

The one-time migration from `fwa_sync_alerts` still preserves non-recipient
configuration when needed. It does not migrate a fixed recipient list or enable
broadcasts. Existing obsolete recipient fields may remain in MongoDB but are
ignored. No historical collection is deleted by this retirement.

Before sending queued work, the worker rechecks the current member response and
selected reminder. Removed subscriptions and queued legacy-only rows become
terminal `abandoned` deliveries with `opt_in_removed`, and their leases are cleared.
Manual **DM me the time**, normal opted-in reminders, retries, and automatic DM
cleanup keep their existing behavior.
