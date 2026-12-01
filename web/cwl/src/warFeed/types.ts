import type { Health } from "../clanManagement/reminderOverview";
export type FeedSettings = {
  enabled: boolean;
  channel_id: string;
  cwl_channel_id: string;
};
export type FeedReceipt = {
  at: string;
  status: string;
  event?: string;
  test?: boolean;
  url?: string;
  urls?: string[];
  detail?: string;
};
export type FeedData = {
  settings: FeedSettings;
  revision: string;
  history: FeedReceipt[];
  status?: { checked_at?: string; detail: string } | null;
  health?: Health;
};

export const feedBoardStatus = (status: string): string =>
  (
    ({
      preparation: "Preparation",
      inWar: "Battle day",
      ended: "War ended",
      final: "Final board",
      unconfirmed: "Unconfirmed; check the channel before acting",
      sent: "Sent",
      sending: "Unconfirmed; check the channel before acting",
      uncertain: "Unconfirmed; check the channel before acting",
      failed: "Failed",
      skipped: "Skipped",
    }) as Record<string, string>
  )[status] || "Board status unavailable";
