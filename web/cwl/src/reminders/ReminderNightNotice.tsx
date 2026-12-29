import { Moon } from "lucide-react";
import type { Occurrence } from "../reminderCampaign";
import { reminderNightLabel } from "./reminderNight";

export default function ReminderNightNotice({
  occurrence,
  alreadySent = false,
}: {
  occurrence: Pick<Occurrence, "run_at" | "status">;
  alreadySent?: boolean;
}) {
  const label = reminderNightLabel(occurrence, alreadySent);
  return label ? (
    <small className="reminder-night-notice">
      <Moon size={14} aria-hidden="true" />
      {label}
    </small>
  ) : null;
}
