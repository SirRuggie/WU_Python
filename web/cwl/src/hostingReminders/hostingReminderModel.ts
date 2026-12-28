import type { Season } from "../api";
import type { Clan } from "../clanManagement/types";
import {
  scheduleSummary,
  type OverviewData,
} from "../clanManagement/reminderOverview";
import type { LazyReminderData } from "../lazyWarReminders";
import type { RosterClan } from "../roster";

export type HostingReminderAction = "setup" | "edit" | "channel" | "review";
export type HostingReminderLine = {
  label: string;
  detail: string;
  tone: "on" | "muted" | "setup" | "error";
  action: HostingReminderAction | null;
};
export type HostingReminderSeason = "same" | "future" | "hidden" | "unknown";
export function hostingReminderSeason(
  season: Pick<Season, "cwl_month" | "status" | "history_only"> | null,
  memberMonth: string | null,
): HostingReminderSeason {
  if (!season || season.status === "archived" || season.history_only)
    return "hidden";
  const month = season.cwl_month;
  const valid = (value: string | null | undefined): value is string =>
    !!value && /^\d{4}-(0[1-9]|1[0-2])$/.test(value);
  if (!valid(month) || !valid(memberMonth)) return "unknown";
  return month < memberMonth
    ? "hidden"
    : month > memberMonth
      ? "future"
      : "same";
}
export function mainHostingReminderLine(
  clan: RosterClan,
  overview: OverviewData,
  family: Clan[],
  writable: boolean,
): HostingReminderLine | null {
  if (!clan.pool || clan.archived || clan.awaiting) return null;
  const row = overview.clans.find((item) => item.clan.tag === clan.tag);
  const action = (value: HostingReminderAction) => (writable ? value : null);
  const familyClan = family.find((item) => item.tag === clan.tag);
  if (!familyClan) {
    if (overview.unavailable?.includes("clan_identity")) return null;
    return {
      label: "Not in Family clans",
      detail: "No reminders or war tracking",
      tone: "setup",
      action: action("setup"),
    };
  }
  if (!familyClan.type)
    return {
      label: "Reminders not set up",
      detail: "",
      tone: "setup",
      action: action("setup"),
    };
  if (!row)
    return overview.unavailable?.includes(clan.tag)
      ? null
      : {
          label: "Reminders not set up",
          detail: "",
          tone: "setup",
          action: action("setup"),
        };
  if (
    row.health.category === "attention" &&
    overview.unavailable?.includes(clan.tag)
  )
    return {
      label: "Reminders need attention",
      detail: row.health.label,
      tone: "error",
      action: action("review"),
    };
  if (row.settings.enabled && !row.settings.channel_id)
    return {
      label: "No reminder channel",
      detail: "",
      tone: "error",
      action: action("channel"),
    };
  if (row.health.category === "not_configured")
    return {
      label: "Reminders not set up",
      detail: "",
      tone: "setup",
      action: action("setup"),
    };
  if (!row.settings.enabled)
    return {
      label: "Reminders off",
      detail: "",
      tone: "muted",
      action: action("edit"),
    };
  if (
    row.health.category === "pending" ||
    row.health.category === "maintenance"
  )
    return {
      label: row.health.label,
      detail: "",
      tone: "muted",
      action: action("edit"),
    };
  if (row.health.category === "attention")
    return {
      label: "Reminders need attention",
      detail: row.health.label,
      tone: "error",
      action: action("review"),
    };
  return {
    label: "Reminders on",
    detail: scheduleSummary(row.settings),
    tone: "on",
    action: action("edit"),
  };
}
export function lazyHostingReminderLine(
  clan: RosterClan,
  data: LazyReminderData,
  visibility: HostingReminderSeason,
  month: string | null,
  overview: OverviewData | null,
  writable: boolean,
  family?: Clan[] | null,
): HostingReminderLine | null {
  if (
    !clan.pool ||
    clan.archived ||
    clan.awaiting ||
    visibility === "hidden" ||
    visibility === "unknown"
  )
    return null;
  if (visibility === "future") {
    if (!month) return null;
    const name = new Intl.DateTimeFormat("en", {
      month: "long",
      timeZone: "UTC",
    }).format(new Date(`${month}-01T00:00:00Z`));
    return {
      label: `Starts with ${name} CWL`,
      detail: "Shared schedule",
      tone: "muted",
      action: null,
    };
  }
  const row = data.clans.find((item) => item.tag === clan.tag);
  if (!row) return null;
  const own = overview?.clans.find((item) => item.clan.tag === clan.tag);
  const familyClan = family?.find((item) => item.tag === clan.tag);
  if (
    overview &&
    familyClan &&
    !own &&
    !overview.unavailable?.includes(clan.tag) &&
    !overview.unavailable?.includes("clan_identity")
  )
    return {
      label: "Reminders off",
      detail: "Not active in Family clans",
      tone: "muted",
      action: null,
    };
  if (row.own_reminders) {
    if (!own)
      return overview
        ? {
            label: "Reminder status unavailable",
            detail: "Own schedule",
            tone: "error",
            action: null,
          }
        : {
            label: "Reminders on",
            detail: "Own schedule",
            tone: "on",
            action: null,
          };
    const ownLine = mainHostingReminderLine(
      clan,
      overview!,
      family || [{ ...own.clan, type: own.clan.type || "CWL" }],
      writable,
    );
    if (!ownLine) return null;
    return {
      ...ownLine,
      detail: `Own schedule${ownLine.detail ? ` · ${ownLine.detail}` : ""}`,
    };
  }
  if (row.health === "attention")
    return {
      label: "Reminders need attention",
      detail: "",
      tone: "error",
      action: writable ? "review" : null,
    };
  if (row.health === "waiting" || row.health === "maintenance")
    return {
      label: "Waiting for a check",
      detail: "Shared schedule",
      tone: "muted",
      action: null,
    };
  return {
    label: row.health === "ok" ? "Reminders on" : "Reminders off",
    detail: "Shared schedule",
    tone: row.health === "ok" ? "on" : "muted",
    action: null,
  };
}
export function mainHostingReminderSummary(lines: HostingReminderLine[]) {
  const counts = { on: 0, off: 0, setup: 0, attention: 0 };
  for (const line of lines) {
    if (line.tone === "setup") counts.setup++;
    else if (line.tone === "error") counts.attention++;
    else if (line.label === "Reminders off") counts.off++;
    else if (line.label === "Reminders on") counts.on++;
  }
  return [
    [counts.on, "on"],
    [counts.off, "off"],
    [counts.setup, "to set up"],
    [
      counts.attention,
      counts.attention === 1 ? "needs attention" : "need attention",
    ],
  ]
    .filter(([count]) => count)
    .map(([count, label]) => `${count} ${label}`)
    .join(" · ");
}
export function sharedLazyReminderSummary(
  data: LazyReminderData,
  channelName = "",
) {
  return {
    label: `Shared Lazy schedule ${data.settings.enabled ? "on" : "off"}`,
    detail: [
      channelName ? `#${channelName.replace(/^#/, "")}` : "",
      scheduleSummary({ ...data.settings, audience: "remaining" }),
    ]
      .filter(Boolean)
      .join(" · "),
  };
}
