# Main CWL bonuses

## January 2027 and later

Main ranks eligible accounts by total stars, then total destruction across the
season. The top group includes the first three accounts and anyone fully tied
with third place. Equal scores share the same rank. If there are enough bonuses
for the top group, every account in that group receives a top award. If there
are fewer bonuses, rank order decides the awards and an equal-chance draw
breaks the tie at the last available place. A top award earned in that tie
draw still counts as a top award.

After the top awards, any remaining bonuses go to a weighted draw. If the
total bonus count covers every eligible account, each account receives one
bonus and there is no draw. Those awards do not reduce future draw chances.
Unneeded bonuses stay unused.

Eligibility requires every attack to be used, every target to be within three
spots of the attacker's own spot, and the Main minimum attack count. Benching
does not count as a miss. The existing roster, completeness, participation
and one-bonus-per-account-per-month checks still apply. Missing range or
destruction evidence makes the results incomplete.

Staff can exclude a Main account with a reason and undo the exclusion until
the draw is saved. The staff audit records the change. Exclusions and reasons
stay out of the announcement.

Every eligible account outside the top awards can enter the draw. An account
gets one ticket if it won a confirmed Main draw in either of the previous two
calendar CWL months. Other accounts get five tickets. The rule uses account tags
across Main clans and only counts approved, non-cancelled, non-voided Main
draw wins from January 2027 onward. Two wins within the window still give
one ticket. Top awards, including equal-chance tie draws, do not lower the
chance. Lazy awards and Lazy sit-out rules are independent.

The saved draw records the tickets, winners and rules used. Approval rechecks
the inputs without rerolling. Old draws keep their original winners and
announcement wording. Main settings now save the clan's chat channel. The
stored months field remains for existing data and new draws do not use it.
A current season without a saved chat channel setting uses the newest earlier
saved setting for the same clan.

### Clan announcements

Set **Clan chat channel** for the Main clan, then approve the draw and use
**Announce**. A blank channel disables Announce. The message lists top ranks and scores and the other winners. When there are
draw winners, it explains their lower chance for the next two CWL draws.
Only winners are mentioned. Existing delivery receipts track the manual send.
While a Main announcement is sending, staff cannot void a confirmation linked
to that draw. A cancelled request or backend restart retains delivered page
receipts and marks any unresolved delivery uncertain. Check the saved receipts
and the clan chat before taking further action. Uncertain delivery never
retries automatically.

## Rules for members

Members with at least one Main account from January 2027 onward can open
**How Main bonuses work** on **My clan assignments**. The same text appears in
staff help. It stays available after the season ends.
`GET /seasons/{id}/my-assignments` returns the member-facing minimum in
`main_minimum_attacks` when the member has a published Main assignment. If
the minimum cannot be read, the field is null and the assignments still load.

> 1. Follow these rules to get any bonus
> • Attack in all 7 wars.
> • Attack a base near your number on the war map. The limit is 3 numbers up or down.
> • Example: You are #8. You can attack #5 to #11.
> You get no bonus if you miss an attack, if you are not in one of the wars, or if you attack outside the limit.
>
> 2. The Top 3 players get a bonus
> • The players with the most stars win.
> • If the stars are the same, the higher total destruction % wins.
> • If the % is also the same, all of these players get a bonus. If there are not enough bonuses, a random draw selects the winners.
>
> 3. A random draw gives the other bonuses
> • All other players who followed the rules are in the draw.
> • The number of bonuses depends on the league and on how many wars we win.
> • If there are enough bonuses for everyone, there is no draw.
> • If you win the draw, your chance is 80% lower in the next 2 CWL draws. Then it is normal again.
> • You can still win a Top 3 bonus in those CWLs.
> • Example: You win the draw in January. Your chance is 80% lower in February and March. It is normal in April.
>
> 4. More information
> • You can win a bonus in every CWL.
> • If you have 2 or more accounts, each account counts separately.
> • We post the results in your clan's Discord chat.
> • Leaders can remove a player who harms the clan or ignores the war plan many times.

For a minimum of 1, the first line asks players to use all attacks and make at
least one. For a minimum of 2–6, it names the saved number. A minimum of zero
asks players to use all attacks. If the saved minimum cannot be read, the
text refers to the clan's minimum. In these variants, a war the player did
not join is not a missed attack.

## December 2026 rules preview

In **Results & bonuses**, open a December 2026 Main clan and select
**Preview new rules**. The December preview shows the established retrospective ranking,
including the bonus count, Top 3, draw pool and failed rules. The retrospective preview uses the full December count and one
hypothetical spot per assigned account across clans. Actual December awards,
confirmations and reservations do not affect it. Opening it reads the saved
season and clan evidence. It re-reads a saved league war tag from Clash only
when validated details for that tag are missing. It saves no draw, changes no
December result, starts no cooldown and sends no message.

A missed attack means a player was in the lineup of an ended war and made zero
attacks. Being on the bench does not count as a miss. An attack must be within
three spots of the attacker's own spot in that war, inclusive. A spot is the
member's rank on their side. Rank by Clash's positive map position, then by
player tag when positions tie. Raw map positions can have gaps.
The preview starts with the effective saved Main minimum attack count. Enter
0–7 in **Minimum attacks (preview only)** to compare results. An empty field
pauses the ranking until a number is entered. The preview field does not save
the minimum. Existing eligibility checks still apply.
The preview ranks eligible players by total stars, then total destruction.
It identifies a tie for the remaining top spots without drawing a winner.

If war or lineup evidence is missing, or saved and observed attack totals
differ, the preview lists the affected accounts and the available war numbers.
The partial ranking covers accounts with sufficient evidence. It is provisional.
A failed refresh appears with the existing **Check Clash now** action. December
and older seasons continue to use the existing bonus workflow and saved snapshots.

## Main minimum across seasons

The saved minimum applies to all Main clans for the season. A season without its
own Main minimum uses the saved value from the newest earlier resolved CWL month
that has one. If eligible source seasons share that month, the latest season ID
wins. An explicitly saved value, including zero, takes precedence. Archived
seasons use their own saved value, and imported history-only seasons are excluded
as sources. The Rules form shows the source month when a value carries forward.

Inheritance is read-only. It creates no policy row, leaves Lazy unchanged, and
leaves saved draws and approval snapshots at their original minimum.

## League war evidence

The existing league war fetch reads each raw member map position and attack
stars, destruction percentage and defender tag. Stored positions use rank.
The defender spot comes from the opponent lineup in the same response. A completed war's validated detail is
stored separately from its allowance score, keyed by dashboard season, CWL
month and war tag. Previously saved results are preserved.

Normal participation checks use their existing fetch schedule. Previously
captured final wars may already be cached in the older format. The December
preview can read missing details while Clash still serves those wars. Preview
reads do not update the cache.

## After Clash retires a finished league group

**Final results saved** means Clash no longer serves that league group and the
dashboard already has a finished group and complete final war observations for
the clan and selected month. The refresh keeps the saved scores and captured
war evidence. It shows no refresh failure for that clan. The same rule applies
to Main and Lazy. Missing observations and other provider failures still show
the warning.

## One-time December evidence capture

`tools/capture_cwl_wars.py --season 2026-12` is a dry run unless
`--apply` is supplied. The pool defaults to Main. Provide the existing dashboard
SQLite path with `--db` or `CWL_WEB_DB_PATH`. The tool takes its candidates from
saved Main hosting-clan league groups and allowance war tags for that month.
Already saved rows are skipped even if Clash no longer serves the war.

Dry run reads the existing SQLite file and requests missing war evidence. Its
summary distinguishes wars already saved, wars eligible to insert, wars no
longer served, and other failures. Apply inserts validated final evidence into
`bonus_main_war_details` through `AllowanceStore`. It does not rewrite allowance
scores, December results, draws, reservations or delivery receipts. A partial
provider failure leaves completed inserts available to a later run. A rerun
skips those inserts.

The production apply is a separate maintenance step after the approved release,
with a verified backup and protected counts. The running dashboard owns the
database recovery lock. Apply requires the same lock and a recovery checkpoint
that matches the existing SQLite database. It does not initialize a database or
restore a checkpoint. Resolve an uncertain checkpoint write before retrying.
After capture, the read-only preview uses validated stored details first and
only requests wars whose details are missing.

## Saved draw approval and final war evidence, January 2, 2027

Ruggie's decision, approved through Shaka on January 2, 2027, keeps the full
preview freshness check when a Main draw is created. Approving an existing
draw checks the rule inputs that determined eligibility, rank, chances and
bonus count. A changed input blocks approval and identifies what changed.
The saved draw and its winners remain available for review. Names, Town
Hall levels, channel selection, display state, check times and roster
publication version do not block approval by themselves. Announcing uses
the clan channel saved when the announcement is made. Ruggie's January 2,
2027 decision also lets the dashboard record a failed receipt save as
uncertain after storage recovers. The recorded attempt and any saved
message receipts stay available. Recovery never resends a Main
announcement automatically.

A saved staff exclusion releases an incomplete account from the Main
draw's unchecked-results count. An archived group can use saved final
results after a definitive Clash group 404 for the same month, with the
current assignment and complete ended own-clan wars for every expected
round. If the assignment token changed, the result is recomputed from the
saved wars for that account's current assignment.

Main and Lazy approval both require a confirmation dialog. Cancel, Back
and Escape close it without submitting approval. Errors appear beside
the action. Load latest retrieves the saved state and preserves the
typed draft fields. If the outcome of a request is unclear, the page
reads the saved result and asks staff to check it before retrying.

## Range failure timing during CWL, January 2, 2027

Ruggie's decision, clarified through Shaka on January 2, 2027, uses the same
saved final war evidence for the participation list and the bonus steps.
An out-of-range hit appears at the first result check after that individual
war ends and its complete details are saved. A fault in ended war 2 is
therefore visible while war 4 of 7 is in progress. A missed attack follows
the same timing.

During a live war, an out-of-range hit has no saved final evidence yet.
The result remains In progress, with no missing-evidence reason for that
future result. When the war ends and its details are saved, both views show
the failure. A known ended war whose results were not saved still shows a
missing-results warning. Both views use stored war evidence and make no
war provider request during GET. This timing adds no fields to the
observation JSON and requires no backfill.


## Shared Main outcomes and draw counts, January 2, 2027

Ruggie's decision (January 2, 2027) gives each Main account under the
January 2027 rules one saved-evidence result shared by the participation
list and the bonus steps. The list chip, outcome filter and counts use that
result. Each request reads a Main clan's saved wars once and reuses them
for its accounts.

During an unfinished group with complete evidence for the wars already
ended, both views show the shared amber In progress chip. The clan line
shows CWL in progress · War 4 of 7, or Before the first war before any war
has finished. The Results step presents that progress without a
missing-capture warning. Future wars and the unfinished round list do
not supply failure reasons. The minimum becomes a failure when the
remaining wars can no longer bring the account to that minimum.

An ended war with missing saved results still needs attention. A missed
attack or out-of-range hit in a completed war appears as Does not meet
Main rules as soon as its final evidence is saved, including while later
wars are active. The saved ended-war timing described above applies to
both views. Draw and approval require final results even when an account
already has a conclusive failure.

Meets rule describes the participation result. Eligible describes an
account that also passes the draw's sit-out, staff-exclusion and
already-confirmed-winner checks. The clan menu uses the eligible count.
The list and steps share the status response's separate meet-rule,
eligible and winner totals. After approval, a winner remains in the
meet-rule total and appears in the winner total. A results line can read
15 players · 12 meet rule · 12 eligible, then include 8 winners after
approval.

December 2026 and earlier Main seasons retain their existing outcome
rules. Lazy uses its existing participation and draw eligibility rules.
