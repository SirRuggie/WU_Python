import { useEffect, useRef, useState } from "react";
import { api, type Pool } from "./api";
import { Button } from "./rosterUi/primitives";
import ConfirmDialog from "./ConfirmDialog";
import { DISCORD_GUILD_ID } from "./discordGuild";
import type { ImageUpdate } from "./rosterImagePosting";

type Review = {
  seasonId: string;
  pool: Pool;
  version: number;
  revision: string;
};
export default function ImageUpdateClosingRecovery({
  seasonId,
  pool,
  run,
  channelName,
  channelId,
  messageUrl,
  allowed,
  disabled = false,
  onUpdated,
}: {
  seasonId: string;
  pool: Pool;
  run: ImageUpdate;
  channelName: string;
  channelId?: string | null;
  messageUrl?: string | null;
  allowed: boolean;
  disabled?: boolean;
  onUpdated: () => Promise<void>;
}) {
  const [review, setReview] = useState<Review | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const running = useRef(false),
    mounted = useRef(true),
    latest = useRef({ seasonId, pool, run, allowed, disabled });
  latest.current = { seasonId, pool, run, allowed, disabled };
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    setReview(null);
    setError("");
  }, [
    seasonId,
    pool,
    run.target_version,
    run.recovery_revision,
    run.closing_recovery_required,
    allowed,
  ]);
  async function recover() {
    const current = latest.current;
    if (
      !review ||
      running.current ||
      !current.allowed ||
      current.disabled ||
      !current.run.closing_recovery_required ||
      current.seasonId !== review.seasonId ||
      current.pool !== review.pool ||
      current.run.target_version !== review.version ||
      current.run.recovery_revision !== review.revision
    )
      return;
    running.current = true;
    setBusy(true);
    setReview(null);
    setError("");
    const stillCurrent = () =>
      mounted.current &&
      latest.current.seasonId === current.seasonId &&
      latest.current.pool === current.pool &&
      latest.current.run.target_version === current.run.target_version &&
      latest.current.run.recovery_revision === current.run.recovery_revision;
    try {
      await api(
        `/seasons/${encodeURIComponent(current.seasonId)}/roster-image-update/${current.pool}/recover-closing`,
        "POST",
        {
          version: review.version,
          recovery_revision: review.revision,
          confirm_duplicate: true,
        },
      );
      if (stillCurrent()) await onUpdated();
    } catch (caught) {
      if (stillCurrent())
        setError(
          caught instanceof Error
            ? caught.message
            : "Could not confirm closing-note recovery. Refresh status before acting again.",
        );
    } finally {
      running.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  if (!allowed || !run.closing_recovery_required) return null;
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {!run.recovery_revision && (
        <p role="status">Refresh status to review the closing note.</p>
      )}
      <Button
        disabled={disabled || busy || !run.recovery_revision}
        onClick={() => {
          if (run.recovery_revision)
            setReview({
              seasonId,
              pool,
              version: run.target_version,
              revision: run.recovery_revision,
            });
        }}
      >
        Check Discord
      </Button>
      {review && (
        <ConfirmDialog
          heading="Check Discord first"
          text={`The closing note may already have posted in ${channelName}. Check Discord before continuing. Posting again may create a duplicate. The announcement is not resent. No pings.`}
          confirmLabel="Post again anyway"
          disabled={disabled || busy}
          onCancel={() => setReview(null)}
          onConfirm={() => void recover()}
        >
          {(messageUrl &&
            /^https:\/\/discord\.com\/channels\/\d+\/\d+\/\d+$/.test(
              messageUrl,
            )) ||
          (channelId && /^\d+$/.test(channelId)) ? (
            <a
              className="announcement-result-link"
              href={
                messageUrl &&
                /^https:\/\/discord\.com\/channels\/\d+\/\d+\/\d+$/.test(
                  messageUrl,
                )
                  ? messageUrl
                  : `https://discord.com/channels/${DISCORD_GUILD_ID}/${channelId}`
              }
              target="_blank"
              rel="noreferrer"
            >
              Open Discord
            </a>
          ) : null}
        </ConfirmDialog>
      )}
    </>
  );
}
