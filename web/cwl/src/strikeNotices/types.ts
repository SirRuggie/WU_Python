import type { Health } from "../clanManagement/reminderOverview";
export type StrikeNoticeSettings = { enabled: boolean; channel_id: string };
export type StrikeNoticeReceipt = {
  at: string | null;
  status: "sent" | "failed" | "claimed" | "uncertain" | "skipped";
  test: boolean;
  urls: string[];
  detail: string;
};
export type StrikeNoticeData = {
  settings: StrikeNoticeSettings;
  revision: string;
  history: StrikeNoticeReceipt[];
  tests: StrikeNoticeReceipt[];
  status: {
    checked_at?: string;
    detail?: string;
    last_posted_at?: string;
  } | null;
  health: Health;
};
export function noticeStatus(status: string) {
  if (status === "sent") return "Sent";
  if (status === "failed") return "Failed";
  if (status === "skipped") return "Skipped";
  return "Needs review · check the channel";
}
