import {
  effectiveDestination,
  hasInvalidEventDestination,
  type Destination,
  type ModerationKind,
  type SettingsDraft,
} from "../moderationSettingsModel";
import type { LogProblem } from "./logTypes";

/** Do not infer deleted, archived or locked states from a missing inventory row. */
export function moderationProblem(
  settings: SettingsDraft,
  kind: ModerationKind,
  channels: Destination[],
  inventoryAvailable: boolean,
): LogProblem | null {
  const { target, source } = effectiveDestination(settings, kind);
  if (!settings.events[kind].enabled || source === "off") return null;
  if (!target?.channel_id)
    return {
      label: "No channel",
      fix: "Select a channel.",
      cause: "no-channel",
    };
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
