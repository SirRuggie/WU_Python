# FWA Town Hall upgrade alerts

The hourly player activity poll detects a Town Hall increase for a current
member of an active FWA clan. It uses the same player response and the previous
baseline from the successful activity-store write. A first read, a rejoin, a
failed player read or a gap longer than seven days does not produce an alert. A
jump across multiple levels produces an alert for the new level. There is no
backfill.

## Destination and mention

The alert uses the clan's configured chat channel. Missing or invalid channels
skip delivery and produce one warning per clan per process. The sender mentions
one linked owner who belongs to that Discord server. When links are missing or
conflicting, or Discord confirms the linked owner has left, it mentions the
FWA Rep role. A link service failure or an inconclusive member lookup gets one
retry after five minutes, then uses the role. Allowed mentions are limited to
that one member or role.

## Base and remaining upgrades

The alert shares the upgrade-notes block with `/fwa new-th-upgrade`. It uses the
Non-merged base for TH16 and above and the single base below TH16. The alert
shows “No FWA base is set for THN yet.” when the required variant has no link
or the level is below the configured FWA minimum.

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
The claim records the clan, channel, mention kind and timestamps. Delivery
moves it from `claimed` to `sent` with the Discord message ID, or to `failed`
only after a confirmed rejection.

The separate sender inserts the claim before the Discord request and uses a
stable nonce. An interrupted or uncertain send stays claimed. Any existing
claim for that player and TH prevents another send, including after restart.
This gives at most one send attempt per player and TH. A restart can also lose
an event that was queued only in memory before a claim was written.
