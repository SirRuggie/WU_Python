import { countLabel } from "../countLabel";
import { formatDateTime } from "../format";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import ConfirmDialog from "../ConfirmDialog";
import type { ManagementDocument } from "../serverManagement";
import {
  actionLabels,
  canApply,
  returnOperation,
  returnFrequency,
  clanKey,
  localDate,
  scheduleValues,
  sendReviewText,
  sendReviewMatches,
  sendReviewValues,
  type ReturnSendReview,
  type ReturnAction,
  type ReturnClan,
} from "./model";

type Receipt = {
  status: string;
  message: string;
  status_url?: string;
  result?: { details?: string };
};
type Props = {
  action: ReturnAction;
  clans: ReturnClan[];
  hiddenIds?: string[];
  channelNames?: Record<string, string>;
  onClose: () => void;
  onDone: () => void;
};
export default function ReturnBatch({
  action,
  clans,
  hiddenIds = [],
  channelNames = {},
  onClose,
  onDone,
}: Props) {
  const [document, setDocument] = useState<ManagementDocument | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [minutes, setMinutes] = useState(
    String(
      action === "resume" && clans.length > 1
        ? "keep"
        : clans.length === 1
          ? clans[0].return_status?.every_minutes || 60
          : 60,
    ),
  );
  const [start, setStart] = useState(
    clans.length === 1 && clans[0].return_status?.starts_at
      ? localDate(clans[0].return_status.starts_at)
      : "",
  );
  const [end, setEnd] = useState(
    clans.length === 1 && clans[0].return_status?.expires_at
      ? localDate(clans[0].return_status.expires_at)
      : clans.length > 1 &&
          clans.every(
            (clan) =>
              clan.return_status?.list_expires_at &&
              clan.return_status.list_expires_at ===
                clans[0].return_status?.list_expires_at,
          )
        ? localDate(clans[0].return_status!.list_expires_at!)
        : "",
  );
  const [review, setReview] = useState<Record<string, unknown> | null>(null);
  const [sendPreview, setSendPreview] = useState<ReturnSendReview | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const requestId = useRef(crypto.randomUUID());
  const submitted = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const statusUrl = useRef("");
  const reviewedScope = useRef("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    heading.current?.focus();
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    let active = true;
    setError("");
    setDocument(null);
    void api<ManagementDocument>(
      `/manage/return-bulk/${returnOperation(action)}`,
    )
      .then((value) => {
        if (active) setDocument(value);
      })
      .catch((cause) => {
        if (active) setError(cause.message || "Could not load this action.");
      });
    return () => {
      active = false;
    };
  }, [action, attempt]);
  const clanOptions =
    document?.fields.find((field) => field.key === "clans")?.options || [];
  const permitted = new Set(clanOptions.map((option) => option.value));
  const skipped = clans
    .map((clan) => ({
      clan,
      reason: hiddenIds.includes(clan.id)
        ? "Hidden by the current filters; not changed."
        : !canApply(clan, action)
          ? action === "frequency"
            ? `${clan.return_status?.label || "Unavailable"}; frequency changes require running automatic reminders.`
            : `${clan.return_status?.label || "Unavailable"}; this action does not apply.`
          : document && !permitted.has(clanKey(clan))
            ? "No longer available for this action; not changed."
            : "",
    }))
    .filter((item) => item.reason);
  const targets = clans.filter(
    (clan) => !skipped.some((item) => item.clan.id === clan.id),
  );
  const expiryBlocked =
    (action === "start" || action === "schedule") &&
    document?.return_expiry_window_available !== true;
  const scope = JSON.stringify([
    document?.revision,
    document?.return_recipient_review_available,
    document?.return_expiry_window_available,
    targets.map(clanKey),
    hiddenIds,
    minutes,
    start,
    end,
  ]);
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const pending = receipt?.status === "pending";
  const captureCount = targets.filter(
    (clan) => clan.return_status?.state === "not_saved",
  ).length;
  const check = async () => {
    if (!statusUrl.current || busy) return;
    setBusy(true);
    setError("");
    try {
      const next = await api<Receipt>(statusUrl.current);
      if (!alive.current) return;
      setReceipt(next);
      if (next.status !== "pending") onDone();
    } catch (cause) {
      if (alive.current)
        setError(
          cause instanceof Error
            ? cause.message
            : "Could not check status. Do not submit again.",
        );
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => {
      if (!window.document.hidden) void check();
    }, 3000);
    return () => clearInterval(timer);
  });
  const submit = async () => {
    if (!review || !document || submitted.current) return;
    if (reviewedScope.current !== currentScope.current) {
      setReview(null);
      setError("The selected clans changed. Review the action again.");
      return;
    }
    submitted.current = true;
    setBusy(true);
    setError("");
    setReview(null);
    try {
      const result = await api<Receipt>(
        `/manage/return-bulk/${returnOperation(action)}/run`,
        "POST",
        {
          revision: document.revision,
          request_id: requestId.current,
          values: review,
        },
      );
      if (!alive.current) return;
      statusUrl.current = result.status_url || "";
      setReceipt(result);
      if (result.status !== "pending") onDone();
    } catch (cause) {
      if (alive.current)
        setError(
          (cause instanceof Error
            ? cause.message
            : "Could not confirm the action.") +
            " If the outcome is uncertain, check Recent actions. Retrying this unchanged review uses the same request ID.",
        );
      // Retain the request identity so transport retries cannot create a new job.
      if (alive.current) submitted.current = false;
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  const reviewAction = async () => {
    if (!document || busy || targets.length === 0 || expiryBlocked) return;
    try {
      setError("");
      reviewedScope.current = scope;
      const values = {
        clans: targets.map(clanKey),
        every_minutes: minutes === "keep" ? "keep" : Number(minutes),
        ...(action === "schedule"
          ? scheduleValues(
              start,
              end,
              targets.flatMap((clan) =>
                clan.return_status?.list_expires_at
                  ? [clan.return_status.list_expires_at]
                  : [],
              ),
            )
          : {}),
      };
      if (action === "send" && document.return_recipient_review_available) {
        setBusy(true);
        setSendPreview(null);
        const requestScope = scope;
        const preview = await api<ReturnSendReview>(
          "/manage/return-bulk/send/preview",
          "POST",
          {
            revision: document.revision,
            values: { clans: values.clans },
          },
        );
        if (!alive.current) return;
        if (currentScope.current !== requestScope)
          throw new Error("The selected clans changed. Review Send now again.");
        if (!sendReviewMatches(preview, document.revision, values.clans))
          throw new Error(
            "The selected clans changed. Refresh and review Send now again.",
          );
        setSendPreview(preview);
        setReview(
          preview.clans.every((clan) => clan.away_count === 0)
            ? null
            : { ...values, send_preview: sendReviewValues(preview.clans) },
        );
      } else setReview(values);
    } catch (cause) {
      if (alive.current)
        setError(
          cause instanceof Error
            ? cause.message
            : "Could not review this action.",
        );
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  return (
    <section
      className="return-batch card"
      aria-labelledby="return-batch-heading"
    >
      <div className="section-heading">
        <h3 id="return-batch-heading" tabIndex={-1} ref={heading}>
          {actionLabels[action]} · {countLabel(clans.length, "clan")}
        </h3>
        <button disabled={busy || pending} onClick={onClose}>
          {receipt ? "Done" : "Cancel"}
        </button>
      </div>
      <div className="return-review-scope" aria-label="Selected clans">
        <p>
          {countLabel(targets.length, "clan")} will{" "}
          {action === "away" ? "be checked" : "change"}.
        </p>
        <ul>
          {targets.map((clan) => (
            <li key={clan.id}>
              {clan.clan_name || clan.label}
              {action === "resume" &&
                clanOptions.find((option) => option.value === clanKey(clan))
                  ?.paused_before_group_pause &&
                " · Paused before the last group pause"}
              {action === "frequency"
                ? ` · currently ${returnFrequency(clan.return_status?.every_minutes || 60).toLowerCase()}`
                : ""}
            </li>
          ))}
        </ul>
        {skipped.length > 0 && (
          <>
            <h4>Skipped ({skipped.length})</h4>
            <ul>
              {skipped.map(({ clan, reason }) => (
                <li key={clan.id}>
                  {clan.clan_name || clan.label} · {reason}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      {document && expiryBlocked && (
        <p role="status">
          Start and schedule changes are temporarily unavailable while WU Wizard
          is being updated. Check away players, Pause, Resume and Send now
          remain available.
        </p>
      )}
      {sendPreview?.clans.every((clan) => clan.away_count === 0) && (
        <p role="status" className="return-results">
          {sendReviewText(sendPreview.clans, channelNames)}
          {"\n"}Nobody away. Nothing sent.
        </p>
      )}
      {error && (
        <div role="alert" className="notice error">
          {error}
          {!document && (
            <button onClick={() => setAttempt(attempt + 1)}>Try again</button>
          )}
        </div>
      )}
      {!document && !error && <p role="status">Checking member lists…</p>}
      {receipt ? (
        <div aria-live="polite">
          <p>{receipt.message}</p>
          {receipt.status !== "pending" && action === "save" && (
            <p>
              Next:{" "}
              {clans.every(
                (clan) =>
                  clan.return_section === "MAIN" || clan.id.startsWith("MAIN"),
              )
                ? "Send now."
                : "Start return reminders."}
            </p>
          )}
          {receipt.result?.details && (
            <pre className="return-results">{receipt.result.details}</pre>
          )}
          {pending && (
            <button disabled={busy} onClick={() => void check()}>
              Check status
            </button>
          )}
        </div>
      ) : (
        <>
          <fieldset
            disabled={
              busy || !document || targets.length === 0 || expiryBlocked
            }
          >
            {["schedule", "start", "resume", "frequency"].includes(action) && (
              <label>
                Frequency
                <select
                  value={minutes}
                  onChange={(event) => setMinutes(event.target.value)}
                >
                  {action === "resume" && clans.length > 1 && (
                    <option value="keep">Keep each clan’s frequency</option>
                  )}
                  <option value="30">Every 30 minutes</option>
                  <option value="60">Every hour</option>
                  <option value="120">Every 2 hours</option>
                </select>
              </label>
            )}
            {action === "schedule" && (
              <>
                <div className="return-date-fields">
                  <label>
                    Start
                    <input
                      type="datetime-local"
                      value={start}
                      onChange={(event) => setStart(event.target.value)}
                    />
                  </label>
                  <label>
                    Stop
                    <input
                      type="datetime-local"
                      value={end}
                      onChange={(event) => setEnd(event.target.value)}
                    />
                  </label>
                </div>
                <p className="small">
                  Your timezone:{" "}
                  {Intl.DateTimeFormat().resolvedOptions().timeZone}. End at or
                  before each list’s expiry. These dates replace the selected
                  clans’ schedules; other clans keep theirs.
                </p>
                <details>
                  <summary>Selected clan limits</summary>
                  {clans.map((clan) => (
                    <p key={clan.id}>
                      {clan.clan_name || clan.label}: list cutoff{" "}
                      {clan.return_status?.list_expires_at
                        ? formatDateTime(
                            new Date(clan.return_status.list_expires_at),
                          )
                        : "Checked when saved"}
                      {clan.return_status?.starts_at &&
                        ` · Current window ends ${formatDateTime(clan.return_status.expires_at)}`}
                    </p>
                  ))}
                </details>
              </>
            )}
            {action === "start" && (
              <>
                <p>
                  {captureCount
                    ? `${countLabel(captureCount, "clan")}: capture current members first. `
                    : ""}
                  {clans.length > captureCount &&
                    `${countLabel(clans.length - captureCount, "clan")}: keep the saved member lists. `}
                  {captureCount > 0 &&
                    "Only members currently in a clan can be captured; accounts already away are not included in a new list."}
                </p>
                <p>
                  Starts now. Repeats{" "}
                  {returnFrequency(Number(minutes)).toLowerCase()}.
                </p>
              </>
            )}
            {action === "start" && (
              <ul>
                {targets.map((clan) => (
                  <li key={clan.id}>
                    {clan.clan_name || clan.label} · Stops{" "}
                    {formatDateTime(
                      clan.return_status?.start_expires_at ||
                        clan.return_status?.expires_at ||
                        clan.return_status?.list_expires_at,
                    )}
                  </li>
                ))}
              </ul>
            )}
            {action === "save" && (
              <p>
                Save the list of the members who are now in the home clan,
                before they leave for CWL. This does not send reminders. Your
                clan selection is kept for the next step.
              </p>
            )}
            {action === "send" && (
              <p>Sends now. Automatic reminders stay unchanged.</p>
            )}
            {action === "send" &&
              clans
                .filter((clan) => clan.return_status?.last_sent_at)
                .map((clan) => (
                  <p key={clan.id}>
                    {clan.clan_name || clan.label}: Last sent{" "}
                    {formatDateTime(
                      new Date(clan.return_status!.last_sent_at!),
                    )}
                    .
                  </p>
                ))}
            {action === "away" && <p>Checks only. Sends nothing.</p>}
            {action === "replace" && (
              <p>
                Replaces the selected saved member lists with current clan
                members. Sends nothing.
              </p>
            )}
            {action === "clear" && (
              <p>
                This closes the selected member lists and stops their reminders.
                The history stays.
              </p>
            )}
            <button className="primary" onClick={() => void reviewAction()}>
              Review {action === "schedule" ? "schedule" : "action"}
            </button>
          </fieldset>
        </>
      )}
      {review && (
        <ConfirmDialog
          confirmLabel={`${actionLabels[action]} for ${countLabel(action === "send" && sendPreview ? sendPreview.clans.filter((clan) => clan.away_count > 0).length : targets.length, "clan")}`}
          onCancel={() => setReview(null)}
          onConfirm={() => void submit()}
          preserveLines
          text={
            action === "send" && sendPreview
              ? sendReviewText(sendPreview.clans, channelNames)
              : `${actionLabels[action]} for ${targets.map((clan) => clan.clan_name || clan.label).join(", ")}?${skipped.length ? ` Skipped: ${skipped.map(({ clan, reason }) => `${clan.clan_name || clan.label}: ${reason}`).join("; ")}` : ""}${action === "schedule" ? ` Start ${formatDateTime(new Date(String(review.schedule_start)))}; stop ${formatDateTime(new Date(String(review.schedule_end)))}; ${returnFrequency(Number(minutes)).toLowerCase()}.` : ""}${action === "start" ? `${captureCount ? ` Capture current members for ${countLabel(captureCount, "clan")} without a list.` : ""} Start now and repeat ${returnFrequency(Number(minutes)).toLowerCase()}. This can send Discord messages immediately and replaces any future start; ${targets.map((clan) => `${clan.clan_name || clan.label} stops ${formatDateTime(clan.return_status?.start_expires_at || clan.return_status?.expires_at || clan.return_status?.list_expires_at)}`).join("; ")}.` : ""}${action === "resume" && minutes === "keep" ? " Keep each clan’s frequency." : ""}${action === "frequency" ? ` ${returnFrequency(Number(minutes))}. The existing stop time stays unchanged.` : ""}${action === "send" ? " This sends Discord messages. Away players and account links are checked again when sent." : ""}${action === "schedule" || action === "start" || action === "resume" ? " Automatic reminders will be enabled." : ""}`
          }
        />
      )}
    </section>
  );
}
