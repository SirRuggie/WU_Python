import type { ReactNode } from "react";
import BonusAccountList from "./BonusAccountList";
import type { Pool } from "./api";
import type { RafflePreview, SavedDraw } from "./bonusRaffle";

type Props = {
  pool: Pool;
  /** "Finish Results first." and similar; hides the action. */
  gate: string;
  /** First blocker of this step, shown under the action. */
  blocker: string;
  draw: SavedDraw | undefined;
  preview: RafflePreview | null;
  busy: boolean;
  minimum: number | null;
  canSave: boolean;
  /** Extra fix beside one blocking reason of the preview. */
  reasonFix: (reason: string) => ReactNode;
  onDraw: () => void;
};

/** Step 3: the preview loads on its own; one button saves the winners. */
export default function BonusDrawStep({
  pool,
  gate,
  blocker,
  draw,
  preview,
  busy,
  minimum,
  canSave,
  reasonFix,
  onDraw,
}: Props) {
  if (draw)
    return (
      <>
        <div className="bonus-stats">
          <div>
            <strong>{draw.snapshot.winners.length}</strong>
            <span>Winners</span>
          </div>
          <div>
            <strong>{draw.snapshot.eligible.length}</strong>
            <span>Eligible</span>
          </div>
          <div>
            <strong>{draw.snapshot.slots}</strong>
            <span>Bonus allowance</span>
          </div>
        </div>
        {pool === "main" &&
          [2, 5].includes(draw.snapshot.rules_version ?? 0) && (
            <>
              <h3>
                {draw.snapshot.rules_version === 5 ? "Top players" : "Top 3"}
              </h3>
              <BonusAccountList
                accounts={draw.snapshot.winners.filter(
                  (account) => account.award_type === "top",
                )}
                mode="winners"
                minimum={draw.snapshot.minimum}
              />
              {draw.snapshot.winners.some(
                (account) => account.award_type === "everyone",
              ) && (
                <>
                  <h3>Bonus · enough for everyone</h3>
                  <BonusAccountList
                    accounts={draw.snapshot.winners.filter(
                      (account) => account.award_type === "everyone",
                    )}
                    mode="winners"
                    minimum={draw.snapshot.minimum}
                  />
                </>
              )}
              <h3>Draw winners</h3>
              <BonusAccountList
                accounts={draw.snapshot.winners.filter(
                  (account) => account.award_type === "draw",
                )}
                mode="winners"
                minimum={draw.snapshot.minimum}
              />
            </>
          )}
        <details className="bonus-secondary">
          <summary>Draw details and all eligible accounts</summary>
          <p>
            {draw.snapshot.allowance_source === "automatic"
              ? "Calculated"
              : "Staff-confirmed"}{" "}
            allowance · Saved results do not change if the rules change later.
          </p>
          <BonusAccountList
            accounts={draw.snapshot.eligible}
            mode="eligible"
            minimum={draw.snapshot.minimum}
          />
        </details>
      </>
    );
  if (gate) return <p className="bonus-action-blocker">{gate}</p>;
  if (!preview)
    return blocker ? (
      <p className="bonus-action-blocker">{blocker}</p>
    ) : (
      <p className="bonus-empty" role="status">
        {busy ? "Working…" : "The draw preview is not loaded."}
      </p>
    );
  const newMainRules = pool === "main" && preview.rules_version === 5;
  const mainRules =
    pool === "main" && [2, 5].includes(preview.rules_version ?? 0);
  const all = preview.available >= preview.eligible.length;
  const drawPool = preview.draw_pool || [];
  const topGroups = [
    ...(preview.top_three || []).map((account) => ({
      key: `account:${account.tag}`,
      rank: account.rank ?? Number.MAX_SAFE_INTEGER,
      accounts: [account],
      tie: null,
    })),
    ...(preview.top_ties || []).map((tie, index) => ({
      key: `tie:${index}`,
      rank:
        "first_rank" in tie && typeof tie.first_rank === "number"
          ? tie.first_rank
          : Number.MAX_SAFE_INTEGER,
      accounts: tie.accounts,
      tie,
    })),
  ].sort((left, right) => left.rank - right.rank);
  return (
    <section className="bonus-preview" aria-label="Draw preview">
      <div className="bonus-section-heading">
        <h3>
          {preview.eligible.length} eligible ·{" "}
          {Math.min(preview.available, preview.eligible.length)} winners
        </h3>
        <span>{preview.available} slots remaining</span>
      </div>
      <p>
        {preview.allowance_source === "automatic"
          ? "Calculated"
          : "Staff-confirmed"}{" "}
        allowance · {preview.slots} total bonuses
        {pool === "main" && preview.minimum !== null
          ? ` · Minimum ${preview.minimum} attacks`
          : ""}
      </p>
      {all && (!mainRules || newMainRules) && (
        <p>
          {newMainRules
            ? "Bonus · enough for everyone. There is no draw."
            : "Every eligible account will win. Unused slots remain open."}
        </p>
      )}
      {mainRules && !(newMainRules && all) && (
        <>
          <h4>{newMainRules ? "Top players" : "Top 3"}</h4>
          <p>
            {newMainRules ? (
              "Stars rank first, then total destruction. Fully tied players receive the same rank. When bonuses cannot cover a tie, an equal-chance draw selects the winners."
            ) : (
              <>
                Top places receive the first {Math.min(3, preview.available)}{" "}
                bonuses. Stars rank first, then total destruction.
              </>
            )}
          </p>
          {topGroups.length === 0 && (
            <BonusAccountList accounts={[]} mode="eligible" minimum={minimum} />
          )}
          {topGroups.map((group) =>
            group.tie ? (
              <section key={group.key} aria-label="Tie for top places">
                <p>
                  {group.tie.spots} open top{" "}
                  {group.tie.spots === 1 ? "place" : "places"} · A random draw
                  breaks this full tie when winners are saved.
                </p>
                <BonusAccountList
                  accounts={group.accounts}
                  mode="eligible"
                  minimum={minimum}
                />
              </section>
            ) : (
              <BonusAccountList
                key={group.key}
                accounts={group.accounts}
                mode="eligible"
                minimum={minimum}
              />
            ),
          )}
        </>
      )}
      {!!preview.blocking_reasons.length && (
        <div className="notice error" role="alert">
          {preview.blocking_reasons.map((reason) => (
            <p key={reason}>
              {reason}
              {reasonFix(reason)}
            </p>
          ))}
          <p>Check Clash now before you draw.</p>
        </div>
      )}
      <h4>{mainRules ? "Remaining draw pool" : "In the draw"}</h4>
      {mainRules &&
      (newMainRules ? !drawPool.length || all : preview.available <= 3) ? (
        <p>
          {newMainRules && all
            ? "Every eligible account gets a bonus. Unused bonuses remain open."
            : "These bonuses go to the top places. There is no remaining draw."}
        </p>
      ) : (
        <BonusAccountList
          accounts={mainRules ? drawPool : preview.eligible}
          mode="eligible"
          minimum={minimum}
        />
      )}
      {mainRules && (
        <p>
          {newMainRules
            ? "A recent draw win gives an 80% lower chance in the next 2 CWL draws. Top awards keep the same chance."
            : "Only remaining eligible accounts can win the draw. Accounts on draw cooldown can still take a Top 3 place."}
        </p>
      )}
      <details className="bonus-secondary">
        <summary>Excluded ({preview.excluded.length})</summary>
        <BonusAccountList
          accounts={preview.excluded}
          mode="excluded"
          minimum={minimum}
        />
      </details>
      <div className="bonus-action-bar">
        <span>Saved draws cannot be redrawn by refreshing.</span>
        <button
          type="button"
          className="primary"
          disabled={!canSave}
          onClick={onDraw}
        >
          {newMainRules && all
            ? "Save all winners"
            : mainRules
              ? "Select and save winners"
              : all
                ? "Save all winners"
                : "Draw and save winners"}
        </button>
      </div>
      {blocker && <p className="bonus-action-blocker">{blocker}</p>}
    </section>
  );
}
