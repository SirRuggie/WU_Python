# FWA Town Hall upgrade alerts

The hourly player activity poll detects a Town Hall increase for a current
member of an active FWA clan. It uses the same player response and the previous
baseline from the successful activity-store write. A first read, a rejoin, a
failed player read or a gap longer than seven days does not produce an alert. A
jump across multiple levels produces an alert for the new level. There is no
backfill.

## Destination and mention

The alert uses the clan's configured chat channel.
Channel IDs read from Mongo can be 64-bit BSON integers; the alert accepts any integer type.
Missing or invalid channels
skip delivery and produce one warning per clan per process. The sender mentions
one linked owner who belongs to that Discord server. When links are missing or
conflicting, or Discord confirms the linked owner has left, it mentions the
FWA Rep role. A link service failure or an inconclusive member lookup gets one
retry after five minutes, then uses the role. Allowed mentions are limited to
that one member or role.

When the FWA Rep role is mentioned, one bold line directly below the mention
explains the fallback, before the alert header:

- `no_link` — **Not linked to a Discord account.**
- `multiple_owners` — **Linked to two Discord users.**
- `owner_not_in_server` — **Linked Discord user is not in this server.**
- `lookup_failed` — **Link check failed.**

The line appears with either base layout. An owner mention has no reason line.

## Base and remaining upgrades

The alert shares the upgrade-notes block with `/fwa new-th-upgrade`. It uses the
Non-merged base for TH16 and above and the single base below TH16. The alert
shows “No FWA base is set for THN yet.” when the required variant has no link
or the level is below the configured FWA minimum.
The clan name and the gold footer close the last container.

The percentage follows the level-count approach in the [ClashPerk Town Hall
upgrade log](https://docs.clashperk.com/features/logs#town-hall-upgrade-log).
For unlocked home-village troops, spells, heroes, pets and siege machines, the
calculation is `100 - sum(min(level, max_at_TH)) * 100 / sum(max_at_TH)`,
shown to two decimals. A missing unlocked unit contributes level zero. Super
and seasonal troops, hero equipment and builder-base units are excluded. The
existing player response supplies levels and coc.py supplies Town Hall maxima.
The installed coc.py 3.10.0 data stops at TH18, so TH19 alerts omit the
percentage. A zero denominator or unavailable data also omits it.

## Claims and restart behavior

`utils/th_upgrade_alerts.py` owns the `th_upgrade_alerts` collection. The
permanent unique `_id` is the normalized player tag and new TH joined by a colon.
The claim records the clan, channel, mention kind and timestamps. New claims also
record `ping_reason`, one of the four fallback reasons above for a Rep mention
and null for a user mention. Existing rows remain as recorded. Delivery
moves it from `claimed` to `sent` with the Discord message ID, or to `failed`
only after a confirmed rejection.

The separate sender inserts the claim before the Discord request and uses a
stable nonce. An interrupted or uncertain send stays claimed. Any existing
claim for that player and TH prevents another send, including after restart.
This gives at most one send attempt per player and TH. A restart can also lose
an event that was queued only in memory before a claim was written.

## Dashboard

Open **Clans → TH upgrades** after **War feed** to see each active FWA clan's
configured Chat channel and latest alert. **Change in Channels** opens the
clan's existing Channels settings. A missing or invalid channel shows
**No chat channel · alerts skipped**. **No alerts yet** is a normal state.

Alerts show **Sent**, **Failed**, or **Status unknown** for an unconfirmed
claim. For an unknown status, check the channel. A sent alert includes an
**Open in Discord** link when the stored message reference is valid. Player
names come from player activity when available, with the player tag as a
fallback. **Recent alerts** loads the last ten when opened and has its own
refresh control. The overview refresh does not reload open alert histories.

Both read-only routes require the Clans Manage permission:

- `GET /api/cwl/manage/th-upgrade-alerts/overview`
- `GET /api/cwl/manage/th-upgrade-alerts/{tag}/recent`

Recent alerts are ordered by newest claim. The alert store uses an index on
`clan_tag` and descending `claimed_at` for the clan history. This tab has no
write action, delivery switch or test send. Changes made separately in Channels
follow that page's existing save flow.

## Per-clan alert setting (333)

`ThUpgradeAlertStore` owns `th_upgrade_alert_settings` in the bot-config database.
Clan-tag `_id` documents use majority writes and version-checked saves. A missing
document or `enabled` field means On. There is no migration, backfill or new index.
User saves record a before-image and confirmed change in clan history.

The activity baseline advances while alerts are Off. Eligible observations carry
the setting revision, and the worker re-reads it before preparation, claim and
transport. A queued observation from an earlier setting revision is discarded,
including after Off then On. A settings read failure fails closed while the player
baseline still advances. Newly observed upgrades after re-enabling remain eligible.

If Off wins after a permanent claim but before Discord transport, the receipt is
marked `suppressed` and excluded from visible alert history. Its unique key stays
durable to prevent replay. A request already accepted by Discord keeps its normal
delivery receipt and is never automatically retried.

Settings and alert claims are separate Mongo writes. A setting may turn Off
between the pre-claim read and insertion; the post-claim guard records that
receipt as suppressed without invoking Discord. A change after the last guard
cannot revoke a transport already in flight. These checks do not claim atomic
settings-and-transport admission.

An alert already sending when Off is saved can still post.
