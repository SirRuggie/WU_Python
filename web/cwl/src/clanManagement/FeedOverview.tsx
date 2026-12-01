import ClanFeatureOverview, {
  type OverviewFeature,
  type OverviewProps,
} from "./ClanFeatureOverview";
import { feedBoardStatus, type FeedSettings } from "../warFeed/types";
const feature: OverviewFeature<FeedSettings> = {
  slug: "war-feed",
  name: "War feed",
  noun: "war feed",
  empty: "Add your first clan, then select its war feed channel.",
  note: "Each war has one live board. CWL is posted only when a CWL channel is selected. A status check does not prove a delivery.",
  noDelivery: "No boards posted yet",
  deliveryName: (status) => `Last board · ${feedBoardStatus(status)}`,
  summary: (settings, names, ready) =>
    !settings.cwl_channel_id
      ? "CWL not posted"
      : names.has(settings.cwl_channel_id)
        ? `CWL #${names.get(settings.cwl_channel_id)}`
        : ready
          ? "CWL channel missing · select a new one"
          : "CWL channel name unavailable",
};
export default function FeedOverview(props: OverviewProps) {
  return <ClanFeatureOverview {...props} feature={feature} />;
}
