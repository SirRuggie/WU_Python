# Clash of Cards, January 2027

Members enter their collection through `/cards` in Discord or on the dashboard
under Events. The catalog has 61 cards in four groups. Collections show who
needs a card and who has a spare. Members complete the trade in Clash of Clans.

## Access and event settings

Dashboard owners can set a Discord role and turn on **Show Clash of Cards** from
Events. The switch is off by default and needs a role before it can be enabled.
Access is checked on each request and requires that role or dashboard ownership.
Turning the event off hides the member entry points and retains saved
collections. The role stays selected while the event is on. A failed role
lookup requires the member to try again.

The event uses linked ClashKing and ClashPerk accounts in the Warriors United
server. Members can view, save and change **Show my cards** for every linked
account that loads, including accounts in other clans and accounts with no clan.
The server checks ownership on each read and write and supplies the
`in_family` flag from the current family clan list. The account control marks
other clans as **Not a family clan** and shows **No clan** where applicable.

Accounts that load remain available if another linked account or link source
fails. A partial refresh preserves the selected account and its draft. A
confirmed player 404 removes the deleted account from the list. The empty state
appears when both link sources succeed and there are no accounts left to show.
Other failed reads surface a retry. Player lookups retain the five-at-a-time
limit and 20-second deadline.

Everyone, individual member pages and Find trades use a family roster snapshot
that is at most 30 seconds old. An expired snapshot must refresh successfully
before it can serve a request. Discord Ask reads family membership again for
each request and checks both accounts. Accounts outside the checked family
membership are excluded from other members' results and counts. A saved visible
collection becomes eligible after the account joins a family clan and the
membership view refreshes, without a new save.

The dashboard and Discord list linked accounts by Town Hall from highest to
lowest, with unknown levels last. Equal levels sort by account name and then
tag. The Town Hall comes from the existing player lookup and is read-only.
The dashboard shows the Town Hall and clan in the account menu. If two
accounts have the same name, Town Hall and clan, both rows show their tags.
The dashboard starts on the first account. Its account menu scrolls to the
selected account and keeps Close available while the list scrolls. Discord
shows up to 25 accounts per page and opens the page containing the selected
account.

## Saving and matching

Save each group once to include it in matching. A saved group treats cards
outside Missing and Spares as one copy. An unentered group stays unknown.
Dashboard and Discord changes stay in the draft until the group is saved.
A save checks only that group's revision. If another save changes it first,
the editor keeps the draft and offers to load the latest group.

An unentered group shows its instruction until the first save. The bottom
save bar shows the open group's Save button and saves only that group.
The card layout leaves space for the hint after the first save.
**Back to everyone** restores focus to the member who opened the detail
after the directory loads.

The two match lists prioritize two-way trades, then same-clan members, then
recent updates. Trade suggestions use the same group by default, based on the
August event rule. The January game rules for cross-group trades are unconfirmed.

## Discord Ask

Discord can post one Ask for a holder account and card per asker account in a
24-hour window, with at most 10 asks per asker account. Ask verifies current
availability, visibility and membership.
While matching is limited to one group, the return suggestion uses the group
of the requested card. It mentions only the selected holder. An unknown delivery result keeps the
record and receives no automatic retry. A confirmed refusal releases the record
so a member can try again.

## Storage and rollout

`card_collections` stores one document per event season and player. Saved
groups have independent revisions and timestamps. Directory reads use the
season prefix of `_id` and leave Ask receipts out of their projection.
A revisioned `bot_config` record owns visibility and the role setting. The
August inventory and trade records remain archived. Creating the production
collection needs explicit authorization as part of the separate release. The
collection uses MongoDB's `_id` index. The dashboard and Discord command ship in
the same release.

The dashboard bundles the 61 card illustrations from ClashKing Assets under
`/assets/card-events/2027-01/`. The release staging tool copies this nested
folder into the shared cached assets. The source commit and GNU GPLv3 notice
stay alongside the files.
