import type { ReminderSettings } from "../warReminders/types";
import { scheduleSummary } from "./reminderOverview";
import ClanFeatureOverview, {
  type OverviewFeature,
  type OverviewProps,
} from "./ClanFeatureOverview";
const reminders: OverviewFeature<ReminderSettings> = {
  slug: "war-reminders",
  name: "War reminders",
  noun: "reminders",
  empty: "Add your first clan, then select its reminder channel and times.",
  note: "Times count back from the end of the active war. A status check does not prove a delivery.",
  summary: scheduleSummary,
  noDelivery: "No reminders sent yet",
  statusChips: true,
};
export default function ReminderOverview(props: OverviewProps) {
  return <ClanFeatureOverview {...props} feature={reminders} />;
}
