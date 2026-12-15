import { AWAITING_CLAN_TYPE } from "../clanManagement/ClanCategories";
import HelpButton from "../HelpButton";
import { type ReactNode } from "react";
import type { AnnouncementChannel } from "../announcements";
import type { Clan } from "../clanManagement/types";
import { clanRoute, type ClanRoute } from "../clanManagement/routes";
import CwlPageHeader from "../CwlPageHeader";
import DashboardLink from "../DashboardLink";
import { formatDateTime } from "../format";
import { relativeTime } from "../commandTime";
import LoadError from "../LoadError";
import RefreshControl from "../RefreshControl";
import { logGroups, logProblem, type LogRow, type LogType } from "./logTypes";
import { useClanLogs } from "./useClanLogs";
import LogProblem from "./LogProblem";
import "./ClanLogs.css";
import ClanLogsOverview from "./ClanLogsOverview";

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
      aria-description={estimated ? "Estimated post time" : undefined}
      title={
        (estimated ? "Estimated post time · " : "") +
        formatDateTime(date, { seconds: true })
      }
    >
      Posted {relative}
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
  if (
    row.needsChannel &&
    !row.channelId &&
    problem?.cause !== "strike-notice-delivery"
  )
    return (
      <li className="clan-log-row">
        <div className="clan-log-main">
          <strong>{family ? row.clan.name : row.name}</strong>
          <p>
            Not set up ·{" "}
            <EditorLink row={row} onNavigate={onNavigate}>
              Select a channel
            </EditorLink>
          </p>
        </div>
      </li>
    );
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
          {row.enabled &&
            row.enabledKnown !== false &&
            row.clan.type === AWAITING_CLAN_TYPE && (
              <span>Paused: Awaiting</span>
            )}
          <PostedTime at={row.postedAt} estimated={row.postedAtEstimated} />
        </div>
        {row.health &&
          !["attention", "tracking", "off"].includes(row.health.category) && (
            <p role="status">
              {row.health.label}
              {row.health.detail ? ` · ${row.health.detail}` : ""}
            </p>
          )}
        <LogProblem
          problem={problem}
          hideFix={
            row.needsChannel &&
            !row.channelId &&
            problem?.cause !== "strike-notice-delivery"
          }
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
  onNavigate,
}: {
  rows: LogRow[];
  channels: AnnouncementChannel[];
  channelsReady: boolean;
  clanTag?: string;
  registry?: readonly LogType[];
  onNavigate?: (route: ClanRoute) => void;
}) {
  const scoped = rows.filter((row) => !clanTag || row.clan.tag === clanTag);
  return (
    <>
      {!scoped.length && <p>No clan logs match this view.</p>}
      {logGroups(scoped).map((group) => (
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
                ? " · log settings unavailable"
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
      ))}
    </>
  );
}

export default function ClanLogs({
  active,
  clans,
  channels,
  channelsReady,
  canViewWarPlans = false,
  onOpenFwaPointsSettings,
  clanTag,
  onNavigate,
}: {
  active: boolean;
  clans: Clan[];
  channels: AnnouncementChannel[];
  channelsReady: boolean;
  canViewWarPlans?: boolean;
  onOpenFwaPointsSettings?: () => void;
  clanTag?: string;
  onNavigate?: (route: ClanRoute) => void;
}) {
  const exactTag =
    clans.find((clan) => clan.tag === clanTag)?.type === AWAITING_CLAN_TYPE
      ? clanTag
      : undefined;
  const state = useClanLogs(active && !!clanTag, {
    clans,
    canViewWarPlans,
    exactTag,
  });
  if (!clanTag)
    return (
      <ClanLogsOverview
        active={active}
        clans={clans}
        channels={channels}
        channelsReady={channelsReady}
        choicesError=""
        onRetryChoices={() => {}}
        canViewWarPlans={canViewWarPlans}
        onOpenFwaPointsSettings={onOpenFwaPointsSettings}
        returnTag={null}
        onAdd={() => onNavigate?.({ tab: "clans" })}
        onOpenLog={(clan, section) =>
          onNavigate?.({ tab: "clans", tag: clan.tag, section })
        }
      />
    );
  return (
    <section
      className="clan-logs roster-ui"
      aria-label={clanTag ? "Clan logs" : "Family clan logs"}
    >
      <CwlPageHeader
        help={
          <HelpButton title="About Clan logs">
            <p>
              <strong>Features</strong> Review reminders, feeds and alerts by
              clan.
            </p>
            <p>
              <strong>Status</strong> Inspect destination and delivery problems.
            </p>
            <p>
              <strong>Settings</strong> Select a feature to review its saved
              controls.
            </p>
          </HelpButton>
        }
        title={<h2>{clanTag ? "Logs" : "Clan logs"}</h2>}
        description={`Reminders, feeds and alerts for ${clanTag ? "this clan" : "every clan"}.`}
      >
        <RefreshControl
          updatedAt={state.updatedAt}
          busy={state.loading}
          onRefresh={state.refresh}
          refreshLabel="Refresh clan logs"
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
