export type TrackingStatus =
  | "healthy"
  | "behind"
  | "private"
  | "error"
  | "idle";
export type CurrentWarState =
  | "notInWar"
  | "preparation"
  | "inWar"
  | "warEnded"
  | "private"
  | "unknown";
export type DisplayTrackingStatus = TrackingStatus | "unverified";

export type ClanTracking = {
  clan_tag: string;
  clan_name: string;
  status: TrackingStatus;
  slow?: boolean;
  current_war_state?: CurrentWarState | null;
  last_checked_at?: string | null;
  last_success_at?: string | null;
  latest_recorded_war_at?: string | null;
  regular_wars?: number;
  cwl_wars?: number;
  deferred_accounts?: number;
  deferred_details?: {
    player_tag: string;
    player_name: string;
    reason: string;
    war_end: string | null;
  }[];
  resolved_conflicts?: {
    player_tag: string;
    player_name: string;
    link_owner_name: string;
    link_reason: "in_server" | "clashperk_preferred";
    war_end: string;
  }[];
  skipped_wars?: number;
  error?: string | null;
  retry_pending?: boolean;
  retry_requested_at?: string | null;
};

export type TrackingResponse = {
  clans: ClanTracking[];
  summary?: {
    healthy: number;
    behind: number;
    private: number;
    error: number;
    idle?: number;
    slow?: number;
    total: number;
  };
};

export function displayTrackingStatus(
  clan: ClanTracking,
): DisplayTrackingStatus {
  // A missing record and unconfirmed war state cannot establish a healthy scan.
  if (
    clan.status === "healthy" &&
    !clan.latest_recorded_war_at &&
    clan.current_war_state !== "notInWar"
  ) {
    return "unverified";
  }
  return clan.status;
}

export function trackingSummary(clans: ClanTracking[]): {
  label: string;
  tone: "healthy" | "warning" | "unknown";
} {
  if (!clans.length) return { label: "No clans tracked", tone: "unknown" };
  const counts = {
    healthy: 0,
    idle: 0,
    behind: 0,
    private: 0,
    error: 0,
    unverified: 0,
  };
  for (const clan of clans) counts[displayTrackingStatus(clan)] += 1;
  if (counts.healthy === clans.length) {
    return {
      label: `${clans.length} ${clans.length === 1 ? "clan" : "clans"} on track`,
      tone: "healthy",
    };
  }
  const fine = counts.healthy + counts.idle === clans.length;
  const parts = [
    counts.healthy && `${counts.healthy} on track`,
    counts.idle && `${counts.idle} idle`,
    counts.behind && `${counts.behind} behind`,
    counts.private && `${counts.private} private`,
    counts.error && `${counts.error} error`,
    counts.unverified && `${counts.unverified} unverified`,
  ].filter(Boolean);
  return { label: parts.join(" · "), tone: fine ? "healthy" : "warning" };
}

export function needsReviewCount(clans: ClanTracking[]): number {
  return clans.filter((clan) => {
    const status = displayTrackingStatus(clan);
    return status !== "healthy" && status !== "idle";
  }).length;
}

export function trackingStatusLabel(status: DisplayTrackingStatus): string {
  switch (status) {
    case "healthy":
      return "On track";
    case "idle":
      return "Idle";
    case "behind":
      return "Behind";
    case "private":
      return "War log private";
    case "error":
      return "Error";
    case "unverified":
      return "Unverified";
  }
}

export function currentWarStateLabel(state?: CurrentWarState | null): string {
  switch (state) {
    case "notInWar":
      return "Not in war";
    case "preparation":
      return "Preparation";
    case "inWar":
      return "In war";
    case "warEnded":
      return "War ended";
    case "private":
      return "War log private";
    default:
      return "Unknown";
  }
}

export function trackingIssues(clan: ClanTracking): string {
  const notes = [];
  if (clan.deferred_accounts)
    notes.push(
      `${clan.deferred_accounts} ${clan.deferred_accounts === 1 ? "account needs" : "accounts need"} review`,
    );
  if (clan.skipped_wars)
    notes.push(
      `${clan.skipped_wars} skipped ${clan.skipped_wars === 1 ? "war" : "wars"}`,
    );
  return notes.join(" · ");
}

export function deferredReasonLabel(reason: string): string {
  switch (reason) {
    case "multiple_provider_owners":
      return "Link conflict · several owners";
    case "roles_unavailable":
      return "Discord roles unavailable";
    case "earlier_war":
      return "Earlier captured war pending";
    case "links_unavailable":
      return "Account links unavailable";
    default:
      return "Needs review";
  }
}
