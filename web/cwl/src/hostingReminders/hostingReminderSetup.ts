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
  addedHere?: boolean;
  typeSaved: boolean;
  pendingReminderSettings?: ReminderSettings;
  reminderSave?: "written" | "recovered" | "unchanged";
};
export class RemovedHostingClan extends Error {}
export class HostingReminderSettingsConflict extends Error {
  constructor(public data: ReminderData) {
    super("Reminders changed elsewhere.");
  }
}
export const hasSavedReminderSettings = (data: ReminderData) =>
  data.health?.category !== "not_configured";
export class HostingClanTypeConflict extends Error {
  constructor(public clan: SetupClan) {
    super(
      `${clan.name} is already in Family clans as ${clan.type}. Its type stays ${clan.type}.`,
    );
  }
}
export class HostingSetupFailure extends Error {
  constructor(
    public step: "clan" | "type" | "reminders",
    public cause: unknown,
    message?: string,
  ) {
    super(
      message ??
        (step === "type"
          ? "The type did not save. Try again."
          : step === "reminders"
            ? "Reminders did not save. Try again."
            : "The clan add could not be confirmed. Try again to check it."),
    );
  }
}
export const reminderPath = (tag: string) =>
  `/manage/clans/${encodeURIComponent(tag)}/war-reminders`;
const clanPath = (tag: string) => `/manage/clans/${encodeURIComponent(tag)}`;
export const equalReminderSettings = (
  a: ReminderSettings,
  b: ReminderSettings,
) =>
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
  expectedRevision?: string | null,
  turnOn = true,
): Promise<ReminderData | null> {
  if (!current()) return null;
  const acceptExistingClan = (clan: SetupClan) => {
    const typeSetHere = progress.typeSaved && progress.clan?.type === clan.type;
    progress.clan = clan;
    if (clan.type && clan.type !== type && !typeSetHere)
      throw new HostingClanTypeConflict(clan);
  };
  if (!progress.clan) {
    let attemptedAdd = progress.addAttempted;
    try {
      const lookup = await api<{
        state: "found" | "existing" | "removed";
        clan?: SetupClan;
        name?: string;
      }>(`${clanPath(tag)}/lookup`);
      if (!current()) return null;
      if (lookup.state === "removed")
        throw new RemovedHostingClan(
          "This clan was removed from Family clans before. Restore it there.",
        );
      if (lookup.state === "existing" && lookup.clan)
        acceptExistingClan(lookup.clan);
      else {
        if (lookup.state !== "found")
          throw new Error(
            "The Family clan lookup returned an incomplete result.",
          );
        // A confirmed absence permits a later explicit attempt, not an automatic replay.
        if (progress.addAttempted) {
          progress.addAttempted = false;
          throw new HostingSetupFailure(
            "clan",
            null,
            `${lookup.name || tag} was not added. Try again.`,
          );
        }
        progress.addAttempted = true;
        attemptedAdd = true;
        try {
          const added = await api<{ clan: SetupClan }>(
            "/manage/clans",
            "POST",
            { tag },
          );
          progress.clan = added.clan;
          progress.addedHere = true;
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status >= 400 &&
            error.status < 500 &&
            error.status !== 408
          ) {
            progress.addAttempted = false;
            if (error.status !== 409)
              throw new HostingSetupFailure(
                "clan",
                error,
                `${lookup.name || tag} was not added. Try again.`,
              );
          }
          if (!(error instanceof ApiError) || error.status !== 409) throw error;
          const existing = await api<{
            state: "found" | "existing" | "removed";
            clan?: SetupClan;
          }>(`${clanPath(tag)}/lookup`);
          if (!current()) return null;
          if (existing.state === "removed")
            throw new RemovedHostingClan(
              "This clan was removed from Family clans before. Restore it there.",
            );
          if (existing.state !== "existing" || !existing.clan)
            throw new HostingSetupFailure(
              "clan",
              error,
              "The clan add did not save. Try again.",
            );
          acceptExistingClan(existing.clan);
        }
      }
      onProgress();
    } catch (error) {
      if (
        error instanceof RemovedHostingClan ||
        error instanceof HostingClanTypeConflict ||
        error instanceof HostingSetupFailure
      )
        throw error;
      throw new HostingSetupFailure(
        "clan",
        error,
        !attemptedAdd
          ? "Family clans could not be checked. Try again."
          : undefined,
      );
    }
  }
  if (!current()) return null;
  if (!progress.clan)
    throw new HostingSetupFailure(
      "clan",
      new Error("The Family clan save returned an incomplete result."),
    );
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
      acceptExistingClan(lookup.clan);
      if (progress.clan.type !== type)
        progress.clan = await api<SetupClan>(clanPath(tag), "PATCH", {
          revision: progress.clan.revision,
          values: { type },
        });
      progress.typeSaved = true;
      onProgress();
    } catch (error) {
      if (
        error instanceof RemovedHostingClan ||
        error instanceof HostingClanTypeConflict
      )
        throw error;
      throw new HostingSetupFailure(
        "type",
        error,
        progress.addedHere
          ? "Clan added. The type did not save. Try again."
          : "The type did not save. Try again.",
      );
    }
  }
  if (!current()) return null;
  try {
    const existing = await api<ReminderData>(reminderPath(tag));
    if (!current()) return null;
    const desired = {
      ...settings,
      enabled: turnOn ? true : settings.enabled,
      audience:
        expectedRevision && hasSavedReminderSettings(existing)
          ? existing.revision === expectedRevision
            ? existing.settings.audience
            : settings.audience
          : ("remaining" as const),
    };
    if (equalReminderSettings(existing.settings, desired)) {
      progress.reminderSave =
        progress.pendingReminderSettings &&
        equalReminderSettings(progress.pendingReminderSettings, desired)
          ? "recovered"
          : "unchanged";
      progress.pendingReminderSettings = undefined;
      return existing;
    }
    if (
      expectedRevision !== undefined &&
      ((expectedRevision === null && hasSavedReminderSettings(existing)) ||
        (expectedRevision !== null && existing.revision !== expectedRevision))
    )
      throw new HostingReminderSettingsConflict(existing);
    progress.pendingReminderSettings = desired;
    const result = await api<ReminderData>(reminderPath(tag), "PUT", {
      settings: desired,
      revision: existing.revision,
    });
    progress.pendingReminderSettings = undefined;
    progress.reminderSave = "written";
    return result;
  } catch (error) {
    if (error instanceof HostingReminderSettingsConflict) throw error;
    if (
      error instanceof ApiError &&
      error.status >= 400 &&
      error.status < 500 &&
      error.status !== 408
    )
      progress.pendingReminderSettings = undefined;
    throw new HostingSetupFailure("reminders", error);
  }
}
