# Main CWL bonuses

## January 2027 and later

Main awards the highest-ranked eligible accounts first, up to three bonuses.
It ranks by total stars and then total destruction across the season. A full
tie for the remaining top spots is resolved by a random choice among the tied
accounts. The draw saves that result, so reloading does not reroll the tie.
With three or fewer bonuses, the top spots use the entire count. Any remaining
bonuses go to an equal-chance draw among the remaining eligible accounts who
are not on cooldown.

Eligibility requires every attack to be used, every target to be within three
spots of the attacker's own spot, and the Main minimum attack count. Benching
does not count as a miss. The existing roster, completeness, participation
and one-bonus-per-account-per-month checks still apply. Missing range or
destruction evidence makes the results incomplete.

Staff can exclude a Main account with a reason and undo the exclusion until
the draw is saved. The staff audit records the change. Exclusions and reasons
stay out of the announcement.

The hosting clan sets the draw cooldown from zero to six CWL months, with a
default of two. A January draw winner on a two-month cooldown can next enter
the draw in April. The cooldown does not affect Top 3 eligibility. Top 3 and
Lazy wins do not start a Main cooldown, and Main cooldown does not prevent a
Lazy award. A later season without saved settings for that clan uses the
latest earlier CWL month's saved cooldown and channel. Settings saved in the
current season take precedence, and archived seasons retain their own values.

### Clan announcements

Set **Clan chat channel** for the Main clan, then approve the draw and use
**Announce**. A blank channel disables Announce. The message lists Top 3
ranks and scores, draw winners, and when each draw winner can next enter.
Only winners are mentioned. Existing delivery receipts track the manual send.
While a Main announcement is sending, staff cannot void a confirmation linked
to that draw. A cancelled request or backend restart retains delivered page
receipts and marks any unresolved delivery uncertain. Check the saved receipts
and the clan chat before taking further action. Uncertain delivery never
retries automatically.

## Rules for members

> Main CWL bonuses
>
> Who can get a bonus
> • Use every attack you get. A day on the bench is not a miss.
> • Attack only within 3 spots of your own spot on that war's map. Example: #8 can attack #5 to #11.
> • Make at least the clan's minimum number of attacks.
> Miss one rule and you get no bonus this CWL.
>
> Top 3
> The 3 eligible players with the most stars get a bonus. Destruction % breaks a tie. A random draw breaks a full tie.
>
> Random draw
> All other eligible players go into a random draw for the bonuses that are left.
> If you win the draw, you sit out the draw for the next 2 CWLs. You can still get a Top 3 spot.
> Example: win in January, sit out February and March, back in April.
>
> Results are posted in your clan's Discord chat.
>
> Leaders can remove a player from bonuses for sabotage, ignoring war plans again and again, or behavior that hurts the clan.

## December 2026 rules preview

In **Results & bonuses**, open a December 2026 Main clan and select
**Preview new rules**. The preview shows how the January rules would apply to
that clan's December results, including the bonus count, Top 3, draw pool and
failed rules. The retrospective preview uses the full December count and one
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
