import { useState, type ReactNode } from "react";
import type { AnnouncementChannel } from "../announcements";
import type { Clan } from "../clanManagement/types";
import { clanRoute, type ClanRoute } from "../clanManagement/routes";
import CwlPageHeader from "../CwlPageHeader";
import DashboardLink from "../DashboardLink";
import FilterChips from "../FilterChips";
import { searchInputProps } from "../inputProps";
import { formatDateTime } from "../format";
import { relativeTime } from "../commandTime";
import LoadError from "../LoadError";
import { RefreshButton } from "../RefreshControl";
import {
  logGroups,
  logProblem,
  logTypes,
  type LogRow,
  type LogType,
} from "./logTypes";
import { useClanLogs } from "./useClanLogs";
import LogProblem from "./LogProblem";
import "./ClanLogs.css";

export function PostedTime({
  at,
  estimated = false,
}: {
  at: string | null;
  estimated?: boolean;
}) {
  if (!at || !Number.isFinite(Date.parse(at))) return null;
  const date = new Date(at);
  const relative = relativeTime(at);
  return (
    <time
      dateTime={at}
      title={
        (estimated ? "Estimated post time · " : "") +
        formatDateTime(date, { seconds: true })
      }
    >
      Posted {relative}
      {estimated ? " (estimated)" : ""}
    </time>
  );
}
function EditorLink({
  row,
  children,
  onNavigate,
}: {
  row: LogRow;
  children: ReactNode;
  onNavigate?: (route: ClanRoute) => void;
}) {
  const route = clanRoute(row.editor);
  const label = `${typeof children === "string" ? children : "Review settings"} for ${row.name} in ${row.clan.name}`;
  return route && onNavigate ? (
    <DashboardLink
      href={row.editor}
      aria-label={label}
      onNavigate={() => onNavigate(route)}
    >
      {children}
    </DashboardLink>
  ) : (
    <a href={row.editor} aria-label={label}>
      {children}
    </a>
  );
}
export function ClanLogRow({
  row,
  channels,
  channelsReady,
  family = false,
  onNavigate,
}: {
  row: LogRow;
  channels: AnnouncementChannel[];
  channelsReady: boolean;
  family?: boolean;
  onNavigate?: (route: ClanRoute) => void;
}) {
  const channel = channels.find((item) => item.id === row.channelId);
  const problem = logProblem(row, channels, channelsReady);
  return (
    <li className={`clan-log-row${row.enabled ? "" : " is-off"}`}>
      <div className="clan-log-main">
        <strong>{family ? row.clan.name : row.name}</strong>
        <p>{row.cadence}</p>
        <div className="clan-log-meta">
          <span
            className={`roster-ui-status ${row.enabled && row.enabledKnown !== false ? "is-success" : "is-neutral"}`}
          >
            {row.enabledKnown === false
              ? "Unknown"
              : row.enabled
                ? "On"
                : "Off"}
          </span>
          <PostedTime at={row.postedAt} estimated={row.postedAtEstimated} />
        </div>
        {row.stateLabel && <p>{row.stateLabel}</p>}
        {row.health &&
          !["attention", "tracking", "off"].includes(row.health.category) && (
            <p role="status">
              {row.health.label}
              {row.health.detail ? ` · ${row.health.detail}` : ""}
            </p>
          )}
        <LogProblem
          problem={problem}
          hideFix={row.needsChannel && !row.channelId}
        />
      </div>
      <div className="clan-log-destination">
        {row.channelId ? (
          <span className="clan-log-channel">
            {channel ? `#${channel.name}` : "Channel name unavailable"}
          </span>
        ) : row.needsChannel ? (
          <>
            {!problem && <span className="clan-log-channel">No channel</span>}
            <EditorLink row={row} onNavigate={onNavigate}>
              Select a channel
            </EditorLink>
          </>
        ) : (
          <span className="clan-log-channel">Global setting</span>
        )}
        {(row.channelId || !row.needsChannel) && (
          <EditorLink row={row} onNavigate={onNavigate}>
            Review settings
          </EditorLink>
        )}
      </div>
    </li>
  );
}
export function ClanLogsContent({
  rows,
  channels,
  channelsReady,
  clanTag,
  registry = logTypes,
  onNavigate,
}: {
  rows: LogRow[];
  channels: AnnouncementChannel[];
  channelsReady: boolean;
  clanTag?: string;
  registry?: readonly LogType[];
  onNavigate?: (route: ClanRoute) => void;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState(
    () => new URLSearchParams(window.location.search).get("type") || "all",
  );
  const term = query.trim().toLocaleLowerCase();
  const scoped = rows.filter(
    (row) =>
      (!clanTag || row.clan.tag === clanTag) &&
      (filter === "all" || row.id === filter) &&
      `${row.clan.name} ${row.name} ${channels.find((item) => item.id === row.channelId)?.name || ""}`
        .toLocaleLowerCase()
        .includes(term),
  );
  return (
    <>
      {!clanTag && (
        <div className="clan-logs-toolbar">
          <label>
            <span className="sr-only">Search clan logs</span>
            <input
              {...searchInputProps}
              aria-label="Search clan logs"
              value={query}
              placeholder="Search clans or channels"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <FilterChips
            label="Log types"
            value={filter}
            onChange={setFilter}
            className="filter-chips--flow"
            role="group"
            options={[
              { value: "all", label: "All logs" },
              ...registry
                .filter((type) => rows.some((row) => row.id === type.id))
                .map((type) => ({ value: type.id, label: type.name })),
            ]}
          />
        </div>
      )}
      {!scoped.length && <p>No clan logs match this view.</p>}
      {clanTag
        ? logGroups(scoped).map((group) => (
            <section className="clan-log-group" key={group.name}>
              <h3>
                {group.name}
                <span>
                  {
                    group.rows.filter(
                      (row) => row.enabled && row.enabledKnown !== false,
                    ).length
                  }{" "}
                  of {group.rows.length} on
                  {group.rows.some((row) => row.enabledKnown === false)
                    ? " · auto-post state unavailable"
                    : ""}
                </span>
              </h3>
              <ul>
                {group.rows.map((row) => (
                  <ClanLogRow
                    key={`${row.id}:${row.clan.tag}`}
                    row={row}
                    channels={channels}
                    channelsReady={channelsReady}
                    onNavigate={onNavigate}
                  />
                ))}
              </ul>
            </section>
          ))
        : registry.map((type) => {
            const groupRows = scoped.filter((row) => row.id === type.id);
            if (!groupRows.length) return null;
            const attention = groupRows.filter(
              (row) => !!logProblem(row, channels, channelsReady),
            ).length;
            return (
              <details className="clan-log-family" key={type.id}>
                <summary>
                  <strong>{type.name}</strong>
                  <span>
                    {groupRows.length}{" "}
                    {groupRows.length === 1 ? "clan" : "clans"} ·{" "}
                    {
                      groupRows.filter(
                        (row) => row.enabled && row.enabledKnown !== false,
                      ).length
                    }{" "}
                    of {groupRows.length} on
                    {groupRows.some((row) => row.enabledKnown === false)
                      ? " · auto-post state unavailable"
                      : ""}
                  </span>
                  {attention > 0 && (
                    <span className="roster-ui-status is-warning">
                      {attention} {attention === 1 ? "needs" : "need"} attention
                    </span>
                  )}
                </summary>
                <ul>
                  {groupRows.map((row) => (
                    <ClanLogRow
                      key={row.clan.tag}
                      row={row}
                      channels={channels}
                      channelsReady={channelsReady}
                      family
                      onNavigate={onNavigate}
                    />
                  ))}
                </ul>
              </details>
            );
          })}
    </>
  );
}
export default function ClanLogs({
  active,
  clans,
  channels,
  channelsReady,
  canViewWarPlans = false,
  clanTag,
  onNavigate,
}: {
  active: boolean;
  clans: Clan[];
  channels: AnnouncementChannel[];
  channelsReady: boolean;
  canViewWarPlans?: boolean;
  clanTag?: string;
  onNavigate?: (route: ClanRoute) => void;
}) {
  const state = useClanLogs(active, { clans, canViewWarPlans });
  return (
    <section
      className="clan-logs roster-ui"
      aria-label={clanTag ? "Clan logs" : "Family clan logs"}
    >
      <CwlPageHeader
        title={<h2>{clanTag ? "Logs" : "Clan logs"}</h2>}
        description={`Reminders, feeds and alerts for ${clanTag ? "this clan" : "every clan"}.`}
      >
        <RefreshButton
          busy={state.loading}
          onRefresh={state.refresh}
          label="Refresh clan logs"
        />
      </CwlPageHeader>
      <LoadError
        message={state.failures}
        note={
          state.rows.length ? "Showing the last successful update." : undefined
        }
        onRetry={state.refresh}
        busy={state.loading}
      />
      {state.loading && !state.rows.length ? (
        <p role="status">Loading clan logs…</p>
      ) : (
        <ClanLogsContent
          rows={state.rows}
          channels={channels}
          channelsReady={channelsReady}
          clanTag={clanTag}
          onNavigate={onNavigate}
        />
      )}
    </section>
  );
}
