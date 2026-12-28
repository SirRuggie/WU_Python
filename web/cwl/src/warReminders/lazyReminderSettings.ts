import { api } from "../api";
import type {
  LazyReminderData,
  LazyReminderSettings,
} from "../lazyWarReminders";
import type { ReminderSettings } from "./types";
export type {
  LazyReminderData,
  LazyReminderSettings,
} from "../lazyWarReminders";

export const lazyReminderBase = "/manage/lazy-cwl-reminders";
export const readLazyReminderSettings = () =>
  api<LazyReminderData>(lazyReminderBase);
export function saveLazyReminderSettings(
  settings: LazyReminderSettings,
  revision: string,
) {
  return api<LazyReminderData>(lazyReminderBase, "PUT", { settings, revision });
}
export const lazyEditorSettings = (
  settings: LazyReminderSettings,
): ReminderSettings => ({ ...settings, audience: "remaining" });
export function lazySavedSettings({
  enabled,
  channel_id,
  minutes,
  war_started,
}: ReminderSettings): LazyReminderSettings {
  return { enabled, channel_id, minutes, war_started };
}
