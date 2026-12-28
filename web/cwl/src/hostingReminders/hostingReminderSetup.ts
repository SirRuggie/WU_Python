import { api, ApiError } from "../api";
import type { ReminderData, ReminderSettings } from "../warReminders/types";

export type SetupClan = {
  tag: string;
  name: string;
  type: string;
  revision: string;
};
export type SetupProgress = {
  clan: SetupClan | null;
  addAttempted: boolean;
  typeSaved: boolean;
};
export class RemovedHostingClan extends Error {}
export class HostingSetupFailure extends Error {
  constructor(
    public step: "clan" | "type" | "reminders",
    public cause: unknown,
  ) {
    super(
      step === "type"
        ? "Clan added. The type did not save. Try again."
        : step === "reminders"
          ? "Reminders did not save. Try again."
          : "The clan add could not be confirmed. Try again to check it.",
    );
  }
}
export const reminderPath = (tag: string) =>
  `/manage/clans/${encodeURIComponent(tag)}/war-reminders`;
const clanPath = (tag: string) => `/manage/clans/${encodeURIComponent(tag)}`;
const equalSettings = (a: ReminderSettings, b: ReminderSettings) =>
  a.enabled === b.enabled &&
  a.channel_id === b.channel_id &&
  a.war_started === b.war_started &&
  a.audience === b.audience &&
  JSON.stringify(a.minutes) === JSON.stringify(b.minutes);

/** Every retry reads before writing and retains the completed Family-clan steps. */
export async function saveHostingSetup(
  tag: string,
  type: string,
  settings: ReminderSettings,
  progress: SetupProgress,
  onProgress: () => void,
  current: () => boolean = () => true,
): Promise<ReminderData | null> {
  if (!current()) return null;
  if (!progress.clan) {
    try {
      const lookup = await api<{
        state: "found" | "existing" | "removed";
        clan?: SetupClan;
      }>(`${clanPath(tag)}/lookup`);
      if (!current()) return null;
      if (lookup.state === "removed")
        throw new RemovedHostingClan(
          "This clan was removed from Family clans before. Restore it there.",
        );
      if (lookup.state === "existing" && lookup.clan)
        progress.clan = lookup.clan;
      else {
        if (lookup.state !== "found")
          throw new Error(
            "The Family clan lookup returned an incomplete result.",
          );
        // An unresolved POST is reconciled by lookup, never replayed automatically.
        if (progress.addAttempted)
          throw new Error(
            "The earlier add is still unconfirmed. Refresh Family clans before continuing.",
          );
        progress.addAttempted = true;
        try {
          const added = await api<{ clan: SetupClan }>(
            "/manage/clans",
            "POST",
            { tag },
          );
          progress.clan = added.clan;
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status >= 400 &&
            error.status < 500 &&
            error.status !== 408
          )
            progress.addAttempted = false;
          throw error;
        }
      }
      onProgress();
    } catch (error) {
      if (error instanceof RemovedHostingClan) throw error;
      throw new HostingSetupFailure("clan", error);
    }
  }
  if (!current()) return null;
  if (progress.clan.type !== type) {
    try {
      const lookup = await api<{ state: string; clan?: SetupClan }>(
        `${clanPath(tag)}/lookup`,
      );
      if (!current()) return null;
      if (lookup.state !== "existing" || !lookup.clan)
        throw new RemovedHostingClan(
          "This clan was removed from Family clans before. Restore it there.",
        );
      progress.clan = lookup.clan;
      if (progress.clan.type !== type)
        progress.clan = await api<SetupClan>(clanPath(tag), "PATCH", {
          revision: progress.clan.revision,
          values: { type },
        });
      progress.typeSaved = true;
      onProgress();
    } catch (error) {
      if (error instanceof RemovedHostingClan) throw error;
      throw new HostingSetupFailure("type", error);
    }
  }
  if (!current()) return null;
  try {
    const existing = await api<ReminderData>(reminderPath(tag));
    if (!current()) return null;
    const desired = {
      ...settings,
      enabled: true,
      audience: "remaining" as const,
    };
    if (equalSettings(existing.settings, desired)) return existing;
    return await api<ReminderData>(reminderPath(tag), "PUT", {
      settings: desired,
      revision: existing.revision,
    });
  } catch (error) {
    throw new HostingSetupFailure("reminders", error);
  }
}
