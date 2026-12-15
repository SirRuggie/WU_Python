import type { AnnouncementChannel } from "../announcements";
import { clanCategory } from "../clanManagement/ClanCategories";
import {
  scheduleSummary,
  deliveryCounts,
  type Health,
  type OverviewData,
  type OverviewSettings,
} from "../clanManagement/reminderOverview";
import { clanPath } from "../clanManagement/routes";
import type { Clan } from "../clanManagement/types";
import type { UpgradeClan } from "../clanManagement/ThUpgradeHistory";
import type { OverviewFeature } from "../clanManagement/ClanFeatureOverview";
import type { ReminderSettings } from "../warReminders/types";

export type LogProblem = { label: string; fix: string; cause: string };
export type LogRow = {
  id: string;
  clan: Clan;
  name: string;
  group: string;
  enabled: boolean;
  enabledKnown?: boolean;
  revision?: string;
  cadence: string;
  channelId: string | null;
  needsChannel: boolean;
  postedAt: string | null;
  postedAtEstimated?: boolean;
  editor: string;
  health?: Health;
  problem?: LogProblem | null;
  counts?: Partial<Record<"sent" | "skipped" | "failed" | "uncertain", number>>;
  next_run_at?: string | null;
  next_event?: string | null;
  group_ends_at?: string | null;
};
export type LogContext = {
  exactTag?: string;
  clans: Clan[];
  canViewWarPlans: boolean;
};
export type LogType = {
  id: string;
  name: string;
  group: string;
  endpoint: string;
  permitted?: (context: LogContext) => boolean;
  overview?: {
    label: string;
    noun: string;
    readOnly: boolean;
    settingsEndpoint?: string;
    section:
      | "War reminders"
      | "War feed"
      | "Strike notices"
      | "Channels"
      | "TH upgrades";
  };
  applies: (clan: Clan) => boolean;
  load: (response: unknown, context: LogContext) => LogRow[];
};
type SummaryRow = OverviewData<OverviewSettings>["clans"][number] &
  Pick<LogRow, "counts" | "next_run_at" | "group_ends_at" | "problem">;
type SummaryData = { clans: SummaryRow[]; unavailable?: string[] };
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
    health:
      data.unavailable?.includes(row.clan.tag) &&
      row.health?.category !== "attention"
        ? {
            category: "pending",
            label: "Summary unavailable",
            detail: "Some reminder counts or next runs could not be loaded.",
          }
        : row.health,
    counts: row.counts,
    next_run_at: row.next_run_at,
    next_event: row.next_event,
    group_ends_at: row.group_ends_at,
    problem: row.problem,
  }));
}

/** Pages consume this registry, including group names and loaders. */
export const logTypes: readonly LogType[] = [
  {
    id: "war-reminders",
    overview: {
      label: "War reminders",
      noun: "reminders",
      readOnly: false,
      section: "War reminders",
    },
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
    overview: {
      label: "War feed",
      noun: "war feed",
      readOnly: false,
      section: "War feed",
    },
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
    id: "strike-notices",
    overview: {
      label: "Strike notices",
      noun: "strike notices",
      readOnly: false,
      section: "Strike notices",
    },
    name: "Strike notices",
    group: "War",
    applies: everyClan,
    endpoint: "/manage/strike-notices/overview",
    load: (value) => {
      const data = value as SummaryData;
      return data.clans.map((row) => ({
        id: "strike-notices",
        name: "Strike notices",
        group: "War",
        clan: row.clan,
        enabled: row.settings.enabled,
        enabledKnown: typeof row.settings.enabled === "boolean",
        revision: row.revision,
        cadence: "After each war with new strikes",
        channelId: row.settings.channel_id || null,
        needsChannel: true,
        postedAt:
          (row as SummaryRow & { last_posted_at?: string }).last_posted_at ||
          null,
        health: row.health,
        editor: clanPath({
          tab: "clans",
          tag: row.clan.tag,
          section: "Strike notices",
        }),
      }));
    },
  },
  {
    id: "fwa-war-plans",
    overview: {
      label: "FWA war plans",
      noun: "war plans",
      readOnly: false,
      settingsEndpoint: "/manage/fwa-war-plans",
      section: "Channels",
    },
    name: "FWA war plans",
    group: "War",
    applies: fwaClan,
    endpoint: "/manage/fwa-war-plans/overview",
    permitted: (context) => context.canViewWarPlans,
    load: (value, context) => {
      const data = value as {
        auto_post?: boolean;
        unavailable?: string[];
        clans?: {
          tag: string;
          name: string;
          type: string;
          channel_id?: string | null;
          state: string | null;
          sent_at?: string | null;
          settings?: { enabled: boolean } | null;
          revision?: string | null;
        }[];
      };
      return (data.clans || []).flatMap((item) => {
        const clan = context.clans.find((clan) => clan.tag === item.tag);
        if (!clan || !fwaClan(clan)) return [];
        const unavailable =
          data.unavailable?.includes(item.tag) ||
          !["idle", "claimed", "sent", "failed"].includes(item.state || "");
        return [
          {
            id: "fwa-war-plans",
            name: "FWA war plans",
            group: "War",
            clan,
            enabled: item.settings?.enabled === true,
            enabledKnown:
              typeof item.settings?.enabled === "boolean" &&
              typeof item.revision === "string" &&
              item.revision.length > 0,
            revision: item.revision || "",
            cadence: "When a new FWA war is seen",
            channelId: item.channel_id || null,
            needsChannel: true,
            postedAt:
              item.state === "sent" && !unavailable
                ? item.sent_at || null
                : null,
            // The endpoint does not distinguish finish-time estimates from seeded receipts.
            postedAtEstimated: true,
            problem:
              item.state === "failed" && !unavailable
                ? {
                    label: "War plan failed",
                    fix: "Check the clan channel and review FWA war plans.",
                    cause: "fwa-plan-failed",
                  }
                : null,
            health: unavailable
              ? {
                  category: "pending" as const,
                  label: "Summary unavailable",
                  detail: "Could not load this clan’s war plan state.",
                }
              : item.state === "failed"
                ? {
                    category: "attention" as const,
                    label: "War plan failed",
                    detail: "Check the clan channel and review FWA war plans.",
                  }
                : item.state === "claimed"
                  ? {
                      category: "pending" as const,
                      label: "Delivery unconfirmed",
                      detail:
                        "Check the clan channel before sending another plan.",
                    }
                  : item.state === "idle"
                    ? {
                        category: "pending" as const,
                        label: "No recent war plan",
                        detail: "",
                      }
                    : undefined,
            editor: "/server/fwa?points=settings",
          },
        ];
      });
    },
  },
  {
    id: "th-upgrades",
    overview: {
      label: "TH upgrades",
      noun: "TH upgrades",
      readOnly: false,
      settingsEndpoint: "/manage/th-upgrade-alerts",
      section: "TH upgrades",
    },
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
        enabled: item.settings?.enabled === true,
        enabledKnown:
          typeof item.settings?.enabled === "boolean" &&
          typeof item.revision === "string" &&
          item.revision.length > 0,
        revision: item.revision || "",
        cadence: "When a Town Hall upgrade is seen",
        channelId: item.chat_channel_id || null,
        needsChannel: true,
        postedAt:
          item.last_alert?.state === "sent" ? item.last_alert.sent_at : null,
        editor: clanPath({
          tab: "clans",
          tag: item.tag,
          section: item.chat_channel_id ? "TH upgrades" : "Channels",
        }),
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
  if (row.id === "fwa-war-plans" && row.problem?.cause === "fwa-plan-failed")
    return row.problem;
  if (row.id === "strike-notices" && row.health?.category === "attention")
    return {
      label: row.health.label,
      fix: row.health.detail,
      cause: "strike-notice-delivery",
    };
  if (!row.enabled) return null;
  if (row.problem) return row.problem;
  if (row.needsChannel && !row.channelId)
    return {
      label: "No channel",
      fix: "Select a channel.",
      cause: "no-channel",
    };
  const counts = deliveryCounts(row.counts);
  if (row.id === "war-reminders" && counts && counts.failed > 0)
    return {
      label: "Reminder delivery failed",
      fix: "Review the clan’s reminder history and channel.",
      cause: "delivery-failed",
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

/** The family screen adapts every registry source into the existing shared list. */
export function logOverviewFeature(
  type: LogType,
  context: LogContext,
): OverviewFeature<OverviewSettings> {
  const meta = type.overview;
  return {
    slug: type.id,
    endpoint: type.endpoint,
    settingsEndpoint: meta?.settingsEndpoint,
    name: meta?.label || type.name,
    noun: meta?.noun || type.name,
    empty: "No clans are available for this log type.",
    note: "",
    noDelivery: "",
    readOnly: meta?.readOnly !== false,
    statusChips: true,
    summary: () => "",
    normalize: (value) => {
      const response = value as Partial<OverviewData<OverviewSettings>>;
      const source = Array.isArray(response.clans) ? response.clans : [];
      const raw = new Map(
        source.filter((row) => row.clan?.tag).map((row) => [row.clan.tag, row]),
      );
      return {
        familyAutoPost:
          !response.unavailable?.includes("auto_post") &&
          typeof (value as { auto_post?: unknown }).auto_post === "boolean"
            ? (value as { auto_post: boolean }).auto_post
            : undefined,
        generated_at: response.generated_at || new Date().toISOString(),
        counts: response.counts,
        days: response.days,
        unavailable: response.unavailable,
        clans: type
          .load(value, context)
          .filter((row) => type.applies(row.clan))
          .map((row) => {
            const original = raw.get(row.clan.tag);
            const problem = logProblem(row, [], false);
            return {
              ...original,
              clan: row.clan,
              settings: original?.settings || {
                enabled: row.enabled,
                channel_id: row.channelId || "",
              },
              revision: original?.revision || row.revision || "",
              checked_at: original?.checked_at || null,
              health: problem
                ? {
                    category: "attention" as const,
                    label: problem.label,
                    detail: problem.fix,
                  }
                : row.health || {
                    category:
                      row.enabledKnown === false
                        ? ("pending" as const)
                        : row.enabled
                          ? ("tracking" as const)
                          : ("off" as const),
                    label:
                      row.enabledKnown === false
                        ? "State unavailable"
                        : row.enabled
                          ? "On"
                          : "Off",
                    detail: "",
                  },
              counts: deliveryCounts(row.counts),
              next_run_at: row.next_run_at,
              next_event: row.next_event,
              last_delivery: row.postedAt
                ? { at: row.postedAt, status: "sent", event: "" }
                : null,
              display: {
                cadence: row.cadence,
                postedAt: row.postedAt,
                estimated: row.postedAtEstimated,
                enabledKnown: row.enabledKnown,
                editor: row.editor,
              },
            };
          }),
      };
    },
  };
}
