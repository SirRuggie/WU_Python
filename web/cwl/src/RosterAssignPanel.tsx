import RosterSavingStatus from "./RosterSavingStatus";
import { rosterEligibilityUnavailable } from "./roster";
import { countLabel } from "./countLabel";
import { rosterCapacity } from "./rosterCapacity";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Input, ProgressBar, StatusPill } from "./rosterUi/primitives";
import { ChevronRight, Search, Unlink } from "lucide-react";
import ActionPanel from "./ActionPanel";
import type { RosterAccount, RosterClan, RosterSnapshot } from "./roster";
import { formattedRosterWeight } from "./rosterTotalWeight";
import {
  comparisonWeightRange,
  outsideComparisonRange,
} from "./comparePresentation";
import { compactRosterWeight } from "./rosterCompactWeight";
import "./RosterAssignPanel.css";

type Props = {
  roster: RosterSnapshot;
  selectedAccounts: RosterAccount[];
  hiddenTags: string[];
  busy: boolean;
  saving?: boolean;
  savingFeedback?: boolean;
  trigger: HTMLElement | null;
  onClose: () => void;
  onAssign: (destination: string | null) => Promise<boolean>;
  error?: string;
  recoveryRequired?: boolean;
  onRefresh?: () => Promise<void>;
  onKeepPool?: (pool: "main" | "lazy") => void;
};

type Destination = {
  clan: RosterClan;
  currentCount: number;
  projectedCount: number;
  incomingCount: number;
  projectedFillerCount: number;
  currentTotalWeight: number | null;
  currentKnownWeights: number;
};

function destinationProjection(
  clan: RosterClan,
  roster: RosterSnapshot,
  selected: RosterAccount[],
): Destination {
  const currentAccounts = roster.accounts.filter(
    (account) => account.assigned_clan_tag === clan.tag,
  );
  const currentCount = clan.assigned_count;
  const incomingCount = selected.filter(
    (account) => account.assigned_clan_tag !== clan.tag,
  ).length;
  const weights = currentAccounts
    .map((account) => account.effective_weight)
    .filter((weight): weight is number => weight !== null);
  return {
    clan,
    currentCount,
    projectedCount: currentCount + incomingCount,
    incomingCount,
    projectedFillerCount:
      (clan.assigned_filler_count ??
        currentAccounts.filter((a) => a.roster_filler).length) +
      selected.filter(
        (a) => a.roster_filler && a.assigned_clan_tag !== clan.tag,
      ).length,
    currentTotalWeight: weights.length
      ? weights.reduce((total, weight) => total + weight, 0)
      : null,
    currentKnownWeights: weights.length,
  };
}

export default function RosterAssignPanel({
  roster,
  selectedAccounts,
  hiddenTags,
  busy,
  saving,
  savingFeedback = false,
  trigger,
  onClose,
  onAssign,
  onKeepPool,
  error: serverError,
  recoveryRequired = false,
  onRefresh,
}: Props) {
  const pending = useRef(false);
  const panel = useRef<HTMLDivElement>(null);
  const focusAfterKeep = useRef(false);
  const [selectionAnnouncement, setSelectionAnnouncement] = useState("");
  const [localError, setError] = useState("");
  const error = serverError || localError;
  const errorElement = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (error) {
      errorElement.current?.focus();
      errorElement.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [error]);
  const [submitting, setSubmitting] = useState(false);
  const [savingDestination, setSavingDestination] = useState<
    string | null | undefined
  >(undefined);
  const [search, setSearch] = useState("");
  const hidden = new Set(hiddenTags);
  const reviewAccounts = [...selectedAccounts].sort(
    (left, right) =>
      Number(hidden.has(right.tag)) - Number(hidden.has(left.tag)),
  );
  const pools = new Set(selectedAccounts.map((account) => account.pool));
  const pool = pools.size === 1 ? selectedAccounts[0]?.pool : null;
  useLayoutEffect(() => {
    if (!focusAfterKeep.current || pool === null) return;
    focusAfterKeep.current = false;
    panel.current
      ?.querySelector<HTMLInputElement>(".roster-assign-search input")
      ?.focus({ preventScroll: true });
    setSelectionAnnouncement(
      `${countLabel(selectedAccounts.length, "account")} selected.`,
    );
  }, [pool, selectedAccounts.length]);
  const eligibilityUnavailable = rosterEligibilityUnavailable(roster);
  const destinations = useMemo(
    () =>
      roster.clans
        .filter(
          (clan) =>
            !eligibilityUnavailable &&
            !clan.archived &&
            !clan.awaiting &&
            pool !== null &&
            clan.pool === pool,
        )
        .map((clan) => destinationProjection(clan, roster, selectedAccounts))
        .sort((left, right) => left.clan.name.localeCompare(right.clan.name)),
    [pool, roster, selectedAccounts, eligibilityUnavailable],
  );
  const term = search.trim().toLocaleLowerCase();
  const shownDestinations = term
    ? destinations.filter(({ clan }) =>
        [clan.name, clan.tag].some((value) =>
          value.toLocaleLowerCase().includes(term),
        ),
      )
    : destinations;
  const locked = selectedAccounts.filter((account) => account.kept);
  const canUnassign = selectedAccounts.some(
    (account) => account.assigned_clan_tag !== null,
  );
  const selectedWeights = selectedAccounts
    .map((account) => account.effective_weight)
    .filter((weight): weight is number => weight !== null);
  const missingWeights = selectedAccounts.length - selectedWeights.length;
  const lowestWeight = Math.min(...selectedWeights);
  const highestWeight = Math.max(...selectedWeights);
  const selectedWeightLabel = selectedWeights.length
    ? `${compactRosterWeight(lowestWeight)}${lowestWeight === highestWeight ? "" : `–${compactRosterWeight(highestWeight)}`}${missingWeights ? ` · ${missingWeights} no weight` : ""}`
    : selectedAccounts.length === 1
      ? "no weight"
      : "no weights";
  const showSaving = savingFeedback && submitting && (saving ?? true);
  const unavailable =
    busy ||
    recoveryRequired ||
    submitting ||
    selectedAccounts.length === 0 ||
    selectedAccounts.length > 50;

  const assign = async (destination: string | null) => {
    if (
      unavailable ||
      pending.current ||
      (destination !== null && eligibilityUnavailable) ||
      (destination === null && !canUnassign)
    )
      return;
    pending.current = true;
    setSubmitting(true);
    setSavingDestination(destination);
    setError("");
    try {
      if (await onAssign(destination)) onClose();
      else
        setError(
          "Could not confirm the assignment. Review the roster status before trying again.",
        );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not confirm the assignment. Refresh the roster before trying again.",
      );
    } finally {
      pending.current = false;
      setSubmitting(false);
      setSavingDestination(undefined);
    }
  };

  return (
    <ActionPanel
      className="roster-ui"
      title="Assign selected accounts"
      trigger={trigger}
      busy={busy || submitting}
      ariaBusy={showSaving}
      expandOnSearchFocus
      footer={
        error ? (
          <div
            role="alert"
            tabIndex={-1}
            ref={errorElement}
            className="roster-assign-error"
          >
            {error}
            {recoveryRequired && onRefresh && (
              <button
                type="button"
                disabled={busy || submitting}
                onClick={() => void onRefresh()}
              >
                Check saved assignment
              </button>
            )}
          </div>
        ) : undefined
      }
      onClose={() => {
        if (!pending.current) onClose();
      }}
    >
      <div
        ref={panel}
        aria-busy={showSaving || undefined}
        className="roster-assign-panel"
      >
        <span className="sr-only" role="status" aria-live="polite">
          {selectionAnnouncement}
        </span>
        <p className="roster-assign-intro">
          Assign{" "}
          {selectedAccounts.length === 1
            ? selectedAccounts[0].player_name
            : countLabel(selectedAccounts.length, "account")}
          {" · "}
          {selectedWeightLabel}
          {" · "}manual assignment locks placement
        </p>
        {pool !== null && (
          <label className="roster-assign-search">
            Search hosting clans
            <Input
              icon={Search}
              type="search"
              value={search}
              disabled={busy || submitting}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Name or clan tag…"
            />
          </label>
        )}
        {hiddenTags.length > 0 && (
          <p className="roster-assign-warning">
            {countLabel(
              hiddenTags.length,
              "selected account is",
              "selected accounts are",
            )}{" "}
            not visible in the list and will be included below.
          </p>
        )}
        {pool === null && selectedAccounts.length > 0 && (
          <div className="roster-assign-warning">
            <p>
              Main and Lazy accounts are selected together. Keep one pool to
              assign a clan.
            </p>
            {onKeepPool && (
              <>
                <div className="roster-assign-keep-actions">
                  {(["main", "lazy"] as const).map((keepPool) => {
                    const leaving = selectedAccounts.filter(
                      (account) => account.pool !== keepPool,
                    ).length;
                    return (
                      <button
                        key={keepPool}
                        type="button"
                        className="roster-ui-button roster-assign-keep-pool"
                        disabled={busy || submitting}
                        onClick={() => {
                          focusAfterKeep.current = true;
                          onKeepPool(keepPool);
                        }}
                      >
                        Keep {keepPool === "main" ? "Main" : "Lazy"} only ·{" "}
                        {leaving} leave
                      </button>
                    );
                  })}
                </div>
                <details className="roster-assign-leave-list">
                  <summary>Review accounts leaving the selection</summary>
                  {(["main", "lazy"] as const).map((keepPool) => (
                    <div key={keepPool}>
                      <p>
                        If keeping {keepPool === "main" ? "Main" : "Lazy"} only,
                        these accounts leave:
                      </p>
                      <ul>
                        {selectedAccounts
                          .filter((account) => account.pool !== keepPool)
                          .map((account) => (
                            <li key={account.tag}>
                              {account.player_name} ({account.tag})
                            </li>
                          ))}
                      </ul>
                    </div>
                  ))}
                </details>
              </>
            )}
          </div>
        )}
        {eligibilityUnavailable && (
          <p role="status">
            Hosting clans are unavailable. Refresh before placing accounts.
          </p>
        )}
        {(pool !== null || canUnassign) && (
          <section
            className="roster-assign-destinations"
            aria-label="Hosting clan destinations"
          >
            <div className="roster-assign-destinations-heading">
              <h3>
                {pool === null
                  ? "Placement"
                  : `${pool === "main" ? "Main" : "Lazy"} CWL hosting clans`}
              </h3>
              {pool !== null && (
                <small>
                  {shownDestinations.length} of {destinations.length}
                </small>
              )}
            </div>
            {!eligibilityUnavailable &&
              pool !== null &&
              destinations.length === 0 && (
                <p>No active hosting clans are available for this pool.</p>
              )}
            {pool !== null &&
              destinations.length > 0 &&
              shownDestinations.length === 0 && (
                <p>No hosting clans match “{search.trim()}”.</p>
              )}
            <ul>
              {shownDestinations.map(
                ({
                  clan,
                  currentCount,
                  projectedCount,
                  incomingCount,
                  projectedFillerCount,
                  currentTotalWeight,
                  currentKnownWeights,
                }) => {
                  const projectedCapacity = rosterCapacity(
                    projectedCount,
                    projectedFillerCount,
                    clan.capacity === null ? null : clan.effective_capacity,
                  );
                  const range = comparisonWeightRange(clan);
                  const outsideCount = selectedAccounts.filter(
                    (account) =>
                      account.assigned_clan_tag !== clan.tag &&
                      outsideComparisonRange(account.effective_weight, clan),
                  ).length;
                  const unchanged = incomingCount === 0;
                  const disabled = unavailable || unchanged;
                  const reason = unchanged ? "Already assigned" : null;
                  return (
                    <li key={clan.tag}>
                      <button
                        type="button"
                        className="roster-assign-clan"
                        disabled={disabled}
                        onClick={() => void assign(clan.tag)}
                      >
                        <span className="roster-assign-clan-head">
                          <span
                            className={`roster-assign-clan-name${showSaving && savingDestination === clan.tag ? " is-saving" : ""}`}
                          >
                            <span className="roster-assign-visually-hidden">
                              Assign selected accounts to{" "}
                            </span>
                            <strong>{clan.name}</strong>{" "}
                            <small>{clan.tag}</small>
                            {showSaving && savingDestination === clan.tag && (
                              <RosterSavingStatus />
                            )}
                          </span>
                          <span
                            className={`roster-assign-clan-count${projectedCapacity.over ? " is-over" : ""}`}
                          >
                            {currentCount} → {projectedCount}
                            {clan.capacity === null
                              ? " · Not set up"
                              : ` / ${clan.effective_capacity}`}
                            {projectedCapacity.regularOverflow > 0 && (
                              <>
                                <span aria-hidden="true">
                                  {" "}
                                  (+{projectedCapacity.regularOverflow} over)
                                </span>
                                <span className="roster-assign-visually-hidden">
                                  {" "}
                                  {projectedCapacity.regularOverflow} over clan
                                  size
                                </span>
                              </>
                            )}
                            {projectedCapacity.fillerLabel && (
                              <small> · {projectedCapacity.fillerLabel}</small>
                            )}
                          </span>
                        </span>
                        <span className="roster-assign-clan-meta">
                          <span>Range: {range || "Any weight"}</span>
                          <span className="roster-assign-visually-hidden">
                            ,{" "}
                          </span>
                          <span>
                            {currentTotalWeight === null
                              ? "Current total: no weights yet"
                              : `Current total ${formattedRosterWeight(currentTotalWeight)}`}
                          </span>
                          {currentKnownWeights < currentCount && (
                            <>
                              <span className="roster-assign-visually-hidden">
                                ,{" "}
                              </span>
                              <span>
                                {currentKnownWeights}/{currentCount} weighed
                              </span>
                            </>
                          )}
                          {reason && (
                            <>
                              <span className="roster-assign-visually-hidden">
                                ,{" "}
                              </span>
                              <span className="roster-assign-warning">
                                {reason}
                              </span>
                            </>
                          )}
                          {range && outsideCount > 0 && !unchanged && (
                            <>
                              <span className="roster-assign-visually-hidden">
                                ,{" "}
                              </span>
                              <StatusPill tone="warning">
                                {selectedAccounts.length === 1
                                  ? "Outside weight range"
                                  : `${outsideCount} of ${incomingCount} outside range`}
                              </StatusPill>
                            </>
                          )}
                        </span>
                        {clan.capacity !== null && (
                          <ProgressBar
                            className={projectedCapacity.barClass}
                            value={projectedCount}
                            max={clan.effective_capacity}
                            label={`${clan.name} projected clan size`}
                            valueText={`${projectedCount} of ${clan.effective_capacity}`}
                          />
                        )}
                        <span className="roster-assign-progress-slot">
                          {!(showSaving && savingDestination === clan.tag) && (
                            <ChevronRight
                              className="roster-assign-chevron"
                              aria-hidden="true"
                            />
                          )}
                        </span>
                      </button>
                    </li>
                  );
                },
              )}
              {canUnassign && (
                <li>
                  <button
                    type="button"
                    className="roster-assign-clan roster-assign-unassign"
                    disabled={unavailable}
                    onClick={() => void assign(null)}
                  >
                    <span className="roster-assign-clan-head">
                      <span className="roster-assign-clan-name">
                        <Unlink aria-hidden="true" />
                        <strong>Unassign selected accounts</strong>
                      </span>
                      <span className="roster-assign-progress-slot">
                        {!(showSaving && savingDestination === null) && (
                          <ChevronRight
                            className="roster-assign-chevron"
                            aria-hidden="true"
                          />
                        )}
                      </span>
                    </span>
                    <span className="roster-assign-clan-meta roster-assign-unassign-copy">
                      <span
                        className={
                          showSaving && savingDestination === null
                            ? "is-saving"
                            : undefined
                        }
                      >
                        Keeps signups and clears placement locks.
                      </span>
                      {showSaving && savingDestination === null && (
                        <RosterSavingStatus />
                      )}
                    </span>
                  </button>
                </li>
              )}
            </ul>
          </section>
        )}
        <div className="roster-assign-review">
          <details
            className="roster-assign-accounts"
            open={hiddenTags.length > 0 ? true : undefined}
          >
            <summary>
              Review all {selectedAccounts.length} selected{" "}
              {selectedAccounts.length === 1 ? "account" : "accounts"}
            </summary>
            <ul>
              {reviewAccounts.map((account) => (
                <li key={account.tag}>
                  <span>
                    {account.player_name} <small>{account.tag}</small>
                  </span>
                  {hidden.has(account.tag) && (
                    <small className="roster-assign-hidden">
                      Not visible in list
                    </small>
                  )}
                </li>
              ))}
            </ul>
          </details>
          {locked.length > 0 && (
            <details className="roster-assign-accounts">
              <summary>
                {countLabel(locked.length, "locked placement")} affected
              </summary>
              <ul>
                {locked.map((account) => (
                  <li key={account.tag}>
                    {account.player_name} <small>{account.tag}</small>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      </div>
    </ActionPanel>
  );
}
