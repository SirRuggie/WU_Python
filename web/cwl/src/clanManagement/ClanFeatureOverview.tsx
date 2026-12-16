import DashboardLink from "../DashboardLink";
import { clanPath } from "./routes";
import SectionTabs from "../SectionTabs";
import FiltersTrigger from "../rosterUi/FiltersTrigger";
import { Search } from "lucide-react";
import { relativeTime } from "../commandTime";
import { countdown } from "../activity/calendar";
import { useClock } from "../activity/useClock";
import { RefreshButton, type RefreshControlProps } from "../RefreshControl";
import ListToolbar from "../rosterUi/ListToolbar";
import { searchInputProps } from "../inputProps";
import { formatDateTime, formatTime } from "../format";
import LoadError from "../LoadError";
import { clanCategory } from "./ClanCategories";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError } from "../api";
import Switch from "../rosterUi/Switch";
import { Button, Chip, Input, StatusPill } from "../rosterUi/primitives";
import type { AnnouncementChannel } from "../announcements";
import type { Clan } from "./types";
import {
  rowHealth,
  destinationIssue,
  deliveryLabel,
  notSetUp,
  reminderStatus,
  setReminderStatus,
  lastSent,
  deliveryCounts,
  nextReminder,
  visibleRows,
  type OverviewFilter,
  type OverviewData,
  type OverviewRow,
  type OverviewSettings,
} from "./reminderOverview";
import ReminderOverviewFilters, {
  noOverviewFilters,
  statusLabels,
  type OverviewFilters,
} from "./ReminderOverviewFilters";
import "./ReminderOverview.css";
import "./FamilyClanToolbar.css";
import "../warReminders/maintenance.css";

export type OverviewListState = {
  status: OverviewFilter;
  query: string;
  category: string;
};
export type OverviewProps = {
  active: boolean;
  channels: AnnouncementChannel[];
  channelsReady: boolean;
  choicesError: string;
  onRetryChoices: () => void;
  onOpen: (clan: Clan, setUp?: boolean) => void;
  returnTag: string | null;
  onAdd: () => void;
  listState?: OverviewListState;
  onListStateChange?: (state: OverviewListState) => void;
  onVisibleClans?: (clans: Clan[]) => void;
  onLoaded?: () => void;
  onRefreshControl?: (control: RefreshControlProps | null) => void;
  editorHref?: (clan: Clan, setUp?: boolean) => string;
};
export type OverviewFeature<S extends OverviewSettings> = {
  slug: string;
  name: string;
  noun: string;
  empty: string;
  note: string;
  summary: (settings: S, names: Map<string, string>, ready: boolean) => string;
  noDelivery: string;
  statusChips?: boolean;
  endpoint?: string;
  /** Per-clan enabled-only settings use their existing overview prefix. */
  settingsEndpoint?: string;
  deliveryName?: (status: string) => string;
  /** Read-only overviews expose destinations and history without settings controls. */
  readOnly?: boolean;
  loading?: string;
  normalize?: (data: unknown) => OverviewData<S>;
  renderSummary?: (data: OverviewData<S>) => ReactNode;
};
// Submitted per-clan saves survive switching log types or remounting the list.
const pendingSaves = new Map<string, Promise<unknown>>();

export default function ClanFeatureOverview<S extends OverviewSettings>({
  feature,
  active,
  channels,
  channelsReady,
  choicesError,
  onRetryChoices,
  onOpen,
  returnTag,
  onAdd,
  listState,
  onListStateChange,
  onVisibleClans,
  onLoaded,
  onRefreshControl,
  editorHref,
}: OverviewProps & { feature: OverviewFeature<S> }) {
  const now = useClock();
  const loadedCallback = useRef(onLoaded);
  loadedCallback.current = onLoaded;
  const [data, setData] = useState<OverviewData<S> | null>(null),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const [query, setQuery] = useState(listState?.query || ""),
    [filters, setFilters] = useState<OverviewFilters>(() => ({
      ...noOverviewFilters,
      filter:
        listState?.status ||
        (feature.statusChips ? reminderStatus(location.search) : "all"),
      category: listState?.category || "",
    })),
    [panelTrigger, setPanelTrigger] = useState<HTMLElement | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({}),
    [busyTags, setBusyTags] = useState<string[]>([]);
  const hasLoaded = useRef(false);
  const generation = useRef(0),
    pending = useRef(false),
    inflight = useRef(new Set<string>()),
    heading = useRef<HTMLHeadingElement>(null);
  const load = useCallback(
    async (afterSave = false) => {
      if (pending.current && !afterSave) return;
      pending.current = true;
      const turn = ++generation.current;
      setLoading(true);
      try {
        if (feature.settingsEndpoint && !hasLoaded.current) {
          const submitted = [...pendingSaves.entries()]
            .filter(([key]) => key.startsWith(feature.settingsEndpoint + "/"))
            .map(([, operation]) => operation.catch(() => {}));
          await Promise.all(submitted);
          if (turn !== generation.current) return;
        }
        const response = await api<OverviewData<S>>(
          feature.endpoint || `/manage/${feature.slug}/overview`,
        );
        const result = feature.normalize
          ? feature.normalize(response)
          : response;
        if (turn === generation.current) {
          hasLoaded.current = true;
          // A row with a save in flight keeps its local state until that save ends.
          setData((old) => ({
            ...result,
            clans: result.clans.map(
              (row) =>
                (inflight.current.has(row.clan.tag) &&
                  old?.clans.find((item) => item.clan.tag === row.clan.tag)) ||
                row,
            ),
          }));
          setError("");
        }
      } catch (e) {
        if (turn === generation.current) {
          if (e instanceof ApiError && [401, 403].includes(e.status))
            setData(null);
          setError(
            e instanceof Error
              ? e.message
              : "Could not load the family overview.",
          );
        }
      } finally {
        if (turn === generation.current) {
          pending.current = false;
          setLoading(false);
        }
      }
    },
    [feature],
  );
  useEffect(() => {
    if (data && active) loadedCallback.current?.();
  }, [data, active]);
  useEffect(() => {
    if (!active) return;
    void load();
    if (returnTag)
      requestAnimationFrame(() => {
        const link = [
          ...(heading.current
            ?.closest("section")
            ?.querySelectorAll<HTMLElement>("[data-clan-edit]") || []),
        ].find((item) => item.dataset.clanEdit === returnTag);
        (link || heading.current)?.focus();
      });
    const timer = feature.statusChips
      ? undefined
      : setInterval(() => {
          if (!document.hidden) void load();
        }, 30000);
    return () => {
      clearInterval(timer);
      ++generation.current;
      pending.current = false;
    };
  }, [active, load, returnTag]);

  function updateList(nextQuery: string, next: OverviewFilters) {
    setQuery(nextQuery);
    setFilters(next);
    onListStateChange?.({
      query: nextQuery,
      status: next.filter,
      category: next.category,
    });
    if (!onListStateChange && feature.statusChips)
      setReminderStatus(next.filter);
  }
  function applyFilters(next: OverviewFilters) {
    updateList(query, next);
  }
  useEffect(() => {
    if (!listState) return;
    setQuery(listState.query);
    setFilters({ filter: listState.status, category: listState.category });
  }, [listState?.status, listState?.query, listState?.category]);
  useEffect(() => {
    if (listState || !feature.statusChips || !active) return;
    const restore = () =>
      setFilters((old) => ({
        ...old,
        filter: reminderStatus(location.search),
      }));
    restore();
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, [feature.statusChips, active, !!listState]);

  function patchRow(tag: string, patch: Partial<OverviewRow<S>>) {
    setData((old) =>
      old
        ? {
            ...old,
            clans: old.clans.map((row) =>
              row.clan.tag === tag ? { ...row, ...patch } : row,
            ),
          }
        : old,
    );
  }
  async function toggle(row: OverviewRow<S>, next: boolean) {
    if (feature.readOnly || row.display?.enabledKnown === false) return;
    const tag = row.clan.tag;
    const endpoint = feature.settingsEndpoint
      ? `${feature.settingsEndpoint}/${encodeURIComponent(tag)}`
      : `/manage/clans/${encodeURIComponent(tag)}/${feature.slug}`;
    if (inflight.current.has(tag) || pendingSaves.has(endpoint)) return;
    inflight.current.add(tag);
    // A load that started before this toggle may finish after it; drop it.
    if (pending.current) {
      ++generation.current;
      pending.current = false;
      setLoading(false);
    }
    setBusyTags([...inflight.current]);
    setRowErrors((old) => ({ ...old, [tag]: "" }));
    const settings = { ...row.settings, enabled: next };
    patchRow(tag, { settings });
    let changedElsewhere = false;
    const operation = api<{ settings: S; revision: string }>(endpoint, "PUT", {
      settings: feature.settingsEndpoint ? { enabled: next } : settings,
      revision: row.revision,
    });
    pendingSaves.set(endpoint, operation);
    try {
      const result = await operation;
      patchRow(tag, {
        settings: { ...settings, ...result.settings },
        revision: result.revision,
      });
    } catch (e) {
      patchRow(tag, { settings: row.settings });
      changedElsewhere = e instanceof ApiError && e.status === 409;
      if (e instanceof ApiError && [401, 403].includes(e.status)) {
        ++generation.current;
        pending.current = false;
        setLoading(false);
        setData(null);
        setError(e.message);
      }
      setRowErrors((old) => ({
        ...old,
        [tag]: e instanceof Error ? e.message : "Could not save. Try again.",
      }));
    } finally {
      if (pendingSaves.get(endpoint) === operation)
        pendingSaves.delete(endpoint);
      inflight.current.delete(tag);
      setBusyTags([...inflight.current]);
    }
    if (changedElsewhere || (feature.settingsEndpoint && pending.current)) {
      pending.current = false;
      await load(true);
    }
  }

  const names = new Map(
      channels
        .filter((c) => [0, 5].includes(c.type))
        .map((c) => [c.id, c.name]),
    ),
    ids = new Set(names.keys());
  const rows = data?.clans || [],
    visible = visibleRows(
      rows,
      query,
      filters.filter,
      names,
      channelsReady,
      filters.category,
    );
  const activeChips: { label: string; clear: Partial<OverviewFilters> }[] = [
    ...(filters.category
      ? [{ label: filters.category, clear: { category: "" } }]
      : []),
    ...(!feature.statusChips && filters.filter !== "all"
      ? [
          {
            label: statusLabels[filters.filter],
            clear: { filter: "all" as const },
          },
        ]
      : []),
  ];
  const renderRow = (row: OverviewRow<S>) => {
    const state = rowHealth(row, ids, channelsReady),
      config = row.settings,
      tag = row.clan.tag,
      setUp = !notSetUp(row),
      missing = setUp && channelsReady && !names.has(config.channel_id),
      issue =
        destinationIssue(row, ids, channelsReady, feature.noun) || missing,
      type = clanCategory(row.clan.type) || "Type not set";
    const line = !setUp
      ? "Not set up"
      : [
          names.has(config.channel_id)
            ? `#${names.get(config.channel_id)}`
            : missing
              ? "Channel missing · select a new one"
              : "Channel name unavailable",
          (row.display?.cadence ||
            feature.summary(config, names, channelsReady)) +
            (config.enabled ? "" : " · saved"),
        ].join(" · ");
    const editor =
      editorHref?.(row.clan, setUp) ||
      (setUp ? row.display?.editor : undefined) ||
      clanPath({
        tab: "clans",
        tag,
        section:
          feature.slug === "war-feed"
            ? "War feed"
            : feature.slug === "war-reminders"
              ? "War reminders"
              : "Channels",
      });
    const delivery = row.display
      ? row.display.postedAt
        ? { at: row.display.postedAt, status: "sent", event: "" }
        : null
      : row.last_delivery;
    const deliveryText = delivery
      ? feature.deliveryName
        ? feature.deliveryName(delivery.status)
        : deliveryLabel(delivery.status)
      : feature.noDelivery;
    return (
      <li
        key={tag}
        className={`overview-row${setUp && !config.enabled ? " is-off" : ""}${state.category === "attention" ? " is-problem" : ""}`}
      >
        <div className="overview-row-text">
          <p className="overview-row-name">
            <strong title={row.clan.name}>{row.clan.name}</strong>
            <span>{type}</span>
          </p>
          <p className="overview-row-line">
            {line}
            {!setUp && (
              <>
                {" "}
                ·{" "}
                {editor.startsWith("/clans/") ? (
                  <DashboardLink
                    className="overview-setup-link"
                    data-clan-edit={tag}
                    href={editor}
                    onPointerDown={(event) => {
                      event.currentTarget.href =
                        editorHref?.(row.clan, setUp) || editor;
                    }}
                    onKeyDown={(event) => {
                      event.currentTarget.href =
                        editorHref?.(row.clan, setUp) || editor;
                    }}
                    onNavigate={() => onOpen(row.clan, setUp)}
                  >
                    Select a channel
                  </DashboardLink>
                ) : (
                  <a className="overview-setup-link" href={editor}>
                    Select a channel
                  </a>
                )}
              </>
            )}
            {setUp && (
              <>
                {" "}
                {delivery || !row.display ? <>· {deliveryText}</> : null}
                {delivery && (
                  <>
                    {" "}
                    <time
                      dateTime={delivery.at}
                      aria-description={
                        row.display?.estimated
                          ? "Estimated post time"
                          : undefined
                      }
                      title={
                        (row.display?.estimated
                          ? "Estimated post time · "
                          : "") + formatDateTime(new Date(delivery.at))
                      }
                    >
                      {feature.statusChips
                        ? relativeTime(delivery.at)
                        : formatDateTime(new Date(delivery.at))}
                    </time>
                  </>
                )}
              </>
            )}
          </p>
          {setUp && state.category === "maintenance" && (
            <p className="notice reminder-maintenance" role="status">
              <strong>{state.label}</strong>
              <span>{state.detail}</span>
            </p>
          )}
          {setUp && state.category === "attention" && (
            <p className="overview-row-issue" role="status">
              {state.label} · {state.detail}
            </p>
          )}
          {rowErrors[tag] && (
            <p className="overview-row-error" role="alert">
              {rowErrors[tag]}
            </p>
          )}
        </div>
        <div className="overview-row-state">
          {!feature.readOnly &&
            setUp &&
            row.display?.enabledKnown !== false && (
              <Switch
                className="log-switch"
                checked={config.enabled}
                disabled={busyTags.includes(tag)}
                problem={state.category === "attention"}
                aria-label={`${feature.name} for ${row.clan.name}`}
                onChange={(next) => void toggle(row, next)}
              />
            )}
          {(feature.readOnly ||
            !setUp ||
            row.display?.enabledKnown === false) && (
            <StatusPill tone="neutral">
              {!setUp
                ? "Not set up"
                : row.display?.enabledKnown === false
                  ? "Unknown"
                  : config.enabled
                    ? "On"
                    : "Off"}
            </StatusPill>
          )}
        </div>
        {setUp &&
          (row.display?.editor && !row.display.editor.startsWith("/clans/") ? (
            <a
              className="overview-edit-link"
              href={row.display.editor}
              aria-label={`Edit ${feature.noun} for ${row.clan.name}`}
            >
              Edit
            </a>
          ) : row.display ? (
            <DashboardLink
              className="overview-edit-link"
              data-clan-edit={tag}
              href={editor}
              onPointerDown={(event) => {
                event.currentTarget.href =
                  editorHref?.(row.clan, setUp) || editor;
              }}
              onKeyDown={(event) => {
                event.currentTarget.href =
                  editorHref?.(row.clan, setUp) || editor;
              }}
              aria-label={`Edit ${feature.noun} for ${row.clan.name}`}
              onNavigate={() => onOpen(row.clan, setUp)}
            >
              Edit
            </DashboardLink>
          ) : (
            <Button
              data-clan-edit={tag}
              aria-label={`${!setUp ? "Set up" : issue ? "Review" : "Edit"} ${feature.noun} for ${row.clan.name}`}
              onClick={() => onOpen(row.clan, setUp)}
            >
              Edit
            </Button>
          ))}
      </li>
    );
  };
  const foldedRows =
    feature.statusChips && filters.filter !== "not_set_up"
      ? visible.filter(notSetUp)
      : [];
  const displayedRows = foldedRows.length
    ? visible.filter((row) => !notSetUp(row))
    : visible;
  const orderedClans = [...displayedRows, ...foldedRows].map((row) => row.clan);
  const visibleSignature = orderedClans.map((clan) => clan.tag).join("|");
  useEffect(() => {
    if (data && active) onVisibleClans?.(orderedClans);
  }, [visibleSignature, data, active, onVisibleClans]);
  const latest = feature.statusChips ? lastSent(rows) : undefined;
  const counts =
    feature.statusChips && Number.isSafeInteger(data?.days) && data!.days! > 0
      ? deliveryCounts(data?.counts)
      : null;
  const checkedAt = Date.parse(data?.generated_at || "");
  useEffect(() => {
    if (!onRefreshControl || !active) return;
    onRefreshControl({
      updatedAt: data?.generated_at || null,
      busy: loading,
      onRefresh: () => load(),
      showRefresh: !error,
    });
    return () => onRefreshControl(null);
  }, [onRefreshControl, active, data?.generated_at, loading, error, load]);
  const next = feature.statusChips
    ? nextReminder(
        rows,
        Number.isFinite(checkedAt) ? Math.max(now, checkedAt) : now,
      )
    : undefined;
  const dueAtLastUpdate =
    feature.statusChips && Number.isFinite(checkedAt)
      ? rows.filter(
          (row) =>
            row.settings.enabled &&
            row.next_run_at &&
            Number.isFinite(Date.parse(row.next_run_at)) &&
            Date.parse(row.next_run_at) <= checkedAt,
        )
      : [];
  return (
    <section
      className="reminder-overview"
      aria-labelledby={`${feature.slug}-overview-title`}
    >
      <h2 id={`${feature.slug}-overview-title`} ref={heading} tabIndex={-1}>
        {feature.name} across your family
      </h2>
      <LoadError
        message={[
          choicesError ? "Channel names could not be refreshed." : "",
          error,
        ]}
        note={data && error ? "Showing the last loaded overview." : undefined}
        disabled={loading}
        onRetry={() => {
          if (error) void load();
          if (choicesError) onRetryChoices();
        }}
      />
      {!data ? (
        <p role="status">
          {error
            ? "Overview unavailable. Select Try again to load your clans."
            : feature.loading || `Loading family ${feature.noun}…`}
        </p>
      ) : (
        <>
          {feature.renderSummary?.(data)}
          <ListToolbar
            className="overview-tools family-clans-toolbar"
            search={
              <Input
                aria-label="Find a clan"
                {...searchInputProps}
                icon={Search}
                type="search"
                value={query}
                placeholder="Clan name, tag or channel…"
                onChange={(event) => updateList(event.target.value, filters)}
              />
            }
            scope={
              feature.statusChips && (
                <SectionTabs
                  mode="segmented"
                  className="section-tabs--flow clan-log-status-scope"
                  label={
                    feature.slug === "war-reminders"
                      ? "Reminder status"
                      : feature.name + " status"
                  }
                  value={filters.filter}
                  items={(
                    [
                      "all",
                      "enabled",
                      "off",
                      "not_set_up",
                      "attention",
                    ] as const
                  ).map((filter) => ({
                    id: filter,
                    label: (
                      <>
                        {statusLabels[filter]}{" "}
                        <span>
                          {
                            visibleRows(
                              rows,
                              query,
                              filter,
                              names,
                              channelsReady,
                              filters.category,
                            ).length
                          }
                        </span>
                      </>
                    ),
                  }))}
                  onChange={(filter) => applyFilters({ ...filters, filter })}
                />
              )
            }
            filters={
              <FiltersTrigger
                count={activeChips.length}
                open={!!panelTrigger}
                aria-haspopup="dialog"
                onClick={(event) => setPanelTrigger(event.currentTarget)}
              />
            }
            actions={
              feature.statusChips &&
              !onRefreshControl && (
                <RefreshButton
                  busy={loading}
                  onRefresh={load}
                  label={
                    feature.slug === "war-reminders"
                      ? "Refresh reminder summaries"
                      : `Refresh ${feature.noun} summaries`
                  }
                />
              )
            }
          />
          {panelTrigger && (
            <ReminderOverviewFilters
              rows={rows}
              readOnly={feature.readOnly}
              showStatus={!feature.statusChips}
              statusLabel={
                feature.slug === "war-reminders"
                  ? "Reminder status"
                  : `${feature.name} status`
              }
              query={query}
              names={names}
              channelsReady={channelsReady}
              filters={filters}
              trigger={panelTrigger}
              onClose={() => setPanelTrigger(null)}
              onApply={(next) => {
                applyFilters(next);
                setPanelTrigger(null);
              }}
            />
          )}
          {feature.statusChips && (
            <>
              {counts && (
                <p className="overview-last-sent">
                  Last {data.days} days: {counts.sent} sent · {counts.skipped}{" "}
                  skipped · {counts.failed} failed
                  {counts.uncertain > 0
                    ? " · " + counts.uncertain + " unconfirmed"
                    : ""}
                </p>
              )}
              {feature.statusChips && !!data.unavailable?.length && (
                <p role="status">
                  {feature.slug === "war-reminders"
                    ? "Some reminder summaries are unavailable. Available totals and next runs are shown."
                    : "Some summaries are unavailable. Available results are shown."}
                </p>
              )}
              {dueAtLastUpdate.map((row) => (
                <p className="overview-last-sent" key={row.clan.tag}>
                  Due at last successful update: {row.clan.name}{" "}
                  <time
                    dateTime={data.generated_at}
                    title={formatDateTime(new Date(data.generated_at))}
                  >
                    {formatTime(new Date(data.generated_at), {
                      format: { hour: "numeric", minute: "2-digit" },
                    })}
                  </time>
                </p>
              ))}
              {next?.next_run_at && (
                <p className="overview-last-sent">
                  Next: {next.clan.name}{" "}
                  <time
                    dateTime={next.next_run_at}
                    title={formatDateTime(new Date(next.next_run_at))}
                  >
                    {Date.parse(next.next_run_at) > now
                      ? "in " + countdown(Date.parse(next.next_run_at), now)
                      : "due now"}
                  </time>
                </p>
              )}
              {latest?.last_delivery && (
                <p className="overview-last-sent">
                  Last sent: {latest.clan.name}{" "}
                  <time
                    dateTime={latest.last_delivery.at}
                    aria-description={
                      latest.display?.estimated
                        ? "Estimated post time"
                        : undefined
                    }
                    title={
                      (latest.display?.estimated
                        ? "Estimated post time · "
                        : "") +
                      formatDateTime(new Date(latest.last_delivery.at))
                    }
                  >
                    {relativeTime(latest.last_delivery.at)}
                  </time>
                </p>
              )}
            </>
          )}
          {activeChips.length > 0 && (
            <div className="overview-applied">
              {activeChips.map((chip) => (
                <Chip
                  key={chip.label}
                  removeLabel={`Remove filter ${chip.label}`}
                  onRemove={() => applyFilters({ ...filters, ...chip.clear })}
                >
                  {chip.label}
                </Chip>
              ))}
              <Button onClick={() => applyFilters(noOverviewFilters)}>
                Clear all
              </Button>
            </div>
          )}
          <p className="overview-meta">
            <span role="status">
              {visible.length} of {rows.length} clans
            </span>{" "}
            · Updated{" "}
            {formatTime(new Date(data.generated_at), {
              format: { hour: "numeric", minute: "2-digit" },
            })}{" "}
            {feature.statusChips
              ? " · refresh on request"
              : " · refreshes every 30s"}
          </p>
          {!rows.length ? (
            <div className="overview-empty">
              <h3>
                {feature.readOnly ? "No FWA clans" : "Your family starts here"}
              </h3>
              {feature.empty && <p>{feature.empty}</p>}
              <Button onClick={onAdd}>Add a clan</Button>
            </div>
          ) : !visible.length ? (
            <div className="overview-empty">
              <h3>
                {filters.filter === "attention" && !query && !filters.category
                  ? "No clans need attention"
                  : "No matching clans"}
              </h3>
              <p>
                {filters.filter === "attention" && !query && !filters.category
                  ? "No issues are flagged in the latest stored checks."
                  : "Try another name or clear the filters."}
              </p>
              <Button
                onClick={() => {
                  updateList("", noOverviewFilters);
                }}
              >
                Show all clans
              </Button>
            </div>
          ) : (
            <ul
              className="overview-list"
              aria-label={`${feature.name} by clan`}
            >
              {displayedRows.map(renderRow)}
              {foldedRows.length > 0 && (
                <li className="overview-not-set-up">
                  <details>
                    <summary>
                      {foldedRows.length}{" "}
                      {foldedRows.length === 1 ? "clan" : "clans"} not set up ·
                      Show
                    </summary>
                    <ul className="overview-list">
                      {foldedRows.map(renderRow)}
                    </ul>
                  </details>
                </li>
              )}
            </ul>
          )}
          {feature.note && <p className="overview-note">{feature.note}</p>}
        </>
      )}
    </section>
  );
}
