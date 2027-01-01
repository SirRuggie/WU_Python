import "./PublicationWorkspace.css";
import HelpButton from "./HelpButton";
import { formatNumber } from "./format";
import { countLabel } from "./countLabel";
import { searchInputProps } from "./inputProps";
import RefreshControl, { useRefreshTime } from "./RefreshControl";
import LoadError from "./LoadError";
import {
  monthSeasons,
  seasonMonthLabel,
  seasonShortLabel,
} from "./seasonLabels";
import CwlPageHeader from "./CwlPageHeader";
import { publicationBlockingReason } from "./publicationBlockingReason";
import CwlNextLink from "./CwlNextLink";
import { clanCapacity } from "./rosterCapacity";
import useStaffDetailsPage from "./useStaffDetailsPage";
import RosterMenu from "./rosterUi/Menu";
import TownHallIcon from "./TownHallIcon";
import { Send, EyeOff, TriangleAlert } from "lucide-react";
import { Button } from "./rosterUi/primitives";
import JoiningInstructionsEditor from "./JoiningInstructionsEditor";
import { publicationWarnings, finalizeStatus } from "./publicationStatus";
import type { SeasonState } from "./seasonFlow";
import DashboardLink from "./DashboardLink";
import { dashboardPath } from "./dashboardHistory";
import PublicationChanges, {
  type ComparisonStatus,
} from "./PublicationChanges";
import ConfirmDialog from "./ConfirmDialog";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError, type Season, type Pool } from "./api";
import ClanRosterImages from "./ClanRosterImages";

import { useDashboardPermission } from "./DashboardPermissions";
import ManageBridgeWorkspace from "./ManageBridgeWorkspace";
import { type PublicationDraft, type PublicationMeta } from "./publication";
import { type ReadinessFilter } from "./readiness";
import StaffPlayerButton from "./StaffPlayerButton";
import "./publicationFlow.css";

type Step = "review" | "announce";
type Props = {
  steps?: ReactNode;
  onPublication?: (draft: PublicationDraft) => void;
  onDeclaration?: () => void;
  onAnnouncementsComplete?: (complete: boolean) => void;
  seasonId: string;
  seasons: Season[];
  onSeasonChange: (id: string) => void;
  onFix: (filter: ReadinessFilter, pool?: Pool) => void;
  onSeasons?: () => void;
  step: Step;
  onStepChange: (step: Step) => void;
  onNavigateStep?: (step: Step) => void;
  onDirty?: (dirty: boolean) => void;
  onBusy?: (busy: boolean) => void;
};

const errorText = (error: unknown) =>
  error instanceof Error
    ? error.message
    : "Publication request failed. Try again.";

export default function PublicationWorkspace({
  steps,
  seasonId,
  seasons,
  onSeasonChange,
  onFix,
  onSeasons,
  step,
  onStepChange,
  onNavigateStep,
  onDirty,
  onBusy,
  onPublication,
  onDeclaration,
  onAnnouncementsComplete,
}: Props) {
  const canManage = useDashboardPermission("cwl_publish");
  const canSettings = useDashboardPermission("cwl_settings");
  const canAnnounce = useDashboardPermission("cwl_send");
  const canAnnounceNow = useRef(canAnnounce);
  canAnnounceNow.current = canAnnounce;
  const publicationCallback = useRef(onPublication);
  publicationCallback.current = onPublication;

  const [imageTestAttention, setImageTestAttention] = useState(false);
  const [imagesOpen, setImagesOpen] = useState(false);
  const [imageTestsTarget, setImageTestsTarget] =
    useState<HTMLDivElement | null>(null);
  const [imageRecoveryPool, setImageRecoveryPool] = useState<Pool | null>(null);
  const imageDetails = useRef<HTMLDetailsElement>(null);
  const [changesReady, setChangesReady] = useState(false);
  const [comparisonStatus, setComparisonStatus] =
    useState<ComparisonStatus>("loading");
  const [confirmRevision, setConfirmRevision] = useState<number | null>(null);
  const [hideTarget, setHideTarget] = useState<{
    revision: number;
    version: number;
  } | null>(null);
  const [draft, setDraft] = useState<PublicationDraft | null>(null);
  useEffect(() => {
    if (draft) publicationCallback.current?.(draft);
  }, [draft]);
  const [rosterSearch, setRosterSearch] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [instructionsBaseline, setInstructionsBaseline] = useState("");
  const instructionsDirty = instructions !== instructionsBaseline;
  const instructionsDirtyRef = useRef(false);
  instructionsDirtyRef.current = instructionsDirty;
  const [loading, setLoading] = useState(false);
  const [signupOpen, setSignupOpen] = useState<boolean | null>(null);
  const [checkingSignups, setCheckingSignups] = useState(true);
  const [checkingPublish, setCheckingPublish] = useState(false);
  const seasonReadId = useRef(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [editDirty, setEditDirty] = useState(false);
  const [editBusy, setEditBusy] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [announcementRefreshTarget, setAnnouncementRefreshTarget] =
    useState<HTMLDivElement | null>(null);
  const [announcementDirty, setAnnouncementDirty] = useState(false);
  const [announcementBusy, setAnnouncementBusy] = useState(false);
  const requestId = useRef(0);
  const pageHeading = useRef<HTMLHeadingElement>(null);
  const publishOpener = useRef<HTMLElement | null>(null);
  const hideOpener = useRef<HTMLElement | null>(null);
  const [hideFocusSeason, setHideFocusSeason] = useState<string | null>(null);
  useLayoutEffect(() => {
    if (hideFocusSeason === null) return;
    setHideFocusSeason(null);
    if (
      hideFocusSeason === seasonId &&
      (document.activeElement === document.body ||
        document.activeElement === hideOpener.current ||
        document.activeElement === pageHeading.current)
    ) {
      pageHeading.current?.focus({ preventScroll: true });
    }
  }, [hideFocusSeason, seasonId]);
  const previousStep = useRef(step);
  useEffect(() => {
    if (previousStep.current !== step) {
      requestAnimationFrame(() =>
        pageHeading.current?.focus({ preventScroll: true }),
      );
      previousStep.current = step;
    }
  }, [step]);
  useEffect(() => {
    // The parent has already confirmed leaving the review step.
    if (step !== "review") setInstructions(instructionsBaseline);
  }, [step, instructionsBaseline]);
  const mutationPending = useRef(false);
  const currentSeason = useRef(seasonId);
  currentSeason.current = seasonId;

  const locked = busy || editBusy || editOpen || editDirty || announcementBusy;
  useEffect(() => {
    onDirty?.(editDirty || announcementDirty || instructionsDirty);
    return () => onDirty?.(false);
  }, [editDirty, announcementDirty, instructionsDirty, onDirty]);
  useEffect(() => {
    if (!instructionsDirty) return;
    const protect = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", protect);
    return () => window.removeEventListener("beforeunload", protect);
  }, [instructionsDirty]);
  useEffect(() => {
    onBusy?.(busy || editBusy || editOpen || announcementBusy);
    return () => onBusy?.(false);
  }, [busy, editBusy, editOpen, announcementBusy, onBusy]);

  const readSignupState = useCallback(async () => {
    const sid = seasonId;
    const id = ++seasonReadId.current;
    setCheckingSignups(true);
    try {
      const state = await api<SeasonState>("/seasons");
      const selected = state.seasons?.find(
        (season) => String(season.id) === sid,
      );
      if (id === seasonReadId.current && currentSeason.current === sid)
        setSignupOpen(
          typeof selected?.signup_open === "boolean"
            ? selected.signup_open
            : null,
        );
    } catch {
      if (id === seasonReadId.current && currentSeason.current === sid)
        setSignupOpen(null);
    } finally {
      if (id === seasonReadId.current && currentSeason.current === sid)
        setCheckingSignups(false);
    }
  }, [seasonId]);
  async function reviewPublish(opener: HTMLElement) {
    if (!draft || !canPublish || checkingPublish) return;
    publishOpener.current = opener;
    setCheckingPublish(true);
    const sid = seasonId;
    try {
      await readSignupState();
      if (currentSeason.current === sid)
        setConfirmRevision(draft.draft_revision);
    } finally {
      if (currentSeason.current === sid) setCheckingPublish(false);
    }
  }

  const load = useCallback(async () => {
    if (!seasonId) return;
    const sid = seasonId;
    const id = ++requestId.current;
    setLoading(true);
    setError("");
    try {
      const publication = api<PublicationDraft>(
        `/seasons/${encodeURIComponent(sid)}/publication`,
      );
      void readSignupState();
      const result = await publication;
      if (id !== requestId.current || currentSeason.current !== sid) return;
      setDraft(result);
      const savedInstructions =
        result.published?.joining_instructions ??
        result.last_publication?.joining_instructions ??
        "";
      if (!instructionsDirtyRef.current) setInstructions(savedInstructions);
      setInstructionsBaseline(savedInstructions);
      setAcknowledged(false);
    } catch (cause) {
      if (id === requestId.current && currentSeason.current === sid) {
        // Never leave a protected roster from an earlier successful read on screen.
        setDraft(null);
        setError(errorText(cause));
      }
    } finally {
      if (id === requestId.current && currentSeason.current === sid)
        setLoading(false);
    }
  }, [seasonId, readSignupState]);

  useEffect(() => {
    requestId.current += 1;
    seasonReadId.current += 1;
    setSignupOpen(null);
    setCheckingSignups(true);
    setCheckingPublish(false);
    setDraft(null);
    setInstructions("");
    setInstructionsBaseline("");
    instructionsDirtyRef.current = false;
    setConfirmRevision(null);
    setHideTarget(null);
    setChangesReady(false);
    setAcknowledged(false);
    setError("");
    setSuccess("");
    setRosterSearch("");
    if (seasonId) void load();
    return () => {
      requestId.current += 1;
    };
  }, [seasonId, load]);

  const archived =
    seasons
      .find((season) => String(season.id) === seasonId)
      ?.status.toLowerCase() === "archived";
  const warnings = draft
    ? publicationWarnings(draft, signupOpen, checkingSignups)
    : [];
  const canPublish = Boolean(
    draft &&
      canManage &&
      !locked &&
      !loading &&
      !error &&
      !archived &&
      instructions.length <= 2000 &&
      changesReady &&
      draft.preview.accounts.length &&
      (draft.preview.unassigned_count === 0 || acknowledged),
  );

  const publishReason = publicationBlockingReason({
    hasDraft: !!draft,
    canManage,
    locked,
    loading,
    hasError: !!error,
    archived,
    instructionsLength: instructions.length,
    changesReady,
    comparisonStatus,
    accounts: draft?.preview.accounts.length ?? 0,
    unplaced: draft?.preview.unassigned_count ?? 0,
    acknowledged,
  });

  async function publish() {
    if (!draft || !seasonId || !canPublish || mutationPending.current) return;
    if (confirmRevision !== draft.draft_revision) {
      setConfirmRevision(null);
      setError("The draft changed. Review it again before publishing.");
      return;
    }
    setConfirmRevision(null);
    const sid = seasonId;
    mutationPending.current = true;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const result = await api<{
        published: PublicationMeta;
        image_update_queued_pools?: Pool[];
        image_update_confirmation_pending_pools?: Pool[];
      }>(`/seasons/${encodeURIComponent(sid)}/publication`, "POST", {
        revision: draft.draft_revision,
        acknowledge_unassigned: acknowledged,
        joining_instructions: instructions,
      });
      if (currentSeason.current !== sid) return;
      setDraft((current) =>
        current
          ? {
              ...current,
              draft_revision: result.published.revision + 1,
              draft_changed: false,
              published: result.published,
            }
          : current,
      );
      setAcknowledged(false);
      setInstructionsBaseline(instructions);
      instructionsDirtyRef.current = false;
      if (canAnnounceNow.current) onStepChange("announce");
      setSuccess(
        result.image_update_queued_pools?.length
          ? `Published version ${result.published.version} · Discord images updating`
          : result.image_update_confirmation_pending_pools?.length
            ? `Published version ${result.published.version} · Discord image confirmation pending`
            : `Version ${result.published.version} published. Members can now view these assignments.`,
      );
      await load();
    } catch (cause) {
      if (currentSeason.current === sid) {
        if (cause instanceof ApiError && cause.status === 403) setDraft(null);
        setError(errorText(cause));
      }
    } finally {
      mutationPending.current = false;
      setBusy(false);
    }
  }

  async function withdraw() {
    if (
      !draft?.published ||
      !seasonId ||
      locked ||
      loading ||
      error ||
      !canManage ||
      mutationPending.current
    )
      return;
    if (
      !hideTarget ||
      hideTarget.revision !== draft.draft_revision ||
      hideTarget.version !== draft.published.version
    ) {
      setHideTarget(null);
      setError(
        "The draft changed. Refresh draft and review it before hiding the roster.",
      );
      return;
    }
    setHideTarget(null);
    const sid = seasonId;
    mutationPending.current = true;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await api(
        `/seasons/${encodeURIComponent(sid)}/publication/withdraw`,
        "POST",
        {
          revision: draft.draft_revision,
          version: draft.published.version,
        },
      );
      if (currentSeason.current !== sid) return;
      setSuccess(
        "Roster hidden. Members will see assignments only after you publish again.",
      );
      await load();
      if (currentSeason.current === sid) setHideFocusSeason(sid);
    } catch (cause) {
      if (currentSeason.current === sid) {
        if (cause instanceof ApiError && cause.status === 403) setDraft(null);
        setError(errorText(cause));
      }
    } finally {
      mutationPending.current = false;
      setBusy(false);
    }
  }

  const clanNames = new Map(
    draft?.preview.clans.map((clan) => [clan.tag, clan.name]),
  );
  const rosterGroups = new Map<
    string,
    {
      name: string;
      accounts: NonNullable<typeof draft>["preview"]["accounts"];
    }
  >();
  const poolCounts = { main: 0, lazy: 0 };
  for (const account of draft?.preview.accounts || []) {
    const hostingPool =
      draft?.preview.clans.find(
        (clan) => clan.tag === account.assigned_clan_tag,
      )?.pool || account.pool;
    poolCounts[hostingPool] += 1;

    const key = account.assigned_clan_tag || "unassigned";
    const name = account.assigned_clan_tag
      ? clanNames.get(account.assigned_clan_tag) || account.assigned_clan_tag
      : "Unplaced";
    const group = rosterGroups.get(key) || { name, accounts: [] };
    group.accounts.push(account);
    rosterGroups.set(key, group);
  }
  const query = rosterSearch.trim().toLowerCase();
  const visibleGroups = [...rosterGroups]
    .map(([tag, group]) => {
      const clan = draft?.preview.clans.find((clan) => clan.tag === tag);
      const capacity =
        clan?.capacity === null ? null : clan?.effective_capacity;
      return {
        tag,
        name: group.name,
        total: group.accounts.length,
        fillerCount: group.accounts.filter((account) => account.roster_filler)
          .length,
        occupancy: clanCapacity(group.accounts, tag, capacity ?? null),
        capacity,
        accounts: query
          ? group.accounts.filter((account) =>
              [
                account.player_name,
                account.tag,
                account.pool,
                group.name,
                tag,
              ].some((value) => value.toLowerCase().includes(query)),
            )
          : group.accounts,
      };
    })
    .filter((group) => group.accounts.length)
    .sort((left, right) => {
      if (left.tag === "unassigned") return 1;
      if (right.tag === "unassigned") return -1;
      return (
        left.name.localeCompare(right.name, undefined, {
          sensitivity: "base",
        }) || left.tag.localeCompare(right.tag)
      );
    });
  const visibleCount = visibleGroups.reduce(
    (total, group) => total + group.accounts.length,
    0,
  );

  useStaffDetailsPage({
    seasonId,
    archived,
    order: visibleGroups.flatMap((group) =>
      group.accounts.map((account) => account.tag),
    ),
    onChanged: load,
    onDirty: setEditDirty,
    onBusy: setEditBusy,
    onOpenChange: setEditOpen,
  });

  const refreshUpdatedAt = useRefreshTime(loading, !!draft, error);
  return (
    <div
      className={`publication-workspace roster-ui${step === "review" ? " finalize-review" : " announce-step"}`}
    >
      {confirmRevision !== null && draft && (
        <ConfirmDialog
          describeChildren
          returnFocus={() =>
            publishOpener.current?.isConnected &&
            !publishOpener.current.matches(":disabled")
              ? publishOpener.current
              : pageHeading.current
          }
          heading={
            draft.next_version == null
              ? "Publish roster?"
              : `Publish version ${draft.next_version}?`
          }
          confirmLabel="Publish roster"
          text={`Publish the current draft for Main and Lazy? ${countLabel(draft.preview.accounts.length, "account")}: ${formatNumber(draft.preview.assigned_count)} assigned and ${formatNumber(draft.preview.unassigned_count)} unplaced. Members will see these assignments. ${draft.announced_pools?.length ? "Sent announcements update their clan images." : draft.image_update_confirmation_pending_pools?.length ? "Discord image confirmation is pending; verified announcements may update their clan images." : "No Discord message is sent."}`}
          onCancel={() => setConfirmRevision(null)}
          onConfirm={() => void publish()}
          disabled={!canPublish}
        >
          {warnings.length > 0 && (
            <ul className="publication-confirm-warnings">
              {warnings.map((warning) => (
                <li key={warning.id}>{warning.text}</li>
              ))}
            </ul>
          )}
        </ConfirmDialog>
      )}

      {hideTarget && draft?.published && (
        <ConfirmDialog
          returnFocus={() =>
            hideOpener.current?.isConnected &&
            !hideOpener.current.matches(":disabled")
              ? hideOpener.current
              : pageHeading.current
          }
          heading="Hide roster from members?"
          confirmLabel="Hide roster"
          danger
          text="Members will not see assignments until you publish again. The working roster and signups stay saved. Discord messages that you already sent do not change. When you publish again, the dashboard makes the next version."
          onCancel={() => setHideTarget(null)}
          onConfirm={() => void withdraw()}
          disabled={locked || loading || !!error || !canManage}
        />
      )}

      <CwlPageHeader
        className="publication-page-header cwl-flow-header"
        help={
          <HelpButton
            title={
              step === "announce"
                ? "About Announcements"
                : "About Finalize roster"
            }
          >
            {step === "announce" ? (
              <p>
                Review each pool’s saved destination and message before sending
                its announcement. Check posting status here after sending.
              </p>
            ) : (
              <>
                <p>
                  <strong>Review</strong> Check assignments and blocking issues.
                </p>
                <p>
                  <strong>Publish</strong> Confirm publication when the roster
                  is ready.
                </p>
              </>
            )}
          </HelpButton>
        }
        title={
          <h1 ref={pageHeading} tabIndex={-1}>
            {step === "announce" ? "Announcements" : "Finalize roster"}
          </h1>
        }
      >
        <RosterMenu
          label="Season"
          value={seasonId}
          disabled={locked || loading}
          aria-label="Season"
          onValueChange={onSeasonChange}
          options={
            monthSeasons(seasons).length
              ? monthSeasons(seasons).map((season) => ({
                  value: String(season.id),
                  label: seasonMonthLabel(season),
                  compactLabel: seasonShortLabel(season),
                }))
              : [{ value: "", label: "Select a season" }]
          }
        />
        {step === "review" && (
          <RefreshControl
            updatedAt={refreshUpdatedAt}
            busy={loading}
            disabled={locked}
            onRefresh={load}
            showRefresh={!error}
          />
        )}
        {step === "announce" && (
          <div
            className="publication-header-refresh"
            ref={setAnnouncementRefreshTarget}
          />
        )}
      </CwlPageHeader>
      {steps}
      {!seasonId && (
        <div className="card empty">
          <p>Select a season to review its working roster.</p>
        </div>
      )}
      <LoadError
        message={error}
        onRetry={() => void load()}
        busy={loading}
        disabled={locked}
        retryContext="publication preview"
      />
      {success && (
        <div className="notice success" role="status">
          {success}
        </div>
      )}
      {loading && !draft && <p role="status">Loading publication preview…</p>}

      <div hidden={step !== "review"}>
        {draft && (
          <>
            <section
              className="publication-summary"
              aria-label="Publication and draft status"
            >
              <strong>{finalizeStatus(draft)}</strong>
            </section>
            {step === "review" && (
              <PublicationChanges
                seasonId={seasonId}
                draft={draft}
                archived={archived}
                onReady={setChangesReady}
                onStatus={setComparisonStatus}
              />
            )}
            {instructionsDirty && (
              <p className="publication-instructions-changed">
                Joining instructions changed
              </p>
            )}
            <section
              className="publication-readiness"
              aria-labelledby="publication-readiness-title"
            >
              <h2 id="publication-readiness-title">Before you publish</h2>
              <div className="publication-check-chips">
                {warnings.map((warning) =>
                  warning.id === "not_set_up" ? (
                    <span
                      key={warning.id}
                      className="publication-capacity-warning publication-static-warning"
                    >
                      <span className="publication-warning-content">
                        <TriangleAlert size={16} aria-hidden="true" />
                        <span>{warning.text}</span>
                      </span>
                    </span>
                  ) : warning.id === "signup" ? (
                    signupOpen && canSettings ? (
                      <DashboardLink
                        key={warning.id}
                        className="button roster-ui-button is-secondary publication-capacity-warning"
                        href={dashboardPath({
                          view: "staff",
                          season: seasonId,
                        })}
                        onNavigate={onSeasons ?? (() => {})}
                      >
                        <span className="publication-warning-content">
                          <TriangleAlert size={16} aria-hidden="true" />
                          <span>{warning.text} ›</span>
                        </span>
                      </DashboardLink>
                    ) : (
                      <span
                        key={warning.id}
                        className="publication-capacity-warning publication-static-warning"
                      >
                        <span className="publication-warning-content">
                          <TriangleAlert size={16} aria-hidden="true" />
                          <span>{warning.text}</span>
                        </span>
                      </span>
                    )
                  ) : (
                    <Button
                      key={warning.id}
                      className="publication-capacity-warning"
                      disabled={locked || loading}
                      onClick={() => {
                        if ("pool" in warning && warning.pool)
                          onFix(warning.id as ReadinessFilter, warning.pool);
                        else onFix(warning.id as ReadinessFilter);
                      }}
                    >
                      <span className="publication-warning-content">
                        <TriangleAlert size={16} aria-hidden="true" />
                        <span>{warning.text} ›</span>
                      </span>
                    </Button>
                  ),
                )}
                {!warnings.length && <span>Checks clear</span>}
              </div>
            </section>

            <section
              className="publication-finalize"
              aria-label="Publish roster"
            >
              <JoiningInstructionsEditor
                visible={step === "review"}
                value={instructions}
                onChange={setInstructions}
                disabled={locked || loading || archived || !canManage}
              />
              {draft.preview.unassigned_count > 0 && (
                <label className="publication-ack">
                  <input
                    type="checkbox"
                    checked={acknowledged}
                    disabled={locked}
                    onChange={(event) => setAcknowledged(event.target.checked)}
                  />
                  <span>
                    I understand{" "}
                    {countLabel(
                      draft.preview.unassigned_count,
                      "account is",
                      "accounts are",
                    )}{" "}
                    still unplaced and will appear that way to members.
                  </span>
                </label>
              )}
              {publishReason && (
                <p className="inline-reason" id="publish-blocked-reason">
                  {publishReason}
                </p>
              )}
              <Button
                variant="primary"
                icon={Send}
                disabled={!canPublish || checkingPublish}
                aria-describedby={
                  publishReason ? "publish-blocked-reason" : undefined
                }
                onClick={(event) => void reviewPublish(event.currentTarget)}
              >
                {checkingPublish
                  ? "Checking…"
                  : busy
                    ? "Publishing…"
                    : draft.published
                      ? "Publish updated roster"
                      : "Publish roster"}
              </Button>
            </section>
            <details className="publication-preview">
              <summary>
                Full roster preview · Main {poolCounts.main} · Lazy{" "}
                {poolCounts.lazy} ›
              </summary>
              <div className="publication-preview-filters">
                <label>
                  Find a player or clan
                  <input
                    {...searchInputProps}
                    type="search"
                    value={rosterSearch}
                    disabled={locked || loading}
                    onChange={(event) => setRosterSearch(event.target.value)}
                    placeholder="Find a player or clan"
                  />
                </label>
              </div>
              {query && (
                <p className="publication-result-count">
                  {countLabel(visibleCount, "matching account")}
                </p>
              )}
              {visibleGroups.length ? (
                <div className="publication-groups">
                  {visibleGroups.map((group) => (
                    <details
                      key={`${group.tag}:${query}`}
                      className="publication-group"
                      open={!!query}
                    >
                      <summary>
                        <strong>{group.name}</strong>
                        <span
                          className={
                            group.total === group.capacity
                              ? "publication-full"
                              : "publication-clan-meta"
                          }
                        >
                          {group.tag === "unassigned"
                            ? `${countLabel(group.total, "account")}`
                            : `${group.tag} · ${formatNumber(group.total)}${group.capacity === null ? " · Not set up" : ` / ${group.capacity === undefined ? "—" : formatNumber(group.capacity)}`}`}
                          {group.fillerCount > 0 && (
                            <small>{` · +${countLabel(group.fillerCount, "filler")}`}</small>
                          )}
                          {group.capacity && group.occupancy.over ? (
                            <span className="publication-over">{` · +${formatNumber(group.occupancy.regularOverflow)} over`}</span>
                          ) : null}
                        </span>
                      </summary>
                      <div className="publication-list">
                        {group.accounts.map((account) => (
                          <div key={account.tag} className="publication-row">
                            <TownHallIcon level={account.town_hall} />
                            <div>
                              <strong>{account.player_name}</strong>
                              <small>
                                TH {account.town_hall ?? "—"} · {account.tag} ·{" "}
                                {account.pool === "main" ? "Main" : "Lazy"} CWL
                              </small>
                            </div>
                            <StaffPlayerButton
                              rosterUi
                              seasonId={seasonId}
                              tag={account.tag}
                              disabled={busy || editBusy}
                              archived={archived}
                              order={visibleGroups.flatMap((item) =>
                                item.accounts.map((account) => account.tag),
                              )}
                              onChanged={load}
                              onDirty={setEditDirty}
                              onBusy={setEditBusy}
                              onOpenChange={setEditOpen}
                            >
                              Details
                              <span className="publication-visually-hidden">
                                {" "}
                                for {account.player_name}
                              </span>
                            </StaffPlayerButton>
                          </div>
                        ))}
                      </div>
                    </details>
                  ))}
                </div>
              ) : draft.preview.accounts.length ? (
                <p>No accounts match this view.</p>
              ) : (
                <p>No signup accounts are in the working roster.</p>
              )}
            </details>
            {draft.published && canManage && (
              <section className="publication-hide" aria-label="Hide roster">
                <Button
                  variant="danger"
                  icon={EyeOff}
                  disabled={locked || loading || !!error}
                  onClick={(event) => {
                    hideOpener.current = event.currentTarget;
                    setHideTarget({
                      revision: draft.draft_revision,
                      version: draft.published!.version,
                    });
                  }}
                >
                  Hide roster from members
                </Button>
              </section>
            )}
          </>
        )}
      </div>
      {seasonId && step === "announce" && (
        <div>
          <ManageBridgeWorkspace
            refreshTarget={announcementRefreshTarget}
            onTestsTarget={setImageTestsTarget}
            imageTestAttention={imageTestAttention}
            onImageRecovery={(pool) => {
              setImageRecoveryPool(pool);
              setImagesOpen(true);
              requestAnimationFrame(() =>
                imageDetails.current?.querySelector("summary")?.focus(),
              );
            }}
            publication={draft ?? undefined}
            onFinalize={
              canManage
                ? () => (onNavigateStep ?? onStepChange)("review")
                : undefined
            }
            onDeclaration={onDeclaration}
            onAnnouncementsComplete={onAnnouncementsComplete}
            onDirty={setAnnouncementDirty}
            onBusy={setAnnouncementBusy}
            seasonId={seasonId}
            seasonLabel={
              seasons.find((season) => String(season.id) === seasonId)?.label
            }
            publicationVersion={draft?.published?.version ?? null}
          />
          <details
            ref={imageDetails}
            open={imagesOpen}
            className="card"
            onToggle={(event) => setImagesOpen(event.currentTarget.open)}
          >
            <summary className="target-summary-44">Clan images</summary>
            {(imagesOpen || !!imageTestsTarget) && (
              <ClanRosterImages
                key={seasonId}
                seasonId={seasonId}
                version={draft?.published?.version ?? null}
                embeddedTests
                testsTarget={imageTestsTarget}
                onTestAttentionChange={setImageTestAttention}
                recoveryPool={imageRecoveryPool}
              />
            )}
          </details>
        </div>
      )}
      {step === "review" && draft?.published && canAnnounce && (
        <CwlNextLink
          label="Announcements"
          route={{ view: "publication", season: seasonId, step: "announce" }}
          disabled={locked || loading || instructionsDirty}
          onNext={() => (onNavigateStep ?? onStepChange)("announce")}
        />
      )}
    </div>
  );
}
