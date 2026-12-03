import type { DeliveryReceipt, ReminderSettings } from "./warReminders/types";

export type LazyReminderSettings = Omit<ReminderSettings, "audience">;
export type LazyReminderClan = {
  tag: string;
  name: string;
  own_reminders: boolean;
  health: "ok" | "attention" | "off" | "waiting" | "maintenance";
  detail: string;
  checked_at: string | null;
  war_end: string | null;
  latest: Omit<DeliveryReceipt, "test"> | null;
};
export type LazyReminderData = {
  settings: LazyReminderSettings;
  revision: string;
  updated_at: string | null;
  updated_by_name: string | null;
  season: { id: number; label: string; cycle: string } | null;
  season_error: string | null;
  clans: LazyReminderClan[];
  history: DeliveryReceipt[];
};
