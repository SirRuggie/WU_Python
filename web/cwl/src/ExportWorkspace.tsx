import RefreshControl, { useRefreshTime } from "./RefreshControl";
import HelpButton from "./HelpButton";
import { countLabel } from "./countLabel";
import LoadError from "./LoadError";
import FilterChips from "./FilterChips";
import CwlPageHeader from "./CwlPageHeader";
import RosterMenu from "./rosterUi/Menu";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Season } from "./api";
import ExportDownloads from "./ExportDownloads";
import ExportRosterView from "./ExportRosterView";
import ExportWinnersView from "./ExportWinnersView";
import type { ExportKind } from "./exportHistory";
import {
  monthSeasons,
  seasonMonthLabel,
  seasonShortLabel,
} from "./seasonLabels";
import { useDashboardPermission } from "./DashboardPermissions";
import "./ExportWorkspace.css";
import { exportDateText as dateText } from "./exportPreview";

type Kind = ExportKind;
type Basis = "current" | "published";
type PreviewRow = Record<string, unknown>;
type ExportPreview = {
  kind: Kind;
  basis: Basis;
  summary: {
    season_label: string;
    season_status: string;
    cwl_month: string | null;
    published_version: number | null;
    published_at: string | null;
    published_available: boolean;
    roster_revision?: number | null;
  };
  columns: string[];
  rows: PreviewRow[];
  counts: { rows: number };
};
type Props = {
  seasonId: string;
  seasons: Season[];
  onSeasonChange: (id: string) => void;
};

const choices: { kind: Kind; label: string; description: string }[] = [
  {
    kind: "accounts",
    label: "Roster",
    description: "Saved accounts and hosting clans.",
  },
  {
    kind: "participation",
    label: "Signups",
    description: "Current signups and their results.",
  },
  {
    kind: "participation-history",
    label: "Results history",
    description: "Recorded results, including removed signups.",
  },
  {
    kind: "bonus-history",
    label: "Bonus winners",
    description: "Saved selections, not confirmed game awards.",
  },
];
const errorText = (cause: unknown) =>
  cause instanceof Error ? cause.message : "Could not load exports & history.";

export default function ExportWorkspace({
  seasonId,
  seasons,
  onSeasonChange,
}: Props) {
  const [kind, setKind] = useState<Kind>("accounts");
  const [basis, setBasis] = useState<Basis>("published");
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [previewFor, setPreviewFor] = useState("");
  const [publication, setPublication] = useState<{
    season: string;
    available: boolean;
  } | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [previewDenied, setPreviewDenied] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const canBonuses = useDashboardPermission("cwl_bonuses");
  const canSend = useDashboardPermission("cwl_send");
  const canBonusHistory = canBonuses || canSend;
  const previewRequest = useRef(0);

  useEffect(
    () => () => {
      previewRequest.current += 1;
    },
    [],
  );
  useEffect(() => {
    setPublication(null);
    setBasis("published");
  }, [seasonId]);
  useEffect(() => {
    const request = ++previewRequest.current;
    setPreview(null);
    setPreviewFor("");
    setPreviewError("");
    setPreviewDenied(false);
    if (!seasonId) {
      setPreviewLoading(false);
      return;
    }
    setPreviewLoading(true);
    if (kind === "bonus-history" && !canBonusHistory) {
      setPreviewLoading(false);
      setPreviewDenied(true);
      setPreviewError("You do not have access to this export.");
      return;
    }
    const read = (requested: Basis) =>
      api<ExportPreview>(
        `/seasons/${encodeURIComponent(seasonId)}/export-preview?${new URLSearchParams({ kind, basis: requested })}`,
      );
    const requested: Basis =
      kind === "accounts" &&
      (basis === "published" ||
        seasons.find((season) => String(season.id) === seasonId)?.status ===
          "archived")
        ? "published"
        : "current";
    const loadPreview = async () => {
      try {
        const result = await read(requested);
        if (request !== previewRequest.current) return null;
        if (requested === "published" && !result.summary.published_available)
          return read("current");
        if (
          kind === "accounts" &&
          requested === "current" &&
          result.summary.season_status === "archived" &&
          result.summary.published_available
        )
          return read("published");
        return result;
      } catch (cause) {
        if (request !== previewRequest.current) return null;
        if (
          requested === "published" &&
          cause instanceof ApiError &&
          cause.status === 409
        )
          return read("current");
        throw cause;
      }
    };
    void loadPreview()
      .then((result) => {
        if (!result || request !== previewRequest.current) return;
        const available = result.summary.published_available;
        const archived = result.summary.season_status === "archived";
        setPublication({ season: seasonId, available });
        setPreview(
          kind === "accounts" && archived && !available
            ? { ...result, rows: [], counts: { rows: 0 } }
            : result,
        );
        setPreviewFor(
          `${seasonId}|${kind}|${kind === "accounts" ? basis : "current"}`,
        );
      })
      .catch((cause) => {
        if (request !== previewRequest.current) return;
        const denied =
          cause instanceof ApiError && [401, 403].includes(cause.status);
        setPreviewDenied(denied);
        setPreviewError(
          denied ? "You do not have access to this export." : errorText(cause),
        );
        if (denied) {
          setPreview(null);
          setPublication(null);
        }
      })
      .finally(() => {
        if (request === previewRequest.current) setPreviewLoading(false);
      });
    return () => {
      previewRequest.current += 1;
    };
  }, [seasonId, kind, basis, attempt, canBonusHistory]);

  const changeSeason = (id: string) => {
    setPreview(null);
    setPublication(null);
    setBasis("published");
    onSeasonChange(id);
  };
  const changeKind = (next: Kind) => {
    setPreview(null);
    setKind(next);
    setBasis("published");
  };
  const updatedAt = useRefreshTime(previewLoading, !!preview, previewError);
  const context = `${seasonId}|${kind}|${kind === "accounts" ? basis : "current"}`;
  const displayedPreview = previewFor === context ? preview : null;
  const currentPublication =
    publication?.season === seasonId ? publication : null;
  const publishedAvailable = currentPublication?.available === true;
  const rows = (displayedPreview?.rows || []).filter(
    (row) => kind !== "bonus-history" || !row.voided_at,
  );
  const effectiveBasis =
    currentPublication && !publishedAvailable ? "current" : basis;
  const selectedSeason = seasons.find(
    (season) => String(season.id) === seasonId,
  );

  return (
    <div className="export-workspace">
      <CwlPageHeader
        help={
          <HelpButton title="About Exports and history">
            <p>
              <strong>Season</strong> Select the season to review.
            </p>
            <p>
              <strong>Export</strong> Review the available export before
              downloading it.
            </p>
            <p>
              <strong>History</strong> Inspect saved roster and publication
              records.
            </p>
          </HelpButton>
        }
        className="export-page-head cwl-flow-header"
        title={<h1>Exports &amp; history</h1>}
      >
        <RosterMenu
          label="Season"
          value={seasonId}
          disabled={false}
          onValueChange={changeSeason}
          options={[
            { value: "", label: "Select a season", compactLabel: "Select" },
            ...monthSeasons(seasons).map((season) => ({
              value: String(season.id),
              label: seasonMonthLabel(season),
              compactLabel: seasonShortLabel(season),
            })),
          ]}
        />
        <RefreshControl
          updatedAt={updatedAt}
          busy={previewLoading}
          disabled={!seasonId}
          onRefresh={() => setAttempt((value) => value + 1)}
          showRefresh={!previewError}
        />
      </CwlPageHeader>
      {!seasonId && (
        <p className="export-empty">Select a season to review its data.</p>
      )}
      {seasonId && (
        <>
          <div className="export-controls">
            <label>
              Show
              <select
                name="export-show"
                value={kind}
                disabled={false}
                onChange={(event) => changeKind(event.target.value as Kind)}
              >
                {choices
                  .filter(
                    (choice) =>
                      choice.kind !== "bonus-history" || canBonusHistory,
                  )
                  .map((choice) => (
                    <option key={choice.kind} value={choice.kind}>
                      {choice.label}
                    </option>
                  ))}
              </select>
            </label>
            {kind === "accounts" && selectedSeason?.status !== "archived" && (
              <FilterChips
                className="export-roster-switch"
                label="Roster basis"
                role="group"
                value={effectiveBasis}
                disabled={previewLoading || !currentPublication}
                options={[
                  {
                    value: "published",
                    label: "Published",
                    disabled: !publishedAvailable,
                  },
                  { value: "current", label: "Working" },
                ]}
                onChange={(value) => {
                  if (value === effectiveBasis) return;
                  setPreview(null);
                  setBasis(value);
                }}
              />
            )}
            <p>{choices.find((choice) => choice.kind === kind)?.description}</p>
          </div>
          {previewLoading && <p role="status">Loading exports & history…</p>}
          <LoadError
            message={previewError}
            busy={previewLoading}
            onRetry={
              previewDenied ? undefined : () => setAttempt((value) => value + 1)
            }
          />
          <ExportDownloads
            seasonId={seasonId}
            seasons={seasons}
            basis={
              selectedSeason?.status === "archived"
                ? "published"
                : effectiveBasis
            }
            ready={
              Boolean(displayedPreview) && !previewLoading && !previewDenied
            }
            canDownload={canBonusHistory}
            onDenied={() => {
              setPreview(null);
              setPreviewDenied(true);
            }}
          />
          {displayedPreview && !previewLoading && (
            <>
              <div className="export-ready">
                <div>
                  <strong>{countLabel(rows.length, "account")}</strong>
                  <span>
                    {kind === "accounts" &&
                    displayedPreview.summary.published_available &&
                    basis === "published"
                      ? `Published ${dateText(displayedPreview.summary.published_at)}`
                      : "Saved data for this month"}
                  </span>
                </div>
              </div>
              {rows.some(
                (row) =>
                  kind === "participation" && row.matches_roster === false,
              ) && (
                <p className="export-mismatch-note">
                  Some results are blank (different clan). See Results history.
                </p>
              )}
              {kind === "accounts" && !publishedAvailable && (
                <p className="export-empty">
                  {selectedSeason?.status === "archived"
                    ? "No roster saved for this month."
                    : "Not published yet"}
                </p>
              )}
              {rows.length ? (
                kind === "bonus-history" ? (
                  <ExportWinnersView rows={rows} />
                ) : (
                  <ExportRosterView rows={rows} kind={kind} />
                )
              ) : (
                !(
                  kind === "accounts" &&
                  selectedSeason?.status === "archived" &&
                  !publishedAvailable
                ) && (
                  <p className="export-empty">
                    No saved accounts for this month.
                  </p>
                )
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
