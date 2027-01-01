import { useEffect, useRef, useState } from "react";
import { api, type Pool } from "./api";
import { Button } from "./rosterUi/primitives";
import ConfirmDialog from "./ConfirmDialog";
import type { ImageUpdate } from "./rosterImagePosting";

/** Only a confirmed manual retry may resume a stopped automatic image run. */
export default function ImageUpdateRetry({
  seasonId,
  pool,
  run,
  allowed,
  disabled = false,
  onUpdated,
  actionLabel = "Retry",
}: {
  seasonId: string;
  pool: Pool;
  run: ImageUpdate;
  allowed: boolean;
  disabled?: boolean;
  onUpdated: () => Promise<void>;
  actionLabel?: string;
}) {
  const [review, setReview] = useState<{
      seasonId: string;
      pool: Pool;
      version: number;
    } | null>(null),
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
  }, [seasonId, pool, run.target_version, run.state, allowed]);
  async function retry() {
    const current = latest.current;
    if (
      review === null ||
      running.current ||
      !current.allowed ||
      current.disabled ||
      current.run.state !== "stopped" ||
      current.run.closing_recovery_required ||
      current.run.target_version !== review.version ||
      current.seasonId !== review.seasonId ||
      current.pool !== review.pool
    )
      return;
    running.current = true;
    setBusy(true);
    setError("");
    setReview(null);
    try {
      await api(
        `/seasons/${encodeURIComponent(current.seasonId)}/roster-image-update/${current.pool}/retry`,
        "POST",
        { version: review.version },
      );
      if (
        mounted.current &&
        latest.current.seasonId === current.seasonId &&
        latest.current.pool === current.pool
      )
        await onUpdated();
    } catch (caught) {
      if (
        mounted.current &&
        latest.current.seasonId === current.seasonId &&
        latest.current.pool === current.pool &&
        latest.current.run.target_version === current.run.target_version
      )
        setError(
          caught instanceof Error
            ? caught.message
            : "Could not retry images. Refresh status.",
        );
    } finally {
      running.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  if (!allowed || run.state !== "stopped" || run.closing_recovery_required)
    return null;
  return (
    <>
      {error && <p role="alert">{error}</p>}
      <Button
        disabled={disabled || busy}
        onClick={() =>
          setReview({ seasonId, pool, version: run.target_version })
        }
      >
        {actionLabel}
      </Button>
      {review !== null && (
        <ConfirmDialog
          heading="Retry clan images"
          text={`Retry clan images for version ${review.version}? The announcement is not sent again. No pings.`}
          confirmLabel="Retry images"
          disabled={disabled || busy}
          onCancel={() => setReview(null)}
          onConfirm={() => void retry()}
        />
      )}
    </>
  );
}
