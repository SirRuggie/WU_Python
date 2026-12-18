import { useEffect, useId, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import DiscordIdentity from "../DiscordIdentity";
import type useDiscordIdentities from "../useDiscordIdentities";
import { strikeCountLabel } from "../strikeCountLabel";
import { importEmptyText, isCwlRecord } from "../strikeHistoryView";

import { dateText, reviewCount } from "./format";
import type {
  ActiveImportJob,
  ImportEntry,
  ImportPreview,
  ImportWar,
} from "./types";

export default function StrikesImportPanel({
  open: importOpen,
  onToggle,
  busy,
  importJob,
  preview,
  selectedWars,
  setSelectedWars,
  excluded,
  setExcluded,
  jobRetryPaused,
  discordProfiles,
  days,
  onDaysChange,
  previewDays,
  onPreview,
  onApply,
  onRetryStatus,
}: {
  open: boolean;
  onToggle: (open: boolean) => void;
  busy: boolean;
  importJob: ActiveImportJob | null;
  preview: ImportPreview | null;
  selectedWars: string[];
  setSelectedWars: (update: (current: string[]) => string[]) => void;
  excluded: string[];
  setExcluded: (update: (current: string[]) => string[]) => void;
  jobRetryPaused: boolean;
  discordProfiles: ReturnType<typeof useDiscordIdentities>;
  days: number;
  onDaysChange: (days: number) => void;
  previewDays: number | null;
  onPreview: () => void;
  onApply: () => void;
  onRetryStatus: () => void;
}) {
  const wars = preview?.wars || [];
  const selected = new Set(selectedWars);
  const blocked = new Set(excluded);
  const entriesByWar = new Map<string, ImportEntry[]>();
  const omittedByWar = new Map<string, { records: number; strikes: number }>();
  for (const item of preview?.entries || []) {
    if (!item.war_key) continue;
    const entries = entriesByWar.get(item.war_key) || [];
    entries.push(item);
    entriesByWar.set(item.war_key, entries);
    if (
      selected.has(item.war_key) &&
      !item.duplicate &&
      blocked.has(item.key)
    ) {
      const omitted = omittedByWar.get(item.war_key) || {
        records: 0,
        strikes: 0,
      };
      omitted.records += 1;
      omitted.strikes += Number(item.will_strike);
      omittedByWar.set(item.war_key, omitted);
    }
  }
  const recordCount = (war: ImportWar) =>
    war.records ?? war.strikes + war.exempt + war.history_only;
  const counts = (war: ImportWar) => {
    const omitted = omittedByWar.get(war.war_key);
    return {
      records: recordCount(war) - (omitted?.records || 0),
      strikes: war.strikes - (omitted?.strikes || 0),
    };
  };
  const selectedWarRows = wars.filter((war) => selected.has(war.war_key));
  const importRecords = selectedWarRows.reduce(
    (total, war) => total + counts(war).records,
    0,
  );
  const importStrikes = selectedWarRows.reduce(
    (total, war) => total + counts(war).strikes,
    0,
  );
  const clans = new Map<
    string,
    {
      key: string;
      name: string;
      wars: ImportWar[];
      emptyStatus:
        | "All recorded"
        | "Unavailable"
        | "Needs review"
        | "Incomplete check";
    }
  >();
  const clanKey = (row: {
    clan_name: string;
    clan_tag?: string;
    war_key?: string;
  }) => {
    if (row.clan_tag) return row.clan_tag;
    const keyTag = row.war_key?.match(/^(?:cwl:)?(#[A-Z0-9]+):/i)?.[1];
    if (keyTag && preview?.coverage.some((clan) => clan.clan_tag === keyTag))
      return keyTag;
    const matching =
      preview?.coverage.filter((clan) => clan.clan_name === row.clan_name) ||
      [];
    return matching.length === 1
      ? matching[0].clan_tag || row.clan_name
      : row.clan_name;
  };
  for (const row of preview?.coverage || []) {
    clans.set(clanKey(row), {
      key: clanKey(row),
      name: row.clan_name,
      wars: [],
      emptyStatus: row.error
        ? "Unavailable"
        : row.deferred_accounts
          ? "Needs review"
          : row.skipped || row.processing_skipped_wars
            ? "Incomplete check"
            : "All recorded",
    });
  }
  for (const war of wars) {
    const key = clanKey(war);
    const clan = clans.get(key) || {
      key,
      name: war.clan_name,
      wars: [],
      emptyStatus: "Incomplete check" as const,
    };
    if (recordCount(war) > 0) clan.wars.push(war);
    clans.set(key, clan);
  }
  const clanRows = [...clans.values()].sort(
    (a, b) =>
      Number(a.wars.length === 0 && a.emptyStatus === "All recorded") -
        Number(b.wars.length === 0 && b.emptyStatus === "All recorded") ||
      a.name.localeCompare(b.name),
  );
  const [confirmCheck, setConfirmCheck] = useState(false);
  const identity = useId();
  const checkTrigger = useRef<HTMLButtonElement>(null);
  const cancelTrigger = useRef<HTMLButtonElement>(null);
  const applyFooter = useRef<HTMLDivElement>(null);
  const hasSelection = importOpen && selectedWarRows.length > 0;
  useEffect(() => {
    const footer = applyFooter.current;
    const viewportHeight = window.visualViewport?.height ?? window.innerHeight;
    if (
      hasSelection &&
      footer &&
      viewportHeight > 600 &&
      footer.getBoundingClientRect().bottom > viewportHeight
    ) {
      footer.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    }
  }, [hasSelection]);
  const restoreCheckFocus = useRef(false);
  useEffect(() => {
    if (confirmCheck && importOpen && selectedWarRows.length)
      cancelTrigger.current?.focus();
    if (!importOpen || selectedWarRows.length === 0) setConfirmCheck(false);
    if (!confirmCheck && restoreCheckFocus.current) {
      restoreCheckFocus.current = false;
      checkTrigger.current?.focus();
    }
  }, [confirmCheck, importOpen, selectedWarRows.length]);
  const cancelCheck = () => {
    restoreCheckFocus.current = true;
    setConfirmCheck(false);
  };
  useEffect(() => setConfirmCheck(false), [preview?.preview_id]);
  const requestCheck = () => {
    if (selectedWarRows.length) setConfirmCheck(true);
    else onPreview();
  };
  const deferredAccounts = preview?.deferred_accounts || [];
  const deferredCount = preview?.deferred_count ?? deferredAccounts.length;
  return (
    <details
      className="card strikes-import-settings"
      open={importOpen}
      onToggle={(event) => {
        if (!event.currentTarget.open && confirmCheck) cancelCheck();
        onToggle(event.currentTarget.open);
      }}
    >
      <summary>
        Import past wars
        {importJob ? " · In progress" : preview ? " · Preview ready" : ""}
      </summary>
      <div
        className={`strikes-import-content${selectedWarRows.length ? " has-selection" : ""}`}
      >
        <div className="strikes-import-toolbar">
          <label>
            Check the last
            <select
              value={days}
              disabled={busy || !!importJob}
              onChange={(event) => onDaysChange(Number(event.target.value))}
            >
              {[3, 7, 14, 30, 60].map((value) => (
                <option key={value} value={value}>
                  {value} days
                </option>
              ))}
            </select>
          </label>
          <button
            ref={checkTrigger}
            className={!preview && !confirmCheck ? "primary" : undefined}
            disabled={busy || !!importJob || confirmCheck}
            onClick={requestCheck}
          >
            {importJob?.phase === "preview"
              ? "Checking wars…"
              : preview
                ? "Check again"
                : "Check past wars"}
          </button>
        </div>
        <p className="strikes-import-hint">CWL wars add records only</p>
        {confirmCheck && selectedWarRows.length > 0 && (
          <div
            className="strikes-import-confirm"
            role="group"
            aria-label="Confirm a new check"
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                event.stopPropagation();
                cancelCheck();
              }
            }}
          >
            <span id={`${identity}-confirm-check`}>
              Clear your {selectedWarRows.length} selected wars?
            </span>
            <div>
              <button
                aria-describedby={`${identity}-confirm-check`}
                disabled={busy || !!importJob}
                onClick={() => {
                  setConfirmCheck(false);
                  onPreview();
                }}
              >
                Check again
              </button>
              <button
                ref={cancelTrigger}
                aria-describedby={`${identity}-confirm-check`}
                disabled={busy || !!importJob}
                onClick={cancelCheck}
              >
                Cancel
              </button>
            </div>
          </div>
        )}
        {importJob && (
          <div className="strikes-job-status" role="status">
            <span>
              {jobRetryPaused
                ? "Connection paused. Retry status."
                : importJob.phase === "preview"
                  ? "Checking wars… You can return later."
                  : "Importing records… You can return later."}
            </span>
            {jobRetryPaused && (
              <button onClick={onRetryStatus}>Retry status</button>
            )}
          </div>
        )}
        {preview && (
          <>
            <p className="strikes-import-summary" aria-live="polite">
              {previewDays ? `Last ${previewDays} days · ` : ""}
              {strikeCountLabel(preview.complete_wars, "war")}
              {preview.incomplete_wars > 0
                ? ` · ${strikeCountLabel(preview.incomplete_wars, "skipped war")}`
                : ""}
            </p>
            {preview.wars && preview.wars.length > 0 && (
              <div className="strikes-import-bulk">
                <button
                  disabled={busy || !!importJob}
                  onClick={() =>
                    setSelectedWars(() => wars.map((war) => war.war_key))
                  }
                >
                  Select all
                </button>
                <button
                  disabled={busy || !!importJob}
                  onClick={() => setSelectedWars(() => [])}
                >
                  Clear
                </button>
              </div>
            )}
            <div className="strikes-import-review-body">
              {!preview.wars ? (
                <p role="status">Create a new preview.</p>
              ) : clanRows.length === 0 ? (
                <p className="strikes-empty">
                  {importEmptyText(
                    preview.entries,
                    deferredCount,
                    preview.incomplete_wars,
                  )}
                </p>
              ) : (
                <div className="strikes-import-clans" key={preview.preview_id}>
                  {clanRows.map((clan) => {
                    const clanStrikes = clan.wars.reduce(
                      (total, war) => total + counts(war).strikes,
                      0,
                    );
                    const clanRecords = clan.wars.reduce(
                      (total, war) => total + counts(war).records,
                      0,
                    );
                    const selectedCount = clan.wars.filter((war) =>
                      selected.has(war.war_key),
                    ).length;
                    const selectClan = (checked: boolean) => {
                      const keys = new Set(
                        clan.wars.map((war) => war.war_key),
                      );
                      setSelectedWars((current) =>
                        checked
                          ? [...new Set([...current, ...keys])]
                          : current.filter((key) => !keys.has(key)),
                      );
                    };
                    const heading = (
                      <>
                        <span className="strikes-import-clan-name">
                          {clan.name}
                        </span>
                        <span className="strikes-import-clan-totals">
                          {strikeCountLabel(clan.wars.length, "war")} ·{" "}
                          <span className="strikes-import-strikes">
                            {strikeCountLabel(clanStrikes, "strike")}
                          </span>{" "}
                          · {strikeCountLabel(clanRecords, "record")}
                        </span>
                        {selectedCount > 0 && (
                          <span className="strikes-import-selected">
                            {selectedCount} selected
                          </span>
                        )}
                      </>
                    );
                    if (!clan.wars.length)
                      return (
                        <div
                          className="strikes-import-clan-empty"
                          key={clan.key}
                        >
                          <strong>{clan.name}</strong>
                          <span>{clan.emptyStatus}</span>
                        </div>
                      );
                    return (
                      <details className="strikes-import-clan" key={clan.key}>
                        <summary>
                          <label
                            className="strikes-import-clan-select"
                            onClickCapture={(event) => {
                              // Stop before the summary's native activation.
                              event.stopPropagation();
                              if (busy || importJob) {
                                event.preventDefault();
                                return;
                              }
                              if (event.target instanceof HTMLInputElement)
                                selectClan(event.target.checked);
                              else {
                                event.preventDefault();
                                event.currentTarget.control?.focus({
                                  preventScroll: true,
                                });
                                selectClan(selectedCount !== clan.wars.length);
                              }
                            }}
                          >
                            <input
                              type="checkbox"
                              aria-label={`Select all wars in ${clan.name}`}
                              checked={selectedCount === clan.wars.length}
                              ref={(input) => {
                                if (input)
                                  input.indeterminate =
                                    selectedCount > 0 &&
                                    selectedCount < clan.wars.length;
                              }}
                              disabled={busy || !!importJob}
                              onKeyDown={(event) => {
                                if (event.key === " " || event.key === "Enter")
                                  event.stopPropagation();
                              }}
                              onChange={(event) =>
                                selectClan(event.currentTarget.checked)
                              }
                            />
                          </label>
                          <ChevronRight aria-hidden="true" />
                          {heading}
                        </summary>
                        <div className="strikes-import-wars">
                          {[...clan.wars]
                            .sort(
                              (a, b) =>
                                Date.parse(b.war_end) - Date.parse(a.war_end),
                            )
                            .map((war) => {
                              const entries =
                                entriesByWar.get(war.war_key) || [];
                              const records = recordCount(war);
                              const grouped =
                                war.grouped_records ??
                                records -
                                  entries.filter((entry) => !entry.duplicate)
                                    .length;
                              const totals = counts(war);
                              const warLabel = `${identity}-${war.war_key}`;
                              return (
                                <div
                                  className="strikes-import-war"
                                  key={war.war_key}
                                >
                                  <label className="strikes-import-war-select">
                                    <input
                                      type="checkbox"
                                      aria-labelledby={warLabel}
                                      checked={selected.has(war.war_key)}
                                      disabled={busy || !!importJob}
                                      onChange={(event) => {
                                        const checked = event.target.checked;
                                        setSelectedWars((current) =>
                                          checked
                                            ? [
                                                ...new Set([
                                                  ...current,
                                                  war.war_key,
                                                ]),
                                              ]
                                            : current.filter(
                                                (key) => key !== war.war_key,
                                              ),
                                        );
                                        const keys = new Set(
                                          entries.map((entry) => entry.key),
                                        );
                                        setExcluded((current) =>
                                          current.filter(
                                            (key) => !keys.has(key),
                                          ),
                                        );
                                      }}
                                    />
                                    <span>
                                      <strong id={warLabel}>
                                        vs {war.opponent_name} ·{" "}
                                        {dateText(war.war_end)}
                                        {war.war_type === "cwl" && (
                                          <span className="strikes-import-cwl">
                                            CWL
                                          </span>
                                        )}
                                      </strong>
                                      <small>
                                        {totals.strikes > 0 ? (
                                          <>
                                            <span className="strikes-import-strikes">
                                              {strikeCountLabel(
                                                totals.strikes,
                                                "strike",
                                              )}
                                            </span>{" "}
                                            ·{" "}
                                            {strikeCountLabel(
                                              totals.records,
                                              "record",
                                            )}
                                          </>
                                        ) : (
                                          <>Records only · no strikes</>
                                        )}
                                      </small>
                                    </span>
                                  </label>
                                  <details className="strikes-import-war-records">
                                    <summary>
                                      Records ({totals.records})
                                    </summary>
                                    {entries.map((item) => (
                                      <div
                                        className="strikes-import-row"
                                        key={item.key}
                                      >
                                        {!item.duplicate && (
                                          <label className="strikes-check">
                                            <input
                                              type="checkbox"
                                              aria-label={`Select ${item.player_name} record vs ${war.opponent_name} on ${dateText(war.war_end)}`}
                                              checked={
                                                selected.has(war.war_key) &&
                                                !excluded.includes(item.key)
                                              }
                                              disabled={
                                                busy ||
                                                !!importJob ||
                                                !selected.has(war.war_key)
                                              }
                                              onChange={(event) =>
                                                setExcluded((current) =>
                                                  event.target.checked
                                                    ? current.filter(
                                                        (key) =>
                                                          key !== item.key,
                                                      )
                                                    : [...current, item.key],
                                                )
                                              }
                                            />
                                          </label>
                                        )}
                                        <div>
                                          <strong>{item.player_name}</strong>
                                          <small>
                                            {item.player_tag} · {item.clan_name}{" "}
                                            · {dateText(item.war_end)} ·{" "}
                                            <DiscordIdentity
                                              userId={item.discord_id}
                                              linkStatus={
                                                "link_status" in item
                                                  ? (item.link_status as string)
                                                  : undefined
                                              }
                                              resolvedMember={
                                                discordProfiles.members[
                                                  item.discord_id || ""
                                                ] || null
                                              }
                                              resolving={
                                                discordProfiles.loading
                                              }
                                              variant="compact"
                                            />
                                          </small>
                                          {item.link_status ===
                                            "resolved_conflict" && (
                                            <span>
                                              Link conflict · used{" "}
                                              {item.link_owner_name ||
                                                "Owner unavailable"}
                                            </span>
                                          )}
                                          <span>
                                            {isCwlRecord(item)
                                              ? `CWL · ${item.duplicate ? "Already recorded" : item.attacks_used === 0 || item.missed_attacks > 0 ? "Attack missed" : "Attack used"} · No strikes`
                                              : `${item.missed_attacks} missed · ${item.duplicate ? "Already recorded" : item.exempt ? "Exempt" : item.will_strike ? "Strike" : "Record only"}`}
                                          </span>
                                        </div>
                                      </div>
                                    ))}

                                    {grouped > 0 && (
                                      <p className="strikes-import-grouped">
                                        {strikeCountLabel(grouped, "record")} ·
                                        no missed attack · no strike
                                      </p>
                                    )}
                                  </details>
                                </div>
                              );
                            })}
                        </div>
                      </details>
                    );
                  })}
                </div>
              )}
              {deferredCount > 0 && (
                <details className="strikes-needs-review">
                  <summary>Needs review ({deferredCount})</summary>
                  <div className="strikes-review-list">
                    {deferredAccounts.map((item, index) => (
                      <div key={`${item.player_tag}-${item.war_end || index}`}>
                        <strong>{item.player_name || item.player_tag}</strong>
                        <small>
                          {item.player_tag} · {item.clan_name}
                          {item.war_end ? ` · ${dateText(item.war_end)}` : ""}
                        </small>
                        <span>
                          {item.missed_attacks != null
                            ? `${item.missed_attacks} missed · `
                            : ""}
                          {item.reason || "Account link needs review."}
                        </span>
                      </div>
                    ))}
                  </div>
                </details>
              )}
              <details className="strikes-coverage">
                <summary>Coverage by clan</summary>
                <p>ClashPerk (import)</p>
                {preview.coverage.map((item) => (
                  <div key={clanKey(item)}>
                    <strong>{item.clan_name}</strong>
                    <span>
                      {item.error
                        ? "Unavailable"
                        : `${strikeCountLabel(item.wars, "war")} · ${dateText(item.earliest)} to ${dateText(item.latest)}`}
                      {!item.error &&
                      (item.skipped || item.processing_skipped_wars)
                        ? ` · ${strikeCountLabel((item.skipped || 0) + (item.processing_skipped_wars || 0), "skipped war")}`
                        : ""}
                      {item.deferred_accounts
                        ? ` · ${reviewCount(item.deferred_accounts)}`
                        : ""}
                    </span>
                  </div>
                ))}
              </details>
            </div>
            {selectedWarRows.length > 0 && (
              <div className="strikes-import-apply" ref={applyFooter}>
                <span aria-live="polite">
                  {strikeCountLabel(selectedWarRows.length, "war")} selected ·{" "}
                  {strikeCountLabel(importRecords, "record")}
                </span>
                <button
                  className={
                    importRecords > 0 && !busy && !importJob
                      ? "primary"
                      : undefined
                  }
                  disabled={busy || !!importJob || importRecords === 0}
                  onClick={onApply}
                >
                  {importJob?.phase === "apply"
                    ? "Adding…"
                    : `Add ${strikeCountLabel(importStrikes > 0 ? importStrikes : importRecords, importStrikes > 0 ? "strike" : "record")}`}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </details>
  );
}
