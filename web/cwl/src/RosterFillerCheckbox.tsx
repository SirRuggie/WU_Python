import RosterSavingStatus from "./RosterSavingStatus";
import type { FillerMarkQueue } from "./fillerMarkQueue";
import { useFillerQueueVersion } from "./useFillerMarkQueue";
import type { RosterUndo } from "./roster";
export type FillerSaveResult = {
  tag?: string;
  roster_filler?: boolean;
  mark_revision?: number;
  revision: number;
  undo?: RosterUndo | null;
};
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/** An explicit staff mark, separate from placement and weight edits. */
export default function RosterFillerCheckbox({
  seasonId,
  tag,
  name,
  value,
  markRevision,
  revision,
  disabled = false,
  onChanged,
  queue,
  label = "Filler",
  savingFeedback = false,
  onBusy,
}: {
  savingFeedback?: boolean;
  onBusy?: (busy: boolean) => void;
  label?: "Filler" | "Didn't join";
  queue?: FillerMarkQueue;
  seasonId: string;
  tag: string;
  name: string;
  value: boolean;
  markRevision: number;
  revision: number;
  disabled?: boolean;
  onChanged: (result?: FillerSaveResult) => void | Promise<void>;
}) {
  useFillerQueueVersion(queue);
  const queued = queue?.row(tag);
  const pending = useRef(false);
  const [accessLost, setAccessLost] = useState(false);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => () => onBusy?.(false), [onBusy]);
  async function change(next: boolean) {
    if (queue) {
      if (!disabled) queue.enqueue({ tag, name, value, markRevision }, next);
      return;
    }
    if (disabled || accessLost || pending.current) return;
    pending.current = true;
    setBusy(true);
    onBusy?.(true);
    setError("");
    try {
      const saved = await api<FillerSaveResult>(
        `/seasons/${encodeURIComponent(seasonId)}/roster-filler/${encodeURIComponent(tag)}`,
        "PATCH",
        {
          revision,
          roster_filler: next,
          mark_revision: markRevision,
        },
      );
      await onChanged({ ...saved, tag: saved.tag || tag });
    } catch (cause) {
      if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
        setAccessLost(true);
        // Refresh/clear protected parent state without replaying this mutation.
        try {
          await onChanged();
        } catch {
          /* The original permission failure remains visible. */
        }
      }
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not save filler mark. Refresh and try again.",
      );
    } finally {
      pending.current = false;
      setBusy(false);
      onBusy?.(false);
    }
  }
  return (
    <div
      className="roster-filler-control"
      aria-busy={(savingFeedback && busy) || undefined}
    >
      <label
        style={{ minHeight: 44, display: "flex", alignItems: "center", gap: 8 }}
      >
        <input
          type="checkbox"
          aria-label={`${label}: ${name}`}
          checked={queued?.value ?? value}
          disabled={
            disabled ||
            (queue
              ? queue.disabled ||
                (queue.markKind === "declaration-absence" && queued?.pending)
              : accessLost || busy)
          }
          onChange={(e) => void change(e.target.checked)}
        />
        {label}
        {queue?.notSaved.some((row) => row.tag === tag) ? (
          " · Not saved"
        ) : (queue ? queued?.pending : busy) ? (
          savingFeedback ? (
            <RosterSavingStatus />
          ) : (
            " · Saving…"
          )
        ) : (
          ""
        )}
      </label>
      {(error ||
        (queue?.notSaved.some((row) => row.tag === tag) &&
          queue.errorMessage)) && (
        <p role="alert">{error || queue?.errorMessage}</p>
      )}
    </div>
  );
}
