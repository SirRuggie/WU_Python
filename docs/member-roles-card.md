# Member roles card

Any Warriors United member can open `/roles [member]`, the user Apps menu's
**View roles**, or the **Roles** button on a profile or New Warrior card.
The target defaults to yourself for `/roles`. Each roles reply is ephemeral.
A Roles button on a public profile creates a new private reply for the viewer.
`/profile` remains public. **View accounts** and the roles card's **Accounts**
button open the shared profile card privately.

The commands are installed for guild interactions. Every entry point checks
Warriors United before fetching member data. Member and role definitions are
read from Discord on each open and Refresh, using the shared read-only snapshot.
No cached member fallback is used for the roles card.

## Groups

The card shows the shared safe identity header, `Roles`, and a singular or plural
role count that excludes @everyone and hidden divider roles. Each role appears
once, in the first matching group.

1. **Clans** uses role and leader-role IDs from kept family clans, in Tactical,
   Flexible Fun, FWA, CWL, then Awaiting order. Archived and removed clans are
   excluded. Awaiting remains a family membership classification.
2. **CWL** uses the backend's Main and Lazy settings, Main first.
3. **Town Hall levels** uses the joined Town Hall registry in descending level
   order. Hidden levels fall through to Other.
4. **Server roles** uses the same configured list as My roles, in list order.
   The shared registry adapter gives Town Hall roles precedence on overlap.
5. **Other** contains remaining Discord roles, highest position first. Title-only
   roles with no permissions and names starting and ending in a divider character
   are hidden. A dash inside an ordinary role name does not hide it.

The count reflects all displayed eligible roles. A card with none says
`No server roles`. A missing member retains their identity and says
`Not in the server`. A bot member is displayed normally. A role ID that Discord
no longer lists is omitted.

## Buttons and access

**Accounts** creates a new ephemeral shared profile reply. **Refresh** fetches
current roles and edits the same ephemeral card. These stateless IDs survive
restarts: `roles_card:<user_id>`, `roles_accounts:<user_id>`, and
`profile_roles:<user_id>`. IDs must be ASCII decimal, positive, and below 2^64.
Invalid IDs say `Run /roles again.` Expired interaction tokens are logged and
stopped without a fallback message edit.

**Open in dashboard** and **Member history ↗** appear only when the viewer has
the dashboard `member_roles` permission. Administrator permissions alone do not
bypass that grant. The check is reevaluated at every render. Dashboard sessions
can additionally restrict `dashboard_scopes`, so a visible link can return 403.

## Read-only by design

There are no add/remove controls. Role changes remain in dashboard Members and
`/manage` Roles. All sends and edits suppress user, role, and everyone mentions.
A registry failure places ungrouped roles in Other and adds
`Some roles could not be grouped. Select Refresh.` Discord fetch failure shows
a red `Roles` card with `Discord did not answer. Select Refresh.` and Refresh.

The renderer budgets all Text Displays together below Discord's 4000 UTF-16
unit limit with the shared profile margin. Other is shortened first. Any
shortened group ends in `+N more`, preserving the group headings.

The CWL reader reuses the existing authenticated pool-role bridge. Its
`settings` action returns Main/Lazy role IDs without leases, jobs, audits,
backups, or worker-contact updates. Successful results are cached in process for
60 seconds. An unavailable or older backend places those roles in Other with the
same grouping note. Backend is released before the matching bot release.

## Later

Show the same groups in the dashboard Members person panel (frontend change,
not decided).
