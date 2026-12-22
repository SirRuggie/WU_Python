import { countLabel } from "./countLabel";
import { useCallback, useEffect, useRef, useState } from "react";
import ActionPanel from "./ActionPanel";
import BonusRepAccounts from "./BonusRepAccounts";
import BonusMainSettings, { type MainSettingDraft } from "./BonusMainSettings";
import useConfirmDialog from "./useConfirmDialog";
import { api, ApiError } from "./api";
import { exportMonthLabel } from "./exportPreview";
import { formatCycleMonth, formatNumber } from "./format";
import { resultTimeText } from "./participationOutcome";
import {
  validCwlCycle,
  type ParticipationData,
  type ParticipationSync,
} from "./participation";
import type { RaffleData, RepAccount } from "./bonusRaffle";
import "./ResultsSettingsSheet.css";

type Draft = {
  cycle: string;
  enabled: boolean;
  expected_updated_at: string | null;
};
export type SettingsSaved = {
  kind: "capture" | "odds";
  /** The CWL month moved, so loaded results no longer match. */
  cycleChanged?: boolean;
  enabled?: boolean;
};
type Props = {
  seasonId: string;
  /** Results access: the CWL capture section. */
  canCapture: boolean;
  /** Bonus access: the FWA Rep accounts section. */
  canOdds: boolean;
  archived: boolean;
  /** Unsaved result edits in the page behind the sheet. */
  dirtyResults?: number;
  trigger: HTMLElement | null;
  onDirty: (dirty: boolean) => void;
  onClose: () => void;
  onSaved: (saved: SettingsSaved) => void | Promise<void>;
};

const errorText = (cause: unknown) =>
  cause instanceof Error
    ? cause.message
    : "Settings could not be saved. Refresh to check their saved status.";

function SettingsSummary({
  title,
  value,
  dirty,
}: {
  title: string;
  value: string;
  dirty: boolean;
}) {
  return (
    <summary>
      <span className="results-settings-title">{title}</span>
      <span className="results-settings-value"> · {value}</span>
      {dirty && <span className="results-settings-unsaved"> · Unsaved</span>}
    </summary>
  );
}

function captureMonth(value: string | null | undefined) {
  if (!value) return "Month not set";
  return validCwlCycle(value) ? formatCycleMonth(value, "short") : value;
}

function sitOutValue(rows: NonNullable<RaffleData["sit_out_settings"]>) {
  if (!rows.length) return "No Lazy clans";
  const min = Math.min(...rows.map((row) => row.months));
  const max = Math.max(...rows.map((row) => row.months));
  const length =
    min !== max
      ? `${formatNumber(min)}–${formatNumber(max)} months`
      : max === 0
        ? "None"
        : `${countLabel(max, "month")}`;
  return `${countLabel(rows.length, "clan")} · ${length}`;
}

/** CWL capture and FWA Rep accounts in one sheet, off the results and bonus flow. */
export default function ResultsSettingsSheet({
  seasonId,
  canCapture,
  canOdds,
  archived,
  dirtyResults = 0,
  trigger,
  onDirty,
  onClose,
  onSaved,
}: Props) {
  const { confirm, dialog: confirmation } = useConfirmDialog(seasonId);
  const sid = useRef(seasonId);
  sid.current = seasonId;
  const base = `/seasons/${encodeURIComponent(seasonId)}`;
  const [phone, setPhone] = useState(
    () => window.matchMedia("(max-width: 680px)").matches,
  );
  useEffect(() => {
    const media = window.matchMedia("(max-width: 680px)");
    const change = () => setPhone(media.matches);
    change();
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  const disclosureName = phone ? "results-settings" : undefined;

  const [sync, setSync] = useState<ParticipationSync | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [captureDirty, setCaptureDirty] = useState(false);
  const [captureError, setCaptureError] = useState("");
  const [captureLoading, setCaptureLoading] = useState(canCapture);
  const [revision, setRevision] = useState<number | null>(null);
  const [repAccounts, setRepAccounts] = useState<RepAccount[]>([]);
  const [sitOut, setSitOut] = useState<
    NonNullable<RaffleData["sit_out_settings"]>
  >([]);
  const [sitOutDraft, setSitOutDraft] = useState<Record<string, number>>({});
  const sitOutDirty = sitOut.some(
    (row) => (sitOutDraft[row.tag] ?? row.months) !== row.months,
  );
  const [mainSettings, setMainSettings] = useState<
    NonNullable<RaffleData["main_settings"]>
  >([]);
  const [mainRules, setMainRules] = useState(false);
  const [mainDrafts, setMainDrafts] = useState<
    Record<string, MainSettingDraft>
  >({});
  const mainDirty = mainSettings.some(
    (row) =>
      mainDrafts[row.tag] &&
      (mainDrafts[row.tag].months !== row.months ||
        mainDrafts[row.tag].channel_id !== row.channel_id),
  );
  const [repDirty, setRepDirty] = useState(false);
  const [oddsError, setOddsError] = useState("");
  const [oddsLoading, setOddsLoading] = useState(canOdds);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const pending = useRef(false);
  const dirty =
    captureDirty || (canOdds && (repDirty || sitOutDirty || mainDirty));
  useEffect(() => {
    onDirty(dirty);
  }, [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  const loadCapture = useCallback(async () => {
    if (!canCapture) return;
    setCaptureLoading(true);
    try {
      const result = await api<ParticipationData>(`${base}/participation`);
      if (!result.sync) throw new Error("Capture settings are unavailable.");
      setSync(result.sync);
      setDraft({
        cycle: result.sync.cycle || "",
        enabled: result.sync.enabled,
        expected_updated_at: result.sync.updated_at ?? null,
      });
      setCaptureDirty(false);
      setCaptureError("");
    } catch (cause) {
      setCaptureError(errorText(cause));
    } finally {
      setCaptureLoading(false);
    }
  }, [base, canCapture]);
  const takeOdds = (result: RaffleData, preserveDrafts: boolean) => {
    setRevision(result.revision);
    setRepAccounts(result.rep_accounts || []);
    setSitOut(result.sit_out_settings || []);
    if (!preserveDrafts) setSitOutDraft({});
    setMainRules(result.main_rules_version === 2);
    setMainSettings(result.main_settings || []);
    if (!preserveDrafts) setMainDrafts({});
  };
  const loadOdds = useCallback(
    async (preserveDrafts = false) => {
      if (!canOdds) return;
      setOddsLoading(true);
      try {
        takeOdds(await api<RaffleData>(`${base}/bonus-raffle`), preserveDrafts);
        setOddsError("");
      } catch (cause) {
        setOddsError(errorText(cause));
      } finally {
        setOddsLoading(false);
      }
    },
    [base, canOdds],
  );
  useEffect(() => {
    void loadCapture();
    if (canOdds) void loadOdds();
  }, [loadCapture, loadOdds, canOdds]);

  const saveCapture = async () => {
    if (
      !draft ||
      busy ||
      pending.current ||
      archived ||
      !validCwlCycle(draft.cycle)
    )
      return;
    const cycleChanged = draft.cycle !== sync?.cycle;
    if (
      cycleChanged &&
      dirtyResults &&
      !(await confirm(
        `Changing the CWL month will discard unsaved result edits for ${countLabel(dirtyResults, "account")}. Continue?`,
        "Change CWL month",
      ))
    )
      return;
    const season = seasonId;
    pending.current = true;
    setBusy(true);
    setCaptureError("");
    setNotice("");
    try {
      const result = await api<{ sync: ParticipationSync }>(
        `${base}/participation/sync-settings`,
        "POST",
        draft,
      );
      if (sid.current !== season) return;
      setSync(result.sync);
      setDraft({
        cycle: result.sync.cycle || "",
        enabled: result.sync.enabled,
        expected_updated_at: result.sync.updated_at ?? null,
      });
      setCaptureDirty(false);
      setNotice(
        result.sync.enabled
          ? "Automatic CWL capture enabled."
          : "Automatic CWL capture disabled. You can still check manually.",
      );
      await onSaved({
        kind: "capture",
        cycleChanged,
        enabled: result.sync.enabled,
      });
    } catch (cause) {
      if (sid.current === season) {
        // A conflict loads the latest settings and keeps its message.
        if (cause instanceof ApiError && cause.status === 409)
          await loadCapture();
        setCaptureError(errorText(cause));
      }
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const mutateRep = async (
    method: "POST" | "PATCH" | "DELETE",
    body: Record<string, unknown>,
    message: string,
  ) => {
    if (busy || pending.current || archived || revision === null) return false;
    const season = seasonId;
    pending.current = true;
    setBusy(true);
    setOddsError("");
    setNotice("");
    try {
      const result = await api<RaffleData>(
        `${base}/bonus-raffle/rep-accounts`,
        method,
        { ...body, revision },
      );
      if (sid.current !== season) return false;
      setRevision(result.revision);
      setRepAccounts(result.rep_accounts || []);
      setSitOut(result.sit_out_settings || []);
      // A successful add/note/remove does not discard another section's draft.
      setNotice(message);
      await onSaved({ kind: "odds" });
      return true;
    } catch (cause) {
      if (sid.current === season) {
        // A conflict loads the latest list and keeps its message.
        if (cause instanceof ApiError && cause.status === 409)
          await loadOdds(true);
        setOddsError(errorText(cause));
      }
      return false;
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const saveSitOut = async (tag: string, months: number) => {
    if (!canOdds || busy || pending.current || archived || revision === null)
      return;
    const season = seasonId;
    pending.current = true;
    setBusy(true);
    setOddsError("");
    setNotice("");
    try {
      const result = await api<RaffleData>(
        `${base}/bonus-raffle/policy`,
        "PATCH",
        {
          clan_tag: tag,
          sit_out_months: months,
          revision,
        },
      );
      if (sid.current !== season) return;
      // Preserve other unsaved clan lengths while updating the shared revision.
      setRevision(result.revision);
      setSitOut(result.sit_out_settings || []);
      setSitOutDraft((current) => {
        const next = { ...current };
        delete next[tag];
        return next;
      });
      setNotice("Sit-out length saved.");
      await onSaved({ kind: "odds" });
    } catch (cause) {
      if (sid.current === season) {
        if (cause instanceof ApiError && cause.status === 409)
          await loadOdds(true);
        setOddsError(errorText(cause));
      }
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const saveMainSettings = async (tag: string, draft: MainSettingDraft) => {
    if (!canOdds || busy || pending.current || archived || revision === null)
      return;
    const season = seasonId;
    pending.current = true;
    setBusy(true);
    setOddsError("");
    setNotice("");
    try {
      const result = await api<RaffleData>(
        `${base}/bonus-raffle/main-settings`,
        "PATCH",
        { clan_tag: tag, ...draft, revision },
      );
      if (sid.current !== season) return;
      setRevision(result.revision);
      setMainSettings(result.main_settings || []);
      setMainDrafts((current) => {
        const next = { ...current };
        delete next[tag];
        return next;
      });
      setNotice("Main bonus settings saved.");
      await onSaved({ kind: "odds" });
    } catch (cause) {
      if (sid.current === season) {
        if (cause instanceof ApiError && cause.status === 409)
          await loadOdds(true);
        setOddsError(errorText(cause));
      }
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const requestClose = () => {
    if (!dirty) {
      onClose();
      return undefined;
    }
    void confirm("Discard unsaved settings?", "Discard settings").then(
      (discard) => {
        if (discard) onClose();
      },
    );
    // false keeps the Back entry while the discard question is open.
    return false;
  };

  const captureLocked = archived || busy || captureLoading || !draft;
  return (
    <>
      {confirmation}
      <ActionPanel
        title="Settings"
        className="results-settings"
        trigger={trigger}
        busy={busy}
        onClose={requestClose}
      >
        {archived && <p className="notice">Archived season · Read only</p>}
        {notice && <p role="status">{notice}</p>}
        {canCapture && (
          <>
            {captureError && (
              <p role="alert">
                {captureError}{" "}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void loadCapture()}
                >
                  Retry
                </button>
              </p>
            )}
          </>
        )}
        {canOdds && (
          <>
            {oddsError && (
              <p role="alert">
                {oddsError}{" "}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void loadOdds(true)}
                >
                  Refresh
                </button>
              </p>
            )}
          </>
        )}
        {canCapture && (
          <details
            className="results-settings-section"
            name={disclosureName}
            aria-label="CWL capture"
          >
            <SettingsSummary
              title="CWL capture"
              value={
                captureLoading
                  ? "Loading…"
                  : captureError
                    ? "Not loaded"
                    : `${sync?.enabled ? "On" : "Off"} · ${captureMonth(sync?.cycle)}`
              }
              dirty={captureDirty}
            />
            {captureLoading && <p role="status">Loading capture settings…</p>}
            {draft && (
              <>
                <div className="results-settings-fields">
                  <label>
                    CWL month
                    <input
                      type="month"
                      name="cwl-month"
                      autoComplete="off"
                      value={draft.cycle}
                      disabled={captureLocked}
                      onChange={(event) => {
                        setDraft({ ...draft, cycle: event.target.value });
                        setCaptureDirty(true);
                      }}
                    />
                  </label>
                  <div>
                    <label className="results-settings-toggle">
                      <input
                        type="checkbox"
                        name="capture-enabled"
                        checked={draft.enabled}
                        disabled={captureLocked}
                        onChange={(event) => {
                          setDraft({ ...draft, enabled: event.target.checked });
                          setCaptureDirty(true);
                        }}
                      />
                      Check automatically every 15 minutes
                    </label>
                    <div className="results-settings-meta">
                      <small>New months keep this setting.</small>
                    </div>
                  </div>
                </div>
                <div className="results-settings-meta">
                  <small>
                    {sync?.cycle
                      ? exportMonthLabel(sync.cycle)
                      : "CWL month not set"}{" "}
                    · Month source:{" "}
                    {sync?.cycle_source === "manage_binding"
                      ? "Manage CWL settings"
                      : sync?.cycle_source === "settings"
                        ? "Staff setting"
                        : "None"}
                  </small>
                  <small>
                    Last success:{" "}
                    {sync?.last_success_at ? (
                      <time dateTime={sync.last_success_at}>
                        {resultTimeText(sync.last_success_at)}
                      </time>
                    ) : (
                      "Never"
                    )}
                  </small>
                </div>
                {captureDirty && (
                  <div className="results-settings-actions">
                    <button
                      type="button"
                      disabled={captureLocked || !validCwlCycle(draft.cycle)}
                      onClick={() => void saveCapture()}
                    >
                      Save capture settings
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void loadCapture()}
                    >
                      Discard changes
                    </button>
                  </div>
                )}
              </>
            )}
          </details>
        )}
        {canOdds && (
          <>
            {oddsLoading && <p role="status">Loading bonus settings…</p>}
            {mainRules && (
              <BonusMainSettings
                rows={mainSettings}
                drafts={mainDrafts}
                disabled={archived || busy || oddsLoading || revision === null}
                onChange={(tag, draft) =>
                  setMainDrafts((current) => ({ ...current, [tag]: draft }))
                }
                onSave={(tag, draft) => void saveMainSettings(tag, draft)}
              />
            )}
            <details
              className="results-settings-section"
              name={disclosureName}
              aria-label="Sit-out after a win"
            >
              <SettingsSummary
                title="Sit-out after a win"
                value={
                  oddsLoading
                    ? "Loading…"
                    : oddsError
                      ? "Not loaded"
                      : sitOutValue(sitOut)
                }
                dirty={sitOutDirty}
              />
              <p>Lazy CWL · Months to sit out in this hosting clan.</p>
              {sitOut.map((row) => {
                const months = sitOutDraft[row.tag] ?? row.months;
                return (
                  <div className="results-sit-out-row" key={row.tag}>
                    <label>
                      {row.name}
                      <select
                        name={`sit-out-${row.tag}`}
                        value={months}
                        disabled={archived || busy || oddsLoading}
                        onChange={(event) =>
                          setSitOutDraft((current) => ({
                            ...current,
                            [row.tag]: Number(event.target.value),
                          }))
                        }
                      >
                        {[0, 1, 2, 3, 4, 5, 6].map((value) => (
                          <option key={value} value={value}>
                            {value === 0
                              ? "None"
                              : `${countLabel(value, "month")}`}
                          </option>
                        ))}
                      </select>
                    </label>
                    {months !== row.months && (
                      <button
                        type="button"
                        disabled={archived || busy}
                        onClick={() => void saveSitOut(row.tag, months)}
                      >
                        Save {row.name}
                      </button>
                    )}
                  </div>
                );
              })}
              {!sitOut.length && <p>No Lazy hosting clans in this season.</p>}
            </details>
            <details
              className="results-settings-section"
              name={disclosureName}
              aria-label="FWA Rep accounts"
            >
              <SettingsSummary
                title="FWA Rep accounts"
                value={
                  oddsLoading
                    ? "Loading…"
                    : oddsError
                      ? "Not loaded"
                      : repAccounts.length
                        ? `${countLabel(repAccounts.length, "account")}`
                        : "None"
                }
                dirty={repDirty}
              />
              <BonusRepAccounts
                seasonId={seasonId}
                accounts={repAccounts}
                disabled={busy || archived || oddsLoading || revision === null}
                onDirty={setRepDirty}
                onConfirm={confirm}
                onMutate={mutateRep}
              />
            </details>
          </>
        )}
      </ActionPanel>
    </>
  );
}
