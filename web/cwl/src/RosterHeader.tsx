import { rosterEligibilityUnavailable } from "./roster";
import { formatNumber } from "./format";
import RefreshControl from "./RefreshControl";
import { monthSeasons, seasonMonthLabel } from "./seasonLabels";
import RosterHelp from "./RosterHelp";
import CwlPageHeader from "./CwlPageHeader";
import { useEffect, useId, useRef, useState } from "react";
import { ChevronDown, TriangleAlert, WandSparkles } from "lucide-react";
import { api, ApiError, type Pool, type Season } from "./api";
import { draftPublicationStatus, type PublicationDraft } from "./publication";
import type { RosterSnapshot } from "./roster";
import RosterMenu from "./rosterUi/Menu";
import { Button } from "./rosterUi/primitives";
import "./RosterHeader.css";
import SignupActivity from "./SignupActivity";
import type { SignupChange } from "./signupActivityModel";
import PublicationAwarenessBanner from "./PublicationAwarenessBanner";
import { useHorizontalFades } from "./useHorizontalFades";
import "./horizontalFades.css";
import { countLabel, countNoun } from "./countLabel";

type StatusFilter = "all" | "unassigned" | "missing_weight";

type Props = {
  onFillSignupSpot: (item: SignupChange) => boolean;
  onSignupDetails: (tag: string) => boolean;
  signupControls?: import("react").ReactNode;
  steps?: import("react").ReactNode;
  signupAttention?: boolean;
  seasonId: string;
  seasons: Season[];
  roster: RosterSnapshot | null;
  pool: Pool | "all";
  canRoster: boolean;
  canSignups: boolean;
  canPublish: boolean;
  uiLocked: boolean;
  navigationDisabled?: boolean;
  archived: boolean;
  refreshKey?: number;
  refreshBusy?: boolean;
  refreshUpdatedAt?: number | null;
  refreshError?: string;
  viewLabel?: string;
  activeStatuses?: readonly string[];
  onSeasonChange: (id: string) => void;
  onRefresh: () => void;
  onAutoPlace: (trigger: HTMLElement) => void;
  onFinalize?: () => void;
  onStatusFilter: (status: StatusFilter) => void;
  onAccessError: (error: ApiError) => void;
  onPublication?: (draft: PublicationDraft) => void;
  onCapacitySettings?: (tag: string) => void;
};

export default function RosterHeader({
  seasonId,
  seasons,
  roster,
  pool,
  canRoster,
  canSignups,
  canPublish,
  uiLocked,
  navigationDisabled = uiLocked,
  archived,
  refreshKey = 0,
  refreshBusy = false,
  refreshUpdatedAt = null,
  refreshError = "",
  viewLabel = "Accounts & signups",
  activeStatuses = [],
  onSeasonChange,
  onRefresh,
  onAutoPlace,
  onFinalize,
  onStatusFilter,
  onAccessError,
  signupControls,
  steps,
  signupAttention = false,
  onFillSignupSpot,
  onSignupDetails,
  onPublication,
  onCapacitySettings,
}: Props) {
  const [publication, setPublication] = useState<{
    seasonId: string;
    status: ReturnType<typeof draftPublicationStatus> | "unavailable";
    publishedAt: string | null;
    draft?: PublicationDraft;
  } | null>(null);
  const [publicationAttempt, setPublicationAttempt] = useState(0);
  const [toolsOpen, setToolsOpen] = useState(false);
  const [attentionOpen, setAttentionOpen] = useState(false);
  const disclosureId = useId();
  const [activityAttention, setActivityAttention] = useState({
    seasonId,
    count: 0,
    danger: false,
  });
  const workingFades = useHorizontalFades<HTMLDivElement>();
  const request = useRef(0);
  const onAccessErrorRef = useRef(onAccessError);
  onAccessErrorRef.current = onAccessError;
  const publicationCallback = useRef(onPublication);
  publicationCallback.current = onPublication;

  useEffect(() => {
    if (!seasonId || (!canRoster && !canSignups && !canPublish)) {
      setPublication(null);
      return;
    }
    const turn = ++request.current;
    let active = true;
    // Retain this season’s last status until the replacement read completes.
    void api<PublicationDraft>(
      `/seasons/${encodeURIComponent(seasonId)}/publication`,
    )
      .then((draft) => {
        if (!active || turn !== request.current) return;
        setPublication({
          seasonId,
          status: draftPublicationStatus(draft),
          publishedAt: draft.published?.published_at ?? null,
          draft,
        });
        publicationCallback.current?.(draft);
      })
      .catch((error) => {
        if (!active || turn !== request.current) return;
        setPublication({ seasonId, status: "unavailable", publishedAt: null });
        if (
          error instanceof ApiError &&
          (error.status === 401 || error.status === 403)
        )
          onAccessErrorRef.current(error);
      });
    return () => {
      active = false;
      request.current++;
    };
  }, [
    seasonId,
    roster?.revision,
    refreshKey,
    publicationAttempt,
    canRoster,
    canSignups,
    canPublish,
  ]);

  const accounts =
    roster?.accounts.filter(
      (account) => pool === "all" || account.pool === pool,
    ) ?? [];
  const allAccounts = roster?.accounts ?? [];
  const assigned = accounts.filter(
    (account) => account.assigned_clan_tag !== null,
  ).length;
  const unplaced = accounts.length - assigned;
  const missingWeight = allAccounts.filter(
    (account) => account.effective_weight === null,
  ).length;
  const poolMissingWeight = accounts.filter(
    (account) => account.effective_weight === null,
  ).length;
  const publicationStatus =
    publication?.seasonId === seasonId ? publication.status : null;
  const selectedSeason = seasons.find(
    (season) => String(season.id) === seasonId,
  );
  const selectedSeasonLabel = selectedSeason
    ? seasonMonthLabel(selectedSeason)
    : undefined;
  const canAutoPlace =
    !!roster &&
    !rosterEligibilityUnavailable(roster) &&
    canRoster &&
    !archived &&
    accounts.length > 0 &&
    !!roster?.clans.some((clan) => !clan.archived && !clan.awaiting);
  const assignedClanTags = new Set(
    allAccounts.map((account) => account.assigned_clan_tag).filter(Boolean),
  );
  const missingCapacityClans =
    roster?.clans.filter(
      (clan) =>
        !clan.archived &&
        !clan.awaiting &&
        clan.pool &&
        assignedClanTags.has(clan.tag) &&
        clan.capacity !== 15 &&
        clan.capacity !== 30,
    ) ?? [];

  const activitySummary =
    activityAttention.seasonId === seasonId && canSignups
      ? activityAttention
      : { count: 0, danger: false };
  const attentionCount =
    activitySummary.count + (canRoster ? missingCapacityClans.length : 0);

  return (
    <header className="roster-header roster-ui" aria-label="Roster overview">
      <span role="status" className="sr-only" aria-atomic="true">
        {attentionCount === 0
          ? "No roster items need attention."
          : attentionCount === 1
            ? "1 roster item needs attention."
            : `${attentionCount} roster items need attention.`}
      </span>
      <CwlPageHeader
        className="roster-header-title-row"
        help={<RosterHelp />}
        title={
          <h1 data-roster-heading tabIndex={-1}>
            Build roster
          </h1>
        }
      >
        <div className="roster-header-season">
          <RosterMenu
            label="Season"
            value={seasonId}
            aria-label={`Season: ${selectedSeasonLabel || "Select a season"}`}
            disabled={navigationDisabled}
            onValueChange={onSeasonChange}
            options={[
              ...(seasons.length
                ? []
                : [{ value: "", label: "Select a season" }]),
              ...monthSeasons(seasons).map((season) => ({
                value: String(season.id),
                label: seasonMonthLabel(season),
              })),
            ]}
          />
        </div>
        <RefreshControl
          updatedAt={refreshUpdatedAt}
          busy={refreshBusy}
          disabled={uiLocked}
          onRefresh={onRefresh}
          showRefresh={!refreshError}
        />
      </CwlPageHeader>
      {steps}
      <div className="roster-header-overview">
        <span className="roster-header-counts">
          {roster
            ? `${accounts.length}${pool === "all" ? "" : pool === "main" ? " Main" : " Lazy"} signups · ${unplaced} unplaced · ${missingWeight} no weight${pool !== "all" ? " (all pools)" : ""}`
            : "Loading roster…"}
        </span>
        <div className="roster-header-status-line">
          {signupControls ? (
            <div
              className="roster-header-signups"
              data-attention={signupAttention}
            >
              {signupControls}
            </div>
          ) : selectedSeason ? (
            <span className="roster-header-season-status" role="status">
              {archived
                ? "Archived"
                : selectedSeason.signup_open
                  ? "Signups open"
                  : "Signups closed"}
            </span>
          ) : null}
          {publication?.seasonId === seasonId && publication.draft ? (
            <div className="roster-header-publication">
              <PublicationAwarenessBanner
                hiddenLabel="Roster hidden"
                published={publication.draft.published}
                lastPublication={publication.draft.last_publication}
                changed={publication.draft.draft_changed}
                canPublish={canPublish}
                onReview={onFinalize}
                disabled={uiLocked}
              />
            </div>
          ) : publicationStatus === "unavailable" ? (
            <div className="roster-header-publication">
              <div className="publication-awareness" role="status">
                <span className="publication-awareness-status">
                  Publication status unavailable
                </span>
                <Button
                  disabled={uiLocked}
                  onClick={() => setPublicationAttempt((value) => value + 1)}
                >
                  Retry status
                </Button>
              </div>
            </div>
          ) : (
            <span className="roster-header-status" role="status">
              Checking publication…
            </span>
          )}
          <div className="roster-header-disclosures">
            <div
              className="roster-header-summary roster-header-disclosure"
              data-open={toolsOpen}
            >
              <button
                type="button"
                aria-expanded={toolsOpen}
                aria-controls={`${disclosureId}-tools`}
                onClick={() => setToolsOpen((value) => !value)}
                className="roster-ui-button roster-header-disclosure-toggle"
                aria-label={`Roster tools · ${viewLabel}`}
                title="Roster tools"
              >
                <span>Roster tools</span>
                <ChevronDown size={16} aria-hidden="true" />
              </button>
              <div
                role="region"
                aria-label="Roster tools"
                onKeyDown={(event) => {
                  if (
                    event.key === "Escape" &&
                    !event.defaultPrevented &&
                    event.currentTarget.contains(event.target as Node)
                  ) {
                    setToolsOpen(false);
                    (
                      event.currentTarget
                        .previousElementSibling as HTMLButtonElement
                    )?.focus();
                  }
                }}
                id={`${disclosureId}-tools`}
                hidden={!toolsOpen}
                className="roster-header-summary-content"
              >
                {roster && (
                  <div
                    ref={workingFades.ref}
                    className="roster-header-working has-horizontal-fades"
                    data-fade-left={workingFades.left}
                    data-fade-right={workingFades.right}
                    aria-label="Working roster counts"
                  >
                    <Button
                      onClick={() => onStatusFilter("all")}
                      disabled={uiLocked}
                    >
                      <strong>{formatNumber(accounts.length)}</strong>{" "}
                      {countNoun(accounts.length, "signup")}
                    </Button>
                    <div className="roster-header-unplaced">
                      <Button
                        aria-pressed={activeStatuses.includes("unassigned")}
                        onClick={() => onStatusFilter("unassigned")}
                        disabled={uiLocked}
                      >
                        <strong>{unplaced}</strong> unplaced
                      </Button>
                      {canAutoPlace && (
                        <Button
                          icon={WandSparkles}
                          disabled={uiLocked}
                          onClick={(event) => onAutoPlace(event.currentTarget)}
                        >
                          Auto-place
                        </Button>
                      )}
                    </div>
                    <Button
                      aria-pressed={activeStatuses.includes("missing_weight")}
                      onClick={() => onStatusFilter("missing_weight")}
                      disabled={uiLocked}
                    >
                      <strong>{missingWeight}</strong> no weight
                      {pool !== "all" && missingWeight !== poolMissingWeight
                        ? " (all pools)"
                        : ""}
                    </Button>
                  </div>
                )}{" "}
              </div>
            </div>{" "}
            <div
              className="roster-header-attention roster-header-disclosure"
              data-open={attentionOpen}
              hidden={attentionCount === 0}
              data-danger={activitySummary.danger}
            >
              <button
                type="button"
                aria-expanded={attentionOpen}
                aria-controls={`${disclosureId}-attention`}
                onClick={() => setAttentionOpen((value) => !value)}
                className="roster-ui-button roster-header-disclosure-toggle"
              >
                <TriangleAlert
                  className="roster-header-attention-icon"
                  size={16}
                  aria-hidden="true"
                />
                <span>Needs attention ({attentionCount})</span>
                <ChevronDown
                  className="roster-header-disclosure-arrow"
                  size={16}
                  aria-hidden="true"
                />
              </button>
              <div
                role="region"
                aria-label="Needs attention"
                onKeyDown={(event) => {
                  if (
                    event.key === "Escape" &&
                    !event.defaultPrevented &&
                    event.currentTarget.contains(event.target as Node)
                  ) {
                    setAttentionOpen(false);
                    (
                      event.currentTarget
                        .previousElementSibling as HTMLButtonElement
                    )?.focus();
                  }
                }}
                id={`${disclosureId}-attention`}
                hidden={!attentionOpen}
                className="roster-header-attention-content"
              >
                {seasonId && canSignups && (
                  <SignupActivity
                    key={seasonId}
                    onSummary={(count, danger) =>
                      setActivityAttention((current) =>
                        current.seasonId === seasonId &&
                        current.count === count &&
                        current.danger === danger
                          ? current
                          : { seasonId, count, danger },
                      )
                    }
                    seasonId={seasonId}
                    roster={roster}
                    publishedVersion={
                      publication?.seasonId === seasonId
                        ? publication.draft?.published?.version
                        : undefined
                    }
                    disabled={uiLocked}
                    canCompare={canRoster}
                    onFill={onFillSignupSpot}
                    onDetails={onSignupDetails}
                  />
                )}
                {canRoster && missingCapacityClans.length > 0 && (
                  <div className="roster-capacity-alert">
                    <span>
                      ⚠{" "}
                      {missingCapacityClans.length === 1
                        ? `${missingCapacityClans[0].name} is not set up`
                        : `${countLabel(missingCapacityClans.length, "clan")} are not set up`}
                    </span>
                    {onCapacitySettings && (
                      <button
                        type="button"
                        disabled={navigationDisabled}
                        onClick={() =>
                          onCapacitySettings(missingCapacityClans[0].tag)
                        }
                      >
                        Set in Hosting clans ›
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </header>
  );
}
