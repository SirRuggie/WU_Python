import type { AnnouncementChannel } from "../announcements";
import { clanCategory } from "../clanManagement/ClanCategories";
import {
  scheduleSummary,
  type Health,
  type OverviewData,
  type OverviewSettings,
} from "../clanManagement/reminderOverview";
import { clanPath } from "../clanManagement/routes";
import type { Clan } from "../clanManagement/types";
import type { UpgradeClan } from "../clanManagement/ThUpgradeOverview";
import type { ReminderSettings } from "../warReminders/types";

export type LogProblem = { label: string; fix: string; cause: string };
export type LogRow = {
  id: string;
  clan: Clan;
  name: string;
  group: string;
  enabled: boolean;
  cadence: string;
  channelId: string | null;
  needsChannel: boolean;
  postedAt: string | null;
  editor: string;
  health?: Health;
  stateLabel?: string;
  problem?: LogProblem | null;
  counts?: Partial<Record<"sent" | "skipped" | "failed" | "uncertain", number>>;
  next_run_at?: string | null;
  group_ends_at?: string | null;
};
export type LogContext = { clans: Clan[]; canViewWarPlans: boolean };
export type LogType = {
  id: string;
  name: string;
  group: string;
  endpoint: string;
  permitted?: (context: LogContext) => boolean;
  applies: (clan: Clan) => boolean;
  load: (response: unknown, context: LogContext) => LogRow[];
};
type SummaryRow = OverviewData<OverviewSettings>["clans"][number] &
  Pick<LogRow, "counts" | "next_run_at" | "group_ends_at" | "problem">;
type SummaryData = { clans: SummaryRow[] };
const everyClan = () => true;
const fwaClan = (clan: Clan) => clanCategory(clan.type).toUpperCase() === "FWA";
function overviewRows(
  value: unknown,
  id: string,
  name: string,
  cadence: (settings: OverviewSettings) => string,
): LogRow[] {
  const data = value as SummaryData;
  return data.clans.map((row) => ({
    id,
    name,
    group: "War",
    clan: row.clan,
    enabled: row.settings.enabled,
    cadence: cadence(row.settings),
    channelId: row.settings.channel_id || null,
    needsChannel: true,
    // War feed exposes board creation time, not a successful Discord post time.
    // Its parts have no delivery timestamp, so they cannot establish Last posted.
    postedAt:
      id === "war-reminders" && row.last_delivery?.status === "sent"
        ? row.last_delivery.at
        : null,
    editor: clanPath({
      tab: "clans",
      tag: row.clan.tag,
      section: id === "war-feed" ? "War feed" : "War reminders",
    }),
    health: row.health,
    counts: row.counts,
    next_run_at: row.next_run_at,
    group_ends_at: row.group_ends_at,
    problem: row.problem,
  }));
}

/** Pages consume this registry, including group names and loaders. */
export const logTypes: readonly LogType[] = [
  {
    id: "war-reminders",
    name: "War reminders",
    group: "War",
    applies: everyClan,
    endpoint: "/manage/war-reminders/overview",
    load: (value) =>
      overviewRows(value, "war-reminders", "War reminders", (settings) =>
        scheduleSummary(settings as ReminderSettings),
      ),
  },
  {
    id: "war-feed",
    name: "War feed",
    group: "War",
    applies: everyClan,
    endpoint: "/manage/war-feed/overview",
    load: (value) =>
      overviewRows(
        value,
        "war-feed",
        "War feed",
        () => "One board for each war",
      ),
  },
  {
    id: "fwa-war-plans",
    name: "FWA war plans",
    group: "War",
    applies: fwaClan,
    endpoint: "/manage/operations/fwa_points/settings",
    permitted: (context) => context.canViewWarPlans,
    load: (value, context) => {
      const fields =
        (value as { fields?: { key: string; value: unknown }[] }).fields || [];
      const setting = fields.find((field) => field.key === "auto_post");
      // The existing server omits this field for callers without admin access.
      if (!setting || typeof setting.value !== "boolean") return [];
      return context.clans.filter(fwaClan).map((clan) => ({
        id: "fwa-war-plans",
        name: "FWA war plans",
        group: "War",
        clan,
        enabled: setting.value === true,
        cadence: "When a new FWA war is seen",
        channelId: null,
        needsChannel: false,
        postedAt: null,
        stateLabel: `Auto-post ${setting.value ? "on" : "off"} for all FWA clans`,
        editor: "/server/fwa?points=settings",
      }));
    },
  },
  {
    id: "th-upgrades",
    name: "TH upgrade alerts",
    group: "Members",
    applies: fwaClan,
    endpoint: "/manage/th-upgrade-alerts/overview",
    load: (value, context) =>
      (value as { clans: UpgradeClan[] }).clans.map((item) => ({
        id: "th-upgrades",
        name: "TH upgrade alerts",
        group: "Members",
        clan: context.clans.find((clan) => clan.tag === item.tag) || {
          tag: item.tag,
          name: item.name,
          type: item.type,
          logo: "",
          revision: "",
        },
        enabled: true,
        cadence: "When a Town Hall upgrade is seen",
        channelId: item.chat_channel_id || null,
        needsChannel: true,
        postedAt:
          item.last_alert?.state === "sent" ? item.last_alert.sent_at : null,
        editor: clanPath({ tab: "clans", tag: item.tag, section: "Channels" }),
        health:
          item.last_alert && item.last_alert.state !== "sent"
            ? {
                category: "attention",
                label:
                  item.last_alert.state === "failed"
                    ? "Alert failed"
                    : "Delivery unconfirmed",
                detail: "Check the channel and review TH upgrades.",
              }
            : undefined,
      })),
  },
];
export function availableLogTypes(context: LogContext, registry = logTypes) {
  return registry.filter((type) => !type.permitted || type.permitted(context));
}
export function logProblem(
  row: LogRow,
  channels: AnnouncementChannel[],
  ready: boolean,
): LogProblem | null {
  if (!row.enabled) return null;
  if (row.problem) return row.problem;
  if (row.needsChannel && !row.channelId)
    return {
      label: "No channel",
      fix: "Select a channel.",
      cause: "no-channel",
    };
  if (row.health?.category === "attention")
    return {
      label: row.health.label || "Not posting",
      fix: row.health.detail || "Review this log's settings.",
      cause: "not-posting",
    };
  if (
    row.channelId &&
    ready &&
    !channels.some((channel) => channel.id === row.channelId)
  )
    return {
      label: "Channel unavailable",
      fix: "Select a new channel.",
      cause: "channel-unavailable",
    };
  return null;
}
export function logGroups(rows: LogRow[]) {
  return [...new Set(rows.map((row) => row.group))].map((name) => ({
    name,
    rows: rows.filter((row) => row.group === name),
  }));
}
