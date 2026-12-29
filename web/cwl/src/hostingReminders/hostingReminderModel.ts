import type { Season } from "../api";
import type { Clan } from "../clanManagement/types";
import { AWAITING_CLAN_TYPE } from "../clanManagement/ClanCategories";
import {
  scheduleSummary,
  type OverviewData,
  type OverviewRow,
} from "../clanManagement/reminderOverview";
import type { LazyReminderData } from "../lazyWarReminders";
import type { RosterClan } from "../roster";

export function hasHostingLazySchedule(
  data: LazyReminderData | null | undefined,
): data is LazyReminderData {
  return (
    typeof data?.settings?.enabled === "boolean" &&
    typeof data.settings.channel_id === "string" &&
    typeof data.settings.war_started === "boolean" &&
    Array.isArray(data.settings.minutes) &&
    data.settings.minutes.every(Number.isFinite) &&
    Array.isArray(data.clans) &&
    data.clans.every(
      (row) =>
        typeof row?.tag === "string" &&
        typeof row.name === "string" &&
        typeof row.own_reminders === "boolean" &&
        typeof row.health === "string",
    )
  );
}

export type HostingReminderAction = "setup" | "edit" | "channel" | "review";
export type HostingReminderLine = {
  icon?: "bell" | "off" | "warning" | "clock";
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
function unavailableLine(detail = ""): HostingReminderLine {
  return {
    label: "Reminder status unavailable",
    detail,
    tone: "error",
    icon: "warning",
    action: null,
  };
}
function savedReminderLine(
  row: OverviewRow | undefined,
  writable: boolean,
): HostingReminderLine {
  const action = (value: HostingReminderAction) => (writable ? value : null);
  if (
    !row ||
    (row.health.category === "not_configured" &&
      !row.settings.enabled &&
      !row.settings.channel_id)
  )
    return {
      label: "Reminders not set up",
      detail: "",
      tone: "setup",
      icon: "off",
      action: action("setup"),
    };
  if (row.settings.enabled && !row.settings.channel_id)
    return {
      label: "No reminder channel",
      detail: "",
      tone: "error",
      icon: "warning",
      action: action("channel"),
    };
  if (!row.settings.enabled)
    return {
      label: "Reminders off",
      detail: "",
      tone: "muted",
      icon: "off",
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
      icon: "clock",
      action: action("edit"),
    };
  if (row.health.category === "attention")
    return {
      label: "Reminders need attention",
      detail: row.health.label,
      tone: "error",
      icon: "warning",
      action: action("review"),
    };
  return {
    label: "Reminders on",
    detail: scheduleSummary(row.settings),
    tone: "on",
    icon: "bell",
    action: action("edit"),
  };
}
function unavailableOwnLine(
  clan: RosterClan,
  overview: OverviewData,
  writable: boolean,
): HostingReminderLine | null {
  if (
    !overview.unavailable?.includes(clan.tag) &&
    !overview.unavailable?.includes("clan_identity")
  )
    return null;
  const row = overview.clans.find((item) => item.clan.tag === clan.tag);
  if (
    overview.unavailable.includes(clan.tag) &&
    row?.health.category === "attention" &&
    row.health.label === "Summary unavailable"
  )
    return {
      label: "Reminders need attention",
      detail: row.health.label,
      tone: "error",
      icon: "warning",
      action: writable ? "review" : null,
    };
  // Count/next-run failures add tags without invalidating saved settings.
  // Identity omissions affect missing rows, not independently valid rows.
  return row ? null : unavailableLine();
}
function familyGate(
  clan: RosterClan,
  overview: OverviewData,
  family: Clan[],
  writable: boolean,
  own: boolean,
): HostingReminderLine | null {
  const member = family.find((item) => item.tag === clan.tag);
  if (!member)
    return {
      label: "Not in Family clans",
      detail: own ? "No reminders are sent" : "No reminders or war tracking",
      tone: "setup",
      icon: "off",
      action: writable ? "setup" : null,
    };
  if (member.type === AWAITING_CLAN_TYPE)
    return {
      label: "Reminders off",
      detail: "Awaiting in Family clans",
      tone: "muted",
      icon: "off",
      action: null,
    };
  if (own && !overview.clans.some((item) => item.clan.tag === clan.tag))
    return {
      label: "Reminders off",
      detail: "Not active in Family clans",
      tone: "muted",
      icon: "off",
      action: null,
    };
  return null;
}
export function mainHostingReminderLine(
  clan: RosterClan,
  overview: OverviewData | null,
  family: Clan[] | null,
  writable: boolean,
): HostingReminderLine | null {
  if (!clan.pool || clan.archived || clan.awaiting) return null;
  if (!overview || !family) return unavailableLine();
  return (
    unavailableOwnLine(clan, overview, writable) ||
    (!overview.unavailable?.includes("clan_identity")
      ? familyGate(clan, overview, family, writable, false)
      : null) ||
    savedReminderLine(
      overview.clans.find((item) => item.clan.tag === clan.tag),
      writable,
    )
  );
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
  const row = data.clans.find((item) => item.tag === clan.tag);
  if (!row && visibility !== "future") return null;
  const own = overview?.clans.find((item) => item.clan.tag === clan.tag);
  const unavailable = overview
    ? unavailableOwnLine(clan, overview, writable)
    : null;
  // The Lazy worker allows shared hosts without a Family row. Only own
  // schedules need active Family membership; Awaiting excludes both paths.
  const usesOwnSchedule = !!(
    row?.own_reminders ||
    (!row && own?.settings.enabled)
  );
  const member = family?.find((item) => item.tag === clan.tag);
  // A successfully read explicit type remains evidence even if the independent
  // overview failed. Missing membership, in contrast, needs both reads.
  if (member?.type === AWAITING_CLAN_TYPE)
    return {
      label: "Reminders off",
      detail: "Awaiting in Family clans",
      tone: "muted",
      icon: "off",
      action: null,
    };
  const gate =
    overview &&
    family &&
    !unavailable &&
    !overview.unavailable?.includes("clan_identity") &&
    !overview.unavailable?.includes(clan.tag) &&
    (usesOwnSchedule || !!member)
      ? familyGate(clan, overview, family, writable, true)
      : null;
  if (gate) return gate;
  // The Lazy endpoint lists current-month hosts only. A future-only host can
  // still have an enabled own schedule in the authorized Family overview.
  if (usesOwnSchedule) {
    const line =
      unavailable ||
      (overview
        ? own
          ? savedReminderLine(own, writable)
          : unavailableLine()
        : {
            label: "Reminders on",
            detail: "",
            tone: "on" as const,
            icon: "bell" as const,
            action: null,
          });
    return {
      ...line,
      detail: `Own schedule${line.detail ? ` · ${line.detail}` : ""}`,
    };
  }
  if (!data.settings.enabled)
    return {
      label: "Reminders off",
      detail: "Shared schedule",
      tone: "muted",
      icon: "off",
      action: null,
    };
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
      icon: "clock",
      action: null,
    };
  }
  if (row?.health === "attention")
    return {
      label: "Reminders need attention",
      detail: "",
      tone: "error",
      icon: "warning",
      action: writable ? "review" : null,
    };
  if (row?.health === "waiting" || row?.health === "maintenance")
    return {
      label: "Waiting for a check",
      detail: "Shared schedule",
      tone: "muted",
      icon: "clock",
      action: null,
    };
  return {
    label: row?.health === "ok" ? "Reminders on" : "Reminders off",
    detail: "Shared schedule",
    tone: row?.health === "ok" ? "on" : "muted",
    icon: row?.health === "ok" ? "bell" : "off",
    action: null,
  };
}
export function mainHostingReminderSummary(lines: HostingReminderLine[]) {
  const counts = {
    on: 0,
    off: 0,
    setup: 0,
    attention: 0,
    waiting: 0,
    unavailable: 0,
  };
  for (const line of lines) {
    if (line.label === "Reminder status unavailable") counts.unavailable++;
    else if (line.tone === "setup") counts.setup++;
    else if (line.tone === "error") counts.attention++;
    else if (line.label === "Reminders off") counts.off++;
    else if (line.label === "Reminders on") counts.on++;
    else if (line.tone === "muted") counts.waiting++;
  }
  return [
    [counts.on, "on"],
    [counts.off, "off"],
    [counts.setup, "to set up"],
    [counts.waiting, "waiting"],
    [counts.unavailable, "unavailable"],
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
