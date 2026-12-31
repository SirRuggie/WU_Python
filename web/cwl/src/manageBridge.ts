import { imageUpdateActive, type ImageUpdate } from "./rosterImagePosting";
import type { Pool } from "./api";
export type ManageDelivery = {
  publication_version?: number | null;
  status: "pending" | "sending" | "sent" | "failed" | "uncertain" | "stale";
  message_url?: string | null;
  error?: string | null;
  requested_at?: string | null;
  updated_at?: string | null;
  started_at?: string | null;
  sent_at?: string | null;
};
export type ImageSequence = {
  sequence_id: string | null;
  status:
    | "not_started"
    | "awaiting_announcement"
    | "ready"
    | "stopped"
    | "complete";
  announcement_confirmed: boolean;
  message_url?: string | null;
  version: number | null;
  error: string | null;
  channel_id: string | null;
  clans: {
    tag: string;
    name: string;
    pages: number;
    status: string;
    request_id?: string;
  }[];
  published_clans?: { tag: string; name: string; pages: number }[];
  closing?: { request_id: string; status: string; error: string | null } | null;
};
export type ManageButton = {
  label: string;
  url: string;
  emoji?: string | null;
};
export type ManagePool = {
  image_update?: ImageUpdate | null;
  sequence?: ImageSequence;
  channel_id: string | null;
  title: string;
  body: string;
  media_url: string | null;
  buttons: ManageButton[];
  role_ids: string[];
  enabled: boolean;
  delivery: ManageDelivery | null;
  roster_url: string | null;
};
export type ManageBridge = {
  cycle: string | null;
  generation: string | null;
  worker_ready: boolean;
  pools: Record<Pool, ManagePool>;
  published_version: number | null;
};
const emptyPool = (): ManagePool => ({
  channel_id: null,
  title: "",
  body: "",
  media_url: null,
  buttons: [],
  role_ids: [],
  enabled: false,
  delivery: null,
  roster_url: null,
});
export function normalizeManageBridge(value: ManageBridge): ManageBridge {
  return {
    ...value,
    pools: {
      main: value.pools?.main || emptyPool(),
      lazy: value.pools?.lazy || emptyPool(),
    },
  };
}
export function canQueueAnnouncement(
  bridge: ManageBridge | null,
  pool: Pool,
  channelId: string,
  unsaved: boolean,
): boolean {
  if (
    !bridge?.cycle ||
    !bridge.generation ||
    !bridge.worker_ready ||
    !bridge.published_version ||
    unsaved
  )
    return false;
  const entry = bridge.pools[pool];
  if (!entry.enabled || !entry.channel_id || entry.channel_id !== channelId)
    return false;
  return (
    !entry.delivery ||
    entry.delivery.status === "failed" ||
    entry.delivery.status === "stale"
  );
}
export function shouldPollBridge(bridge: ManageBridge | null): boolean {
  return (
    !!bridge &&
    (["main", "lazy"] as Pool[]).some(
      (pool) =>
        imageUpdateActive(bridge.pools[pool].image_update) ||
        ["pending", "sending"].includes(
          bridge.pools[pool].delivery?.status || "",
        ) ||
        ["awaiting_announcement", "ready"].includes(
          bridge.pools[pool].sequence?.status || "",
        ),
    )
  );
}
export function dashboardRosterUrl(origin: string, seasonId: string): string {
  const url = new URL("/assignments", origin);
  url.searchParams.set("season", seasonId);
  return url.toString();
}

export function isSecureOrigin(): boolean {
  return window.location.protocol === "https:";
}

export function retainSequenceProgress(
  previous: ManageBridge | null,
  next: ManageBridge,
): ManageBridge {
  if (
    !previous ||
    previous.cycle !== next.cycle ||
    previous.published_version !== next.published_version
  )
    return next;
  for (const pool of ["main", "lazy"] as Pool[]) {
    const before = previous.pools[pool].sequence;
    const after = next.pools[pool].sequence;
    if (
      !before?.sequence_id ||
      !after ||
      before.sequence_id !== after.sequence_id ||
      before.version !== after.version ||
      before.channel_id !== after.channel_id
    )
      continue;
    const posted = new Map(
      before.clans
        .filter((clan) => clan.status === "posted")
        .map((clan) => [clan.tag, clan.request_id]),
    );
    next = {
      ...next,
      pools: {
        ...next.pools,
        [pool]: {
          ...next.pools[pool],
          sequence: {
            ...after,
            clans: after.clans.map((clan) =>
              !!clan.request_id &&
              posted.has(clan.tag) &&
              posted.get(clan.tag) === clan.request_id &&
              !["uncertain", "failed", "deleted_confirmed"].includes(
                clan.status,
              )
                ? { ...clan, status: "posted" }
                : clan,
            ),
          },
        },
      },
    };
  }
  return next;
}
