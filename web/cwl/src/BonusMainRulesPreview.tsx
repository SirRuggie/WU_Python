import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import LoadError from "./LoadError";
import { countLabel } from "./countLabel";
import "./BonusMainRulesPreview.css";

type PreviewFailure = {
  code: string;
  message: string;
  war_tag?: string;
  attacker_position?: number;
  defender_position?: number;
};

export type MainRulesPreviewAccount = {
  tag: string;
  player_name: string;
  attacks: number | null;
  stars: number | null;
  destruction: number | null;
  eligible: boolean;
  rank?: number;
  failures: PreviewFailure[];
};

export type MainRulesPreview = {
  season_id: number;
  cycle: "2026-12";
  clan_tag: string;
  clan_name: string;
  label: string;
  minimum: number | null;
  bonus_count: number | null;
  bonus_count_source: "automatic" | "staff" | "unavailable";
  complete: boolean;
  top_three: MainRulesPreviewAccount[];
  top_ties: { spots: number; accounts: MainRulesPreviewAccount[] }[];
  draw_pool: MainRulesPreviewAccount[];
  failed_accounts: MainRulesPreviewAccount[];
  unavailable_wars: { war_tag: string; message: string }[];
  blocking_reasons: string[];
};

function AccountIdentity({ account }: { account: MainRulesPreviewAccount }) {
  return (
    <span className="main-rules-preview-identity">
      <strong>{account.player_name}</strong>
      <span>{account.tag}</span>
    </span>
  );
}

function AccountScores({ account }: { account: MainRulesPreviewAccount }) {
  return (
    <span className="main-rules-preview-scores">
      {account.stars === null
        ? "Stars unknown"
        : countLabel(account.stars, "star")}
      {" · "}
      {account.destruction === null
        ? "Destruction unknown"
        : `${account.destruction}% total destruction`}
      {" · "}
      {account.attacks === null
        ? "Attacks unknown"
        : countLabel(account.attacks, "attack")}
    </span>
  );
}

function AccountList({ accounts }: { accounts: MainRulesPreviewAccount[] }) {
  return (
    <ul className="main-rules-preview-accounts">
      {accounts.map((account) => (
        <li key={account.tag}>
          {account.rank !== undefined && (
            <span className="main-rules-preview-rank">#{account.rank}</span>
          )}
          <div>
            <AccountIdentity account={account} />
            <AccountScores account={account} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** This read belongs to the explicitly opened December preview only. */
export default function BonusMainRulesPreview({
  seasonId,
  clanTag,
}: {
  seasonId: string;
  clanTag: string;
}) {
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [preview, setPreview] = useState<MainRulesPreview | null>(null);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    setPreview(null);
    setError("");
    if (!open) return;
    const controller = new AbortController();
    request.current = controller;
    void api<MainRulesPreview>(
      `/seasons/${encodeURIComponent(seasonId)}/bonus-raffle/main-rules-preview?clan_tag=${encodeURIComponent(clanTag)}`,
      "GET",
      undefined,
      { signal: controller.signal },
    ).then(
      (result) => {
        if (!controller.signal.aborted) setPreview(result);
      },
      (cause: unknown) => {
        if (!controller.signal.aborted)
          setError(
            cause instanceof Error
              ? cause.message
              : "The new-rules preview could not load.",
          );
      },
    );
    return () => controller.abort();
  }, [open, seasonId, clanTag, attempt]);

  return (
    <details
      className="main-rules-preview"
      onToggle={(event) => {
        const isOpen = event.currentTarget.open;
        if (!isOpen) request.current?.abort();
        setOpen(isOpen);
      }}
    >
      <summary>Preview new rules</summary>
      {open && (
        <div className="main-rules-preview-body">
          <h3>Preview · new rules from January 2027</h3>
          <p className="main-rules-preview-note">
            Read-only December comparison using the full bonus count. Existing
            December awards do not affect this comparison.
          </p>
          {error && (
            <LoadError
              message={error}
              onRetry={() => setAttempt((value) => value + 1)}
              retryContext="new-rules preview"
            />
          )}
          {!error && !preview && (
            <p role="status">Loading new-rules preview…</p>
          )}
          {preview && (
            <>
              <dl className="main-rules-preview-totals">
                <div>
                  <dt>Bonuses</dt>
                  <dd>
                    {preview.bonus_count ?? "Not available"}
                    {preview.bonus_count_source === "staff" && " · Staff count"}
                  </dd>
                </div>
                <div>
                  <dt>Minimum attacks</dt>
                  <dd>{preview.minimum ?? "Not set"}</dd>
                </div>
              </dl>
              {!preview.complete && (
                <div className="notice error" role="status">
                  <p>Results are not complete</p>
                  {preview.blocking_reasons.length > 0 && (
                    <ul>
                      {preview.blocking_reasons.map((reason, index) => (
                        <li key={index}>{reason}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              {preview.unavailable_wars.length > 0 && (
                <ul className="main-rules-preview-unavailable">
                  {preview.unavailable_wars.map((war) => (
                    <li key={war.war_tag}>
                      <strong>{war.war_tag}</strong> · {war.message}
                    </li>
                  ))}
                </ul>
              )}
              <section aria-label="Preview Top 3">
                <h4>Top 3</h4>
                {preview.top_three.length > 0 ? (
                  <AccountList accounts={preview.top_three} />
                ) : (
                  <p>
                    {!preview.complete
                      ? "Top 3 is pending complete results."
                      : preview.bonus_count === 0
                        ? "No Top 3 places with zero bonuses."
                        : "No Top 3 places are settled."}
                  </p>
                )}
                {preview.top_ties.map((tie, index) => (
                  <div className="main-rules-preview-tie" key={index}>
                    <p>
                      Full tie for {countLabel(tie.spots, "place")}. These
                      accounts would need a tie draw.
                    </p>
                    <AccountList accounts={tie.accounts} />
                  </div>
                ))}
              </section>
              <section aria-label="Preview draw pool">
                <h4>Draw pool</h4>
                {preview.draw_pool.length > 0 ? (
                  <AccountList accounts={preview.draw_pool} />
                ) : (
                  <p>
                    {!preview.complete
                      ? "Draw pool is pending complete results."
                      : preview.top_ties.length > 0
                        ? "Draw pool is pending the Top 3 tie draw."
                        : preview.bonus_count !== null &&
                            preview.bonus_count <= 3
                          ? "There is no random draw with 3 or fewer bonuses."
                          : "No accounts in the remaining draw pool."}
                  </p>
                )}
              </section>
              <section aria-label="Preview failed checks">
                <h4>Failed checks</h4>
                {preview.failed_accounts.length === 0 ? (
                  <p>
                    {preview.complete
                      ? "Every account passes the checked rules."
                      : "No failed checks are confirmed from the available data."}
                  </p>
                ) : (
                  <ul className="main-rules-preview-failures">
                    {preview.failed_accounts.map((account) => (
                      <li key={account.tag}>
                        <AccountIdentity account={account} />
                        <AccountScores account={account} />
                        <ul>
                          {account.failures.map((failure, index) => (
                            <li key={index}>
                              {failure.message}
                              {failure.war_tag && (
                                <span className="main-rules-preview-war">
                                  {" · War "}
                                  {failure.war_tag}
                                  {failure.attacker_position !== undefined &&
                                    ` · Attacker #${failure.attacker_position}`}
                                  {failure.defender_position !== undefined &&
                                    ` · Defender #${failure.defender_position}`}
                                </span>
                              )}
                            </li>
                          ))}
                        </ul>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </>
          )}
        </div>
      )}
    </details>
  );
}
