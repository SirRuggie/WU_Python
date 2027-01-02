import type { ReactNode } from "react";
import BonusAnnouncement from "./BonusAnnouncement";
import type { LazyAnnouncementPost } from "./lazyAnnouncement";
import { formatDateTime } from "./format";
import { safeDiscordUrl } from "./serverManagement";
import type { SavedDraw } from "./bonusRaffle";

type Props = {
  gate: string;
  draw: SavedDraw | undefined;
  disabled: boolean;
  actionError?: ReactNode;
  configuredChannel?: string;
  postedWithAll?: boolean;
  sharedPost?: LazyAnnouncementPost | null;
  onSend: (channel: string, retry?: boolean) => void;
};

/** Step 5: channel, check box, Send announcement. The medals are given in Clash. */
export default function BonusAnnounceStep({
  gate,
  draw,
  disabled,
  actionError,
  configuredChannel,
  postedWithAll,
  sharedPost,
  onSend,
}: Props) {
  if (sharedPost && sharedPost.status !== "failed") {
    const urls = sharedPost.urls
      .map((url) => safeDiscordUrl(url))
      .filter((url): url is string => !!url);
    return (
      <div className="bonus-step-note">
        <p role={sharedPost.status === "uncertain" ? "alert" : "status"}>
          {sharedPost.status === "sending"
            ? "Another post is being sent. Check Discord."
            : sharedPost.status === "uncertain"
              ? "Check Discord first. The post can be there."
              : sharedPost.scope === "all"
                ? "Posted with all clans"
                : "Already posted"}
          {sharedPost.at && ` · ${formatDateTime(sharedPost.at)}`}
        </p>
        {urls.map((url, index) => (
          <p key={url}>
            <a href={url} target="_blank" rel="noreferrer">
              View post{urls.length > 1 ? ` ${index + 1}` : ""}
            </a>
          </p>
        ))}
        {sharedPost.status !== "sending" && (
          <p>Use Bonus winners in Announcements to post again.</p>
        )}
      </div>
    );
  }
  if (postedWithAll)
    return (
      <p className="bonus-step-note" role="status">
        Posted with all clans
      </p>
    );
  if (!draw || gate) return <p className="bonus-action-blocker">{gate}</p>;
  return (
    <>
      <p className="bonus-step-note">
        Give the medals in Clash. The announcement does not award them.
      </p>
      <BonusAnnouncement
        key={draw.id}
        draw={draw}
        disabled={disabled}
        configuredChannel={configuredChannel}
        actionError={actionError}
        onSend={onSend}
      />
    </>
  );
}
