import CwlReturnStatus from "./CwlReturnStatus";
import { useEffect, useId } from "react";
import InfractionFields, { useInfractionDraft } from "./InfractionFields";
import type { BonusReview } from "./bonusRaffle";
import type { Infractions } from "./useInfractions";

/** What staff changed in the editor; the Details footer Save writes it. */
export type InfractionsDraft = {
  dirty: boolean;
  flags: string[];
  reason: string;
};
export const noInfractionsDraft: InfractionsDraft = {
  dirty: false,
  flags: [],
  reason: "",
};

type Props = {
  open?: boolean;
  recoveredWarning?: string;
  onStrikeWarning?: (message: string) => void;
  tag: string;
  clanTag: string;
  infractions: Infractions;
  /** Changes when staff discard, so the editor starts again from the saved review. */
  resetKey: number;
  busy: boolean;
  error: string;
  notice: string;
  onDraft: (draft: InfractionsDraft) => void;
};

type EditorProps = {
  fwaMember: boolean;
  review: BonusReview | null | undefined;
  readOnly: boolean;
  busy: boolean;
  onDraft: (draft: InfractionsDraft) => void;
};

function InfractionsEditor({
  fwaMember,
  review,
  readOnly,
  busy,
  onDraft,
}: EditorProps) {
  const { flags, setFlags, reason, setReason, dirty } = useInfractionDraft(
    review,
    fwaMember,
  );
  useEffect(() => {
    onDraft({ dirty, flags, reason });
    return () => onDraft(noInfractionsDraft);
  }, [dirty, flags, reason, onDraft]);
  return (
    <InfractionFields
      fwaMember={fwaMember}
      flags={flags}
      reason={reason}
      disabled={busy || readOnly}
      onFlags={setFlags}
      onReason={setReason}
    />
  );
}

/** Lazy infractions inside the player Details sheet; its footer Save writes them. */
export default function InfractionsSection({
  open = true,
  recoveredWarning,
  onStrikeWarning,
  tag,
  clanTag,
  infractions,
  resetKey,
  busy,
  error,
  notice,
  onDraft,
}: Props) {
  const titleId = useId();
  const { data, state, load, lock } = infractions;
  const account = data?.accounts.find((item) => item.tag === tag);
  const locked = lock(clanTag);

  return (
    <section className="participation-infractions" aria-labelledby={titleId}>
      <h3 id={titleId}>Infractions</h3>
      {!data && state !== "failed" && <p>Loading infractions…</p>}
      {((!data && state === "failed") || (data && !account)) && (
        <p role="alert">
          Infractions unavailable ·{" "}
          <button type="button" onClick={load}>
            Retry
          </button>
        </p>
      )}
      {account && (
        <>
          <CwlReturnStatus
            account={account}
            seasonId={infractions.seasonId}
            open={open}
            revision={data?.revision}
            onStrikeWarning={onStrikeWarning}
          />
          {((data?.strike_warning && data.strike_warning_tag === tag) ||
            recoveredWarning) && (
            <p className="notice error" role="alert">
              {data?.strike_warning_tag === tag
                ? data.strike_warning
                : recoveredWarning}
            </p>
          )}
          {locked === "draw" && <p>Draw saved · read only</p>}
          {locked === "locked" && <p>Read only</p>}
          <InfractionsEditor
            fwaMember={account.fwa_member === true}
            key={`${resetKey}:${account.bonus_review?.revision ?? 0}:${account.bonus_review?.updated_at ?? ""}`}
            review={account.bonus_review}
            readOnly={!!locked}
            busy={busy}
            onDraft={onDraft}
          />
        </>
      )}
      {error && (
        <p className="notice error" role="alert">
          Infractions not saved · {error}
        </p>
      )}
      {notice && (
        <p className="notice success" role="status">
          {notice}
        </p>
      )}
    </section>
  );
}
