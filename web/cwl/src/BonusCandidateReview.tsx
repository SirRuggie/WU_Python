import type { ReactNode } from "react";
import LoadError from "./LoadError";
import CwlReturnStatus from "./CwlReturnStatus";
import { formatDateTime } from "./format";
import PriorWinner from "./PriorWinner";
import ActionPanel from "./ActionPanel";
import DiscordIdentity from "./DiscordIdentity";
import { useEffect, useState } from "react";
import type { RaffleAccount } from "./bonusRaffle";
import InfractionFields, { useInfractionDraft } from "./InfractionFields";

type Props = {
  seasonId?: string;
  revision?: number;
  account: RaffleAccount;
  /** The card control that opened the panel; focus returns to it. */
  trigger: HTMLElement | null;
  busy: boolean;
  error: string;
  actionError?: ReactNode;
  onCancel: () => void;
  onDirty: (dirty: boolean) => void;
  onSave: (
    flags: string[],
    overrideReason: string,
    clearFlags: string[],
    retryStrike: boolean,
  ) => Promise<boolean>;
  onRetry?: () => void;
  onRemove?: () => Promise<void>;
  /** After the clan's draw is saved the flags can be read but not changed. */
  readOnly?: boolean;
  strikeWarning?: string;
};

export default function BonusCandidateReview({
  seasonId,
  revision,
  account,
  trigger,
  busy,
  error,
  actionError,
  onCancel,
  onDirty,
  onSave,
  onRetry,
  onRemove,
  readOnly = false,
  strikeWarning,
}: Props) {
  const [recoveredWarning, setRecoveredWarning] = useState("");
  const effectiveWarning = strikeWarning || recoveredWarning;
  const membershipKnown = account.fwa_membership_known === true;
  const { flags, setFlags, clearFlags, reason, setReason, dirty } =
    useInfractionDraft(
      account.bonus_review,
      account.fwa_member === true,
      membershipKnown,
    );

  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  return (
    <ActionPanel
      title={`Infractions for ${account.player_name}`}
      className="bonus-review-editor"
      trigger={trigger}
      busy={busy}
      onClose={() => {
        // Close, Escape, backdrop and Back all go through the discard guard.
        onCancel();
        // false keeps the Back entry while the discard question is open.
        return dirty ? false : undefined;
      }}
      footer={
        <div className="bonus-editor-actions">
          {onRemove && !readOnly && (
            <button
              type="button"
              className="bonus-remove-candidate"
              disabled={busy}
              onClick={() => void onRemove()}
            >
              Remove candidate
            </button>
          )}
          <button type="button" disabled={busy} onClick={onCancel}>
            {readOnly ? "Close" : "Cancel"}
          </button>
          {!readOnly && (
            <button
              type="button"
              className="primary"
              disabled={
                busy ||
                !membershipKnown ||
                (!dirty && !effectiveWarning) ||
                (!!reason && !reason.trim())
              }
              onClick={() =>
                void onSave(
                  flags,
                  reason.trim(),
                  clearFlags,
                  !!effectiveWarning,
                )
              }
            >
              {effectiveWarning ? "Retry strike" : "Save infractions"}
            </button>
          )}
        </div>
      }
    >
      <p className="bonus-review-tag">{account.tag}</p>
      <CwlReturnStatus
        account={account}
        seasonId={seasonId}
        revision={revision}
        onStrikeWarning={setRecoveredWarning}
      />
      {effectiveWarning && (
        <p className="notice error" role="alert">
          {effectiveWarning}
        </p>
      )}
      <div className="bonus-review-context">
        {account.exclusion && (
          <p>
            <strong>Current exclusion:</strong> {account.exclusion}
          </p>
        )}
        <PriorWinner account={account} details />
        {account.manual_candidate_reason && (
          <p>
            <strong>Added by staff:</strong> {account.manual_candidate_reason}
          </p>
        )}
        {account.bonus_review?.updated_at && (
          <p className="bonus-review-attribution">
            Last review saved{" "}
            {formatDateTime(new Date(account.bonus_review.updated_at))}
            {account.bonus_review.updated_by && (
              <>
                {" "}
                by{" "}
                <DiscordIdentity
                  userId={account.bonus_review.updated_by}
                  variant="compact"
                />
              </>
            )}
            .
          </p>
        )}
      </div>
      <p>
        Mark issues from this CWL month. These flags normally exclude the
        account from the draw.
      </p>
      {readOnly && (
        <p className="bonus-review-readonly">Draw saved · read only</p>
      )}
      {!membershipKnown && (
        <LoadError
          message="FWA return membership could not be checked."
          onRetry={onRetry}
          busy={busy}
          retryContext="FWA return membership"
        />
      )}
      <InfractionFields
        fwaMember={account.fwa_member === true}
        membershipKnown={membershipKnown}
        flags={flags}
        reason={reason}
        disabled={busy || readOnly || !membershipKnown}
        onFlags={setFlags}
        onReason={setReason}
      />
      {actionError}
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
    </ActionPanel>
  );
}
