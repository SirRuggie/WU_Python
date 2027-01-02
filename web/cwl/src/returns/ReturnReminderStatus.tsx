import { countLabel } from "../countLabel";
import { formatNumber } from "../format";
import { StatusPill } from "../rosterUi/primitives";
import {
  canApply,
  clanSection,
  type ReturnAction,
  type ReturnClan,
} from "./model";

export default function ReturnReminderStatus({
  clans,
  loading,
  error,
  busy,
  onAction,
}: {
  clans: ReturnClan[];
  loading: boolean;
  error: string;
  busy: boolean;
  onAction: (action: ReturnAction, clans: ReturnClan[]) => void;
}) {
  const automatic = clans.filter((clan) => clanSection(clan) === "FWA");
  const scheduled = automatic.filter(
    (clan) =>
      clan.return_status?.state === "scheduled" ||
      (clan.return_status?.state === "needs_attention" &&
        clan.return_status.automatic_enabled === true),
  );
  const paused = automatic.filter(
    (clan) => clan.return_status?.state === "paused",
  );
  const running = scheduled.filter(
    (clan) =>
      clan.return_status?.label === "Running" &&
      (clan.return_status.last_result === "sent" ||
        clan.return_status.last_result === "nobody_away"),
  );
  const failed = scheduled.filter(
    (clan) => clan.return_status?.last_result === "failed",
  );
  const action = scheduled.length ? "pause" : "resume";
  const targets = (action === "pause" ? scheduled : paused).filter((clan) =>
    canApply(clan, action),
  );
  const unavailable = loading || !!error;
  return (
    <div
      className="return-scheduling-status"
      aria-label="Automatic FWA reminders"
    >
      <StatusPill
        tone={
          unavailable
            ? "neutral"
            : failed.length
              ? "danger"
              : scheduled.length
                ? "success"
                : paused.length
                  ? "warning"
                  : "neutral"
        }
      >
        {loading
          ? "Loading…"
          : error
            ? "Status unavailable"
            : failed.length
              ? "Needs attention"
              : scheduled.length
                ? "On"
                : paused.length
                  ? "Paused"
                  : "Off"}
      </StatusPill>
      {!unavailable && scheduled.length > 0 && (
        <span> · {formatNumber(running.length)} running</span>
      )}
      <button
        type="button"
        disabled={unavailable || busy || !targets.length || targets.length > 50}
        aria-label={`${action === "pause" ? "Pause" : "Resume"} return reminders for all eligible FWA clans`}
        onClick={() => onAction(action, targets)}
      >
        {action === "pause"
          ? "Pause"
          : `Resume ${countLabel(targets.length, "clan")}`}
      </button>
      {targets.length > 50 && (
        <span className="small">
          Use Clans to review up to 50 clans at a time.
        </span>
      )}
    </div>
  );
}
