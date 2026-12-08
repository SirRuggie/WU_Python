import {
  effectiveDestination,
  hasInvalidEventDestination,
  type Destination,
  type DestinationProblem,
  type ModerationKind,
  type SettingsDraft,
  type SettingsResponse,
} from "../moderationSettingsModel";
import type { LogProblem } from "./logTypes";

const reportedProblems: Record<DestinationProblem, LogProblem> = {
  deleted: {
    label: "Channel deleted",
    fix: "Select a new channel.",
    cause: "channel-deleted",
  },
  archived_thread: {
    label: "Archived thread",
    fix: "Unarchive it in Discord or select a new channel.",
    cause: "archived-thread",
  },
  locked_post: {
    label: "Post locked",
    fix: "Unlock it or select another post.",
    cause: "post-locked",
  },
  missing_permission: {
    label: "Missing permission",
    fix: "Give WU Wizard Send Messages in this channel.",
    cause: "missing-permission",
  },
  unset: {
    label: "No channel",
    fix: "Select a channel.",
    cause: "no-channel",
  },
};

/** Diagnostics describe the saved route, so a different draft route uses inventory. */
export function moderationProblem(
  settings: SettingsDraft,
  kind: ModerationKind,
  channels: Destination[],
  inventoryAvailable: boolean,
  saved: SettingsDraft & Partial<SettingsResponse> = settings,
): LogProblem | null {
  const { target, source } = effectiveDestination(settings, kind);
  if (!settings.events[kind].enabled || source === "off") return null;
  if (!target?.channel_id)
    return {
      label: "No channel",
      fix: "Select a channel.",
      cause: "no-channel",
    };
  const diagnostic = saved.destination_problems?.events?.[kind];
  const savedTarget = effectiveDestination(saved, kind).target;
  const matchesSaved =
    savedTarget?.channel_id === target.channel_id &&
    savedTarget?.forum_tag_id === target.forum_tag_id;
  const reported =
    matchesSaved && diagnostic?.channel_id === target.channel_id
      ? diagnostic?.problem
      : null;
  if (
    reported &&
    reported !== "unset" &&
    Object.hasOwn(reportedProblems, reported)
  )
    return reportedProblems[reported];
  if (!inventoryAvailable)
    return {
      label: "Channel inventory unavailable",
      fix: "Refresh to check this destination.",
      cause: "inventory-unavailable",
    };
  const channel = channels.find((item) => item.id === target.channel_id);
  if (!channel)
    return {
      label: "Channel unavailable",
      fix: "Select a new channel.",
      cause: "channel-unavailable",
    };
  if (
    channel.problem &&
    channel.problem !== "unset" &&
    Object.hasOwn(reportedProblems, channel.problem)
  )
    return reportedProblems[channel.problem];
  if (channel.locked === true)
    return {
      label: "Post locked",
      fix: "Unlock it or select another post.",
      cause: "post-locked",
    };
  if (!channel.can_post)
    return {
      label: "Missing permission",
      fix: "Give WU Wizard Send Messages in this channel.",
      cause: "missing-permission",
    };
  if (hasInvalidEventDestination(settings, kind, channels))
    return {
      label: "Forum tag unavailable",
      fix: "Select an available forum tag.",
      cause: "forum-tag-unavailable",
    };
  return null;
}
