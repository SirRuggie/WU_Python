import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import type { Clan } from "../clanManagement/types";
import { deliveryCounts } from "../clanManagement/reminderOverview";
import type { AnnouncementChannel } from "../announcements";
import {
  availableLogTypes,
  logProblem,
  type LogRow,
  type LogProblem as Problem,
} from "./logTypes";
import { eventTypes, type SettingsResponse } from "../moderationSettingsModel";
import { moderationProblem } from "./moderationProblem";
import LogProblem from "./LogProblem";
import { gameCalendar, countdown, localTime } from "../activity/calendar";
import type { ClanActivity } from "../activity/useClanActivity";
import { useClock } from "../activity/useClock";
import "./ClanLogs.css";
export type HealthAccess = {
  clans: boolean;
  moderation: boolean;
  familyWars: boolean;
  warPlans: boolean;
};
type Issue = {
  id: string;
  count: number;
  name: string;
  problem: Problem;
  href: string;
};
export type ComingEvent = { id: string; title: string; at: number };
export function comingEvents(
  clans: ClanActivity[],
  now: number,
  reminders: LogRow[] = [],
): ComingEvent[] {
  return [
    ...reminders.flatMap((row) => {
      const at = Date.parse(row.next_run_at || "");
      return row.id === "war-reminders" && row.enabled && at > now
        ? [
            {
              id: "reminder:" + row.clan.tag,
              title: row.clan.name + " next reminder",
              at,
            },
          ]
        : [];
    }),
    ...clans.flatMap((clan) => {
      const war = clan.regular;
      const at = war?.ends_at ? war.ends_at * 1000 : 0;
      return at > now && ["inWar", "preparation"].includes(war?.state || "")
        ? [{ id: clan.tag, title: `${clan.name} war ends`, at }]
        : [];
    }),
    ...gameCalendar(now)
      .filter((event) => event.id !== "cwl")
      .map((event) => ({
        id: event.id,
        title: `${event.title} ${event.id !== "season" && event.start > now ? "starts" : "ends"}`,
        at:
          event.id !== "season" && event.start > now ? event.start : event.end,
      })),
  ]
    .filter((event) => event.at > now)
    .sort((a, b) => a.at - b.at || a.id.localeCompare(b.id));
}
export function groupLogIssues(
  rows: LogRow[],
  channels: AnnouncementChannel[],
  ready: boolean,
): Issue[] {
  const groups = new Map<string, Issue>();
  for (const row of rows) {
    const counts =
      row.id === "war-reminders" ? deliveryCounts(row.counts) : null;
    const historical: Problem | null =
      counts && counts.failed > 0
        ? {
            label: "Reminder delivery failed",
            fix: "Review the clan’s reminder history and channel.",
            cause: "delivery-failed",
          }
        : null;
    const current = logProblem(row, channels, ready);
    const problems = new Map(
      [current, historical]
        .filter((problem): problem is Problem => !!problem)
        .map((problem) => [problem.cause, problem]),
    );
    for (const problem of problems.values()) {
      const id = `${row.id}:${problem.cause}`;
      const group = groups.get(id);
      if (group) group.count++;
      else
        groups.set(id, {
          id,
          count: 1,
          name: row.name,
          problem,
          href: `/clans/logs?type=${encodeURIComponent(row.id)}`,
        });
    }
  }
  return [...groups.values()];
}
export function StaffHealthContent({
  issues,
  events,
  now,
  stale = false,
}: {
  issues: Issue[];
  events: ComingEvent[];
  now: number;
  stale?: boolean;
}) {
  const [all, setAll] = useState(false);
  const futureEvents = events.filter((event) => event.at > now);
  if (!issues.length && !futureEvents.length) return null;
  return (
    <div className="staff-health-grid">
      {issues.length > 0 && (
        <section className="card staff-needs-attention">
          <h2>Needs attention</h2>
          {stale && <p role="status">Showing the last successful update.</p>}
          <ul>
            {issues.map((issue) => (
              <li key={issue.id}>
                <a href={issue.href}>
                  {issue.count}{" "}
                  {issue.count === 1
                    ? issue.name
                        .replace(/ logs$/, " log")
                        .replace(/reminders$/, "reminder")
                        .replace(/plans$/, "plan")
                    : issue.name === "War feed"
                      ? "War feeds"
                      : issue.name}{" "}
                  {issue.problem.cause === "no-channel"
                    ? issue.count === 1
                      ? "has no channel"
                      : "have no channel"
                    : issue.problem.cause === "delivery-failed"
                      ? "had failed deliveries in the last 3 days"
                      : issue.problem.cause === "fwa-plan-failed"
                        ? issue.count === 1
                          ? "has a saved failure"
                          : "have saved failures"
                        : "not posting"}
                </a>
                <LogProblem problem={issue.problem} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {futureEvents.length > 0 && (
        <section className="card staff-coming-up">
          <h2>Coming up</h2>
          {stale && <p role="status">Showing the last successful update.</p>}
          <ul>
            {(all ? futureEvents : futureEvents.slice(0, 5)).map((event) => (
              <li key={event.id}>
                <strong>{event.title}</strong>
                <span title={localTime(event.at)}>
                  In {countdown(event.at, now)}
                </span>
              </li>
            ))}
          </ul>
          {futureEvents.length > 5 && (
            <button
              aria-expanded={all}
              onClick={() => setAll((value) => !value)}
            >
              {all ? "Show fewer" : "Show all"}
            </button>
          )}
        </section>
      )}
    </div>
  );
}
export default function StaffLogHealth({
  access,
  refresh,
}: {
  access: HealthAccess;
  refresh: number;
}) {
  const now = useClock();
  const [data, setData] = useState<{
    issues: Issue[];
    clanSources: { id: string; rows: LogRow[] }[];
    events: ComingEvent[];
    wars: ClanActivity[];
    now: number;
    signature: string;
  } | null>(null);
  const [error, setError] = useState("");
  const signature = `${access.clans}:${access.moderation}:${access.familyWars}:${access.warPlans}`;
  useEffect(() => {
    setData(null);
  }, [signature]);
  useEffect(() => {
    let active = true;
    let accessDenied = false;
    const failedSources = new Set<string>();
    async function read<T>(path: string, source: string): Promise<T> {
      try {
        return await api<T>(path);
      } catch (cause) {
        failedSources.add(source);
        if (
          active &&
          cause instanceof ApiError &&
          [401, 403].includes(cause.status)
        ) {
          accessDenied = true;
          setData(null);
          setError(
            "Your access changed. Refresh to check available log health.",
          );
        }
        throw cause;
      }
    }
    async function load() {
      try {
        const now = Date.now();
        const results = await Promise.allSettled([
          access.clans
            ? (async () => {
                const [directory, choices] = await Promise.all([
                  read<{ clans: Clan[] }>("/manage/clans", "Clan directory"),
                  read<{ channels: AnnouncementChannel[] }>(
                    "/manage/clan-choices",
                    "Channel inventory",
                  ),
                ]);
                const context = {
                  clans: directory.clans,
                  canViewWarPlans: access.warPlans,
                };
                const types = availableLogTypes(context);
                const results = await Promise.allSettled(
                  types.map(async (type) =>
                    type
                      .load(await read(type.endpoint, type.name), context)
                      .filter((row) => type.applies(row.clan)),
                  ),
                );
                const sources = results.map((result, index) => {
                  const type = types[index];
                  if (result.status === "fulfilled")
                    return { id: type.id, rows: result.value };
                  failedSources.add(type.name);
                  return { id: type.id, rows: null };
                });
                return { sources, channels: choices.channels };
              })()
            : Promise.resolve({ sources: [], channels: [] }),
          access.moderation
            ? (async () => {
                const settings = await read<SettingsResponse>(
                  "/manage/member-events/settings",
                  "Moderation logs",
                );
                const issues = new Map<string, Issue>();
                for (const event of eventTypes) {
                  const problem = moderationProblem(
                    settings,
                    event.key,
                    settings.channels || [],
                    settings.channels_available !== false &&
                      Array.isArray(settings.channels),
                  );
                  if (!problem) continue;
                  const prior = issues.get(problem.cause);
                  if (prior) prior.count++;
                  else
                    issues.set(problem.cause, {
                      id: `moderation:${problem.cause}`,
                      count: 1,
                      name: "Moderation logs",
                      problem,
                      href: "/moderation?tab=channels",
                    });
                }
                return [...issues.values()];
              })()
            : Promise.resolve([]),
          access.familyWars
            ? read<{ clans: ClanActivity[] }>(
                "/clan-activity?kind=war&scope=family",
                "Upcoming wars",
              ).then((value) => value.clans)
            : Promise.resolve([]),
        ]);
        if (!active) return;
        const denied = results.some(
          (result) =>
            result.status === "rejected" &&
            result.reason instanceof ApiError &&
            [401, 403].includes(result.reason.status),
        );
        if (accessDenied || denied) {
          setData(null);
          setError(
            "Your access changed. Refresh to check available log health.",
          );
          return;
        }
        const [clanResult, moderationResult, warResult] = results;
        if (
          clanResult.status === "rejected" &&
          !failedSources.has("Clan directory") &&
          !failedSources.has("Channel inventory")
        )
          failedSources.add("Clan logs");
        if (moderationResult.status === "rejected")
          failedSources.add("Moderation logs");
        if (warResult.status === "rejected") failedSources.add("Upcoming wars");
        setData((previous) => {
          const prior = previous?.signature === signature ? previous : null;
          const clanSources =
            clanResult.status === "fulfilled"
              ? clanResult.value.sources.map((source) => ({
                  id: source.id,
                  rows:
                    source.rows ??
                    prior?.clanSources.find((old) => old.id === source.id)
                      ?.rows ??
                    [],
                }))
              : prior?.clanSources || [];
          const wars =
            warResult.status === "fulfilled"
              ? (warResult.value as ClanActivity[])
              : prior?.wars || [];
          return {
            wars,
            clanSources,
            issues: [
              ...(clanResult.status === "fulfilled"
                ? groupLogIssues(
                    clanSources.flatMap((source) => source.rows),
                    clanResult.value.channels,
                    true,
                  )
                : prior?.issues.filter(
                    (issue) => !issue.id.startsWith("moderation:"),
                  ) || []),
              ...(moderationResult.status === "fulfilled"
                ? (moderationResult.value as Issue[])
                : prior?.issues.filter((issue) =>
                    issue.id.startsWith("moderation:"),
                  ) || []),
            ],
            events: access.familyWars
              ? comingEvents(
                  wars,
                  now,
                  clanSources.flatMap((source) => source.rows),
                )
              : [],
            now,
            signature,
          };
        });
        setError(
          failedSources.size
            ? `Could not refresh: ${[...failedSources].sort().join(", ")}. Showing the last successful update where available; other sources are current.`
            : "",
        );
      } catch (cause) {
        if (!active) return;
        if (cause instanceof ApiError && [401, 403].includes(cause.status))
          setData(null);
        setError("Log health and upcoming events could not be refreshed.");
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [signature, refresh]);
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {data && data.signature === signature && (
        <StaffHealthContent {...data} now={now} stale={!!error} />
      )}
    </>
  );
}
