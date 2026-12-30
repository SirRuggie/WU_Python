# Clan members command

Warriors United staff can use `/members clan:<clan>` to post the current clan
roster in the channel. The clan menu uses the same active-clan autocomplete as
`/lineup`. The public reply suppresses mentions and uses gold containers. It
shows the player count, Town Hall totals, clan roles, war weights and masked
links to Discord profiles.

## Sorting

Choose a sort in the slash command or the select menu on the first message.
Town Hall is the default. Every selection checks current staff access and
fetches the current clan roster from Clash again, including the current sort.
The closed menu shows the displayed sort.

- **Town Hall** sorts highest Town Hall first, then highest weight first. At the
  same Town Hall, weighted players appear before players without a weight.
- **Weight** sorts highest weight first. Players without weights appear after
  weighted players, with higher Town Halls first.
- **Role** groups Leader, Co-leaders, Elders and Members. Each group uses the
  Town Hall sort. Larger group headings show the full player count, and
  Discord dividers separate groups displayed in the same message. Role
  labels are omitted from the player rows in this sort.

- **Last seen** puts the longest quiet period first, then exact oldest seen
  time, player name and tag. Values are full days (`16d`), `<1d` or `No data`.
  Seeded observations retain the `~` marker.
- **Missed wars** uses the Strikes activity signal for consecutive regular wars
  without an attack. Most missed comes first, then `Attacked`, then `No data`.
  Within each group, higher Town Halls come first, then name and tag.

Other ties use case-insensitive player name, then player tag. Player tags are
omitted from the display. Role rows use `Leader`, `Co` and `Elder`, with no role
label for ordinary members. Role sort retains the existing full group headings.

## Sources and availability

The official Clash API supplies current membership, roles and Town Hall
levels. Town Halls use the shared emoji mapping with a plain-text fallback.
Weights prefer saved values, including an intentionally blank saved value.
The command reads them from the published dashboard snapshot in MongoDB while
it looks up Discord links. The snapshot read waits up to 20 seconds. Concurrent
requests share one read, and successful results can be reused for five minutes.
A newly published weight can take up to five minutes to appear here.
Players without a saved value use the shared FWA feed, which waits up to
eight seconds and uses the provider's existing cache. If the snapshot read
fails, the command uses available feed weights, shows the weight warning,
and tries the snapshot again on the next request.
Discord account ownership uses the same sources as `/lineup`. Resolved
accounts show their server names with a recognized final time zone removed, or
`Not in server` after a guild-member lookup confirms Discord's Unknown Member code 10007. A cache miss
alone does not establish departure. Cache misses trigger at most 25 guild member
requests with at most four in flight under the eight-second name-resolution
timeout. Ambiguous failures retain the unresolved profile label.
Linked accounts without a resolved name still have a masked profile link.
A player with no link shows `Not linked`.

- Clash failures and timeouts show `Clan members are unavailable. Try again.`
  A failed sort leaves the existing display in place.
- An incomplete account lookup adds
  `Some link sources are unavailable. Links may be missing.`
- A player with no weight shows `No weight`. If a weight source fails, the
  response retains values from the available source and adds
  `Weights are unavailable. Weight sort may be incomplete.`

## Message limits

A 50-player roster can span several gold containers. Sort updates reuse the
first message and its follow-up parts. Only the first message has controls.
Non-staff menu selections receive `Staff access required.` privately.

Each message is capped at 3,800 UTF-16 code units across its text components.
In Role sort, a group continuing in a later message repeats the heading and
full count with `(continued)`. A new group always starts with its first row.
The first message uses one short random select token. Multipart IDs remain
in the process's ownership receipt. No ID manifest or overflow attachment is
sent. The command verifies ownership against the in-memory receipts for
messages it posted, bound to the original server, channel and first message.
Only those messages can be edited or deleted. A restart or one hour of
inactivity expires those receipts. The registry retains up to 256 panels.
An expired, incomplete, or uneditable
response asks staff to `Run /members again.` Failed Discord requests are
never automatically retried. Discord message edits can succeed partway
through an update.


## Short rows and activity reads (397)

Rows put game name, role, value and Discord profile in that order. A single
linked account with the same NFKC, whitespace-folded and case-folded name uses
one bold linked game name. Other profiles keep masked links. The Discord label
has a desired 40-character total row budget and an eight-character minimum.
Truncation preserves combining sequences and joined characters and keeps the
full profile URL. The full game name and minimum Discord label can make the
40-character target impossible. For example, a 15-character game name, Co,
Missed 14, three separators and eight Discord characters occupy 43 characters
before an ellipsis. Multiple linked profiles are all retained and may wrap.

Activity uses the same Mongo connection injected into the running commands and
the activity task. `PlayerActivityStore` owns `player_activity` reads.
`StrikeService` owns `strike_records` reads. There is no dashboard-file read.

Town Hall, Weight and Role read no activity collections. The two activity sorts
skip weight sources and their availability warning because their rows show the
activity value. Last seen first performs two reads, one projected primary-key
query returning at most 50 current-roster activity documents and one projected
document for the newest global tracking update. The newest-update query may
scan the activity collection because there is no updated-at index. It returns
one projected document and adds no index. The global watermark has the Strikes
view's 36-hour freshness meaning, so an old individual row does not make current
tracking stale.

With fresh tracking and usable last-seen values, one additional owner read checks
at most 50 strike profiles, projecting only player/current-clan tags and
roster/departure receipts. A final owner query checks distinct observed and
profile-current clan tags, at most 100 tags and 100 projected clan documents.
This uses the existing active-clan predicate, including archived, removed,
deleted and Awaiting exclusions. The same shared membership helper handles a
later rejoin in any active family clan and a profile-only departure, including
an archived or absent requested clan. Last seen uses at most four reads, each
under the command read timeout. Stale tracking and rosters with no usable seen
time add no membership or clan reads. Last seen reads no strike records. Clan
membership metadata uses the existing exact-tag query path. The existing startup
definitions include the unique clan-tag index and guild/player strike-profile
index. Their presence has not been freshly probed in production. This batch
adds no index.

Missed wars performs two reads, at most 50 projected activity documents and the projected eligible war
ledger dispositions for those same tags in the shared 90-day read scope. The
number of ledger documents depends on retained observations for those tags.
The read does not scan other roster tags or retrieve full ledger documents.
Each owner call has the command's eight-second timeout. Shared `activity_signals`
handles CWL, exemptions, revoked and neutral dispositions, and unusable chains.
No usable source shows `No data`. A failed required read or behind tracking adds
`Activity is unavailable. Try again later.`

An unsuccessful roster sort checks the owned first message and resends only its
previous displayed first part with its previous menu default. An unsuccessful
restore invalidates the panel. Multipart edits retain the existing fail-closed
partial-delivery handling. Discord requests are never automatically retried.
