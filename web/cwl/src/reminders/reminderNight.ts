import type { Occurrence } from "../reminderCampaign";

export function reminderNightLabel(
  occurrence: Pick<Occurrence, "run_at" | "status">,
  alreadySent = false,
  now = Date.now(),
): string | null {
  if (
    alreadySent ||
    ![
      "",
      "scheduled",
      "pending",
      "paused",
      "held",
      "waiting",
      "waiting_state",
      "waiting_member",
    ].includes(occurrence.status || "") ||
    !occurrence.run_at
  )
    return null;
  const date = new Date(occurrence.run_at);
  if (!Number.isFinite(date.getTime()) || date.getTime() <= now) return null;
  const hour = Number(
    new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      hour: "numeric",
      hourCycle: "h23",
    }).format(date),
  );
  if (hour >= 7) return null;
  const time = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(date);
  return `${time} ET · night in the US`;
}
