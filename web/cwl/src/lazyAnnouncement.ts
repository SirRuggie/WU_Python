import { api } from "./api";
import type { PreviewPart } from "./DiscordPreview";

export type LazyAnnouncementScope = "all" | "one";
export type LazyAnnouncementClan = {
  tag: string;
  name: string;
  draw_state: string;
  ready: boolean;
  posted_with_all?: boolean;
};
export type LazyAnnouncementPost = {
  request_id: string;
  status: "sending" | "sent" | "uncertain" | "failed";
  at: string | null;
  scope: LazyAnnouncementScope;
  clans: string[];
  channel_id: string | null;
  urls: string[];
  message_ids: string[];
  failure: string | null;
};
export type LazyAnnouncementPreview = {
  cycle: string | null;
  scope: LazyAnnouncementScope;
  clan_tag: string | null;
  ping: boolean;
  clans: LazyAnnouncementClan[];
  blockers: string[];
  pages: PreviewPart[][];
  /** Seasons in the past-winners image, oldest first. */
  history: { label: string; count: number }[];
  winner_count: number;
  clan_count: number;
  unlinked_count: number;
  /** Discord members who get a ping: this month's linked winners. */
  ping_count: number;
  fingerprint: string;
  previous_posts?: LazyAnnouncementPost[];
};
export type LazyAnnouncementResult = {
  status: "sent" | "failed" | "uncertain";
  failure: string | null;
  urls: string[];
  pages: number;
};

const url = (seasonId: string) =>
  `/seasons/${encodeURIComponent(seasonId)}/bonus-raffle/lazy-announcement`;

/** Read only. Stored winners and approved draws; it never calls Discord. */
export function loadLazyAnnouncement(
  seasonId: string,
  scope: LazyAnnouncementScope,
  clanTag: string,
  ping: boolean,
  signal?: AbortSignal,
) {
  const query = new URLSearchParams({ scope, ping: ping ? "1" : "0" });
  if (scope === "one") query.set("clan_tag", clanTag);
  return api<LazyAnnouncementPreview>(
    `${url(seasonId)}?${query}`,
    "GET",
    undefined,
    {
      signal,
    },
  );
}

export function sendLazyAnnouncement(
  seasonId: string,
  preview: LazyAnnouncementPreview,
  channelId: string,
  requestId: string,
  repost = false,
) {
  return api<LazyAnnouncementResult>(url(seasonId), "POST", {
    scope: preview.scope,
    clan_tag: preview.clan_tag,
    ping: preview.ping,
    channel_id: channelId,
    request_id: requestId,
    fingerprint: preview.fingerprint,
    ...(repost ? { repost: true } : {}),
  });
}

/** 24 hex characters: one per Send, so a double tap or replay never posts twice. */
export function newRequestId() {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function readyCount(clans: { draw_state: string }[]) {
  return clans.filter(
    (c) => c.draw_state === "approved" || c.draw_state === "sent",
  ).length;
}

export type LazyAnnouncementAttempt = {
  requestId: string;
  scope: LazyAnnouncementScope;
  clanTag: string | null;
  ping: boolean;
  channelId: string;
  fingerprint: string;
};
const attempts = new Map<string, LazyAnnouncementAttempt>();
const settledAttempts = new Set<string>();
const attemptKey = (season: string) => `wu-lazy-announcement-pending:${season}`;
export function pendingLazyAnnouncement(
  season: string,
): LazyAnnouncementAttempt | null {
  const live = attempts.get(season);
  if (live) return live;
  try {
    const raw = sessionStorage.getItem(attemptKey(season));
    if (!raw) return null;
    const value = JSON.parse(raw) as LazyAnnouncementAttempt;
    if (
      !value ||
      typeof value.requestId !== "string" ||
      !/^[a-f0-9]{24}$/.test(value.requestId) ||
      !["one", "all"].includes(value.scope) ||
      typeof value.ping !== "boolean" ||
      typeof value.channelId !== "string" ||
      typeof value.fingerprint !== "string" ||
      !(value.clanTag === null || typeof value.clanTag === "string")
    )
      return attempts.get(season) || null;
    if (settledAttempts.has(value.requestId)) return null;
    attempts.set(season, value);
    return value;
  } catch {
    return attempts.get(season) || null;
  }
}
export function rememberLazyAnnouncement(
  season: string,
  attempt: LazyAnnouncementAttempt,
) {
  settledAttempts.delete(attempt.requestId);
  attempts.set(season, attempt);
  try {
    sessionStorage.setItem(attemptKey(season), JSON.stringify(attempt));
  } catch {
    /* The in-memory guard still survives sheet remounts. */
  }
}
export function settleLazyAnnouncement(season: string, requestId: string) {
  if (pendingLazyAnnouncement(season)?.requestId !== requestId) return;
  attempts.delete(season);
  settledAttempts.add(requestId);
  try {
    sessionStorage.removeItem(attemptKey(season));
  } catch {
    /* The memory guard was cleared. */
  }
}
