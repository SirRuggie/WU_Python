import { formatNumber } from "./format";
import { countLabel } from "./countLabel";
import RefreshControl, { type RefreshControlProps } from "./RefreshControl";
import EmptyState from "./EmptyState";
import LoadError from "./LoadError";
import SectionTabs from "./SectionTabs";
import ActionPanel from "./ActionPanel";
import ListToolbar from "./rosterUi/ListToolbar";
import FiltersTrigger from "./rosterUi/FiltersTrigger";
import useConfirmDialog from "./useConfirmDialog";
import CwlNextLink from "./CwlNextLink";
import useFillerMarkQueue from "./useFillerMarkQueue";
import { api } from "./api";
import RosterUndoToast from "./RosterUndoToast";
import type { FillerSaveResult } from "./RosterFillerCheckbox";
import { useDashboardPermission } from "./DashboardPermissions";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import useDeclarationData from "./useDeclarationData";
import { declarationSnapshot } from "./declarationData";
import {
  declarationGroups,
  validDeclarationExtraMembers,
} from "./declarationGroups";
import DeclarationClan from "./DeclarationClan";
import DeclarationPingPanel, {
  type PingAttention,
} from "./DeclarationPingPanel";
import useDeclarationExtras from "./useDeclarationExtras";
import DeclarationExtras, { declarationExtraRows } from "./DeclarationExtras";
import useStaffDetailsPage from "./useStaffDetailsPage";
import { useCwlPool } from "./CwlPoolTabs";
import { hiddenPublicationStatus } from "./publicationStatus";
import AppliedFilters from "./rosterUi/AppliedFilters";
import {
  declarationSearchCount,
  clanMatchesSearch,
  playerMatchesSearch,
} from "./declarationSearch";
import { Button, Input, Chip } from "./rosterUi/primitives";
import "./ArrivalCheck.css";

export default function ArrivalCheck({
  seasonId,
  onFinalize,
  onResults,
  onDirty = () => {},
  onWorking = () => {},
  onRefreshControl,
  onComplete,
}: {
  seasonId: string;
  onRefreshControl?: (control: RefreshControlProps | null) => void;
  onComplete?: (complete: boolean) => void;
  onFinalize?: () => void;
  onResults?: () => void;
  onDirty?: (dirty: boolean) => void;
  onWorking?: (working: boolean) => void;
}) {
  const canMarkRosterFiller = useDashboardPermission("cwl_roster");
  const pingDirty = useRef(false);
  const pingWorking = useRef(false);
  const {
    data,
    error,
    refresh,
    records,
    now,
    checkedAt,
    checking,
    refreshResult,
  } = useDeclarationData(seasonId);
  const fillerQueue = useFillerMarkQueue(seasonId);
  const absenceQueue = useFillerMarkQueue(seasonId, "declaration-absence");
  const fillerWorking = fillerQueue.working || absenceQueue.working;
  const [absenceMarks, setAbsenceMarks] = useState<
    Record<string, FillerSaveResult>
  >({});
  const [absenceUndo, setAbsenceUndo] = useState<
    (FillerSaveResult & { seasonId: string }) | null
  >(null);
  const undoPending = useRef(false);
  const [localMarks, setLocalMarks] = useState<
    Record<string, FillerSaveResult>
  >({});
  const [markUndo, setMarkUndo] = useState<FillerSaveResult | null>(null);
  const [undoBusy, setUndoBusy] = useState(false);
  const [undoError, setUndoError] = useState("");
  const [explicitRefreshing, setExplicitRefreshing] = useState(false);
  const [pool, setPool] = useCwlPool();
  const { confirm, dialog: confirmation } = useConfirmDialog(seasonId);
  const [pingAttention, setPingAttention] = useState<PingAttention | null>(
    null,
  );
  const [search, setSearch] = useState("");
  const searchSnapshot = useRef<{
    expanded: string[];
    activeClan: string;
    scroll: number;
  } | null>(null);
  const [expanded, setExpanded] = useState<string[]>([]);
  const [activeClan, setActiveClan] = useState("");
  const [onlyExtras, setOnlyExtras] = useState(false);
  const [onlyNotReady, setOnlyNotReady] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [filtersTrigger, setFiltersTrigger] = useState<HTMLElement | null>(
    null,
  );
  const root = useRef<HTMLElement>(null);
  const directTag = useRef(new URLSearchParams(location.search).get("account"));
  const published =
    !!data?.publication.published &&
    data.arrival.source === "published" &&
    data.arrival.publication_available;
  function waitForMarkSaves(signal: AbortSignal) {
    return new Promise<void>((resolve, reject) => {
      const queues = [fillerQueue, absenceQueue];
      const unsubscribe: (() => void)[] = [];
      const finish = () => {
        unsubscribe.forEach((stop) => stop());
        signal.removeEventListener("abort", aborted);
      };
      const aborted = () => {
        finish();
        reject(new DOMException("Read canceled", "AbortError"));
      };
      const check = () => {
        if (signal.aborted) aborted();
        else if (queues.every((queue) => !queue.working)) {
          finish();
          resolve();
        }
      };
      unsubscribe.push(...queues.map((queue) => queue.subscribe(check)));
      signal.addEventListener("abort", aborted, { once: true });
      check();
    });
  }
  const extras = useDeclarationExtras(
    seasonId,
    data?.arrival.source || "published",
    data?.arrival.source === "published"
      ? data.arrival.version
      : (data?.roster.revision ?? null),
    !!data && published,
    waitForMarkSaves,
  );
  const context = useMemo(
    () =>
      data && published
        ? {
            roster: {
              ...declarationSnapshot(data),
              revision: Math.max(
                data.roster.revision,
                ...Object.values(localMarks).map((m) => m.revision),
              ),
              accounts: declarationSnapshot(data).accounts.map((a) => {
                const mark = localMarks[a.tag];
                const absence = absenceMarks[`${seasonId}:${a.tag}`];
                const current =
                  absence &&
                  (absence.mark_revision ?? -1) >= (a.didnt_join_revision ?? 0)
                    ? {
                        ...a,
                        didnt_join: absence.roster_filler,
                        didnt_join_revision: absence.mark_revision,
                      }
                    : a;
                return mark && mark.revision > data.roster.revision
                  ? {
                      ...current,
                      roster_filler: mark.roster_filler,
                      roster_filler_revision: mark.mark_revision,
                    }
                  : current;
              }),
            },
            version: data.arrival.version!,
            signupTags: data.roster.accounts.map((a) => a.tag),
          }
        : undefined,
    [data, published, localMarks, absenceMarks, seasonId],
  );
  const groups = useMemo(
    () =>
      data && context
        ? declarationGroups(
            data,
            context.roster,
            records,
            now,
            extras.data?.clans,
          )
        : [],
    [data, context, records, now, extras.data],
  );
  type MarkFocusTarget = {
    tag: string;
    name: string;
    clan: string;
    undo?: boolean;
    label?: string;
  };
  const markFocus = useRef<MarkFocusTarget | null>(null);
  const markOrigins = useRef(new Map<string, MarkFocusTarget>());
  const [markMoveMessage, setMarkMoveMessage] = useState("");
  function rememberMarkFocus(label = "Filler") {
    const element = document.activeElement;
    const row = element?.closest<HTMLElement>("[data-declaration-account]");
    const clan = element?.closest<HTMLElement>("[data-declaration-clan]");
    const focused =
      element instanceof HTMLInputElement &&
      element.type === "checkbox" &&
      row?.dataset.declarationAccount &&
      clan?.dataset.declarationClan
        ? {
            tag: row.dataset.declarationAccount,
            name:
              element
                .getAttribute("aria-label")
                ?.replace(/^(?:Filler|Didn't join): /, "") || "Player",
            clan: clan.dataset.declarationClan,
            label,
          }
        : null;
    if (focused) {
      markFocus.current = focused;
      markOrigins.current.set(focused.tag, focused);
    }
  }
  useLayoutEffect(() => {
    const target = markFocus.current;
    if (!target || undoBusy || explicitRefreshing) return;
    const frame = requestAnimationFrame(() => {
      if (markFocus.current !== target) return;
      markFocus.current = null;
      const clan = [
        ...(root.current?.querySelectorAll<HTMLElement>(
          "[data-declaration-clan]",
        ) || []),
      ].find((element) => element.dataset.declarationClan === target.clan);
      const row = [
        ...(clan?.querySelectorAll<HTMLElement>("[data-declaration-account]") ||
          []),
      ].find((element) => element.dataset.declarationAccount === target.tag);
      const checkbox = row?.querySelector<HTMLInputElement>(
        'input[type="checkbox"]',
      );
      if (checkbox) checkbox.focus({ preventScroll: true });
      else {
        const toggle = clan?.querySelector<HTMLButtonElement>(
          target.label === "Didn't join"
            ? ".declaration-didnt-join button, .declaration-clan-toggle"
            : ".declaration-clan-toggle",
        );
        (toggle || root.current)?.focus({ preventScroll: true });
        setMarkMoveMessage(
          `${target.label || "Filler"} mark ${target.undo ? "restored" : "updated"} for ${target.name}. The previous row is no longer visible. Focus returned to ${toggle ? "its clan" : "Declaration check"}.`,
        );
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [extras.data, localMarks, absenceMarks, undoBusy, explicitRefreshing]);
  function applySavedMark(
    saved?: FillerSaveResult,
    focusTarget?: MarkFocusTarget,
  ) {
    if (focusTarget) markFocus.current = focusTarget;
    else rememberMarkFocus();
    if (!saved?.tag || typeof saved.roster_filler !== "boolean") {
      setMarkUndo(null);
      refresh();
      return;
    }
    fillerQueue.acceptExternal(saved);
    setMarkUndo(saved.undo ? saved : null);
    setUndoError("");
    setLocalMarks((current) => ({ ...current, [saved.tag!]: saved }));
    extras.applyMark?.(saved);
  }
  fillerQueue.syncRevision(
    Math.max(
      data?.roster.revision || 0,
      extras.data?.revision || 0,
      ...Object.values(localMarks).map((mark) => mark.revision),
    ),
  );
  const fillerDisabled =
    !data ||
    !canMarkRosterFiller ||
    !!data.arrival.season_archived ||
    explicitRefreshing ||
    undoBusy ||
    pingWorking.current;
  useLayoutEffect(() => {
    fillerQueue.setDisabled(fillerDisabled || absenceQueue.working);
    absenceQueue.setDisabled(fillerDisabled || fillerQueue.working);
  }, [fillerQueue, absenceQueue, fillerDisabled, fillerWorking]);
  fillerQueue.configure(
    (saved) => {
      rememberMarkFocus();
      const last = saved[saved.length - 1];
      setMarkUndo(last?.undo ? last : null);
      setUndoError("");
      setLocalMarks((current) => ({
        ...current,
        ...Object.fromEntries(saved.map((mark) => [mark.tag!, mark])),
      }));
      extras.applyMarks?.(saved);
    },
    () => {
      refresh();
      extras.refresh();
    },
  );
  absenceQueue.configure(
    (saved) => {
      rememberMarkFocus("Didn't join");
      setAbsenceMarks((current) => ({
        ...current,
        ...Object.fromEntries(
          saved.map((mark) => [`${seasonId}:${mark.tag!}`, mark]),
        ),
      }));
      const last = saved.at(-1);
      setAbsenceUndo(last ? { ...last, seasonId } : null);
    },
    () => {
      refresh();
      extras.refresh();
    },
  );
  const markRefresh = useRef<{ rosterId: number; extrasId: number } | null>(
    null,
  );
  function refreshMembers() {
    if (fillerWorking || explicitRefreshing) return;
    setExplicitRefreshing(true);
    markRefresh.current = { rosterId: refresh(), extrasId: extras.refresh() };
  }
  useEffect(() => {
    const requested = markRefresh.current;
    if (requested) {
      const rosterResult =
        refreshResult?.id === requested.rosterId ? refreshResult : null;
      const extrasResult =
        extras.refreshResult?.id === requested.extrasId
          ? extras.refreshResult
          : null;
      if (
        rosterResult?.status === "failed" ||
        extrasResult?.status === "failed"
      ) {
        // This explicit attempt failed. A later background poll is not a new
        // Refresh and must never silently clear a halted mutation queue.
        markRefresh.current = null;
        setExplicitRefreshing(false);
      } else if (
        rosterResult?.status === "success" &&
        extrasResult?.status === "success" &&
        !checking &&
        !extras.loading
      ) {
        markRefresh.current = null;
        setExplicitRefreshing(false);
        if (data && extras.data && !error && !extras.error) {
          fillerQueue.refreshed(
            Math.max(data.roster.revision, extras.data.revision || 0),
          );
          absenceQueue.refreshed(data.roster.revision);
          setAbsenceMarks({});
          setAbsenceUndo(null);
        }
      }
    }
    absenceQueue.observeRows(
      (context?.roster.accounts || []).map((row) => ({
        tag: row.tag,
        name: row.player_name,
        value: !!row.didnt_join,
        markRevision: row.didnt_join_revision || 0,
      })),
    );
    fillerQueue.observeRows([
      ...(extras.data?.clans
        .flatMap((clan) =>
          validDeclarationExtraMembers(clan)
            ? [
                ...(clan.extras || []),
                ...(clan.fillers || []),
                ...(clan.low_th || []),
                ...(clan.unpublished || []),
              ]
            : [],
        )
        .map((row) => ({
          tag: row.tag,
          name: row.name,
          value: !!row.roster_filler,
          markRevision: row.roster_filler_revision || 0,
        })) || []),
      ...(data?.roster.accounts.map((row) => ({
        tag: row.tag,
        name: row.player_name,
        value: !!row.roster_filler,
        markRevision: row.roster_filler_revision || 0,
      })) || []),
    ]);
  }, [
    data,
    extras.data,
    checking,
    extras.loading,
    refreshResult,
    extras.refreshResult,
    error,
    extras.error,
    fillerQueue,
    absenceQueue,
    context,
    fillerWorking,
  ]);
  useEffect(() => {
    onWorking(fillerWorking || pingWorking.current);
    onDirty(fillerWorking || pingDirty.current);
  }, [fillerWorking, onWorking, onDirty]);
  useEffect(
    () => () => {
      onWorking(false);
      onDirty(false);
    },
    [],
  );
  const markControl =
    data &&
    canMarkRosterFiller &&
    !data.arrival.season_archived &&
    !pingWorking.current
      ? {
          queue: fillerQueue,
          seasonId,
          revision: Math.max(
            data.roster.revision,
            extras.data?.revision || 0,
            ...Object.values(localMarks).map((m) => m.revision),
          ),
          disabled: explicitRefreshing || undoBusy,
          onChanged: applySavedMark,
        }
      : undefined;
  async function undoMark() {
    if (!markUndo?.undo || undoPending.current || fillerQueue.working) return;
    const origin = markUndo.tag
      ? markOrigins.current.get(markUndo.tag)
      : undefined;
    const group = groups.find((candidate) =>
      candidate.accounts.some((account) => account.tag === markUndo.tag),
    );
    const focusAfterUndo = markUndo.tag
      ? {
          tag: markUndo.tag,
          name: fillerQueue.row(markUndo.tag)?.name || origin?.name || "Player",
          clan: origin?.clan || group?.key || "",
          undo: true,
        }
      : undefined;
    undoPending.current = true;
    fillerQueue.setWriteBusy(true);
    fillerQueue.clearUndo();
    setUndoBusy(true);
    setUndoError("");
    try {
      const restored = await api<FillerSaveResult>(
        `/seasons/${encodeURIComponent(seasonId)}/roster/undo`,
        "POST",
        { revision: fillerQueue.latestRevision, undo_id: markUndo.undo.id },
      );
      setMarkUndo(null);
      applySavedMark(restored, focusAfterUndo);
    } catch (cause) {
      setMarkUndo(null);
      setUndoError(
        cause instanceof Error ? cause.message : "Could not undo filler mark.",
      );
    } finally {
      undoPending.current = false;
      fillerQueue.setWriteBusy(false);
      setUndoBusy(false);
    }
  }
  const sortSnapshot = useRef<{
    roster: unknown;
    pool: string;
    keys: string[];
    extrasSettled: boolean;
  } | null>(null);
  if (
    data &&
    (sortSnapshot.current?.roster !== data.roster ||
      sortSnapshot.current?.pool !== pool ||
      (!sortSnapshot.current.extrasSettled &&
        !!extras.data &&
        !extras.loading &&
        !extras.error))
  ) {
    const sorted = [...groups]
      .filter((group) => group.pool === pool)
      .sort(
        (a, b) =>
          Number(!a.tag) - Number(!b.tag) ||
          Number(a.started || a.readiness.ready) -
            Number(b.started || b.readiness.ready) ||
          Number(a.started) - Number(b.started) ||
          b.missingCount - a.missingCount ||
          a.name.localeCompare(b.name),
      );
    sortSnapshot.current = {
      roster: data.roster,
      pool,
      keys: sorted.map((group) => group.key),
      extrasSettled: !!extras.data && !extras.loading && !extras.error,
    };
  }
  const groupOrder = sortSnapshot.current?.keys || [];
  const poolGroups = groups
    .filter((g) => g.pool === pool)
    .sort((a, b) => {
      const position = (key: string) => {
        const index = groupOrder.indexOf(key);
        return index === -1 ? groupOrder.length : index;
      };
      return position(a.key) - position(b.key) || a.name.localeCompare(b.name);
    });
  function extraCounts(clan: NonNullable<typeof extras.data>["clans"][number]) {
    const group = groups.find((candidate) => candidate.tag === clan.tag);
    return declarationExtraRows(clan, group?.departedExtraTags);
  }
  const filteredGroups = poolGroups.filter(
    (g) =>
      (!onlyNotReady ||
        (!g.started &&
          (g.checkingCount > 0 ||
            !g.readiness.ready ||
            (g.pool === "lazy" &&
              !validDeclarationExtraMembers(
                extras.data?.clans.find((c) => c.tag === g.tag),
              ))))) &&
      (pool !== "lazy" ||
        !onlyExtras ||
        !!extras.data?.clans.find(
          (c) =>
            c.tag === g.tag &&
            extraCounts(c).valid &&
            extraCounts(c).notOnRosterCount + extraCounts(c).unpublishedCount >
              0,
        )),
  );
  const needle = search.trim().toLowerCase();
  const countSearch = (g: (typeof groups)[number]) =>
    declarationSearchCount(
      g,
      extras.data?.clans.find((c) => c.tag === g.tag),
      needle,
    );
  const visible = filteredGroups.filter((g) => !needle || countSearch(g) > 0);
  const hiddenSearchMatches = needle
    ? poolGroups
        .filter((group) => !filteredGroups.includes(group))
        .reduce((total, group) => total + countSearch(group), 0)
    : 0;
  const otherPool = pool === "main" ? "lazy" : "main";
  const extraSearchCount = (
    clan: NonNullable<typeof extras.data>["clans"][number],
  ) => {
    const members = extraCounts(clan);
    const rows = [...members.fillers, ...members.other];
    return clanMatchesSearch(clan.name, clan.tag, needle)
      ? Math.max(1, rows.length)
      : rows.filter((account) =>
          playerMatchesSearch(account.name, account.tag, needle),
        ).length;
  };
  const extraOnlySearchHosts =
    extras.data?.clans.filter(
      (clan) => !groups.some((group) => group.tag === clan.tag),
    ) || [];
  const extraOnlySearchMatches = extraOnlySearchHosts.reduce(
    (total, clan) => total + extraSearchCount(clan),
    0,
  );
  const hiddenExtraSearchMatches =
    pool === "lazy" && onlyExtras && needle
      ? extraOnlySearchHosts
          .filter(
            (clan) =>
              extraCounts(clan).notOnRosterCount +
                extraCounts(clan).unpublishedCount ===
              0,
          )
          .reduce((total, clan) => total + extraSearchCount(clan), 0)
      : 0;
  const hiddenMatches = hiddenSearchMatches + hiddenExtraSearchMatches;
  const otherMatches =
    groups
      .filter((g) => g.pool === otherPool)
      .reduce((n, g) => n + countSearch(g), 0) +
    (otherPool === "lazy" && needle ? extraOnlySearchMatches : 0);
  const allMatches =
    groups.reduce((n, g) => n + countSearch(g), 0) +
    (needle ? extraOnlySearchMatches : 0);
  const searchPending = extras.loading || (!extras.data && !extras.error);
  function changeSearch(next: string) {
    if (next.trim() && !needle)
      searchSnapshot.current = {
        expanded: [...expanded],
        activeClan,
        scroll: window.scrollY,
      };
    setSearch(next);
    if (!next.trim() && searchSnapshot.current) {
      const prior = searchSnapshot.current;
      searchSnapshot.current = null;
      setExpanded(prior.expanded);
      setActiveClan(prior.activeClan);
      requestAnimationFrame(() =>
        window.scrollTo({ top: prior.scroll, behavior: "auto" }),
      );
    }
  }
  async function changePool(next: "main" | "lazy") {
    if (pingWorking.current) return false;
    if (next === pool) return true;
    if (
      pingDirty.current &&
      !(await confirm(
        "Discard the unsaved ping channel change?",
        "Discard channel change",
      ))
    )
      return false;
    if (pingWorking.current) return false;
    pingDirty.current = false;
    onDirty(fillerQueue.working);
    setPool(next);
    setActiveClan("");
    return true;
  }
  function openClan(key: string, scrollOnMobile = true) {
    setActiveClan(key);
    setExpanded((old) =>
      matchMedia("(max-width: 767px)").matches
        ? [key]
        : [...new Set([...old, key])],
    );
    if (scrollOnMobile && matchMedia("(max-width: 767px)").matches)
      requestAnimationFrame(() => {
        const index = visible.findIndex((g) => g.key === key);
        root.current
          ?.querySelectorAll(".declaration-clan-toggle")
          [index]?.scrollIntoView({ block: "start", behavior: "auto" });
      });
  }
  useEffect(() => {
    markRefresh.current = null;
    setExplicitRefreshing(false);
    setLocalMarks({});
    setMarkUndo(null);
    setUndoError("");
    markOrigins.current.clear();
    markFocus.current = null;
    setMarkMoveMessage("");
    setExpanded([]);
    setSearch("");
    setActiveClan("");
  }, [seasonId]);
  useEffect(() => {
    if (!needle) return;
    const match = visible[0];
    if (match) {
      setActiveClan(match.key);
      setExpanded(visible.map((group) => group.key));
    }
  }, [needle, pool, extras.data]);
  useEffect(() => {
    if (!directTag.current || !context) return;
    const group = groups.find((g) =>
      g.accounts.some((a) => a.tag === directTag.current),
    );
    if (!group) return;
    const target = directTag.current;
    directTag.current = null;
    setSearch(target);
    setPool(group.pool);
    setActiveClan(group.key);
    setExpanded([group.key]);
  }, [context, groups]);
  const ordered =
    visible.find((g) => g.key === activeClan && expanded.includes(g.key))
      ?.accounts || [];
  useStaffDetailsPage({
    enabled: !!context,
    seasonId,
    viewOnly: "declaration",
    archived: !!data?.arrival.season_archived,
    onFillerChanged: applySavedMark,
    fillerQueue,
    absenceQueue:
      canMarkRosterFiller && !data?.arrival.season_archived
        ? absenceQueue
        : undefined,
    onChanged: refreshMembers,
    publishedSnapshot: context,
    order: ordered.map((a) => a.tag),
  });
  const hosts = groups.filter((g) => g.tag);
  const locationStatus = (group: (typeof groups)[number]) =>
    group.checkingCount > 0
      ? checking || data?.arrival.updating
        ? ("checking" as const)
        : ("unavailable" as const)
      : undefined;
  const completeCallback = useRef(onComplete);
  completeCallback.current = onComplete;
  const allHostsStarted =
    !!published && !error && hosts.length > 0 && hosts.every((g) => g.started);
  useEffect(() => {
    completeCallback.current?.(allHostsStarted);
  }, [seasonId, allHostsStarted]);
  const pendingHosts = hosts.filter((g) => !g.started);
  const selectedPendingHosts = pendingHosts.filter((g) => g.pool === pool);
  const unknownHosts = selectedPendingHosts.some((g) => !!locationStatus(g));
  const extraOnlyHosts =
    extras.data?.clans.filter((c) => !groups.some((g) => g.tag === c.tag)) ||
    [];
  const failedExtras =
    (extras.data?.clans.filter((c) => !declarationExtraRows(c).valid).length ||
      0) +
    groups.filter(
      (g) =>
        g.pool === "lazy" &&
        !!g.tag &&
        !!extras.data &&
        !extras.data.clans.some((c) => c.tag === g.tag),
    ).length;
  const refreshMembersRef = useRef(refreshMembers);
  refreshMembersRef.current = refreshMembers;
  const refreshBusy = explicitRefreshing || checking || extras.loading;
  useLayoutEffect(() => {
    if (!onRefreshControl) return;
    let active = true;
    onRefreshControl({
      updatedAt: checkedAt || null,
      busy: refreshBusy,
      disabled: fillerWorking,
      onRefresh: () => {
        if (active) refreshMembersRef.current();
      },
      showRefresh: !error,
    });
    return () => {
      active = false;
      onRefreshControl(null);
    };
  }, [onRefreshControl, checkedAt, refreshBusy, fillerWorking, error]);
  const missingTotal = selectedPendingHosts.reduce(
    (total, group) => total + group.late.length,
    0,
  );
  const extrasTotal =
    pool === "lazy"
      ? extras.data?.clans.reduce(
          (total, clan) => total + extraCounts(clan).notOnRosterCount,
          0,
        ) || 0
      : 0;
  const unpublishedTotal =
    pool === "lazy"
      ? extras.data?.clans.reduce(
          (total, clan) => total + extraCounts(clan).unpublishedCount,
          0,
        ) || 0
      : 0;
  const summaryParts = [
    unknownHosts
      ? checking || data?.arrival.updating
        ? "Checking locations…"
        : "Locations unavailable"
      : missingTotal
        ? `${countLabel(missingTotal, "player")} not in their clan`
        : "",
    pool === "lazy"
      ? extras.error
        ? "Could not check clan members"
        : extras.loading || !extras.data
          ? "Checking clan members…"
          : extrasTotal
            ? `${countLabel(extrasTotal, "player")} ${failedExtras ? "confirmed " : ""}not on the roster`
            : ""
      : "",
    unpublishedTotal
      ? `${unpublishedTotal} ${failedExtras ? "confirmed " : ""}not published yet`
      : "",
    pool === "lazy" && failedExtras
      ? `${countLabel(failedExtras, "clan")} could not be checked`
      : "",
  ].filter(Boolean);
  return (
    <>
      {!onRefreshControl && (
        <RefreshControl
          updatedAt={checkedAt || null}
          busy={refreshBusy}
          disabled={fillerWorking}
          onRefresh={refreshMembers}
          showRefresh={!error}
        />
      )}
      <section
        ref={root}
        className="arrival-check roster-ui"
        aria-label="Declaration readiness"
        tabIndex={-1}
      >
        {confirmation}
        <span className="sr-only" role="status">
          {markMoveMessage}
        </span>
        {absenceUndo?.tag && absenceUndo.seasonId === seasonId && (
          <div role="status" className="roster-undo-toast">
            Didn't join {absenceUndo.roster_filler ? "marked" : "cleared"} ·{" "}
            {absenceQueue.row(absenceUndo.tag)?.name}
            <Button
              disabled={
                fillerWorking ||
                absenceQueue.disabled ||
                absenceQueue.row(absenceUndo.tag)?.markRevision !==
                  absenceUndo.mark_revision
              }
              onClick={() => {
                const saved = absenceUndo;
                const row = absenceQueue.row(saved.tag!);
                if (row && row.markRevision === saved.mark_revision)
                  absenceQueue.enqueue(row, !saved.roster_filler);
                setAbsenceUndo(null);
              }}
            >
              Undo
            </Button>
          </div>
        )}
        {[
          { queue: fillerQueue, label: "Filler marks not saved" },
          { queue: absenceQueue, label: "Didn't join marks not saved" },
        ].map(
          ({ queue, label }) =>
            queue.notSaved.length > 0 && (
              <section aria-label={label} key={label}>
                <p role="alert">
                  {formatNumber(queue.notSaved.length)} not saved. Refresh and
                  tick {queue.notSaved.length === 1 ? "it" : "them"} again.
                </p>
                {queue.unknownOutcome && (
                  <p>The save may have worked. Refresh to see the result.</p>
                )}
                <ul>
                  {queue.notSaved.map((row) => (
                    <li key={row.tag}>
                      {row.name}{" "}
                      <Button
                        onClick={async () => {
                          const group = groups.find(
                            (g) =>
                              g.accounts.some((a) => a.tag === row.tag) ||
                              g.displayFillers.some((a) => a.tag === row.tag) ||
                              !!extras.data?.clans.some(
                                (clan) =>
                                  clan.tag === g.tag &&
                                  [
                                    ...extraCounts(clan).fillers,
                                    ...extraCounts(clan).other,
                                  ].some((account) => account.tag === row.tag),
                              ),
                          );
                          const extraClan = extras.data?.clans.find((clan) =>
                            [
                              ...extraCounts(clan).fillers,
                              ...extraCounts(clan).other,
                            ].some((account) => account.tag === row.tag),
                          );
                          const nextPool =
                            group?.pool || (extraClan ? "lazy" : pool);
                          if (!(await changePool(nextPool))) return;
                          setOnlyNotReady(false);
                          setOnlyExtras(false);
                          changeSearch(row.tag);
                          if (group) openClan(group.key);
                          requestAnimationFrame(() =>
                            [
                              ...(root.current?.querySelectorAll<HTMLElement>(
                                "[data-declaration-account]",
                              ) || []),
                            ]
                              .find(
                                (element) =>
                                  element.dataset.declarationAccount ===
                                  row.tag,
                              )
                              ?.scrollIntoView({ block: "center" }),
                          );
                        }}
                      >
                        Show
                      </Button>
                    </li>
                  ))}
                </ul>
              </section>
            ),
        )}
        <LoadError
          message={error}
          onRetry={error === "Could not check locations" ? refresh : undefined}
        />
        {!data && !error && <p role="status">Checking published roster…</p>}
        {data && !published && (
          <>
            {data.publication.last_publication?.withdrawn_at && (
              <p>
                {hiddenPublicationStatus(data.publication.last_publication)}
              </p>
            )}
            <EmptyState
              title="Roster not published yet"
              line="Publish this season’s roster to check declarations."
              action={
                onFinalize ? (
                  <button
                    type="button"
                    className="text-link"
                    onClick={onFinalize}
                  >
                    Go to Finalize roster ›
                  </button>
                ) : undefined
              }
            />
          </>
        )}
        {data && published && context && (
          <>
            <div className="declaration-overview">
              <p className="declaration-summary" role="status">
                {summaryParts.join(" · ")}
              </p>
              {data.arrival.publication_outdated && (
                <p className="declaration-help">
                  Checking published version {data.arrival.version} · the draft
                  has changes members cannot see yet
                </p>
              )}
              {pingAttention && (
                <p className="declaration-ping-attention" role="status">
                  <span>Declaration pings: {pingAttention.message}</span>
                  <Button onClick={pingAttention.reveal}>View error</Button>
                </p>
              )}
              <ListToolbar
                className="declaration-toolbar"
                search={
                  <Input
                    aria-label="Find a player or clan"
                    type="search"
                    placeholder="Player name, tag or clan"
                    value={search}
                    onChange={(e) => changeSearch(e.target.value)}
                  />
                }
                scope={
                  <SectionTabs
                    mode="segmented"
                    className="declaration-pools"
                    label="CWL pool"
                    items={(["main", "lazy"] as const).map((p) => {
                      return {
                        id: p,
                        label: (
                          <>
                            {p === "main" ? "Main" : "Lazy"}
                            {hosts.some((g) => g.pool === p) &&
                            !pendingHosts.some((g) => g.pool === p) ? (
                              <> · CWL started</>
                            ) : checking ||
                              data.arrival.updating ||
                              (p === "lazy" &&
                                (extras.loading ||
                                  (!extras.data && !extras.error))) ? (
                              <>{" · "}Checking…</>
                            ) : p === "lazy" &&
                              (extras.error ||
                                pendingHosts.some(
                                  (g) =>
                                    g.pool === p &&
                                    !validDeclarationExtraMembers(
                                      extras.data?.clans.find(
                                        (c) => c.tag === g.tag,
                                      ),
                                    ),
                                )) ? (
                              <> · Fillers not checked</>
                            ) : pendingHosts.some(
                                (g) => g.pool === p && !!locationStatus(g),
                              ) ? null : (
                              <>
                                {" · "}
                                {
                                  pendingHosts.filter(
                                    (g) => g.pool === p && g.readiness.ready,
                                  ).length
                                }
                                /
                                {
                                  pendingHosts.filter((g) => g.pool === p)
                                    .length
                                }{" "}
                                ready
                              </>
                            )}
                          </>
                        ),
                      };
                    })}
                    value={pool}
                    onChange={changePool}
                    revealSelection
                  />
                }
                filters={
                  <FiltersTrigger
                    count={
                      Number(onlyNotReady) +
                      Number(pool === "lazy" && onlyExtras)
                    }
                    open={filtersOpen}
                    onClick={(event) => {
                      setFiltersTrigger(event.currentTarget);
                      setFiltersOpen(true);
                    }}
                  />
                }
              />
              {filtersOpen && (
                <ActionPanel
                  title="Filter Declaration check"
                  trigger={filtersTrigger}
                  onClose={() => setFiltersOpen(false)}
                >
                  <div className="declaration-filter-fields">
                    <label>
                      <input
                        type="checkbox"
                        checked={onlyNotReady}
                        onChange={(event) =>
                          setOnlyNotReady(event.target.checked)
                        }
                      />
                      Not ready only
                    </label>
                    {pool === "lazy" && (
                      <label>
                        <input
                          type="checkbox"
                          checked={onlyExtras}
                          onChange={(event) =>
                            setOnlyExtras(event.target.checked)
                          }
                        />
                        Clans with players who are not on the roster
                      </label>
                    )}
                  </div>
                </ActionPanel>
              )}
            </div>
            <AppliedFilters
              onClear={() => {
                setOnlyNotReady(false);
                setOnlyExtras(false);
              }}
            >
              {onlyNotReady && (
                <Chip
                  onRemove={() => setOnlyNotReady(false)}
                  removeLabel="Remove Not ready only"
                >
                  Not ready only
                </Chip>
              )}
              {pool === "lazy" && onlyExtras && (
                <Chip
                  onRemove={() => setOnlyExtras(false)}
                  removeLabel="Remove players not on roster filter"
                >
                  Players not on roster
                </Chip>
              )}
            </AppliedFilters>
            {needle && (
              <p className="declaration-search-status" role="status">
                {searchPending && <span>Checking fillers… </span>}
                {otherMatches > 0 && (
                  <Button onClick={() => void changePool(otherPool)}>
                    {countLabel(otherMatches, "match", "matches")} in{" "}
                    {otherPool === "main" ? "Main" : "Lazy"}
                  </Button>
                )}
                <Button onClick={() => changeSearch("")}>Clear search</Button>
              </p>
            )}
            {needle && !visible.length && hiddenMatches > 0 && (
              <p role="status">
                {countLabel(hiddenMatches, "match", "matches")} hidden by
                filters{" "}
                <Button
                  onClick={() => {
                    setOnlyNotReady(false);
                    setOnlyExtras(false);
                  }}
                >
                  Clear filters
                </Button>
              </p>
            )}
            {visible.map((group) => (
              <DeclarationClan
                markControl={markControl}
                key={group.key}
                group={group}
                records={records}
                now={now}
                locationStatus={locationStatus(group)}
                search={
                  clanMatchesSearch(group.name, group.tag, needle) ? "" : needle
                }
                extra={extras.data?.clans.find((c) => c.tag === group.tag)}
                extraLoading={extras.loading}
                extraError={
                  extras.error ||
                  (extras.data &&
                  !extras.data.clans.some((c) => c.tag === group.tag)
                    ? "Fillers not checked"
                    : "")
                }
                request={{
                  seasonId,
                  viewOnly: "declaration",
                  publishedSnapshot: context,
                  archived: !!data.arrival.season_archived,
                  onFillerChanged: applySavedMark,
                  fillerQueue,
                  absenceQueue:
                    canMarkRosterFiller && !data.arrival.season_archived
                      ? absenceQueue
                      : undefined,
                  onChanged: refreshMembers,
                }}
                open={expanded.includes(group.key)}
                onToggle={() => {
                  if (expanded.includes(group.key))
                    setExpanded((old) => old.filter((k) => k !== group.key));
                  else openClan(group.key);
                }}
              />
            ))}
            {pool === "lazy" &&
              extraOnlyHosts
                .filter(
                  (c) =>
                    (!needle ||
                      clanMatchesSearch(c.name, c.tag, needle) ||
                      [...extraCounts(c).fillers, ...extraCounts(c).other].some(
                        (a) => playerMatchesSearch(a.name, a.tag, needle),
                      )) &&
                    (!onlyExtras ||
                      extraCounts(c).notOnRosterCount +
                        extraCounts(c).unpublishedCount >
                        0),
                )
                .map((c) => (
                  <section className="declaration-extra-only" key={c.tag}>
                    <h3>{c.name}</h3>
                    <p>
                      No assigned accounts in the shown roster. Member flags
                      only; excluded from readiness.
                    </p>
                    <DeclarationExtras
                      markControl={markControl}
                      row={c}
                      loading={extras.loading}
                      error={extras.error}
                      now={now}
                      search={
                        clanMatchesSearch(c.name, c.tag, needle) ? "" : needle
                      }
                    />
                  </section>
                ))}
            {!visible.length && !needle && (
              <p>
                {pool === "lazy" && onlyExtras ? (
                  <>
                    No checked clans have players who are not on the roster.{" "}
                    {(extras.error ||
                      extras.data?.clans.some((c) => c.status !== "current")) &&
                      "Some checks are unavailable. "}
                    <Button onClick={() => setOnlyExtras(false)}>Clear</Button>
                  </>
                ) : onlyNotReady ? (
                  <>
                    No clans match{" "}
                    <Button onClick={() => setOnlyNotReady(false)}>
                      Clear
                    </Button>
                  </>
                ) : (
                  <>
                    No {pool === "main" ? "Main" : "Lazy"} CWL accounts in this
                    published roster.
                  </>
                )}
              </p>
            )}
            {needle && !allMatches && !searchPending && (
              <p>No matching players or clans.</p>
            )}

            <DeclarationPingPanel
              key={`${seasonId}:${pool}`}
              seasonId={seasonId}
              pool={pool}
              onAttentionChange={setPingAttention}
              missing={selectedPendingHosts.reduce(
                (n, g) => n + g.missingCount,
                0,
              )}
              allStarted={
                hosts.some((g) => g.pool === pool) &&
                !selectedPendingHosts.length
              }
              locationStatus={
                selectedPendingHosts.some((g) => !!locationStatus(g))
                  ? checking || data?.arrival.updating
                    ? "checking"
                    : "unavailable"
                  : undefined
              }
              onWorking={(working) => {
                pingWorking.current = working;
                onWorking(working || fillerWorking);
              }}
              onDirty={(dirty) => {
                pingDirty.current = dirty;
                onDirty(dirty || fillerWorking);
              }}
            />
          </>
        )}
        {undoError && <p role="alert">{undoError}</p>}
        {markUndo?.undo && (
          <RosterUndoToast
            disabled={fillerWorking}
            state={
              undoBusy
                ? {
                    status: "pending",
                    label: `${markUndo.undo.label}${markUndo.tag && fillerQueue.row(markUndo.tag)?.name ? ` · ${fillerQueue.row(markUndo.tag)!.name}` : ""}`,
                  }
                : {
                    status: "available",
                    label: `${markUndo.undo.label}${markUndo.tag && fillerQueue.row(markUndo.tag)?.name ? ` · ${fillerQueue.row(markUndo.tag)!.name}` : ""}`,
                  }
            }
            onUndo={() => void undoMark()}
            onDismiss={() => setMarkUndo(null)}
          />
        )}
        {data && published && (
          <CwlNextLink
            label="Results"
            route={{ view: "participation", season: seasonId }}
            onNext={onResults}
            disabled={checking}
          />
        )}
      </section>
    </>
  );
}
