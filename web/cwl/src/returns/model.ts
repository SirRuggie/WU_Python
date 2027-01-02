import { formatDateTime } from "../format";
import type { ManagementSection, ReturnStatus } from "../serverManagement";
export type ReturnClan = ManagementSection & {
  return_section?: "MAIN" | "FWA";
  clan_tag?: string;
  clan_name?: string;
};
export type ReturnAction =
  | "replace"
  | "clear"
  | "save"
  | "start"
  | "schedule"
  | "pause"
  | "resume"
  | "frequency"
  | "send"
  | "away";
export const actionLabels: Record<ReturnAction, string> = {
  save: "Capture current members",
  replace: "Replace saved lists",
  clear: "Clear lists",
  start: "Start return reminders",
  schedule: "Schedule for later",
  pause: "Pause",
  resume: "Resume",
  frequency: "Change frequency",
  send: "Send now",
  away: "Check away players",
};
export function clanSection(row: ReturnClan): "MAIN" | "FWA" {
  return row.return_section || (row.id.startsWith("MAIN") ? "MAIN" : "FWA");
}
export function clanKey(row: ReturnClan) {
  return `${clanSection(row)}:${row.clan_tag || row.id.replace(/^(MAIN|FWA)/, "")}`;
}
export function canApply(row: ReturnClan, action: ReturnAction) {
  const state = row.return_status?.state;
  if (action === "frequency")
    return (
      clanSection(row) === "FWA" &&
      (state === "scheduled" ||
        (state === "needs_attention" &&
          row.return_status?.automatic_enabled === true)) &&
      row.return_status?.label !== "Scheduled to start"
    );
  if (action === "resume")
    return clanSection(row) === "FWA" && state === "paused";
  if (action === "save") return state === "not_saved";
  if (action === "start" && state === "not_saved")
    return clanSection(row) === "FWA";
  const windowEndedWithList =
    state === "expired" &&
    row.return_status?.list_expires_at &&
    new Date(row.return_status.list_expires_at).getTime() > Date.now();
  if (
    !state ||
    state === "not_saved" ||
    (state === "expired" && !windowEndedWithList)
  )
    return false;
  return (
    !["start", "schedule", "pause", "resume"].includes(action) ||
    clanSection(row) === "FWA"
  );
}
export type ReturnSendClan = {
  key: string;
  clan_name: string;
  destination: string;
  away_count: number;
  recipient_revision: string;
  review_token: string;
};
export type ReturnSendReview = {
  revision: string | number;
  clans: ReturnSendClan[];
};
export function sendReviewMatches(
  review: ReturnSendReview,
  revision: string | number,
  keys: string[],
) {
  return (
    review.revision === revision &&
    Array.isArray(review.clans) &&
    review.clans.length === keys.length &&
    new Set(review.clans.map((clan) => clan.key)).size === keys.length &&
    review.clans.every(
      (clan) =>
        keys.includes(clan.key) &&
        typeof clan.clan_name === "string" &&
        clan.clan_name.trim() &&
        typeof clan.destination === "string" &&
        clan.destination.trim() &&
        Number.isInteger(clan.away_count) &&
        clan.away_count >= 0 &&
        typeof clan.review_token === "string" &&
        clan.review_token &&
        typeof clan.recipient_revision === "string" &&
        clan.recipient_revision,
    )
  );
}

export function sendReviewText(
  clans: ReturnSendClan[],
  names: Record<string, string> = {},
) {
  return clans
    .map((clan) => {
      if (clan.away_count === 0) return `${clan.clan_name}: nobody away`;
      const channel = names[clan.destination]?.replace(/^#/, "").trim();
      const destination =
        channel && !/^\d+$/.test(channel)
          ? `#${channel}`
          : "the return channel";
      return `Send to ${clan.away_count} ${clan.away_count === 1 ? "player" : "players"} of ${clan.clan_name} in ${destination}?`;
    })
    .join("\n");
}
export function sendReviewValues(clans: ReturnSendClan[]) {
  return Object.fromEntries(clans.map((clan) => [clan.key, clan]));
}

export function localDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : new Date(date.getTime() - date.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16);
}
export function scheduleValues(
  start: string,
  end: string,
  cutoffs: string[] = [],
) {
  const first = new Date(start),
    last = new Date(end);
  if (
    !start ||
    !end ||
    Number.isNaN(first.getTime()) ||
    Number.isNaN(last.getTime())
  )
    throw new Error("Select both start and end dates.");
  if (last <= first || last.getTime() <= Date.now())
    throw new Error("End must be after start and still in the future.");
  if (
    cutoffs.some(
      (cutoff) =>
        !Number.isFinite(new Date(cutoff).getTime()) || last > new Date(cutoff),
    )
  )
    throw new Error("Stop must be at or before every selected list’s expiry.");
  return {
    schedule_start: first.toISOString(),
    schedule_end: last.toISOString(),
  };
}
export function lastReturnRun(status: ReturnStatus) {
  if (!status.last_result)
    return status.automatic_enabled ? "Awaiting first run" : "";
  const result =
    status.last_result === "failed"
      ? `Last send failed${status.last_error ? ` · ${status.last_error}` : ""}`
      : status.last_result === "nobody_away"
        ? "Nobody away"
        : "Last send succeeded";
  return `${result} · ${status.last_run_at ? displayDate(status.last_run_at) : "Time unavailable"}`;
}

export function displayDate(value?: string | null) {
  return value
    ? formatDateTime(new Date(value), {
        format: {
          month: "short",
          day: "numeric",
          hour: "numeric",
          minute: "2-digit",
        },
      })
    : "Not set";
}

export function returnOperation(action: ReturnAction) {
  return action === "frequency" ? "resume" : action;
}

// Matches the existing capture policy: lists saved from the 16th use next month.
// This labels new captures, never infers a saved list's persisted season.
export function captureMonth(now = new Date()) {
  return new Intl.DateTimeFormat(undefined, {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(
    new Date(
      Date.UTC(
        now.getUTCFullYear(),
        now.getUTCMonth() + (now.getUTCDate() >= 16 ? 1 : 0),
        1,
      ),
    ),
  );
}

export function returnFrequency(minutes: number) {
  if (minutes === 60) return "Every hour";
  if (minutes === 120) return "Every 2 hours";
  return `Every ${minutes} minutes`;
}
