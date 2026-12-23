# Clan members command

Warriors United staff can use `/members clan:<clan>` to post the current clan
roster in the channel. The clan menu uses the same active-clan autocomplete as
`/lineup`. The public reply suppresses mentions and uses gold containers. It
shows the player count, Town Hall totals, clan roles, war weights and masked
links to Discord profiles.

## Sorting

Choose a sort in the slash command or use the buttons on the first message.
Town Hall is the default. Every button press checks current staff access and
fetches the current clan roster from Clash again. The active sort is disabled.

- **Town Hall** sorts highest Town Hall first, then highest weight first. At the
  same Town Hall, weighted players appear before players without a weight.
- **Weight** sorts highest weight first. Players without weights appear after
  weighted players, with higher Town Halls first.
- **Role** groups Leader, Co-leaders, Elders and Members. Each group uses the
  Town Hall sort. Larger group headings show the full player count, and
  Discord dividers separate groups displayed in the same message. Role
  labels are omitted from the player rows in this sort.

Remaining ties use case-insensitive player name, then player tag. Player
tags are omitted from the display.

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
accounts show their server names or a name marked `(not in server)`.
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
Non-staff button presses receive `Staff access required.` privately.

Each message is capped at 3,800 UTF-16 code units across its text components.
In Role sort, a group continuing in a later message repeats the heading and
full count with `(continued)`. A new group always starts with its first row.
The first message carries
the part IDs in the sort controls when they fit. Larger rosters store the
full part list as a first-message attachment without a display component.
That path requires the app to be able to upload an attachment in the channel.
The command verifies ownership against the in-memory receipts for
messages it posted, bound to the original server, channel and first message.
Only those messages can be edited or deleted. A restart or one hour of
inactivity expires those receipts. The registry retains up to 256 panels.
An expired, incomplete, or uneditable
response asks staff to `Run /members again.` Failed Discord requests are
never automatically retried. Discord message edits can succeed partway
through an update.
