import type { ReactNode } from "react";
import BonusAnnouncement from "./BonusAnnouncement";
import type { SavedDraw } from "./bonusRaffle";

type Props = {
  gate: string;
  draw: SavedDraw | undefined;
  disabled: boolean;
  actionError?: ReactNode;
  configuredChannel?: string;
  postedWithAll?: boolean;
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
  onSend,
}: Props) {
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
