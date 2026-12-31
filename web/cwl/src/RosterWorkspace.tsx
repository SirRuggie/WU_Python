import RosterListCount from "./RosterListCount";
import {
  beginAssignmentAttempt,
  type AssignmentAttempt,
} from "./assignmentRecovery";
import { seasonMonth } from "./seasonLabels";
import useDeclarationMisses from "./useDeclarationMisses";
import { countLabel } from "./countLabel";
import useWorkspacePreference from "./useWorkspacePreference";
import EmptyState from "./EmptyState";
import SectionTabs, { SectionTabPanel, sectionTabId } from "./SectionTabs";
import { useRefreshTime } from "./RefreshControl";
import CwlNextLink from "./CwlNextLink";
import { retainRosterFwa } from "./roster";
import ConfirmDialog from "./ConfirmDialog";
import useStaffDetailsPage from "./useStaffDetailsPage";
import { requestDetailsNavigation } from "./detailsNavigation";
import { sortClans } from "./clanSort";
import { comparisonOrder } from "./compare";
import useLocationNow from "./useLocationNow";
import ClanSettings from "./ClanSettings";
import type { HostingClanAttempt } from "./HostingClanControls";
import type { ClanRules } from "./clanSettingsModel";
import { placementMessage } from "./publicationAwareness";
import { createComparisonMemory } from "./comparisonMemory";
import SortTrigger, { sortTriggerLabel } from "./rosterUi/SortTrigger";
import { rosterSortOptions, rosterSortShortLabels } from "./rosterSortOptions";
import ActionMenu from "./rosterUi/ActionMenu";
import { ChevronDown } from "lucide-react";
import { closeRosterActionMenus } from "./rosterUi/actionMenuState";
import RosterBalance from "./RosterBalance";
import ActionPanel from "./ActionPanel";
import type { MemberOption } from "./MemberPicker";
import DiscordIdentity from "./DiscordIdentity";
import RosterHeader from "./RosterHeader";
import RosterAccountCard from "./RosterAccountCard";
import RosterFilters from "./RosterFilters";
import RosterClanChips from "./RosterClanChips";
import { rosterMemberKey } from "./rosterGrouping";
import { parsePageParam, replacePageParam } from "./pageUrlState";
import useRosterPreferences from "./useRosterPreferences";
import useUnsavedWork from "./useUnsavedWork";
import { Button } from "./rosterUi/primitives";
import "./rosterUi/rosterRefresh.css";
import CwlPoolTabs, { useCwlPool } from "./CwlPoolTabs";
import RosterPlayerDialog from "./RosterPlayerDialog";
import RosterSignupPanel from "./RosterSignupPanel";
import RosterAssignPanel from "./RosterAssignPanel";
import RosterSelectionBar from "./RosterSelectionBar";
import RosterBackToTop from "./RosterBackToTop";
import RosterUndoToast from "./RosterUndoToast";
import type { RosterUndoState } from "./rosterUndoModel";
import {
  reconcileRosterSelection,
  deriveRosterRelease,
  orderRosterReleaseAccounts,
  progressiveRosterReleaseAccounts,
  addAllRosterMatches,
  quickSelectRosterMatches,
  toggleRosterSelection,
  type RosterReleasePreferences,
} from "./rosterReleaseModel";
import StaffSignupControls from "./StaffSignupControls";
import { useDashboardPermission } from "./DashboardPermissions";
import "./RosterWorkspace.css";
import WeightQueue from "./WeightQueue";
import CompareClans from "./CompareClans";
import {
  Fragment,
  useCallback,
  useMemo,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError, type Pool, type Season } from "./api";
import {
  assignmentOptions,
  mergeRosterMetadata,
  type RosterClan,
  type RosterSnapshot,
} from "./roster";

type Props = {
  memberSeasonId?: number | null;
  remindersWritable?: boolean;
  steps?: ReactNode;
  hostingAttempts?: Map<string, HostingClanAttempt>;
  assignmentAttempts?: Map<string, AssignmentAttempt>;
  onFamilyClans?: () => void;
  onPublication?: (draft: import("./publication").PublicationDraft) => void;
  onClanWeights?: (player?: string, clan?: string) => void;
  seasonId: string;
  seasons: Season[];
  onDirty?: (dirty: boolean) => void;
  onDirtySummary?: (summary: {
    weightCount: number;
    onlyWeights: boolean;
  }) => void;
  onEditFocus?: (element: HTMLElement) => void;
  onSeasonChange: (id: string) => void;
  initialReadiness?:
    | "all"
    | "unassigned"
    | "missing_weight"
    | "over_capacity"
    | "under_capacity";
  initialReadinessPool?: Pool;
  onReviewPublication?: () => void;
  onSeasonRefresh?: () => Promise<void>;
  onBusy?: (busy: boolean) => void;
};
type Feedback = { kind: "success" | "error"; text: string; mutation?: boolean };
const errorText = (error: unknown) =>
  error instanceof Error
    ? error.message
    : "The roster request failed. Try again.";
const encoded = (value: string) => encodeURIComponent(value);

export default function RosterWorkspace({
  memberSeasonId,
  remindersWritable = false,
  steps,
  hostingAttempts: providedHostingAttempts,
  seasonId,
  onClanWeights,
  onFamilyClans,
  onPublication,
  assignmentAttempts: providedAssignmentAttempts,
  seasons,
  onSeasonChange,
  initialReadiness = "all",
  initialReadinessPool,
  onReviewPublication,
  onSeasonRefresh,
  onBusy,
  onDirty,
  onDirtySummary,
  onEditFocus,
}: Props) {
  const canRoster = useDashboardPermission("cwl_roster");
  const canSignups = useDashboardPermission("cwl_signups");
  const canSettings = useDashboardPermission("cwl_settings");
  const canPublish = useDashboardPermission("cwl_publish");
  const comparisonMemory = useMemo(createComparisonMemory, [seasonId]);
  const [headerShowAction, setHeaderShowAction] = useState(false);
  const [headerActionsTarget, setHeaderActionsTarget] =
    useState<HTMLDivElement | null>(null);
  const [signupActionTarget, setSignupActionTarget] =
    useState<HTMLDivElement | null>(null);
  const season = seasons.find((item) => String(item.id) === seasonId);
  const archived = season?.status === "archived";
  const [detailsOrder, setDetailsOrder] = useState<string[]>([]);
  const [editingTag, setEditingTag] = useState<string | null>(null);
  const [detailsBackLabel, setDetailsBackLabel] = useState("‹ Build roster");
  const [roster, setRoster] = useState<RosterSnapshot | null>(null);
  const declarations = useDeclarationMisses(
    roster?.accounts.map((account) => account.tag) || [],
    season ? seasonMonth(season) : undefined,
  );
  const [now] = useLocationNow();
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [hostingBusy, setHostingBusy] = useState(false);
  const [rulesPanelOpen, setRulesPanelOpen] = useState(false);
  const [hostingNotice, setHostingNotice] = useState<string | null>(null);
  const localHostingAttempts = useRef(new Map<string, HostingClanAttempt>());
  const hostingAttempts =
    providedHostingAttempts || localHostingAttempts.current;
  const [compareJump, setCompareJump] = useState(0);
  const [hasPublication, setHasPublication] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [assignmentError, setAssignmentError] = useState(() =>
    providedAssignmentAttempts?.has(seasonId)
      ? "The save is not confirmed. Check the saved assignment before trying again."
      : "",
  );
  const workspaceMounted = useRef(true);
  useEffect(() => {
    workspaceMounted.current = true;
    return () => {
      workspaceMounted.current = false;
    };
  }, []);
  const localAssignmentAttempts = useRef(new Map<string, AssignmentAttempt>());
  const assignmentAttempts =
    providedAssignmentAttempts || localAssignmentAttempts.current;
  const [assignmentRecovery, updateAssignmentRecovery] =
    useState<AssignmentAttempt | null>(
      () => assignmentAttempts.get(seasonId) || null,
    );
  const setAssignmentRecovery = (request: AssignmentAttempt | null) => {
    if (request) assignmentAttempts.set(request.seasonId, request);
    else assignmentAttempts.delete(seasonId);
    if (!request || request.seasonId === activeSeason.current)
      updateAssignmentRecovery(request);
  };
  useEffect(() => {
    if (!assignmentRecovery?.pending) return;
    let current = true;
    setAssignmentError(
      "Assignment save is still running. Wait before checking or trying again.",
    );
    void assignmentRecovery.settled.then(() => {
      if (!current) return;
      updateAssignmentRecovery({ ...assignmentRecovery });
      setAssignmentError(
        "The save is not confirmed. Check the saved assignment before trying again.",
      );
    });
    return () => {
      current = false;
    };
  }, [assignmentRecovery]);
  const [panel, setPanel] = useState<
    "assign" | "signup" | "balance" | "auto" | null
  >(null);
  const [panelTrigger, setPanelTrigger] = useState<HTMLElement | null>(null);
  const [barHeight, setBarHeight] = useState(0);
  const [filterOpen, setFilterOpen] = useState(false);
  const [sortOpen, setSortOpen] = useState(false);
  const detailsDialog = useRef<HTMLDialogElement>(null);
  const sortTrigger = useRef<HTMLButtonElement>(null);
  const [sortPanelTrigger, setSortPanelTrigger] = useState<HTMLElement | null>(
    null,
  );
  const [undoToast, setUndoToast] = useState<RosterUndoState | null>(null);
  const [saving, setSaving] = useState<{
    status: "saving";
    season: string;
    label: string;
    startedAt: number;
  } | null>(null);
  const startSaving = (label: string) =>
    setSaving({
      status: "saving",
      season: seasonId,
      label,
      startedAt: Date.now(),
    });
  const finishSaving = (sid: string) =>
    setSaving((current) => (current?.season === sid ? null : current));
  const announcedUndoToast = useRef<RosterUndoState | null>(null);
  const undoReceipt = useRef<{
    id: number;
    revision: number;
    label: string;
  } | null>(null);
  const mutationPending = useRef(false);
  const openPanel = (
    next: "assign" | "signup" | "balance" | "auto",
    trigger: HTMLElement,
    tags?: string[],
  ) => {
    if (!assignmentRecovery) setAssignmentError("");
    setPanelTrigger(trigger);
    setPanelTagsOverride(tags ?? null);
    setFeedback(null);
    setPanel(next);
  };
  const closePanel = () => {
    setPanel(null);
    setPanelTagsOverride(null);
  };
  const initialUrlMode = useRef(
    new URLSearchParams(location.search).has("tab")
      ? parsePageParam("roster", "tab", location.search)
      : null,
  );
  const [mode, setMode] = useWorkspacePreference<
    "assign" | "compare" | "rules" | "weights"
  >(`wu-roster-${seasonId}-mode`, "assign");
  useEffect(() => {
    if (initialUrlMode.current) setMode(initialUrlMode.current as typeof mode);
  }, []);
  useEffect(() => replacePageParam("roster", "tab", mode), [mode]);
  const [renderCount, setRenderCount] = useState(50);
  const [releasePreferences, setReleasePreferences] =
    useRosterPreferences(seasonId);
  const [poolFilter, setPoolFilter] = useCwlPool();
  const [focusClanTag, setFocusClanTag] = useState<string | null>(null);
  const [focusClanRequest, setFocusClanRequest] = useState(0);
  useEffect(() => setFocusClanTag(null), [seasonId]);
  const [refreshEpoch, setRefreshEpoch] = useState(0);
  const viewPool =
    mode === "weights"
      ? "all"
      : mode === "assign"
        ? releasePreferences.pool
        : poolFilter;
  const [selectedTags, setSelectedTags] = useState<string[]>([]);
  const [selectionNotice, setSelectionNotice] = useState("");
  const selectionRef = useRef<string[]>([]);
  useEffect(() => {
    selectionRef.current = selectedTags;
  }, [selectedTags]);
  useEffect(() => setSelectionNotice(""), [seasonId]);
  const applySelection = (next: string[]) => {
    selectionRef.current = next;
    setSelectedTags(next);
  };
  const [panelTagsOverride, setPanelTagsOverride] = useState<string[] | null>(
    null,
  );
  const panelTags = panelTagsOverride ?? selectedTags;
  const [groupNamesLoading, setGroupNamesLoading] = useState(false);
  const [groupNamesError, setGroupNamesError] = useState(false);
  const [groupNamesRetry, setGroupNamesRetry] = useState(0);
  const groupByDiscord = releasePreferences.grouped;
  const sortLabel =
    rosterSortOptions.find(
      ([value]) => value === releasePreferences.sort,
    )?.[1] || "Unplaced first";
  const [groupMembers, setGroupMembers] = useState<
    Record<string, MemberOption>
  >({});
  const appliedInitialReadiness = useRef(false);
  useEffect(() => {
    if (appliedInitialReadiness.current) return;
    appliedInitialReadiness.current = true;
    if (initialReadiness !== "all") {
      setMode(
        initialReadiness === "missing_weight"
          ? "weights"
          : initialReadiness === "over_capacity" ||
              initialReadiness === "under_capacity"
            ? "compare"
            : "assign",
      );
      setReleasePreferences((current) => ({
        ...current,
        statuses: initialReadiness === "unassigned" ? ["unassigned"] : [],
        pool: initialReadinessPool ?? "all",
      }));
      if (initialReadinessPool) setPoolFilter(initialReadinessPool);
    }
  }, [
    initialReadiness,
    initialReadinessPool,
    setPoolFilter,
    setReleasePreferences,
    setMode,
  ]);
  useEffect(() => {
    let active = true;
    setGroupMembers({});
    setGroupNamesError(false);
    setGroupNamesLoading(groupByDiscord);
    if (!groupByDiscord) return;
    api<{ options: MemberOption[] }>(
      `/staff-signup-members?season_id=${encoded(seasonId)}`,
    )
      .then((data) => {
        if (active)
          setGroupMembers(
            Object.fromEntries(
              data.options.map((member) => [member.id, member]),
            ),
          );
      })
      .catch(() => {
        if (active) setGroupNamesError(true);
      })
      .finally(() => {
        if (active) setGroupNamesLoading(false);
      });
    return () => {
      active = false;
    };
  }, [groupByDiscord, seasonId, groupNamesRetry]);
  const [rulesDirty, setRulesDirty] = useState(false);
  const [weightsDirty, setWeightsDirty] = useState(false);
  const [weightsDirtyCount, setWeightsDirtyCount] = useState(0);
  const lastEditFocus = useRef<HTMLElement | null>(null);
  const [discardToken, setDiscardToken] = useState(0);
  const [playerDirty, setPlayerDirty] = useState(false);
  const [signupDirty, setSignupDirty] = useState(false);
  const [signupBusy, setSignupBusy] = useState(false);
  const [signupAttention, setSignupAttention] = useState(false);
  const [signupReviewOpen, setSignupReviewOpen] = useState(false);
  const [signupOpen, setSignupOpen] = useState(false);
  const working = busy || signupBusy || hostingBusy;
  const workingRef = useRef(working);
  workingRef.current = working;
  const uiLocked = working || signupReviewOpen || signupOpen || !!panel;
  const dirty =
    !!panel ||
    rulesDirty ||
    weightsDirty ||
    playerDirty ||
    signupDirty ||
    signupReviewOpen;
  const onlyWeightsDirty =
    weightsDirtyCount > 0 &&
    !rulesDirty &&
    !playerDirty &&
    !signupDirty &&
    !signupReviewOpen &&
    !panel &&
    selectedTags.length === 0;
  useUnsavedWork(dirty || working, onDirty);
  useEffect(() => {
    onDirtySummary?.({
      weightCount: weightsDirtyCount,
      onlyWeights: onlyWeightsDirty,
    });
  }, [weightsDirtyCount, onlyWeightsDirty, onDirtySummary]);
  useEffect(() => {
    onBusy?.(working);
    return () => onBusy?.(false);
  }, [working, onBusy]);
  useEffect(() => {
    if (!canRoster && mode !== "assign") setMode("assign");
  }, [canRoster, mode, setMode]);
  const [pendingLeave, setPendingLeave] = useState<null | {
    action: () => void;
    working: boolean;
  }>(null);
  const requestLeave = (action: () => void, requiresDiscard = dirty) => {
    if (workingRef.current) {
      setPendingLeave({ action: () => {}, working: true });
      return false;
    }
    if (requiresDiscard) {
      setPendingLeave({ action, working: false });
      return false;
    }
    action();
    return true;
  };
  const requestSignupNavigation = (action: () => void) => {
    requestDetailsNavigation(() =>
      requestLeave(action, rulesDirty || weightsDirty || signupDirty),
    );
  };
  const mayLeaveEditor = (action: () => void, requiresDiscard = dirty) =>
    requestLeave(action, requiresDiscard);
  const detailsOpener = useRef<HTMLElement | null>(null);
  const openDetails = (tag: string, trigger?: HTMLElement) => {
    if (!editingTag)
      detailsOpener.current =
        trigger ??
        (document.activeElement instanceof HTMLElement &&
        document.activeElement !== document.body
          ? document.activeElement
          : null);
    let openerMode = new URLSearchParams(location.search).has("tab")
      ? parsePageParam("roster", "tab", location.search)
      : mode;
    if (!appliedInitialReadiness.current && initialReadiness !== "all")
      openerMode =
        initialReadiness === "missing_weight"
          ? "weights"
          : initialReadiness === "over_capacity" ||
              initialReadiness === "under_capacity"
            ? "compare"
            : "assign";
    if (!editingTag)
      setDetailsBackLabel(
        openerMode === "assign"
          ? "‹ Accounts & signups"
          : openerMode === "compare"
            ? "‹ Compare clans"
            : openerMode === "weights"
              ? "‹ Missing weights"
              : "‹ Build roster",
      );
    setEditingTag(tag);
  };
  const pendingViewChange = useRef<null | (() => void)>(null);
  useEffect(() => () => pendingViewChange.current?.(), [seasonId]);
  const changeView = (
    next: typeof mode,
    extra?: () => void,
    focusTab = false,
  ) => {
    if (workingRef.current) {
      requestLeave(() => {});
      return;
    }
    if (pendingViewChange.current) return;
    requestDetailsNavigation(() =>
      mayLeaveEditor(
        () => {
          const applyView = () => {
            applySelection([]);
            setSelectionNotice("");
            extra?.();
            setHostingNotice(null);
            setMode(next);
            if (focusTab)
              requestAnimationFrame(() =>
                requestAnimationFrame(() =>
                  document
                    .getElementById(
                      sectionTabId("roster-workspace-views", next),
                    )
                    ?.focus({ preventScroll: true }),
                ),
              );
          };
          const marker = history.state?.wuActionPanel;
          if (
            editingTag &&
            typeof marker === "string" &&
            marker.startsWith("details:") &&
            !history.state?.wuActionPanelSpent
          ) {
            // Let the normal Details close consume its history entry before a new
            // view or action panel replaces that entry's URL or pushes another.
            const source = new URL(location.href);
            source.searchParams.delete("account");
            source.searchParams.delete("tab");
            pendingViewChange.current?.();
            let timeout = 0;
            const cleanup = () => {
              window.removeEventListener("popstate", afterClose, true);
              window.clearTimeout(timeout);
              pendingViewChange.current = null;
            };
            const afterClose = () => {
              const destination = new URL(location.href);
              cleanup();
              if (destination.searchParams.has("account")) return;
              destination.searchParams.delete("tab");
              if (destination.href === source.href) applyView();
            };
            pendingViewChange.current = cleanup;
            window.addEventListener("popstate", afterClose, true);
            timeout = window.setTimeout(cleanup, 1500);
            setEditingTag(null);
          } else {
            setEditingTag(null);
            applyView();
          }
        },
        !!panel ||
          rulesDirty ||
          weightsDirty ||
          signupDirty ||
          signupReviewOpen,
      ),
    );
  };
  const listHeading = useRef<HTMLDivElement>(null);
  const assignmentView = useRef({ seasonId, mode, editingTag, panel });
  assignmentView.current = { seasonId, mode, editingTag, panel };
  const focusListHeading = (canFocus = () => true) =>
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        if (canFocus()) listHeading.current?.focus({ preventScroll: true });
      }),
    );
  const [listFocusRequest, setListFocusRequest] = useState<{
    seasonId: string;
    mode: typeof mode;
    allowSelection?: boolean;
  } | null>(null);
  useEffect(() => {
    if (!listFocusRequest) return;
    if (
      listFocusRequest.seasonId !== seasonId ||
      listFocusRequest.mode !== mode ||
      (selectedTags.length > 0 && !listFocusRequest.allowSelection)
    ) {
      setListFocusRequest(null);
      return;
    }
    if (panel || editingTag) return;
    setListFocusRequest(null);
    focusListHeading(
      () =>
        assignmentView.current.seasonId === listFocusRequest.seasonId &&
        assignmentView.current.mode === listFocusRequest.mode &&
        !assignmentView.current.panel &&
        !assignmentView.current.editingTag &&
        (listFocusRequest.allowSelection || selectionRef.current.length === 0),
    );
  }, [
    listFocusRequest,
    seasonId,
    mode,
    selectedTags.length,
    panel,
    editingTag,
  ]);
  const requestId = useRef(0);
  const [metadataRequest, setMetadataRequest] = useState(0);
  const [metadataNotice, setMetadataNotice] = useState("");
  const activeSeason = useRef(seasonId);
  activeSeason.current = seasonId;

  const refresh = useCallback(async () => {
    if (!seasonId) return null;
    const id = ++requestId.current;
    try {
      const snapshot = await api<RosterSnapshot>(
        `/seasons/${encoded(seasonId)}/roster?background=1`,
      );
      if (id !== requestId.current || activeSeason.current !== seasonId)
        return null;
      setRoster((current) => retainRosterFwa(current, snapshot));
      setRefreshEpoch((value) => value + 1);
      setMetadataNotice("");
      setMetadataRequest(id);
      return snapshot;
    } catch (error) {
      if (id === requestId.current && activeSeason.current === seasonId) {
        setRoster((current) =>
          current ? { ...current, metadata_updating: false } : current,
        );
      }
      if (
        id === requestId.current &&
        activeSeason.current === seasonId &&
        error instanceof ApiError &&
        [401, 403].includes(error.status)
      ) {
        setRoster(null);
        setSelectedTags([]);
        setEditingTag(null);
        closePanel();
      }
      throw error;
    }
  }, [seasonId]);
  useLayoutEffect(() => {
    setEditingTag(null);
    setRoster(null);
    setSaving(null);
    closePanel();
    setUndoToast(null);
    undoReceipt.current = null;
    setFeedback(null);
    setHostingNotice(null);
    setSelectedTags([]);
    if (!seasonId) return;
    let alive = true;
    setLoading(true);
    void refresh()
      .catch((error) => {
        if (alive) setFeedback({ kind: "error", text: errorText(error) });
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
      requestId.current++;
    };
  }, [seasonId, refresh]);

  useEffect(() => {
    if (!metadataRequest || !roster?.metadata_updating) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const deadline = Date.now() + 90_000;
    const revision = roster.revision;
    const poll = async () => {
      if (!alive || metadataRequest !== requestId.current) return;
      if (Date.now() >= deadline) {
        setRoster((current) =>
          current ? { ...current, metadata_updating: false } : current,
        );
        setMetadataNotice(
          "Some live clan details are still unavailable. Refresh roster to check again.",
        );
        return;
      }
      if (document.hidden) {
        timer = setTimeout(poll, 2000);
        return;
      }
      try {
        const snapshot = await api<RosterSnapshot>(
          `/seasons/${encoded(seasonId)}/roster?background=1`,
        );
        if (
          !alive ||
          metadataRequest !== requestId.current ||
          activeSeason.current !== seasonId
        )
          return;
        if (snapshot.revision !== revision) {
          setRoster((current) =>
            current ? { ...current, metadata_updating: false } : current,
          );
          setMetadataNotice(
            "The roster changed. Refresh roster to see the latest assignments.",
          );
          return;
        }
        setRoster((current) =>
          current ? mergeRosterMetadata(current, snapshot) : current,
        );
        if (snapshot.metadata_updating) timer = setTimeout(poll, 2000);
      } catch (error) {
        if (!alive || metadataRequest !== requestId.current) return;
        if (error instanceof ApiError && [401, 403].includes(error.status)) {
          setRoster(null);
          setSelectedTags([]);
          setEditingTag(null);
          closePanel();
          setFeedback({ kind: "error", text: errorText(error) });
        } else {
          setRoster((current) =>
            current ? { ...current, metadata_updating: false } : current,
          );
          setMetadataNotice(
            "Live clan details could not refresh. Saved assignments are still shown.",
          );
        }
      }
    };
    timer = setTimeout(poll, 1500);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // A fresh saved snapshot starts one bounded, non-overlapping enrichment pass.
    // Metadata updates themselves must not restart its deadline.
  }, [metadataRequest, seasonId]);

  const previousPermissions = useRef({ canRoster, canSignups });
  useEffect(() => {
    const previous = previousPermissions.current;
    if (
      (previous.canRoster && !canRoster) ||
      (previous.canSignups && !canSignups)
    ) {
      setSelectedTags([]);
      setSelectionNotice("");
      closePanel();
    }
    previousPermissions.current = { canRoster, canSignups };
    if (!canRoster && !canSignups) {
      setSelectedTags([]);
      setSelectionNotice("");
      closePanel();
    } else if (roster)
      setSelectedTags((current) =>
        reconcileRosterSelection(current, roster.accounts),
      );
    if (
      roster &&
      undoReceipt.current &&
      roster.revision !== undoReceipt.current.revision
    ) {
      setUndoToast({
        status: "unavailable",
        message: "Undo no longer available",
      });
    }
  }, [roster, canRoster, canSignups]);

  const afterWrite = async (
    success: string,
    placement = false,
    resultMessage?: string,
    allowUndo = true,
    placementResult = true,
  ) => {
    const savedSeason = seasonId;
    if (placement) success = placementMessage(success, hasPublication);
    if (resultMessage && placementResult)
      resultMessage = placementMessage(resultMessage, hasPublication);
    try {
      const latest = await refresh();
      if (!workspaceMounted.current || activeSeason.current !== savedSeason)
        return;
      if (
        allowUndo &&
        latest?.undo &&
        latest.undo.revision === latest.revision
      ) {
        undoReceipt.current = latest.undo;
        setUndoToast({
          status: "available",
          label: placementMessage(latest.undo.label, hasPublication),
          message: resultMessage,
        });
      } else if (resultMessage) {
        undoReceipt.current = null;
        setUndoToast({ status: "unavailable", message: resultMessage });
      }
      setFeedback(resultMessage ? null : { kind: "success", text: success });
    } catch (error) {
      if (!workspaceMounted.current || activeSeason.current !== savedSeason)
        return;
      if (resultMessage) {
        undoReceipt.current = null;
        setUndoToast(null);
      }
      setFeedback({
        kind: "error",
        mutation: true,
        text: `${success} The latest roster could not be loaded: ${errorText(error)}`,
      });
    }
  };
  const fail = async (error: unknown) => {
    if (error instanceof ApiError && [401, 403].includes(error.status)) {
      setRoster(null);
      setSelectedTags([]);
      setEditingTag(null);
      closePanel();
      undoReceipt.current = null;
      setUndoToast(null);
      setFeedback({ kind: "error", text: error.message });
      return;
    }
    if (error instanceof ApiError && error.status === 409) {
      const hadAccountEditor = !!editingTag;
      setEditingTag(null);
      try {
        await refresh();
      } catch {
        /* Original conflict remains the useful error. */
      }
      closePanel();
      undoReceipt.current = null;
      setUndoToast(null);
      setFeedback({
        kind: "error",
        mutation: true,
        text: `${error.message} The roster was refreshed; review it and try again.${hadAccountEditor ? " The account editor closed. Reopen it to review the latest saved values." : ""}`,
      });
    } else {
      undoReceipt.current = null;
      setUndoToast(null);
      setFeedback({ kind: "error", text: errorText(error), mutation: true });
    }
  };
  const removeActedOnSelection = (tags: string[]) => {
    const previous = selectionRef.current;
    const actedOn = new Set(tags);
    const remaining = previous.filter((tag) => !actedOn.has(tag));
    applySelection(remaining);
    return previous.length > 0 && remaining.length === 0;
  };
  const checkAssignment = async (
    request: AssignmentAttempt,
    cause?: unknown,
  ): Promise<boolean> => {
    if (cause instanceof ApiError && cause.status === 409)
      request.rejected = true;
    if (cause) request.reason = errorText(cause);
    const conflict = !!request.rejected;
    assignmentAttempts.set(request.seasonId, request);
    if (!workspaceMounted.current || request.pending) return false;
    try {
      const latest = await refresh();
      if (
        !latest ||
        !workspaceMounted.current ||
        activeSeason.current !== request.seasonId
      ) {
        setAssignmentRecovery(request);
        if (activeSeason.current === request.seasonId)
          setAssignmentError(
            "The save is not confirmed. Check the saved assignment before trying again.",
          );
        return false;
      }
      const present = new Set(latest.accounts.map((account) => account.tag));
      setPanelTagsOverride(
        (tags) => tags?.filter((tag) => present.has(tag)) ?? null,
      );
      setAssignmentRecovery(null);
      const saved =
        !conflict &&
        request.tags.every((tag) => {
          const account = latest.accounts.find((row) => row.tag === tag);
          return (
            account?.assigned_clan_tag === request.destination &&
            account.kept === (request.destination !== null)
          );
        });
      if (saved) {
        removeActedOnSelection(request.tags);
        setAssignmentError("");
        setFeedback(null);
        setUndoToast({
          status: "unavailable",
          message: "Assignment already saved.",
        });
        return true;
      }
      const message = conflict
        ? "The roster changed; review the selected accounts and try again."
        : `The save is not confirmed. ${request.reason ? request.reason.replace(/[.!?]+$/, "") + ". " : ""}The roster was checked. Review it before trying again.`;
      setAssignmentError(message);
      setFeedback(null);
      return false;
    } catch (error) {
      if (
        !workspaceMounted.current ||
        activeSeason.current !== request.seasonId
      )
        return false;
      if (error instanceof ApiError && [401, 403].includes(error.status)) {
        setAssignmentRecovery(request);
        setAssignmentError(
          "The save is not confirmed. Check the saved assignment before trying again.",
        );
        await fail(error);
        return false;
      }
      setAssignmentRecovery(request);
      setAssignmentError(
        `The save is not confirmed. The roster could not be checked: ${errorText(error).replace(/[.!?]+$/, "")}. Check it before trying again.`,
      );
      setFeedback(null);
      return false;
    }
  };
  const retryAssignmentRead = async () => {
    if (!assignmentRecovery || assignmentRecovery.pending || busy) return false;
    setBusy(true);
    try {
      const saved = await checkAssignment(assignmentRecovery);
      if (saved) closePanel();
      return saved;
    } finally {
      setBusy(false);
    }
  };
  const edit = async (
    tag: string,
    body: Record<string, unknown>,
    success: string,
    onFailure?: (message: string) => void,
  ): Promise<boolean> => {
    if (
      !canRoster ||
      !roster ||
      !seasonId ||
      working ||
      archived ||
      ("assigned_clan_tag" in body && assignmentAttempts.has(seasonId))
    )
      return false;
    const sid = seasonId;
    const assignmentRequest =
      "assigned_clan_tag" in body && body.assigned_clan_tag !== null
        ? beginAssignmentAttempt(sid, [tag], body.assigned_clan_tag as string)
        : null;
    if (assignmentRequest) assignmentAttempts.set(sid, assignmentRequest);
    if ("assigned_clan_tag" in body) {
      setAssignmentError("");
      undoReceipt.current = null;
      setUndoToast(null);
    }
    startSaving(
      roster.accounts.find((account) => account.tag === tag)?.player_name ||
        "Details",
    );
    setBusy(true);
    setFeedback(null);
    try {
      await api(`/seasons/${encoded(sid)}/roster/${encoded(tag)}`, "PATCH", {
        revision: roster.revision,
        ...body,
      });
      assignmentRequest?.settle();
      if (
        assignmentRequest &&
        workspaceMounted.current &&
        activeSeason.current === sid
      )
        assignmentAttempts.delete(sid);
      if (activeSeason.current === sid) {
        const assignment = "assigned_clan_tag" in body;
        const selectionClosed = assignment && removeActedOnSelection([tag]);
        await afterWrite(
          success,
          assignment || "kept" in body,
          assignment
            ? `1 ${body.assigned_clan_tag ? "assigned" : "unplaced"}`
            : undefined,
        );
        if (selectionClosed) setListFocusRequest({ seasonId: sid, mode });
      }
      return true;
    } catch (error) {
      finishSaving(sid);
      assignmentRequest?.settle();
      if (
        assignmentRequest &&
        error instanceof ApiError &&
        [401, 403].includes(error.status) &&
        assignmentAttempts.get(sid) === assignmentRequest
      ) {
        assignmentAttempts.delete(sid);
        if (workspaceMounted.current && activeSeason.current === sid)
          updateAssignmentRecovery(null);
      }
      if (
        assignmentRequest &&
        error instanceof ApiError &&
        error.status === 409
      )
        assignmentRequest.rejected = true;
      if (
        assignmentRequest &&
        error instanceof ApiError &&
        [400, 404, 422].includes(error.status)
      ) {
        if (assignmentAttempts.get(sid) === assignmentRequest)
          assignmentAttempts.delete(sid);
        if (workspaceMounted.current && activeSeason.current === sid) {
          updateAssignmentRecovery(null);
          setAssignmentError(error.message);
          setFeedback(null);
          onFailure?.(error.message);
        }
        return false;
      }
      onFailure?.(
        error instanceof ApiError && error.status === 409
          ? "Changed by someone else. Refresh and try again."
          : errorText(error),
      );
      if (activeSeason.current === sid) {
        if (
          "manual_weight" in body &&
          error instanceof ApiError &&
          error.status === 409
        )
          setFeedback({
            kind: "error",
            text: "Changed by someone else · Refresh",
          });
        else if (
          "assigned_clan_tag" in body &&
          body.assigned_clan_tag !== null
        ) {
          if (error instanceof ApiError && [401, 403].includes(error.status))
            await fail(error);
          else return await checkAssignment(assignmentRequest!, error);
        } else await fail(error);
      }
      return false;
    } finally {
      finishSaving(sid);
      setBusy(false);
    }
  };
  const removeSignup = async (tag: string): Promise<boolean> => {
    if (!canSignups || !roster || !seasonId || working || archived)
      return false;
    const sid = seasonId;
    startSaving("Signup");
    setBusy(true);
    setFeedback(null);
    try {
      await api(
        `/seasons/${encoded(sid)}/staff-signups/${encoded(tag)}`,
        "DELETE",
        { revision: roster.revision },
      );
      if (activeSeason.current === sid) {
        setSelectedTags((tags) => tags.filter((value) => value !== tag));
        setUndoToast(null);
        await afterWrite(
          "Signup removed. Publish again to update the published roster.",
          false,
          "Signup removed. Publish again to update the published roster.",
          true,
          false,
        );
      }
      return true;
    } catch (error) {
      finishSaving(sid);
      if (activeSeason.current === sid) await fail(error);
      return false;
    } finally {
      finishSaving(sid);
      setBusy(false);
    }
  };
  const saveRules = async (clan: RosterClan, rules: ClanRules) => {
    if (!canRoster || !roster || !seasonId || working || archived) return false;
    const sid = seasonId;
    startSaving(clan.name);
    setBusy(true);
    setFeedback(null);
    try {
      await api(
        `/seasons/${encoded(sid)}/lineup/${encoded(clan.tag)}/rules`,
        "PATCH",
        { revision: roster.revision, ...rules },
      );
      if (activeSeason.current === sid)
        await afterWrite(`${clan.name} placement rules saved.`);
      return true;
    } catch (error) {
      finishSaving(sid);
      if (error instanceof ApiError && error.status === 409) {
        if (activeSeason.current === sid) {
          try {
            const latest = await refresh();
            const current = latest?.clans.find((row) => row.tag === clan.tag);
            if (current?.archived)
              throw new ApiError(
                "This clan was archived by another staff member. Review Hosting clans.",
                409,
              );
          } catch (refreshError) {
            if (refreshError instanceof ApiError && refreshError.status === 409)
              throw refreshError;
          }
        }
        throw error;
      }
      if (activeSeason.current === sid) await fail(error);
      throw new Error(errorText(error));
    } finally {
      finishSaving(sid);
      setBusy(false);
    }
  };
  const refreshWeights = async () => {
    if (!canRoster || !roster || !seasonId || working || archived) return;
    const sid = seasonId;
    setBusy(true);
    setFeedback(null);
    try {
      const result = await api<{
        revision: number;
        refreshed: number;
        missing: number;
      }>(`/seasons/${encoded(sid)}/roster/refresh-weights`, "POST", {
        revision: roster.revision,
      });
      if (activeSeason.current === sid)
        await afterWrite(
          `Weight refresh finished: ${result.refreshed} refreshed, ${result.missing} missing.`,
        );
    } catch (error) {
      if (activeSeason.current === sid) {
        try {
          await refresh();
        } catch {
          /* Preserve source error. */
        }
        await fail(error);
      }
    } finally {
      setBusy(false);
    }
  };
  const releaseResult = roster
    ? deriveRosterRelease(roster.accounts, roster.clans, {
        ...releasePreferences,
        pool: viewPool,
      })
    : null;
  const filtered = releaseResult
    ? orderRosterReleaseAccounts(
        releaseResult.matches,
        releasePreferences.sort,
        groupByDiscord,
      )
    : [];
  const progressive = progressiveRosterReleaseAccounts(
    filtered,
    renderCount,
    groupByDiscord,
  );
  const pageAccounts = progressive.visible;
  const loadMoreFocus = useRef<{
    tag: string;
    trigger: HTMLButtonElement;
    season: string;
    filter: string;
  } | null>(null);
  useEffect(() => {
    const request = loadMoreFocus.current;
    if (!request || !pageAccounts.some((row) => row.tag === request.tag))
      return;
    const frame = requestAnimationFrame(() => {
      loadMoreFocus.current = null;
      if (
        request.season !== activeSeason.current ||
        request.filter !== previousFilter.current
      )
        return;
      if (
        document.activeElement === request.trigger ||
        (!request.trigger.isConnected &&
          document.activeElement === document.body)
      )
        document.getElementById(`roster-account-${request.tag}`)?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [renderCount, pageAccounts]);
  const filterKey = JSON.stringify([seasonId, releasePreferences, viewPool]);
  const previousFilter = useRef(filterKey);
  useEffect(() => {
    if (previousFilter.current !== filterKey) {
      setRenderCount(50);
      previousFilter.current = filterKey;
    }
  }, [filterKey]);
  const matchingTags = filtered.map((account) => account.tag);
  useStaffDetailsPage({
    seasonId,
    openDirect: openDetails,
  });
  const navigationTags = mode === "assign" ? matchingTags : detailsOrder;
  const hiddenTags = selectedTags.filter(
    (tag) => !pageAccounts.some((account) => account.tag === tag),
  );
  const hiddenSelection = selectedTags.filter(
    (tag) => !matchingTags.includes(tag),
  ).length;
  const unloadedSelection = hiddenTags.length - hiddenSelection;
  const panelHiddenTags = panelTags.filter(
    (tag) => !pageAccounts.some((account) => account.tag === tag),
  );
  const panelAccounts = panelTags
    .map((tag) => roster?.accounts.find((account) => account.tag === tag))
    .filter((account): account is NonNullable<typeof account> => !!account);
  const toggleSelected = (tag: string) => {
    const next = toggleRosterSelection(selectionRef.current, tag);
    if (next === null) setSelectionNotice("50 is the most per action");
    else {
      applySelection(next);
      setSelectionNotice("");
    }
  };
  const quickSelect = (count: 15 | 30) => {
    const next = quickSelectRosterMatches(filtered, count);
    if (next.length > 0) applySelection(next);
    setSelectionNotice(
      next.length < count
        ? `Only ${next.length} unlocked account${next.length === 1 ? "" : "s"} match${next.length === 1 ? "es" : ""}`
        : "",
    );
  };
  const selectAllMatching = () => {
    const next = addAllRosterMatches(selectionRef.current, filtered);
    if (next === null) setSelectionNotice("50 is the most per action");
    else {
      applySelection(next);
      setSelectionNotice("");
    }
  };
  useEffect(() => {
    setAssignmentError(
      assignmentAttempts.get(seasonId)?.pending
        ? "Assignment save is still running. Wait before checking or trying again."
        : assignmentAttempts.has(seasonId)
          ? "The save is not confirmed. Check the saved assignment before trying again."
          : "",
    );
    updateAssignmentRecovery(assignmentAttempts.get(seasonId) || null);
  }, [seasonId, assignmentAttempts]);
  useEffect(() => {
    if (!assignmentAttempts.has(seasonId)) setAssignmentError("");
  }, [editingTag]);
  const assignSelected = async (
    destination: string | null,
  ): Promise<boolean> => {
    if (
      !canRoster ||
      !roster ||
      !seasonId ||
      working ||
      archived ||
      mutationPending.current ||
      !panelTags.length ||
      assignmentAttempts.has(seasonId) ||
      panelTags.length > 50
    )
      return false;
    const sid = seasonId;
    const requestedTags = [...panelTags];
    const assignmentRequest = beginAssignmentAttempt(
      sid,
      requestedTags,
      destination,
    );
    assignmentAttempts.set(sid, assignmentRequest);
    setAssignmentError("");
    undoReceipt.current = null;
    setUndoToast(null);
    mutationPending.current = true;
    startSaving(
      destination
        ? roster.clans.find((clan) => clan.tag === destination)?.name ||
            "Assign"
        : "Unassign",
    );
    setBusy(true);
    setFeedback(null);
    try {
      await api(`/seasons/${encoded(sid)}/roster/assignments`, "PATCH", {
        revision: roster.revision,
        tags: requestedTags,
        assigned_clan_tag: destination,
        include_locked: true,
      });
      assignmentRequest.settle();
      if (workspaceMounted.current && activeSeason.current === sid)
        assignmentAttempts.delete(sid);
      if (activeSeason.current === sid) {
        const selectionClosed = removeActedOnSelection(requestedTags);
        await afterWrite(
          destination
            ? "Accounts assigned. Placements locked."
            : "Accounts unplaced. Signups kept.",
          true,
          `${requestedTags.length} ${destination ? "assigned" : "unplaced"}`,
        );
        if (selectionClosed) setListFocusRequest({ seasonId: sid, mode });
      }
      return true;
    } catch (cause) {
      finishSaving(sid);
      assignmentRequest.settle();
      if (
        cause instanceof ApiError &&
        [401, 403].includes(cause.status) &&
        assignmentAttempts.get(sid) === assignmentRequest
      ) {
        assignmentAttempts.delete(sid);
        if (workspaceMounted.current && activeSeason.current === sid)
          updateAssignmentRecovery(null);
      }
      if (cause instanceof ApiError && cause.status === 409)
        assignmentRequest.rejected = true;
      if (
        cause instanceof ApiError &&
        [400, 404, 422].includes(cause.status) &&
        assignmentAttempts.get(sid) === assignmentRequest
      )
        assignmentAttempts.delete(sid);
      if (activeSeason.current !== sid) return false;
      if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
        await fail(cause);
        return false;
      }
      if (cause instanceof ApiError && [400, 404, 422].includes(cause.status)) {
        if (assignmentAttempts.get(sid) === assignmentRequest)
          assignmentAttempts.delete(sid);
        updateAssignmentRecovery(null);
        setAssignmentError(cause.message);
        setFeedback(null);
        return false;
      }
      return await checkAssignment(assignmentRequest, cause);
    } finally {
      mutationPending.current = false;
      finishSaving(sid);
      setBusy(false);
    }
  };
  const bulkChangeSignups = async (
    action: Pool | "remove",
    tags: string[],
  ): Promise<boolean> => {
    if (
      !canSignups ||
      !roster ||
      !seasonId ||
      working ||
      archived ||
      !tags.length ||
      tags.length > 50
    )
      return false;
    const available = new Set(roster.accounts.map((account) => account.tag));
    if (tags.some((tag) => !available.has(tag))) {
      setFeedback({
        kind: "error",
        text: "The selection changed. Clear it and select the accounts again.",
      });
      return false;
    }
    const sid = seasonId;
    const requestedTags = [...tags];
    if (action !== "remove") {
      undoReceipt.current = null;
      setUndoToast(null);
    }
    startSaving("Signups");
    setBusy(true);
    setFeedback(null);
    try {
      const result = await api<{ count: number }>(
        `/seasons/${encoded(sid)}/staff-signup-changes`,
        "POST",
        { revision: roster.revision, tags: requestedTags, action },
      );
      if (activeSeason.current === sid) {
        if (action === "remove") setUndoToast(null);
        const fromBulk = selectedTags.length > 0;
        const selectionClosed =
          action !== "remove" && removeActedOnSelection(requestedTags);
        await afterWrite(
          `${countLabel(result.count, "signup")} ${action === "remove" ? "removed" : `changed to ${action === "main" ? "Main" : "Lazy"} CWL`}. Publish again to update the published roster.`,
          false,
          action === "remove"
            ? `${countLabel(result.count, "signup")} removed. Publish again to update the published roster.`
            : `${result.count} switched to ${action === "main" ? "Main" : "Lazy"}${hasPublication ? " · Publish again" : ""}`,
          action === "remove",
          false,
        );
        if (selectionClosed) setListFocusRequest({ seasonId: sid, mode });
        else if (action === "remove" && fromBulk) focusListHeading();
      }
      return true;
    } catch (error) {
      finishSaving(sid);
      if (activeSeason.current === sid) {
        if (error instanceof ApiError && error.status === 409) {
          const fromBulk = selectedTags.length > 0;
          setEditingTag(null);
          await fail(error);
          if (fromBulk) focusListHeading();
        } else {
          await fail(error);
        }
      }
      return false;
    } finally {
      finishSaving(sid);
      setBusy(false);
    }
  };
  const undoPlacement = async () => {
    if (
      !canRoster ||
      !roster ||
      !undoReceipt.current ||
      !seasonId ||
      uiLocked ||
      archived ||
      mutationPending.current
    )
      return;
    const sid = seasonId;
    const detailsTag = editingTag;
    const undoFocus = document.activeElement as HTMLElement | null;
    mutationPending.current = true;
    setUndoToast({
      status: "pending",
      label: placementMessage(undoReceipt.current.label, hasPublication),
    });
    setBusy(true);
    setFeedback(null);
    try {
      await api(`/seasons/${encoded(sid)}/roster/undo`, "POST", {
        revision: roster.revision,
        undo_id: undoReceipt.current.id,
      });
      if (activeSeason.current === sid) {
        undoReceipt.current = null;
        await afterWrite(
          "Last placement change undone.",
          true,
          "Last placement change undone.",
          false,
        );
        if (!editingTag)
          setListFocusRequest({ seasonId: sid, mode, allowSelection: true });
      }
    } catch (error) {
      if (activeSeason.current === sid) {
        if (!(error instanceof ApiError && error.status === 409)) {
          try {
            await refresh();
          } catch {
            /* Keep original error. */
          }
        }
        await fail(error);
        const message =
          error instanceof ApiError && [404, 409].includes(error.status)
            ? "Undo no longer available"
            : "Undo could not be confirmed. Refresh the roster before trying again.";
        if (!(error instanceof ApiError && [401, 403].includes(error.status)))
          setFeedback({ kind: "error", mutation: true, text: message });
      }
    } finally {
      mutationPending.current = false;
      setBusy(false);
      if (detailsTag && activeSeason.current === sid)
        requestAnimationFrame(() => {
          if (assignmentView.current.editingTag !== detailsTag) return;
          const dialog = detailsDialog.current;
          if (!dialog?.isConnected || !dialog.open) return;
          const target =
            undoFocus?.isConnected && dialog?.contains(undoFocus)
              ? undoFocus
              : dialog?.querySelector<HTMLElement>("button:not(:disabled)");
          target?.focus({ preventScroll: true });
        });
    }
  };
  const missingWeightByPool = releaseResult?.globalMissingWeightByPool ?? {
    main: 0,
    lazy: 0,
  };
  const missingWeightName = [
    "Missing weights",
    ...(missingWeightByPool.lazy ? [`Lazy ${missingWeightByPool.lazy}`] : []),
    ...(missingWeightByPool.main ? [`Main ${missingWeightByPool.main}`] : []),
  ].join(", ");
  const missingWeightLabel = (
    <span
      aria-label={missingWeightName}
      style={{ fontVariantNumeric: "tabular-nums" }}
    >
      Missing weights
      {missingWeightByPool.lazy > 0 && (
        <>
          {" "}
          ·{" "}
          <strong style={{ color: "var(--roster-text)" }}>
            Lazy {missingWeightByPool.lazy}
          </strong>
        </>
      )}
      {missingWeightByPool.main > 0 && (
        <span style={{ color: "var(--roster-text-muted)" }}>
          {" "}
          · Main {missingWeightByPool.main}
        </span>
      )}
    </span>
  );

  const clanName = (tag: string | null) =>
    roster?.clans.find((clan) => clan.tag === tag)?.name || tag || "Unplaced";

  useEffect(() => closeRosterActionMenus(), [seasonId, poolFilter, mode]);

  const refreshRoster = () => {
    mayLeaveEditor(() => {
      void refresh().catch((error) =>
        setFeedback({ kind: "error", text: errorText(error) }),
      );
    });
  };
  const refreshUpdatedAt = useRefreshTime(
    loading,
    !!roster,
    feedback?.kind === "error" ? feedback.text : "",
  );
  const rosterPoolControl = (
    <CwlPoolTabs
      compactLabels
      value={poolFilter}
      disabled={uiLocked && !working}
      onChange={(pool) =>
        mayLeaveEditor(() => {
          setPoolFilter(pool);
          closePanel();
          setEditingTag(null);
        })
      }
    />
  );
  const signupToolbarTarget = (
    <div className="roster-toolbar-signup" ref={setSignupActionTarget} />
  );
  const mutationError = feedback?.kind === "error" && feedback.mutation;
  const visibleResult = useMemo(
    () =>
      saving?.season === seasonId
        ? saving
        : feedback?.kind === "error" && feedback.mutation
          ? { status: "error" as const, message: feedback.text }
          : undoToast,
    [saving, seasonId, feedback, undoToast],
  );
  const globalUndoResult =
    visibleResult &&
    !panel &&
    !editingTag &&
    !rulesPanelOpen &&
    (canRoster || canSignups) ? (
      <RosterUndoToast
        state={visibleResult}
        announce={announcedUndoToast.current !== visibleResult}
        onAnnounced={() => {
          announcedUndoToast.current = visibleResult;
        }}
        allowUndo={canRoster && !mutationError}
        disabled={working}
        bottomOffset={selectedTags.length ? barHeight + 24 : 16}
        onDismiss={() => {
          setUndoToast(null);
          if (mutationError) setFeedback(null);
          focusListHeading();
        }}
        onUndo={() => void undoPlacement()}
      />
    ) : null;
  return (
    <div
      className={`roster-workspace roster-ui page-wide${mode === "assign" ? " roster-workspace-assign" : ""}`}
      onFocusCapture={(event) => {
        if (
          event.target instanceof HTMLInputElement ||
          event.target instanceof HTMLTextAreaElement
        ) {
          lastEditFocus.current = event.target;
          onEditFocus?.(event.target);
        }
      }}
    >
      {roster && panel === "assign" && (
        <RosterAssignPanel
          roster={roster}
          selectedAccounts={panelAccounts}
          hiddenTags={panelHiddenTags}
          busy={working}
          saving={saving?.season === seasonId}
          savingFeedback
          trigger={panelTrigger}
          error={assignmentError}
          recoveryRequired={assignmentRecovery !== null}
          onRefresh={
            assignmentRecovery?.pending
              ? undefined
              : async () => {
                  await retryAssignmentRead();
                }
          }
          onClose={closePanel}
          onAssign={assignSelected}
          onKeepPool={(pool) => {
            const kept = panelAccounts
              .filter((account) => account.pool === pool)
              .map((account) => account.tag);
            applySelection(kept);
            setPanelTagsOverride(kept);
            setSelectionNotice("");
          }}
        />
      )}
      {roster && panel === "signup" && (
        <RosterSignupPanel
          accounts={panelAccounts}
          clans={roster.clans}
          hiddenTags={panelHiddenTags}
          busy={working}
          error={feedback?.kind === "error" ? feedback.text : undefined}
          trigger={panelTrigger}
          onClose={closePanel}
          onApply={bulkChangeSignups}
          onReviewChange={setSignupReviewOpen}
        />
      )}
      {(panel === "balance" || panel === "auto") && roster && (
        <RosterBalance
          roster={roster}
          seasonId={seasonId}
          tags={selectedTags}
          hiddenTags={
            panel === "auto"
              ? roster.accounts
                  .filter(
                    (account) =>
                      !pageAccounts.some(
                        (visible) => visible.tag === account.tag,
                      ),
                  )
                  .map((account) => account.tag)
              : hiddenTags
          }
          trigger={panelTrigger}
          automatic={panel === "auto"}
          pool={viewPool}
          onClose={closePanel}
          onBusy={setBusy}
          onPermissionError={(error) => void fail(error)}
          onSaved={async (actedOnTags) => {
            const selectionClosed = removeActedOnSelection(actedOnTags);
            await afterWrite(
              "Placements applied. Signups unchanged.",
              true,
              panel === "auto"
                ? "Placements applied. Signups unchanged."
                : undefined,
            );
            if (selectionClosed) setListFocusRequest({ seasonId, mode });
          }}
        />
      )}
      {mode !== "assign" && globalUndoResult}
      {mode === "assign" && !archived && (
        <RosterSelectionBar
          selectedCount={selectedTags.length}
          hiddenCount={hiddenSelection}
          unloadedCount={unloadedSelection}
          busy={working}
          canRoster={canRoster}
          canSignups={canSignups}
          hidden={!!panel || !!editingTag || filterOpen || sortOpen}
          onAssign={(trigger) => openPanel("assign", trigger)}
          onBalance={(trigger) => openPanel("balance", trigger)}
          onSignup={(trigger) => openPanel("signup", trigger)}
          onClear={() => {
            applySelection([]);
            setSelectionNotice("");
          }}
          onHeight={setBarHeight}
        />
      )}
      {pendingLeave && (
        <ConfirmDialog
          key={pendingLeave.working ? "working" : "dirty"}
          heading={
            pendingLeave.working ? "Save in progress" : "Unsaved changes"
          }
          text={
            pendingLeave.working
              ? "Wait for the save to finish."
              : onlyWeightsDirty
                ? `You have ${weightsDirtyCount} unsaved weight${weightsDirtyCount === 1 ? "" : "s"}.`
                : "You have unsaved roster changes."
          }
          confirmLabel={pendingLeave.working ? "OK" : "Discard"}
          cancelLabel="Keep editing"
          hideCancel={pendingLeave.working}
          cancelOnBackdrop
          returnFocus={() => lastEditFocus.current}
          danger={!pendingLeave.working}
          onCancel={() => setPendingLeave(null)}
          onConfirm={() => {
            const { action, working: wasWorking } = pendingLeave;
            setPendingLeave(null);
            if (wasWorking) return;
            if (working) {
              setPendingLeave({ action: () => {}, working: true });
              return;
            }
            setWeightsDirtyCount(0);
            setWeightsDirty(false);
            setRulesDirty(false);
            setPlayerDirty(false);
            setSignupDirty(false);
            setSelectedTags([]);
            setEditingTag(null);
            closePanel();
            setDiscardToken((value) => value + 1);
            action();
          }}
        />
      )}
      <RosterHeader
        steps={steps}
        onSignupActionsTarget={setHeaderActionsTarget}
        headerShowAction={headerShowAction}
        refreshBusy={loading}
        refreshUpdatedAt={refreshUpdatedAt}
        refreshError={
          feedback?.kind === "error" && !roster ? feedback.text : ""
        }
        seasonId={seasonId}
        seasons={seasons}
        roster={roster}
        onPublication={(draft) => {
          setHasPublication(!!draft.published);
          onPublication?.(draft);
        }}
        pool={viewPool}
        canRoster={canRoster}
        canSignups={canSignups}
        canPublish={canPublish}
        uiLocked={uiLocked}
        navigationDisabled={uiLocked && !working}
        archived={!!archived}
        refreshKey={refreshEpoch}
        onSeasonChange={(value) => {
          mayLeaveEditor(() => {
            applySelection([]);
            setSelectionNotice("");
            onSeasonChange(value);
          });
        }}
        onRefresh={refreshRoster}
        onAutoPlace={(trigger) => {
          if (mode !== "assign") {
            changeView("assign", () => {
              setReleasePreferences((current) => ({
                ...current,
                pool: viewPool,
              }));
              openPanel("auto", trigger);
            });
          } else {
            openPanel("auto", trigger);
          }
        }}
        onFillSignupSpot={(item) => {
          if (!canRoster || (uiLocked && !working)) return false;
          if (working) {
            requestLeave(() => {});
            return false;
          }
          changeView("compare", () => {
            const pool = item.from_pool === "lazy" ? "lazy" : "main";
            try {
              if (item.assigned_clan_tag) {
                const key = `wu-compare-clans:${seasonId}:${pool}`;
                const available = sortClans(
                  assignmentOptions(
                    roster?.clans ?? [],
                    undefined,
                    roster?.clan_eligibility_unavailable,
                  ).filter((clan) => clan.pool === pool),
                  "name",
                ).map((clan) => clan.tag);
                const saved: unknown = JSON.parse(
                  localStorage.getItem(key) || "null",
                );
                const existing = comparisonOrder(saved, available);
                localStorage.setItem(
                  key,
                  JSON.stringify(
                    comparisonOrder(
                      [item.assigned_clan_tag, ...existing],
                      available,
                    ),
                  ),
                );
              }
            } catch {}
            setPoolFilter(pool);
            setSelectedTags([]);
            setCompareJump((value) => value + 1);
          });
          return true;
        }}
        onSignupDetails={(tag) => {
          if (uiLocked && !working) return false;
          if (working) {
            requestLeave(() => {});
            return false;
          }
          requestSignupNavigation(() => {
            setSelectedTags([]);
            setFeedback(null);
            openDetails(tag);
          });
          return true;
        }}
        onFinalize={onReviewPublication}
        onComparePool={(pool) =>
          changeView("compare", () => setPoolFilter(pool))
        }
        onCapacitySettings={(tag) => {
          if (uiLocked && !working) return;
          const clan = roster?.clans.find((item) => item.tag === tag);
          if (!clan) return;
          changeView("rules", () => {
            setPoolFilter(clan.pool || "main");
            setFocusClanTag(tag);
            setFocusClanRequest((value) => value + 1);
          });
        }}
        signupAttention={signupAttention}
        signupControls={
          season &&
          (canSignups || canSettings) && (
            <StaffSignupControls
              headerActionsTarget={headerActionsTarget}
              onHeaderShowActionChange={setHeaderShowAction}
              compactHeader
              savingFeedback
              primaryAction={mode === "assign"}
              addTarget={signupActionTarget}
              onAttentionChange={setSignupAttention}
              key={`${seasonId}:${discardToken}`}
              disabled={
                busy ||
                selectedTags.length > 0 ||
                !!editingTag ||
                rulesDirty ||
                weightsDirty
              }
              onOpenChange={setSignupOpen}
              season={season}
              onChanged={async () => {
                await refresh();
                await onSeasonRefresh?.();
              }}
              onDirty={setSignupDirty}
              onBusy={setSignupBusy}
            />
          )
        }
        onAccessError={(error) => void fail(error)}
      />
      {!seasonId && (
        <EmptyState
          title="No season selected"
          line="Select a season to build its CWL roster."
        />
      )}
      {declarations.cycleMissing && (
        <p className="notice error" role="alert">
          Missed declarations unavailable · Season month unavailable.
        </p>
      )}
      {declarations.failed && (
        <p className="notice error" role="alert">
          Missed declarations unavailable ·{" "}
          <button type="button" onClick={declarations.retry}>
            Retry
          </button>
        </p>
      )}
      {feedback && !panel && !editingTag && !mutationError && (
        <div
          className={`notice ${feedback.kind}`}
          role={feedback.kind === "error" ? "alert" : "status"}
        >
          {feedback.text}
          {feedback.kind === "error" && !roster && (
            <Button
              disabled={loading}
              onClick={() => {
                setLoading(true);
                void refresh()
                  .then(() => setFeedback(null))
                  .catch((error) =>
                    setFeedback({ kind: "error", text: errorText(error) }),
                  )
                  .finally(() => setLoading(false));
              }}
            >
              Retry loading roster
            </Button>
          )}
          <Button
            aria-label="Dismiss message"
            onClick={() => setFeedback(null)}
          >
            ×
          </Button>
        </div>
      )}
      {loading && <p role="status">Loading roster…</p>}
      {metadataNotice && <p role="status">{metadataNotice}</p>}
      {roster && (
        <>
          <div className="roster-workspace-navigation">
            {canRoster && (
              <SectionTabs
                id="roster-workspace-views"
                className="roster-workflow-nav section-tabs--flow"
                label="Roster workspace views"
                items={(
                  [
                    { id: "assign", label: "Accounts & signups" },
                    { id: "compare", label: "Compare clans" },
                    { id: "rules", label: "Hosting clans" },
                    {
                      id: "weights",
                      label: missingWeightLabel,
                    },
                  ] as const
                ).map((item) => {
                  return {
                    id: item.id,
                    label: (
                      <span
                        className="roster-tab-label"
                        style={{ fontVariantNumeric: "tabular-nums" }}
                        aria-label={
                          item.id === "weights"
                            ? missingWeightName
                            : String(item.label)
                        }
                        data-short={
                          {
                            assign: "Accounts",
                            compare: "Compare",
                            rules: "Hosting",
                            weights: "Weights",
                          }[item.id]
                        }
                      >
                        <span aria-hidden="true">{item.label}</span>
                      </span>
                    ),
                  };
                })}
                value={mode}
                onChange={(next) => {
                  if (next === mode) return;
                  changeView(next, () => setSelectedTags([]), true);
                }}
                disabled={uiLocked && !working}
                revealSelection
              />
            )}
          </div>
          <SectionTabPanel
            id="roster-workspace-views"
            className="roster-workspace-tab-panel"
            value={mode}
            enabled={canRoster}
          >
            {canRoster && mode === "weights" && (
              <WeightQueue
                toolbarActions={signupToolbarTarget}
                onOrderChange={setDetailsOrder}
                onDirty={setWeightsDirty}
                onDirtyCount={setWeightsDirtyCount}
                resetToken={discardToken}
                onEdit={(tag) => {
                  setFeedback(null);
                  requestDetailsNavigation(() => openDetails(tag));
                }}
                key={`weights:${seasonId}`}
                accounts={roster.accounts}
                clans={roster.clans}
                metadataUpdating={roster.metadata_updating}
                busy={busy}
                onRefresh={() => void refreshWeights()}
                archived={!!archived}
                onSave={async (tag, weight) => {
                  let failure = "";
                  const saved = await edit(
                    tag,
                    {
                      manual_weight: weight,
                      weight_revision:
                        roster.accounts.find((account) => account.tag === tag)
                          ?.weight_revision ?? 0,
                    },
                    "Manual weight saved. Existing placement preserved.",
                    (message) => {
                      failure = message;
                    },
                  );
                  return saved || failure || false;
                }}
              />
            )}
            {canRoster && mode === "rules" && (
              <ClanSettings
                season={season || null}
                memberMonth={
                  seasons.find((item) => item.id === memberSeasonId)
                    ?.cwl_month || null
                }
                remindersWritable={remindersWritable}
                seasonId={seasonId}
                hostingAttempts={hostingAttempts}
                toolbarScope={rosterPoolControl}
                toolbarActions={signupToolbarTarget}
                key={`rules:${seasonId}:${discardToken}`}
                focusClanTag={focusClanTag}
                focusClanRequest={focusClanRequest}
                onFocusHandled={() => setFocusClanTag(null)}
                onHostingChanged={async () => {
                  const snapshot = await refresh();
                  if (!snapshot)
                    throw new Error(
                      "Saved, but the roster could not refresh. Refresh before making more changes.",
                    );
                  return snapshot;
                }}
                notice={hostingNotice}
                onNotice={(text) => {
                  setFeedback(null);
                  setHostingNotice(text);
                }}
                onHostingBusy={setHostingBusy}
                onFamily={onFamilyClans}
                clans={roster.clans}
                eligibilityUnavailable={roster.clan_eligibility_unavailable}
                accounts={roster.accounts}
                pool={poolFilter}
                busy={busy || hostingBusy}
                saving={saving?.season === seasonId}
                onEditorOpenChange={setRulesPanelOpen}
                archived={!!archived}
                onPoolChange={setPoolFilter}
                onDirty={setRulesDirty}
                onLeave={mayLeaveEditor}
                onSave={saveRules}
              />
            )}
            {editingTag &&
              roster.accounts.some((a) => a.tag === editingTag) && (
                <RosterPlayerDialog
                  dialogRef={detailsDialog}
                  returnFocus={() => {
                    const opener = document.getElementById(
                      `roster-account-${editingTag}`,
                    );
                    if (
                      detailsOpener.current?.isConnected &&
                      !detailsOpener.current.closest("[hidden], [inert]")
                    )
                      return detailsOpener.current;
                    return opener?.matches("button, [tabindex]")
                      ? opener
                      : (listHeading.current ??
                          document.querySelector<HTMLElement>(
                            "[data-roster-heading]",
                          ));
                  }}
                  declarationMisses={declarations.accounts[editingTag]}
                  seasonId={seasonId}
                  onFillerChanged={async (saved) => {
                    if (saved) await afterWrite("Filler mark saved.");
                    else
                      await fail(
                        new ApiError(
                          "Your roster access changed. Refresh after access is restored.",
                          403,
                        ),
                      );
                  }}
                  onClanWeights={onClanWeights}
                  rosterUi
                  onDirty={setPlayerDirty}
                  backLabel={detailsBackLabel}
                  key={`details:${seasonId}`}
                  previous={
                    navigationTags.indexOf(editingTag) > 0
                      ? () =>
                          setEditingTag(
                            navigationTags[
                              navigationTags.indexOf(editingTag) - 1
                            ],
                          )
                      : undefined
                  }
                  next={
                    navigationTags.indexOf(editingTag) >= 0 &&
                    navigationTags.indexOf(editingTag) <
                      navigationTags.length - 1
                      ? () =>
                          setEditingTag(
                            navigationTags[
                              navigationTags.indexOf(editingTag) + 1
                            ],
                          )
                      : undefined
                  }
                  account={roster.accounts.find((a) => a.tag === editingTag)!}
                  clans={roster.clans}
                  roster={roster}
                  locations={comparisonMemory.records}
                  undo={
                    visibleResult &&
                    visibleResult.status !== "error" && (
                      <RosterUndoToast
                        state={visibleResult}
                        announce={announcedUndoToast.current !== visibleResult}
                        onAnnounced={() => {
                          announcedUndoToast.current = visibleResult;
                        }}
                        allowUndo={canRoster}
                        disabled={working}
                        onUndo={() => void undoPlacement()}
                        onDismiss={() => {
                          setUndoToast(null);
                          detailsDialog.current
                            ?.querySelector<HTMLElement>(
                              ".details-player-heading h2",
                            )
                            ?.focus();
                        }}
                      />
                    )
                  }
                  busy={busy}
                  saving={saving?.season === seasonId}
                  savingFeedback
                  error={
                    assignmentError ||
                    (feedback?.kind === "error" ? feedback.text : undefined)
                  }
                  assignmentRecoveryRequired={assignmentRecovery !== null}
                  onCheckAssignment={
                    assignmentRecovery?.pending
                      ? undefined
                      : retryAssignmentRead
                  }
                  onClose={() => {
                    if (!busy) setEditingTag(null);
                  }}
                  onReload={async () => {
                    await refresh();
                    setFeedback(null);
                  }}
                  onSave={(body) => edit(editingTag, body, "Account updated.")}
                  onRemove={() => removeSignup(editingTag)}
                  archived={archived}
                  onPoolChange={(pool) => bulkChangeSignups(pool, [editingTag])}
                />
              )}
            {canRoster && mode === "compare" && (
              <CompareClans
                toolbarScope={rosterPoolControl}
                toolbarActions={signupToolbarTarget}
                onOrderChange={setDetailsOrder}
                memory={comparisonMemory}
                refreshKey={refreshEpoch}
                key={`compare:${seasonId}:${compareJump}`}
                pool={poolFilter}
                seasonId={seasonId}
                roster={roster}
                busy={busy}
                onEdit={(tag) => {
                  setFeedback(null);
                  requestDetailsNavigation(() => openDetails(tag));
                }}
              />
            )}
            {mode === "assign" && (
              <>
                <RosterFilters
                  poolControl={
                    <SectionTabs
                      mode="segmented"
                      className="roster-list-pool-tabs workflow-tabs section-tabs--flow"
                      label="CWL account pool"
                      items={(["all", "main", "lazy"] as const).map((pool) => {
                        return {
                          id: pool,
                          label: (
                            <>
                              {pool === "all"
                                ? "All"
                                : pool === "main"
                                  ? "Main"
                                  : "Lazy"}
                              <span className="roster-pool-label-extra">
                                {" "}
                                {pool === "all" ? "accounts" : "CWL"}
                              </span>
                            </>
                          ),
                        };
                      })}
                      value={releasePreferences.pool}
                      onChange={(pool) => {
                        setReleasePreferences((current) => ({
                          ...current,
                          pool,
                        }));
                      }}
                      disabled={uiLocked}
                      revealSelection
                    />
                  }
                  onOpenChange={setFilterOpen}
                  roster={roster}
                  value={releasePreferences}
                  disabled={uiLocked}
                  onChange={(next) =>
                    setReleasePreferences((current) => ({
                      ...current,
                      ...next,
                    }))
                  }
                  sortControl={
                    <SortTrigger
                      ref={sortTrigger}
                      disabled={uiLocked || !!editingTag}
                      label={sortLabel}
                      grouped={groupByDiscord}
                      aria-expanded={sortOpen}
                      onClick={(event) => {
                        setSortPanelTrigger(event.currentTarget);
                        setSortOpen(true);
                      }}
                    />
                  }
                >
                  {sortOpen && (
                    <ActionPanel
                      title="Sort accounts"
                      trigger={sortPanelTrigger || sortTrigger.current}
                      className="roster-ui"
                      onClose={() => setSortOpen(false)}
                    >
                      <div className="roster-sort-options">
                        {rosterSortOptions.map(([value, label]) => (
                          <Button
                            key={value}
                            aria-pressed={releasePreferences.sort === value}
                            onClick={() => {
                              setReleasePreferences((current) => ({
                                ...current,
                                sort: value as RosterReleasePreferences["sort"],
                              }));
                              setSortOpen(false);
                            }}
                          >
                            {label}
                          </Button>
                        ))}
                        <label className="roster-group-toggle">
                          <input
                            type="checkbox"
                            checked={groupByDiscord}
                            disabled={uiLocked || !!editingTag}
                            onChange={(event) =>
                              setReleasePreferences((current) => ({
                                ...current,
                                grouped: event.target.checked,
                              }))
                            }
                          />
                          Group by Discord user
                        </label>
                      </div>
                    </ActionPanel>
                  )}
                  <div
                    className="roster-toolbar-signup"
                    ref={setSignupActionTarget}
                  />
                </RosterFilters>
                <div className="roster-clan-strip">
                  <RosterClanChips
                    key={seasonId}
                    roster={roster}
                    pool={viewPool}
                    selectedTags={releasePreferences.assignedClanTags}
                    disabled={uiLocked}
                    onSelect={(tag) =>
                      setReleasePreferences((current) => ({
                        ...current,
                        assignedClanTags: current.assignedClanTags.includes(tag)
                          ? current.assignedClanTags.filter(
                              (item) => item !== tag,
                            )
                          : [...current.assignedClanTags, tag],
                      }))
                    }
                  />
                </div>
                <div
                  className="roster-list-heading"
                  ref={listHeading}
                  tabIndex={-1}
                >
                  <div
                    className="roster-quick-select"
                    aria-label="Quick account selection"
                  >
                    <ActionMenu
                      name="Select accounts"
                      label="Select"
                      triggerIcon={ChevronDown}
                      items={[
                        ...([15, 30] as const).map((count) => ({
                          id: `select-${count}`,
                          label: `Select ${count}`,
                          disabled:
                            uiLocked ||
                            archived ||
                            (!canRoster && !canSignups) ||
                            !matchingTags.length,
                          onAction: () => quickSelect(count),
                        })),
                        ...(matchingTags.length > 0 && matchingTags.length <= 50
                          ? [
                              {
                                id: "select-all",
                                label: `All ${matchingTags.length}`,
                                disabled:
                                  uiLocked ||
                                  archived ||
                                  (!canRoster && !canSignups),
                                onAction: selectAllMatching,
                              },
                            ]
                          : []),
                        ...(selectedTags.length > 0
                          ? [
                              {
                                id: "clear",
                                label: "Clear selection",
                                disabled: uiLocked || archived,
                                separatorBefore: true,
                                onAction: () => {
                                  applySelection([]);
                                  setSelectionNotice("");
                                },
                              },
                            ]
                          : []),
                      ]}
                    />
                  </div>
                  <span className="roster-list-count">
                    <span className="roster-list-count-text">
                      <RosterListCount
                        matching={filtered.length}
                        selected={selectedTags.length}
                      />
                      <span className="roster-count-sort">
                        {" · "}
                        <button
                          type="button"
                          aria-label={sortTriggerLabel(
                            sortLabel,
                            groupByDiscord,
                          )}
                          aria-expanded={sortOpen}
                          disabled={uiLocked || !!editingTag}
                          onClick={(event) => {
                            setSortPanelTrigger(event.currentTarget);
                            setSortOpen(true);
                          }}
                        >
                          {rosterSortShortLabels[releasePreferences.sort]}
                          {groupByDiscord ? " · Grouped" : ""}
                        </button>
                      </span>
                    </span>
                    {roster.metadata_updating && (
                      <span className="roster-list-updating" role="status">
                        Updating live clan details…
                      </span>
                    )}
                  </span>
                </div>
                {globalUndoResult}
                <div
                  className="roster-account-column-titles"
                  aria-hidden="true"
                >
                  <span>Account</span>
                  <span>Pool</span>
                  <span>Assigned clan</span>
                  <span>Current clan</span>
                  <span>Weight</span>
                </div>
                {selectionNotice && (
                  <p className="roster-selection-hint" role="status">
                    {selectionNotice}
                  </p>
                )}
                {groupByDiscord && groupNamesError && (
                  <p role="status">
                    Discord profiles could not be loaded. Accounts remain
                    grouped by Discord ID.
                    <Button
                      type="button"
                      onClick={() => setGroupNamesRetry((value) => value + 1)}
                    >
                      Retry profiles
                    </Button>
                  </p>
                )}
                {filtered.length ? (
                  <div className="roster-account-list">
                    {pageAccounts.map((account, index) => (
                      <Fragment key={account.tag}>
                        {groupByDiscord &&
                          (index === 0 ||
                            rosterMemberKey(pageAccounts[index - 1]) !==
                              rosterMemberKey(account)) && (
                            <header className="roster-member-heading">
                              <DiscordIdentity
                                userId={account.user_id}
                                resolvedMember={
                                  groupMembers[account.user_id] || null
                                }
                                resolving={groupNamesLoading}
                              />
                              <small>
                                {
                                  pageAccounts.filter(
                                    (item) =>
                                      rosterMemberKey(item) ===
                                      rosterMemberKey(account),
                                  ).length
                                }{" "}
                                accounts shown
                              </small>
                            </header>
                          )}
                        <RosterAccountCard
                          declarationMisses={declarations.accounts[account.tag]}
                          now={now}
                          account={account}
                          assignedClanName={clanName(account.assigned_clan_tag)}
                          showPool={viewPool === "all"}
                          selected={selectedTags.includes(account.tag)}
                          selectionMode={selectedTags.length > 0}
                          disabled={uiLocked}
                          canRoster={canRoster}
                          canSignups={canSignups}
                          archived={!!archived}
                          onToggle={() => toggleSelected(account.tag)}
                          onDetails={() => {
                            setFeedback(null);
                            requestDetailsNavigation(() =>
                              openDetails(account.tag),
                            );
                          }}
                          onAssign={(trigger) =>
                            openPanel("assign", trigger, [account.tag])
                          }
                          onSignup={(trigger) =>
                            openPanel("signup", trigger, [account.tag])
                          }
                        />
                      </Fragment>
                    ))}
                  </div>
                ) : (
                  <EmptyState
                    title="No matching accounts"
                    line="Change the filters to see other accounts."
                  />
                )}
                <div className="roster-load-more" aria-live="polite">
                  <span>
                    Showing {pageAccounts.length} of {filtered.length} matching
                    accounts
                  </span>
                  {progressive.hasMore && (
                    <Button
                      disabled={uiLocked}
                      onClick={(event) => {
                        const next = filtered[pageAccounts.length];
                        if (next)
                          loadMoreFocus.current = {
                            tag: next.tag,
                            trigger: event.currentTarget,
                            season: seasonId,
                            filter: filterKey,
                          };
                        setRenderCount(progressive.nextCount);
                      }}
                    >
                      Load more
                    </Button>
                  )}
                </div>
              </>
            )}
          </SectionTabPanel>
        </>
      )}
      {canPublish && mode === "assign" && roster && (
        <div className="roster-finalize-cue">
          <CwlNextLink
            label="Finalize roster"
            route={{ view: "publication", season: seasonId, step: "review" }}
            disabled={uiLocked}
            onNext={onReviewPublication}
          />
          {roster.accounts.some((account) => !account.assigned_clan_tag) && (
            <span>
              {
                roster.accounts.filter((account) => !account.assigned_clan_tag)
                  .length
              }{" "}
              unplaced
            </span>
          )}
        </div>
      )}
      <div
        className="roster-selection-spacer"
        style={{
          height: mode === "assign" && selectedTags.length ? barHeight + 24 : 0,
        }}
        aria-hidden="true"
      />
      {mode === "assign" && (
        <RosterBackToTop
          blocked={
            !!panel ||
            !!editingTag ||
            filterOpen ||
            sortOpen ||
            signupOpen ||
            signupReviewOpen ||
            !!pendingLeave ||
            !!undoToast
          }
          selectionBarHeight={!archived && selectedTags.length ? barHeight : 0}
        />
      )}
    </div>
  );
}
