import { useEffect, useId, useRef, useState } from "react";
import { api } from "./api";
import BonusBlockers from "./BonusBlockers";
import { numericInputProps } from "./inputProps";
import LoadError from "./LoadError";
import { countLabel } from "./countLabel";
import "./BonusMainRulesPreview.css";

type PreviewFailure = {
  code: string;
  message: string;
  war_tag?: string;
  war_number?: number;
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
  partial?: boolean;
  incomplete_accounts?: (MainRulesPreviewAccount & {
    reasons: PreviewFailure[];
  })[];
  refresh_warning?: string | null;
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
  revision = 0,
  savedMinimum = null,
  onCheckClash,
  checkClashDisabled = false,
  refreshWarning,
}: {
  seasonId: string;
  clanTag: string;
  revision?: number;
  savedMinimum?: number | null;
  onCheckClash?: () => void;
  checkClashDisabled?: boolean;
  refreshWarning?: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [minimumOverride, setMinimumOverride] = useState<string | null>(null);
  const minimumId = useId();
  const minimum = minimumOverride ?? String(savedMinimum ?? "");
  const minimumValid = minimum === "" || /^[0-7]$/.test(minimum);
  const [attempt, setAttempt] = useState(0);
  const [preview, setPreview] = useState<MainRulesPreview | null>(null);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    setPreview(null);
    setError("");
    if (!open || !minimumValid) return;
    const controller = new AbortController();
    request.current = controller;
    const query = new URLSearchParams({ clan_tag: clanTag });
    if (minimumOverride !== null) query.set("minimum", minimumOverride);
    void api<MainRulesPreview>(
      `/seasons/${encodeURIComponent(seasonId)}/bonus-raffle/main-rules-preview?${query}`,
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
  }, [
    open,
    seasonId,
    clanTag,
    attempt,
    revision,
    savedMinimum,
    minimumOverride,
    minimumValid,
  ]);

  const incomplete = preview?.incomplete_accounts ?? [];
  const blocked = !!preview?.blocking_reasons.length;
  const warning = refreshWarning || preview?.refresh_warning;

  return (
    <details
      className="main-rules-preview"
      onToggle={(event) => {
        const isOpen = event.currentTarget.open;
        if (!isOpen) {
          request.current?.abort();
          setMinimumOverride(null);
        }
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
          <div className="main-rules-preview-minimum">
            <label htmlFor={minimumId}>Minimum attacks (preview only)</label>
            <input
              {...numericInputProps}
              id={minimumId}
              type="number"
              min="0"
              max="7"
              step="1"
              value={minimum}
              onChange={(event) => setMinimumOverride(event.target.value)}
              aria-describedby={`${minimumId}-hint`}
              aria-invalid={!minimumValid || undefined}
            />
            <small id={`${minimumId}-hint`} className="bonus-field-hint">
              Preview only. The saved minimum does not change.
            </small>
            {!minimumValid && (
              <p role="alert">Enter a whole number from 0 to 7.</p>
            )}
          </div>
          {error && (
            <LoadError
              message={error}
              onRetry={() => setAttempt((value) => value + 1)}
              retryContext="new-rules preview"
            />
          )}
          {!error && !preview && minimumValid && (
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
              <BonusBlockers
                lines={
                  preview.blocking_reasons.length
                    ? [
                        {
                          id: "results",
                          text: preview.blocking_reasons.join(" · "),
                          blocks: true,
                          bar: false,
                        },
                      ]
                    : []
                }
                fix={(line) => line.text}
              />
              {preview.partial && (
                <p className="notice" role="status">
                  Partial: {countLabel(incomplete.length, "account")} not ranked
                </p>
              )}
              {warning && (
                <BonusBlockers
                  lines={[
                    {
                      id: "results",
                      text: warning,
                      blocks: false,
                      bar: false,
                    },
                  ]}
                  fix={(line) => (
                    <>
                      {line.text}
                      {onCheckClash && (
                        <>
                          {" "}
                          ·{" "}
                          <button
                            type="button"
                            className="bonus-inline-action"
                            disabled={checkClashDisabled}
                            onClick={onCheckClash}
                          >
                            Check Clash now
                          </button>
                        </>
                      )}
                    </>
                  )}
                />
              )}
              {incomplete.length > 0 && (
                <section aria-label="Incomplete accounts">
                  <h4>
                    {countLabel(incomplete.length, "account")}{" "}
                    {incomplete.length === 1 ? "has" : "have"} incomplete or
                    changed results
                  </h4>
                  <ul className="main-rules-preview-failures">
                    {incomplete.map((account) => (
                      <li key={account.tag}>
                        <AccountIdentity account={account} />
                        <BonusBlockers
                          lines={[
                            {
                              id: "partial",
                              text: account.reasons
                                .map((reason) => reason.message)
                                .join(" · "),
                              blocks: false,
                              bar: false,
                            },
                          ]}
                          fix={(line) => line.text}
                        />
                      </li>
                    ))}
                  </ul>
                </section>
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
                    {blocked
                      ? "Top 3 is pending the checks above."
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
                    {blocked
                      ? "Draw pool is pending the checks above."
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
                                  {failure.war_number ?? failure.war_tag}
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
