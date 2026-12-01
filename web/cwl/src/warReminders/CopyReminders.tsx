import { timeLabel, type ReminderData } from "./types";
import CopyClanSettings from "../clanManagement/CopyClanSettings";
const labels = {
  minutes: "Times",
  audience: "Who to remind",
  war_started: "War-start message",
  enabled: "On/off",
};
export default function CopyReminders(props: {
  base: string;
  source: ReminderData;
  disabled: boolean;
  onBusy: (busy: boolean) => void;
}) {
  const settings = props.source.settings;
  return (
    <CopyClanSettings
      {...props}
      featureName="reminder"
      labels={labels}
      defaultFields={["minutes"]}
      formatValue={(field) =>
        field === "minutes"
          ? settings.minutes.map(timeLabel).join(", ") || "None"
          : field === "audience"
            ? settings.audience === "zero"
              ? "Players with no attacks used"
              : "Players with attacks left"
            : settings[field as "enabled" | "war_started"]
              ? "On"
              : "Off"
      }
    />
  );
}
