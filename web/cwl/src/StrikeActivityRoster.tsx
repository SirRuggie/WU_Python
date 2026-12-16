import { formatTime } from "./format";
import { searchInputProps } from "./inputProps";
import RefreshControl, {
  useRefreshTime,
  type RefreshControlProps,
} from "./RefreshControl";
import EmptyState from "./EmptyState";
import { ChevronDown, Search, X } from "lucide-react";
import SectionTabs from "./SectionTabs";
import LoadError from "./LoadError";
import ActionMenu, { type ActionMenuItem } from "./rosterUi/ActionMenu";
import StrikeActivityRows from "./StrikeActivityRows";
import FindSlots from "./FindSlots";
import SortTrigger from "./rosterUi/SortTrigger";
import ListToolbar from "./rosterUi/ListToolbar";
import FiltersTrigger from "./rosterUi/FiltersTrigger";
import StrikeGroupHeading from "./StrikeGroupHeading";
import StrikeSortPanel from "./StrikeSortPanel";
import StrikeClanPanel from "./StrikeClanPanel";
import useDiscordIdentities from "./useDiscordIdentities";
import { activityPages } from "./strikeActivityGroups";
import useActivityIdentityRefresh, {
  mergeIdentityAccounts,
} from "./useActivityIdentityRefresh";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
  type ReactNode,
} from "react";
import { api, ApiError } from "./api";
import { spendPanelEntry } from "./actionPanelHistory";
import StrikeBulkMark from "./StrikeBulkMark";
import type { ViewMemory } from "./strikeViewMemory";
import type { ActivityAccount } from "./strikeActivityView";
import StrikeActivityFiltersPanel from "./StrikeActivityFiltersPanel";
import {
  activityFilterQuery,
  activityFilterKeys,
  activityGroupLabels,
  activitySortLabels,
  activityRuleText,
  memberName,
  parseActivityFilters,
  clearActivityFilters,
  visibleActivityAccounts,
  activityViews,
  activityViewPreset,
  activityViewCounts,
  normalizeActivityView,
  appliedActivityFilters,
  copyActivityList,
  type ActivityFilters,
} from "./strikeActivityFilters";
import "./StrikeActivityRoster.css";
import { countLabel } from "./countLabel";

type Response = {
  accounts: ActivityAccount[];
  clans: { tag: string; name: string; is_fwa?: boolean }[];
  town_hall_levels?: number[];
  weight_warning?: string;
  identity_warning?: string;
  activity_warning?: string;
  history_warning?: string;
  identity_updating?: boolean;
  activity_updating?: boolean;
  activity_checked_at?: string | null;
  activity_as_of?: string | null;
};
export default function StrikeActivityRoster({
  state,
  canManage = false,
  selectionReset = 0,
  onWorking,
  onDirty,
  markedDefault = false,
  reload = 0,
  memory,
  headingRef,
  focusTag,
  onRestored,
  onState,
  onChoose,
  onDenied,
  overviewActions,
  trackingSlotRef,
  trackingContentRef,
  detailSlot,
  onSlotChoose,
  onRefreshControl,
}: {
  onRefreshControl?: (control: RefreshControlProps | null) => void;
  /** Account actions listed first in the toolbar ⋯ menu. */
  overviewActions?: ActionMenuItem[];
  detailSlot?: ReactNode;
  onSlotChoose?: (account: ActivityAccount) => void;
  trackingSlotRef?: (slot: HTMLDivElement | null) => void;
  trackingContentRef?: (slot: HTMLDivElement | null) => void;
  state?: string;
  canManage?: boolean;
  selectionReset?: number;
  onWorking?: (value: boolean) => void;
  onDirty?: (value: boolean) => void;
  markedDefault?: boolean;
  reload?: number;
  memory?: ViewMemory;
  headingRef?: RefObject<HTMLHeadingElement | null>;
  focusTag?: string | null;
  onRestored?: () => void;
  onState?: (state: string, push: boolean) => void;
  onChoose: (account: ActivityAccount) => void;
  onDenied?: () => void;
}) {
  const rosterRef = useRef<HTMLElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const [data, setData] = useState<Response>({ accounts: [], clans: [] });
  const scrolledView = useRef<string | null>(null);
  const [local, setLocal] = useState(() =>
    parseActivityFilters(state ?? window.location.search, markedDefault),
  );
  const filters = useMemo(
    () =>
      state === undefined ? local : parseActivityFilters(state, markedDefault),
    [state, local, markedDefault],
  );
  const filterIdentity = JSON.stringify({
    ...filters,
    page: 0,
    sort: "wars",
    direction: "desc",
  });
  const [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [loadedAt, setLoadedAt] = useState("");
  useEffect(() => {
    if (loading || scrolledView.current === filters.view) return;
    const row = rosterRef.current?.querySelector<HTMLElement>(
      ".strike-activity-tabs",
    );
    const selected = row?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (!row || !selected) return;
    scrolledView.current = filters.view;
    const rowBounds = row.getBoundingClientRect();
    const selectedBounds = selected.getBoundingClientRect();
    const left = rowBounds.left + row.clientLeft;
    const right = left + row.clientWidth;
    const delta =
      selectedBounds.left < left
        ? selectedBounds.left - left
        : selectedBounds.right > right
          ? selectedBounds.right - right
          : 0;
    if (!delta) {
      // Cancel an earlier smooth reveal before it moves this selection away.
      row.scrollTo({ left: row.scrollLeft, behavior: "instant" });
      return;
    }
    row.scrollTo({
      left: Math.max(
        0,
        Math.min(row.scrollWidth - row.clientWidth, row.scrollLeft + delta),
      ),
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "auto"
        : "smooth",
    });
  }, [filters.view, loading]);
  const [filterTrigger, setFilterTrigger] = useState<HTMLElement | null>(null);
  const [clanTrigger, setClanTrigger] = useState<HTMLElement | null>(null);
  const [sortTrigger, setSortTrigger] = useState<HTMLElement | null>(null);
  const copyIdentity = useRef(filterIdentity);
  copyIdentity.current = filterIdentity;
  async function copyList() {
    const current = filterIdentity;
    try {
      await navigator.clipboard.writeText(copyActivityList(visible));
      if (copyIdentity.current !== current) return;
      setCopied(`Copied ${countLabel(visible.length, "account")}`);
    } catch {
      if (copyIdentity.current !== current) return;
      setCopied("Copy failed. Your browser did not allow clipboard access.");
    }
  }
  const [copied, setCopied] = useState("");
  useEffect(() => {
    setCopied("");
  }, [filterIdentity]);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(""), 4000);
    return () => clearTimeout(timer);
  }, [copied]);
  const [selecting, setSelecting] = useState(false),
    [selected, setSelected] = useState<string[]>([]),
    [bulkBusy, setBulkBusy] = useState(false);
  const [selectionNotice, setSelectionNotice] = useState("");
  const selectionFilterIdentity = useRef(filterIdentity);
  useEffect(() => {
    if (selected.length && selectionFilterIdentity.current !== filterIdentity)
      setSelectionNotice(
        "Account selection cleared because the filters changed.",
      );
    selectionFilterIdentity.current = filterIdentity;
    setSelected([]);
    setSelecting(false);
    // Reset on filter restoration or explicit discard, not on selection edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterIdentity, selectionReset]);
  const writeEpoch = useRef(0);
  const bulkWorking = useCallback(
    (value: boolean) => {
      if (value) writeEpoch.current++;
      setBulkBusy(value);
      onWorking?.(value);
    },
    [onWorking],
  );
  const historyOnly = filters.left === "left";
  const activityEndpoint = `/strikes/accounts?activity=true${historyOnly ? "&left=true" : ""}`;
  const readAbort = useRef<AbortController | null>(null);
  const request = useRef(0),
    pending = useRef(false),
    restored = useRef(false);
  const callbacks = useRef({ onDenied, onRestored });
  callbacks.current = { onDenied, onRestored };
  const read = useCallback(async () => {
    if (pending.current) return;
    const current = ++request.current;
    pending.current = true;
    setLoading(true);
    setError("");
    try {
      const controller = new AbortController();
      readAbort.current = controller;
      const result = await api<Response>(activityEndpoint, "GET", undefined, {
        signal: controller.signal,
      });
      if (!Array.isArray(result.accounts) || !Array.isArray(result.clans))
        throw new Error(
          "Family activity response is incomplete. Refresh to try again.",
        );
      if (current !== request.current) return;
      setData(result);
      setLoadedAt(
        formatTime(new Date(), {
          format: { hour: "numeric", minute: "2-digit" },
        }),
      );
      return true;
    } catch (cause) {
      if (current !== request.current) return false;
      if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
        setData({ accounts: [], clans: [] });
        callbacks.current.onDenied?.();
      }
      setError(
        cause instanceof Error
          ? cause.message
          : "Activity could not be loaded. Try again.",
      );
      return false;
    } finally {
      if (current === request.current) {
        pending.current = false;
        setLoading(false);
      }
    }
  }, [activityEndpoint]);
  useEffect(() => {
    setData({ accounts: [], clans: [] });
    void read();
    return () => {
      request.current++;
      readAbort.current?.abort();
      pending.current = false;
    };
  }, [read, reload]);
  const refreshUpdatedAt = useRefreshTime(loading, true, error);
  const readRef = useRef(read);
  readRef.current = read;
  useLayoutEffect(() => {
    if (!onRefreshControl) return;
    let active = true;
    onRefreshControl({
      updatedAt: refreshUpdatedAt,
      busy: loading,
      disabled: bulkBusy,
      onRefresh: () => (active ? readRef.current() : undefined),
      showRefresh: !error,
    });
    return () => {
      active = false;
      onRefreshControl(null);
    };
  }, [onRefreshControl, refreshUpdatedAt, loading, bulkBusy, error]);
  useActivityIdentityRefresh({
    endpoint: activityEndpoint,
    enabled:
      !!data.identity_updating ||
      !!data.identity_warning ||
      !!data.activity_updating,
    generation: request.current,
    busy: () => pending.current || bulkBusy,
    readVersion: () =>
      `${request.current}:${writeEpoch.current}:${selectionReset}`,
    onResult: (result) =>
      setData((current) => ({
        ...current,
        identity_warning: result.identity_warning ?? undefined,
        identity_updating: result.identity_updating,
        town_hall_levels: result.town_hall_levels ?? current.town_hall_levels,
        ...(current.activity_updating
          ? {
              accounts: result.accounts,
              clans: result.clans ?? current.clans,
              activity_updating: result.activity_updating,
              activity_checked_at: result.activity_checked_at,
              activity_as_of: result.activity_as_of,
              activity_warning: result.activity_warning ?? undefined,
              history_warning: result.history_warning ?? undefined,
              weight_warning: result.weight_warning ?? undefined,
            }
          : {
              accounts: mergeIdentityAccounts(
                current.accounts,
                result.accounts,
              ),
            }),
      })),
    onDenied: () => {
      setData({ accounts: [], clans: [] });
      setError("Your activity access changed. Sign in or refresh permissions.");
      callbacks.current.onDenied?.();
    },
  });
  const visible = useMemo(
    () => visibleActivityAccounts(data.accounts, filters),
    [data.accounts, filters],
  );
  const counts = activityViewCounts(data.accounts, filters.includeLow, filters),
    pages = useMemo(
      () => activityPages(visible, filters.group),
      [visible, filters.group],
    ),
    lastPage = Math.max(0, pages.length - 1),
    page = Math.min(filters.page, lastPage);
  const rows = pages[page] ?? [];
  const pageStart = pages
    .slice(0, page)
    .reduce((total, items) => total + items.length, 0);
  const memberLabel = filters.member
    ? (data.accounts
        .filter((row) => row.discord_id === filters.member)
        .map(memberName)
        .find(Boolean) ?? null)
    : null;
  const profiles = useDiscordIdentities(
    rows.map((row) => row.discord_id),
    filters.group === "discord" && !!rows.length,
    "/strikes/members",
  );
  useEffect(() => {
    if (profiles.denied) callbacks.current.onDenied?.();
  }, [profiles.denied]);
  useEffect(() => {
    if (loading || restored.current) return;
    const frame = requestAnimationFrame(() => {
      if (focusTag) {
        const button = document.querySelector<HTMLButtonElement>(
          `[data-strike-player="${CSS.escape(focusTag)}"]`,
        );
        (button || headingRef?.current)?.focus({ preventScroll: true });
        window.scrollTo(0, Number(memory?.get("activityScroll") || 0));
        callbacks.current.onRestored?.();
      }
      restored.current = true;
    });
    return () => cancelAnimationFrame(frame);
  }, [loading, focusTag, headingRef, memory, rows.length]);
  const weightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const controlledState =
    state === undefined ? null : activityFilterQuery(filters);
  const previousControlledState = useRef(controlledState);
  const publishedControlledState = useRef<string | null>(null);
  const [restorationVersion, setRestorationVersion] = useState(0);
  useLayoutEffect(() => {
    if (
      controlledState !== previousControlledState.current &&
      controlledState !== publishedControlledState.current
    ) {
      if (weightTimer.current) clearTimeout(weightTimer.current);
      weightTimer.current = null;
      setRestorationVersion((version) => version + 1);
    }
    previousControlledState.current = controlledState;
    publishedControlledState.current = null;
  }, [controlledState]);
  const latestChange = useRef(change);
  latestChange.current = change;
  useEffect(
    () => () => {
      if (weightTimer.current) clearTimeout(weightTimer.current);
    },
    [],
  );
  function changeWeights(
    next: Pick<ActivityFilters, "minWeight" | "maxWeight">,
  ) {
    if (weightTimer.current) clearTimeout(weightTimer.current);
    weightTimer.current = null;
    const { minWeight, maxWeight } = next;
    if (
      [minWeight, maxWeight].some(
        (value) =>
          value !== null &&
          (!Number.isFinite(value) || value < 0 || value > 10000000),
      ) ||
      (minWeight !== null && maxWeight !== null && minWeight > maxWeight)
    )
      return;
    weightTimer.current = setTimeout(() => {
      weightTimer.current = null;
      latestChange.current(next, false);
    }, 300);
  }
  const resultText = error
    ? "Activity unavailable"
    : loading && !data.accounts.length
      ? "Loading accounts…"
      : `Showing ${visible.length} of ${data.accounts.length}`;
  const [resultAnnouncement, setResultAnnouncement] = useState(resultText);
  useEffect(() => {
    const timer = setTimeout(() => setResultAnnouncement(resultText), 500);
    return () => clearTimeout(timer);
  }, [resultText]);
  function change(patch: Partial<ActivityFilters>, push = true) {
    if (bulkBusy) return;
    if (("minWeight" in patch || "maxWeight" in patch) && weightTimer.current) {
      clearTimeout(weightTimer.current);
      weightTimer.current = null;
    }
    if (
      Object.keys(patch).some(
        (key) => key !== "page" && key !== "sort" && key !== "direction",
      )
    ) {
      if (selected.length)
        setSelectionNotice(
          "Account selection cleared because the filters changed.",
        );
      setSelected([]);
    }
    const next = normalizeActivityView({
      ...filters,
      ...patch,
      page: "page" in patch ? patch.page! : 0,
    });
    setLocal(next);
    // A route change under an open panel moves it to a new entry; keep the
    // marker there so a nested panel's Back still lands on this panel.
    const panel = history.state?.wuActionPanel;
    if (onState) {
      // Only this next controlled-state echo belongs to our own edit. A later
      // restored route must cancel pending weights rather than inherit them.
      publishedControlledState.current = activityFilterQuery(next);
      onState(publishedControlledState.current, push);
      if (panel)
        history.replaceState(spendPanelEntry(history.state, panel), "");
    } else {
      const url = new URL(window.location.href);
      for (const key of activityFilterKeys) url.searchParams.delete(key);
      new URLSearchParams(activityFilterQuery(next)).forEach((value, key) =>
        url.searchParams.append(key, value),
      );
      const historyState = panel
        ? spendPanelEntry(history.state, panel)
        : { ...history.state };
      history.replaceState(historyState, "", url.pathname + url.search);
    }
  }
  function choose(row: ActivityAccount) {
    memory?.set("activityScroll", window.scrollY);
    onChoose(row);
  }
  useEffect(() => {
    const query = new URLSearchParams(state ?? window.location.search);
    if (query.has("slot_th") || query.has("slot_clan")) change({}, false);
    // Legacy URL keys are consumed once; canonical fields win even when empty.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);
  const selectable = visible.filter(
    (row) => row.current_clan_tag && !row.left_clan,
  );
  const selectedRows = data.accounts.filter((row) =>
    selected.includes(row.player_tag),
  );
  const clearedFilters = clearActivityFilters(filters);
  const appliedFilters = appliedActivityFilters(
    filters,
    data.clans,
    memberLabel,
  );
  const effectiveFilters = appliedFilters.filter(
    (filter) =>
      JSON.stringify(normalizeActivityView({ ...filters, ...filter.clear })) !==
      JSON.stringify(filters),
  );
  const hasExtraFilters = effectiveFilters.length > 0;
  const panelFilterCount = effectiveFilters.reduce(
    (total, filter) =>
      total +
      (filter.key === "query" || filter.key === "clans"
        ? 0
        : filter.key === "th"
          ? filters.townHalls.length
          : 1),
    0,
  );
  const countsPending =
    (loading || !!data.activity_updating) && !data.activity_as_of;
  const countText = (view: (typeof activityViews)[number]) =>
    historyOnly
      ? "–"
      : countsPending
        ? "…"
        : error && !data.accounts.length
          ? "–"
          : counts[view];
  const viewLabels = {
    not_attacking: "Not attacking",
    inactive: "Inactive",
    replacements: "Replacements",
    all: "All",
  } as const;
  const findSlots = filters.view === "replacements" &&
    !historyOnly &&
    !(loading && !data.accounts.length) && (
      <FindSlots
        clans={data.clans}
        accounts={data.accounts}
        search={{
          slotWeights: filters.slotWeights,
          clans: filters.clans,
          slotMember: filters.slotMember,
          townHalls: filters.townHalls,
          slotExpanded: filters.slotExpanded,
        }}
        disabled={bulkBusy}
        onSearch={(next) => change(next, false)}
        onChoose={onSlotChoose || choose}
      />
    );
  return (
    <section
      ref={rosterRef}
      className="strike-activity-roster"
      aria-label="Family activity overview"
    >
      {!onRefreshControl && (
        <RefreshControl
          updatedAt={refreshUpdatedAt}
          busy={loading}
          disabled={bulkBusy}
          onRefresh={read}
          showRefresh={!error}
        />
      )}
      <div className="strike-activity-status">
        <div className="strike-activity-status-line">
          <div className="strike-activity-rule-line">
            <p className="strike-activity-rule">
              {activityRuleText(filters, memberLabel)}
            </p>
            <p
              className="strike-activity-summary"
              title={loadedAt ? `Updated ${loadedAt}` : undefined}
            >
              {(error
                ? "Activity unavailable"
                : loading && !data.accounts.length
                  ? "Loading accounts…"
                  : "") ||
                `Showing ${visible.length} of ${data.accounts.length}`}
            </p>
          </div>
          <div className="strike-activity-freshness">
            {data.activity_as_of ? (
              <p className="strike-activity-as-of">
                {data.activity_as_of}
                {data.activity_updating && (
                  <span role="status"> · Refreshing activity…</span>
                )}
              </p>
            ) : data.activity_updating ? (
              <p className="strike-activity-as-of">Loading activity…</p>
            ) : null}
            <div
              className="strike-activity-tracking-slot"
              ref={trackingSlotRef}
            />
          </div>
        </div>
      </div>
      <div
        className="strike-activity-tracking-content"
        ref={trackingContentRef}
      />
      <SectionTabs
        mode="segmented"
        className="strike-activity-tabs section-tabs--flow"
        label="Account views"
        value={filters.view}
        disabled={bulkBusy}
        items={activityViews.map((view) => ({
          id: view,
          label: (
            <>
              {viewLabels[view]} <small>{countText(view)}</small>
            </>
          ),
        }))}
        onChange={(view) => change(activityViewPreset(filters, view))}
      />
      <ListToolbar
        className="strike-activity-toolbar"
        search={
          <div className="roster-ui roster-ui-input strike-activity-search">
            <div className="roster-ui-input-control has-icon">
              <Search className="roster-ui-input-icon" aria-hidden="true" />
              <input
                {...searchInputProps}
                ref={searchInput}
                aria-label="Find account or member"
                type="search"
                value={filters.query}
                maxLength={80}
                placeholder="Name, player tag or Discord ID"
                disabled={bulkBusy}
                onChange={(event) =>
                  change({ query: event.target.value }, false)
                }
              />
              {filters.query && (
                <button
                  type="button"
                  className="strike-activity-search-clear"
                  aria-label="Clear search"
                  disabled={bulkBusy}
                  onClick={() => {
                    change({ query: "" }, false);
                    searchInput.current?.focus();
                  }}
                >
                  <X size={18} aria-hidden="true" />
                </button>
              )}
            </div>
          </div>
        }
        scope={
          <>
            <SectionTabs
              mode="segmented"
              className="strike-clan-type section-tabs--flow"
              label="Clan type"
              value={filters.clanType}
              disabled={bulkBusy}
              items={
                [
                  { id: "all", label: "All" },
                  { id: "main", label: "Main" },
                  { id: "fwa", label: "FWA" },
                ] as const
              }
              onChange={(clanType) => change({ clanType })}
            />
            <button
              type="button"
              className={`roster-ui-button strike-clans-trigger${filters.clans.length ? " is-selected" : ""}`}
              aria-haspopup="dialog"
              aria-expanded={!!clanTrigger}
              disabled={bulkBusy || historyOnly}
              aria-describedby={
                historyOnly ? "strike-clans-history-note" : undefined
              }
              onClick={(event) => setClanTrigger(event.currentTarget)}
            >
              <span>
                {filters.clans.length > 1
                  ? `${filters.clans.length} clans`
                  : filters.clans.length
                    ? data.clans.find((clan) => clan.tag === filters.clans[0])
                        ?.name || filters.clans[0]
                    : "All clans"}
              </span>
              <ChevronDown size={14} aria-hidden="true" />
            </button>
            <div className="strike-toolbar-tools">
              <div className="roster-ui strike-activity-sort">
                <SortTrigger
                  disabled={bulkBusy}
                  aria-expanded={!!sortTrigger}
                  label={activitySortLabels[filters.sort]}
                  grouped={
                    filters.group === "none"
                      ? false
                      : activityGroupLabels[filters.group]
                  }
                  onClick={(event) => setSortTrigger(event.currentTarget)}
                />
              </div>
              <FiltersTrigger
                className="strike-activity-filters-button"
                data-filter-count={panelFilterCount || undefined}
                aria-label={`Filters${panelFilterCount ? ` · ${panelFilterCount}` : ""}`}
                count={panelFilterCount}
                open={!!filterTrigger}
                disabled={bulkBusy}
                onClick={(event) => setFilterTrigger(event.currentTarget)}
              />
              <ActionMenu
                name="Activity"
                items={[
                  ...(overviewActions || []),
                  {
                    id: "copy-list",
                    label: "Copy list",
                    separatorBefore: !!overviewActions?.length,
                    disabled: !visible.length,
                    onAction: () => void copyList(),
                  },
                  ...(canManage && !selecting
                    ? [
                        {
                          id: "select-accounts",
                          label: "Select accounts",
                          disabled: bulkBusy,
                          onAction: () => setSelecting(true),
                        },
                      ]
                    : []),
                ]}
              />
            </div>
          </>
        }
      />
      {historyOnly && (
        <span id="strike-clans-history-note" className="sr-only">
          Clan selection is kept while viewing Left history.
        </span>
      )}
      {hasExtraFilters && (
        <div className="strike-activity-applied">
          {appliedFilters.map((filter) => {
            const next = normalizeActivityView({
              ...filters,
              ...filter.clear,
            });
            // A rule the tab always applies is the rule line above, not a chip.
            if (
              Object.keys(filter.clear).every(
                (key) =>
                  next[key as keyof ActivityFilters] ===
                  filters[key as keyof ActivityFilters],
              )
            )
              return null;
            return (
              <button
                key={filter.key}
                aria-label={`Remove ${filter.label}`}
                onClick={() => change(filter.clear)}
              >
                {filter.label} ×
              </button>
            );
          })}
        </div>
      )}
      {findSlots}
      {detailSlot}
      {clanTrigger && (
        <StrikeClanPanel
          clans={data.clans}
          accounts={visibleActivityAccounts(data.accounts, {
            ...filters,
            clans: [],
          })}
          filters={filters}
          trigger={clanTrigger}
          onClose={() => setClanTrigger(null)}
          onHistoryClose={() => {
            // Back consumed the modal's duplicate entry. Restore its immediate
            // filters in the URL without editing pagination or account selection.
            const url = new URL(window.location.href);
            for (const key of activityFilterKeys) url.searchParams.delete(key);
            new URLSearchParams(activityFilterQuery(filters)).forEach(
              (value, key) => url.searchParams.append(key, value),
            );
            history.replaceState(history.state, "", url.pathname + url.search);
            setClanTrigger(null);
          }}
          onChange={(clans) => change({ clans }, false)}
        />
      )}
      {sortTrigger && (
        <StrikeSortPanel
          filters={filters}
          trigger={sortTrigger}
          onClose={() => setSortTrigger(null)}
          onChange={(patch) => change(patch)}
        />
      )}
      {filterTrigger && (
        <StrikeActivityFiltersPanel
          filters={filters}
          accounts={data.accounts}
          townHallLevels={data.town_hall_levels || []}
          trigger={filterTrigger}
          onClose={() => setFilterTrigger(null)}
          onChange={(next) => change(next, false)}
          onWeightChange={changeWeights}
          restorationVersion={restorationVersion}
          announcement={resultAnnouncement}
          resultText={resultText}
        />
      )}
      {!filterTrigger && (
        <span
          className="sr-only"
          role="status"
          aria-live="polite"
          aria-atomic="true"
        >
          {resultAnnouncement}
        </span>
      )}
      {selectionNotice && <p className="muted">{selectionNotice}</p>}
      {copied && (
        <div className="strike-copy-toast" role="status">
          {copied}
        </div>
      )}
      <LoadError
        message={error}
        note={
          data.accounts.length ? "Showing the last loaded activity." : undefined
        }
        busy={loading}
        disabled={bulkBusy}
        onRetry={read}
      />
      {data.history_warning && (
        <p className="notice error">{data.history_warning}</p>
      )}
      {data.activity_warning && !data.activity_updating && (
        <p className="notice error">{data.activity_warning}</p>
      )}
      {data.weight_warning && (
        <p className="notice error">{data.weight_warning}</p>
      )}
      {data.identity_warning && !data.identity_updating && (
        <p className="muted" role="status">
          {data.identity_warning}
        </p>
      )}
      <h2 className="sr-only" ref={headingRef} tabIndex={-1}>
        Family accounts <small>({visible.length})</small>
      </h2>
      {loading && !data.accounts.length ? (
        <p role="status">Loading family activity…</p>
      ) : !error && !rows.length ? (
        <EmptyState
          title={
            data.accounts.length
              ? "No matching family accounts"
              : "No family accounts observed"
          }
          line={
            data.accounts.length
              ? `No accounts in the ${filters.view.replaceAll("_", " ")} view match these filters.`
              : "Family activity will appear after accounts are observed."
          }
          action={
            hasExtraFilters ? (
              <button onClick={() => change(clearedFilters)}>
                Clear all filters
              </button>
            ) : undefined
          }
        />
      ) : null}
      {canManage && selecting && (
        <div className="strike-activity-select">
          <button
            disabled={bulkBusy}
            aria-pressed={selecting}
            onClick={() => {
              setSelecting(!selecting);
              setSelected([]);
            }}
          >
            {selecting ? "Cancel selection" : "Select"}
          </button>
          {selecting && (
            <>
              <button
                disabled={
                  bulkBusy || selectable.length > 50 || !selectable.length
                }
                onClick={() =>
                  setSelected(selectable.map((row) => row.player_tag))
                }
              >
                Select all ({selectable.length})
              </button>
              <button
                disabled={bulkBusy || !selected.length}
                onClick={() => setSelected([])}
              >
                Clear selection
              </button>
              {selectable.length > 50 && (
                <small>Filter to 50 or fewer to select all.</small>
              )}
            </>
          )}
        </div>
      )}
      {canManage && selecting && (
        <StrikeBulkMark
          rows={selectedRows}
          onRemaining={setSelected}
          onRefresh={read}
          onBusy={bulkWorking}
          onDirty={onDirty}
          onSaved={() => {
            setSelected([]);
            setSelecting(false);
            void read();
          }}
        />
      )}
      <StrikeActivityRows
        rows={rows}
        filters={filters}
        onSort={(sort) =>
          change({
            sort,
            direction:
              filters.sort === sort
                ? filters.direction === "asc"
                  ? "desc"
                  : "asc"
                : "desc",
          })
        }
        selecting={canManage && selecting}
        selected={selected}
        busy={bulkBusy}
        onSelected={setSelected}
        onChoose={choose}
        renderGroup={
          filters.group === "none"
            ? undefined
            : (head, members) => (
                <StrikeGroupHeading
                  head={head}
                  rows={members}
                  profiles={profiles.members}
                  resolving={profiles.loading}
                />
              )
        }
      />
      {pages.length > 1 && (
        <nav
          className="strike-activity-pages"
          aria-label="Family account pages"
        >
          <button disabled={!page} onClick={() => change({ page: page - 1 })}>
            Previous accounts
          </button>
          <span>
            {pageStart + 1}–{pageStart + rows.length} of {visible.length}
          </span>
          <button
            disabled={page >= lastPage}
            onClick={() => change({ page: page + 1 })}
          >
            Next accounts
          </button>
        </nav>
      )}
    </section>
  );
}
