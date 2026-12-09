import { parsePageParam, replacePageParam } from "../pageUrlState";
import type { Clan } from "./types";
import { timeLabel, type ReminderSettings } from "../warReminders/types";
import { clanCategory } from "./ClanCategories";
export type Health = {
  category:
    | "attention"
    | "pending"
    | "tracking"
    | "off"
    | "not_configured"
    | "maintenance";
  label: string;
  detail: string;
};
export type DeliveryCounts = {
  sent: number;
  skipped: number;
  failed: number;
  uncertain: number;
};
export function deliveryCounts(value: unknown): DeliveryCounts | null {
  if (!value || typeof value !== "object") return null;
  const counts = value as Record<string, unknown>;
  if (
    !["sent", "skipped", "failed"].every(
      (key) =>
        Number.isSafeInteger(counts[key]) && (counts[key] as number) >= 0,
    )
  )
    return null;
  if (
    counts.uncertain !== undefined &&
    (!Number.isSafeInteger(counts.uncertain) ||
      (counts.uncertain as number) < 0)
  )
    return null;
  return {
    sent: counts.sent as number,
    skipped: counts.skipped as number,
    failed: counts.failed as number,
    uncertain: (counts.uncertain as number | undefined) ?? 0,
  };
}
export type OverviewSettings = {
  enabled: boolean;
  channel_id: string;
  cwl_channel_id?: string;
};
export type OverviewRow<S extends OverviewSettings = ReminderSettings> = {
  clan: Clan;
  settings: S;
  revision: string;
  health: Health;
  checked_at: string | null;
  details?: unknown;
  display?: {
    cadence: string;
    postedAt: string | null;
    estimated?: boolean;
    enabledKnown?: boolean;
    editor: string;
  };
  counts?: DeliveryCounts | null;
  next_run_at?: string | null;
  next_event?: string | null;
  last_delivery: { at: string; status: string; event: string } | null;
};
export type OverviewData<S extends OverviewSettings = ReminderSettings> = {
  clans: OverviewRow<S>[];
  generated_at: string;
  familyAutoPost?: boolean;
  counts?: DeliveryCounts | null;
  days?: number;
  unavailable?: string[];
};
export type OverviewFilter =
  | "all"
  | "attention"
  | "enabled"
  | "off"
  | "not_set_up";
export function reminderStatus(search: string): OverviewFilter {
  return parsePageParam(
    "clan-management",
    "reminder-status",
    search,
  ) as OverviewFilter;
}
export function setReminderStatus(filter: OverviewFilter) {
  replacePageParam("clan-management", "reminder-status", filter);
}
export function lastSent<S extends OverviewSettings>(rows: OverviewRow<S>[]) {
  return rows
    .filter(
      (row) =>
        row.last_delivery?.status === "sent" &&
        Number.isFinite(Date.parse(row.last_delivery.at)),
    )
    .sort(
      (a, b) =>
        Date.parse(b.last_delivery!.at) - Date.parse(a.last_delivery!.at),
    )[0];
}
export function nextReminder<S extends OverviewSettings>(
  rows: OverviewRow<S>[],
  now = Date.now(),
) {
  return rows
    .filter(
      (row) =>
        row.settings.enabled &&
        row.next_run_at &&
        Number.isFinite(Date.parse(row.next_run_at)) &&
        Date.parse(row.next_run_at) > now,
    )
    .sort((a, b) => Date.parse(a.next_run_at!) - Date.parse(b.next_run_at!))[0];
}
/** On and Off both have a saved channel; a row without one is not set up. */
export const notSetUp = (row: OverviewRow<OverviewSettings>) =>
  !row.settings.channel_id;
export function scheduleSummary(settings: ReminderSettings): string {
  const parts: string[] = [];
  if (settings.war_started) parts.push("War start");
  if (settings.minutes.length)
    parts.push(
      `${settings.minutes.slice(0, 3).map(timeLabel).join(", ")} before end${
        settings.minutes.length > 3
          ? ` · +${settings.minutes.length - 3} more`
          : ""
      }`,
    );
  return parts.join(" · ") || "No times selected";
}
export function rowHealth(
  row: OverviewRow<OverviewSettings>,
  channels: Set<string>,
  available: boolean,
): Health {
  // Keep delivery/check failures as the primary health state. Destination
  // inventory is displayed separately so it cannot hide an uncertain send.
  if (row.health.category === "attention") return row.health;
  if (
    row.settings.enabled &&
    available &&
    (!channels.has(row.settings.channel_id) ||
      (!!row.settings.cwl_channel_id &&
        !channels.has(row.settings.cwl_channel_id)))
  )
    return {
      category: "attention",
      label: "Channel unavailable",
      detail:
        "The saved channel is missing from the current server channel list. Review the destination.",
    };
  return row.health;
}
export function destinationIssue(
  row: OverviewRow<OverviewSettings>,
  channels: Set<string>,
  available: boolean,
  featureName = "reminders",
): string | null {
  if (!row.settings.enabled || !row.settings.channel_id || !available)
    return null;
  if (
    channels.has(row.settings.channel_id) &&
    (!row.settings.cwl_channel_id || channels.has(row.settings.cwl_channel_id))
  )
    return null;
  return `The saved channel is not in the server channel list. Someone may have removed it, or Discord may not allow ${featureName} there.`;
}

export function deliveryLabel(status: string): string {
  switch (status) {
    case "sent":
      return "Sent";
    case "sending":
    case "uncertain":
      return "Unconfirmed; check the channel before acting";
    case "failed":
      return "Failed";
    case "skipped":
      return "Skipped";
    default:
      return status;
  }
}
export function visibleRows<S extends OverviewSettings>(
  rows: OverviewRow<S>[],
  query: string,
  filter: OverviewFilter,
  channels: Map<string, string>,
  available: boolean,
  category = "",
) {
  const ids = new Set(channels.keys()),
    term = query.trim().toLowerCase();
  return rows
    .filter(
      (row) =>
        (!category || clanCategory(row.clan.type) === category) &&
        (filter === "all" ||
          (filter === "attention" &&
            rowHealth(row, ids, available).category === "attention") ||
          (filter === "enabled" &&
            row.settings.enabled &&
            row.display?.enabledKnown !== false &&
            !notSetUp(row)) ||
          (filter === "off" &&
            !row.settings.enabled &&
            row.display?.enabledKnown !== false &&
            !notSetUp(row)) ||
          (filter === "not_set_up" && notSetUp(row))) &&
        `${row.clan.name} ${row.clan.tag} ${row.clan.type} ${channels.get(row.settings.channel_id) || ""}`
          .toLowerCase()
          .includes(term),
    )
    .sort(
      (a, b) =>
        Number(rowHealth(b, ids, available).category === "attention") -
          Number(rowHealth(a, ids, available).category === "attention") ||
        a.clan.name.localeCompare(b.clan.name) ||
        a.clan.tag.localeCompare(b.clan.tag),
    );
}
