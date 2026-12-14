# Strike notices

Strike notices are optional per-clan posts after an automatically captured regular
war. They start off for every clan. Open **Clan logs → Strike notices**, choose a
text or announcement channel in Warriors United, save it, then turn notices on.
The switch saves immediately; changing a channel requires Save. Settings use a
monotonic revision; a stale save returns 409 and requires a reload.

A gold Components V2 card lists only accounts first given a new automatic strike
by that war, including strikes inserted during earlier partial processing attempts.
Each row shows its account, Town Hall, zero attacks used, and active strike total
when finalization prepared the notice. Linked members can be mentioned once across
all parts. Unlinked accounts display **Not linked · no ping**. External names are
escaped. Roles and everyone are never mentioned. The link opens the member's
**My strikes** card on Home. Parts are measured against Discord's component and
UTF-16 text limits; every part carries the gold footer.

One-missed-attack history, exemptions, neutral wars, deferred accounts, manual
strikes, imported rows and existing un-attributed duplicates are excluded. A war
with zero eligible new strikes posts nothing and still updates the last check.
CWL league wars never post. Removing a strike later does not edit or delete a post.

## Finalization and restart contract

`StrikeService.process_war(..., official_capture=True)` adds an
`official_capture_token` only to newly inserted automatic strike rows. The public
`official_strike_cohort()` query recovers that exact cohort over partial attempts;
it never tags or rewrites an existing row. Imported and manual rows cannot enter
that cohort.

Only after processing reports zero deferrals does the official finalization hook
prepare an explicit notice envelope in the existing tracking snapshot. It freezes
the rows, totals, destination and current enable epoch, then finalizes tracking
before admitting Discord delivery. Recovery reads only finalized snapshots with
that explicit envelope. It never enrolls historical finalized wars or scans old
strike history to create notices. Ordinary channel saves preserve the enable epoch;
turning off and on creates a new one. A destination or enable-epoch change before
delivery skips the old envelope. Delivery failures cannot roll back strike rows or
tracking finalization.

`strike_notice_deliveries` uses a permanent unique guild + war-key claim before
transport. Each part has a deterministic nonce, and accepted message IDs are
persisted in order after every part. Timeout, cancellation, unknown response or a
crash after claiming remains **Needs review** (`uncertain` or an unfinished
`claimed` receipt). No automatic retry reclaims that occurrence. A Discord nonce
is an additional duplicate guard, never permission to resend. Scheduled notice
POSTs use a feature-owned single-attempt HTTP adapter with redirects disabled
and explicit `enforce_nonce`, bypassing GatewayBot REST retries. A confirmed rejection
is `failed`. There is no edit/delete/repost workflow. Check the channel after an
unconfirmed attempt.

Claims do not expire and no startup TTL/index creation is performed. Existing
tracking-snapshot retention remains unchanged; its pending envelopes are not a
second delivery receipt. Unresolved deliveries remain visible in Clan logs even
if a later war posts successfully.

## Send test and storage

**Send test** uses the selected, possibly unsaved channel and a synthetic sample
card labeled **Test**. Its allowed mentions are empty. It changes neither settings
nor strike data. Tests have separate `test:<UUID>` claims and separate history;
reusing the same request cannot post twice.

`utils/strike_notice_store.py` owns both new collections:

- `strike_notice_settings`: clan `_id`, enabled/channel, version, enable epoch,
  editor/time, latest check and latest scheduled post time.
- `strike_notice_deliveries`: unique event or test claim, saved event/rows,
  listed tags, destination, ordered message IDs, attempt/finish time and
  `claimed` / `sent` / `uncertain` / `failed` state.

The shared renderer and finalization handoff live in `utils/`; Discord transport
and its injected HTTP transport adapter live in `extensions/`. HTTP permission,
body, channel and revision checks remain in `cwl_web/`.

Release is held until the owner explicitly approves both new Mongo collections
`strike_notice_settings` and `strike_notice_deliveries`. Live test posts require
separate explicit authorization. Isolated mocks and sample screenshots do not
prove live Discord delivery or recipient push notifications.
