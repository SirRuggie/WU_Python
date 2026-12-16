# Main CWL bonuses

## December 2026 rules preview

In **Results & bonuses**, open a December 2026 Main clan and select
**Preview new rules**. The preview shows how the January rules would apply to
that clan's December results, including the bonus count, Top 3, draw pool and
failed rules. The retrospective preview uses the full December count and one
hypothetical spot per assigned account across clans. Actual December awards,
confirmations and reservations do not affect it. Opening it reads the saved
season and clan evidence and re-reads the clan's saved league war tags. It saves no draw, changes no December result,
starts no cooldown and sends no message.

A missed attack means a player was in the lineup of an ended war and made zero
attacks. Being on the bench does not count as a miss. An attack must be within
three positions of the attacker's own map position in that war, inclusive.
The clan's minimum attack count and existing eligibility checks still apply.
The preview ranks eligible players by total stars, then total destruction.
It identifies a tie for the remaining top spots without drawing a winner.

When a saved war is no longer available from Clash, the preview identifies the
war and still shows misses and minimum checks supported by the saved evidence.
Missing detail can prevent a complete ranking. December and older seasons
continue to use the existing bonus workflow and saved snapshots.

## League war evidence

The existing league war fetch retains member map position and attack stars,
destruction percentage and defender tag. Defender position comes from the
opponent lineup in the same response. A completed war's validated detail is
stored separately from its allowance score, keyed by dashboard season, CWL
month and war tag. Previously saved results are preserved.

Normal participation checks use their existing fetch schedule. Previously
captured final wars may already be cached in the older format. The December
preview can read those wars while Clash still serves them, and its reads do
not update the cache.
