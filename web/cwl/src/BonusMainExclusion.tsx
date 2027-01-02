import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import ActionPanel from "./ActionPanel";
import type { RaffleAccount } from "./bonusRaffle";

export default function BonusMainExclusion({
  account,
  trigger,
  busy,
  readOnly,
  error,
  actionError,
  onDirty,
  onCancel,
  onSave,
}: {
  account: RaffleAccount;
  trigger: HTMLElement | null;
  busy: boolean;
  readOnly: boolean;
  error: string;
  actionError?: ReactNode;
  onDirty: (dirty: boolean) => void;
  onCancel: () => void;
  onSave: (reason: string) => Promise<boolean>;
}) {
  const saved = account.main_exclusion?.reason || "";
  const [reason, setReason] = useState(saved);
  const dirty = reason !== saved;
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);
  return (
    <ActionPanel
      title={`Bonus exclusion for ${account.player_name}`}
      className="bonus-review-editor"
      trigger={trigger}
      busy={busy}
      onClose={() => {
        onCancel();
        return dirty ? false : undefined;
      }}
      footer={
        <div className="bonus-editor-actions">
          <button type="button" disabled={busy} onClick={onCancel}>
            Close
          </button>
          {!readOnly && saved && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void onSave("")}
            >
              Undo exclusion
            </button>
          )}
          {!readOnly && (
            <button
              type="button"
              className="primary"
              disabled={busy || !dirty || !reason.trim()}
              onClick={() => void onSave(reason.trim())}
            >
              Exclude from bonuses
            </button>
          )}
        </div>
      }
    >
      <p>{account.tag}</p>
      <p>
        The reason is saved for staff. Excluded accounts and reasons stay out of
        the results post.
      </p>
      {account.main_exclusion && (
        <p>
          Excluded by {account.main_exclusion.updated_by} ·{" "}
          {account.main_exclusion.updated_at}
        </p>
      )}
      {readOnly && (
        <p>The clan’s draw is saved. Exclusions can no longer change.</p>
      )}
      <label>
        Reason for exclusion
        <textarea
          value={reason}
          maxLength={500}
          disabled={busy || readOnly}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      {actionError}
      {error && <p role="alert">{error}</p>}
    </ActionPanel>
  );
}
