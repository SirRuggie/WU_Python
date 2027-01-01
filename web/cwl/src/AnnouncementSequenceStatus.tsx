import { useEffect, useRef, useState } from "react";
import { api, type Pool } from "./api";
import type { ImageSequence } from "./manageBridge";
import ConfirmDialog from "./ConfirmDialog";
import { DISCORD_GUILD_ID } from "./discordGuild";
import { Button } from "./rosterUi/primitives";

export default function AnnouncementSequenceStatus({
  seasonId,
  pool,
  sequence,
  canSend,
  statusUnavailable = false,
  statusStale = false,
  announcementSent = false,
  channelName = "the reviewed channel",
  onRefresh,
  resultOpen = false,
  onResultClose,
  messageUrl,
  channelId,
  compact = false,
}: {
  seasonId: string;
  pool: Pool;
  sequence?: ImageSequence;
  canSend: boolean;
  statusUnavailable?: boolean;
  statusStale?: boolean;
  announcementSent?: boolean;
  channelName?: string;
  onRefresh: () => Promise<void>;
  resultOpen?: boolean;
  onResultClose?: () => void;
  messageUrl?: string | null;
  channelId?: string | null;
  compact?: boolean;
}) {
  const [showResult, setShowResult] = useState(false);
  const [notice, setNotice] = useState("");
  const [waitExpired, setWaitExpired] = useState(false);
  useEffect(() => {
    setWaitExpired(false);
    if (sequence?.status !== "awaiting_announcement") return;
    const timer = setTimeout(() => setWaitExpired(true), 5000);
    return () => clearTimeout(timer);
  }, [sequence?.sequence_id, sequence?.status]);
  const [confirm, setConfirm] = useState<{
    sequenceId: string;
    requestId: string;
    name: string;
  } | null>(null);
  const [assumeReview, setAssumeReview] = useState(false);
  const [resumeReview, setResumeReview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const running = useRef(false);
  const mounted = useRef(true);
  const permission = useRef(canSend);
  permission.current = canSend && !statusUnavailable;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (!canSend) {
      setShowResult(false);
      setConfirm(null);
      setResumeReview(false);
      setAssumeReview(false);
    }
  }, [canSend]);
  useEffect(() => {
    setAssumeReview(false);
    setResumeReview(false);
    setConfirm(null);
  }, [sequence?.sequence_id, sequence?.version, sequence?.channel_id]);
  if (!sequence?.sequence_id || sequence.status === "not_started") return null;
  const sent = sequence.clans.filter((clan) => clan.status === "posted").length;
  const stopped = sequence.clans.find((clan) => clan.status !== "posted");
  const unknownClan = sequence.clans.find((clan) =>
    ["sending", "uncertain"].includes(clan.status),
  );
  const unknownClosing =
    sequence.closing &&
    ["sending", "uncertain"].includes(sequence.closing.status);
  const unknown = unknownClan?.request_id
    ? { requestId: unknownClan.request_id, name: unknownClan.name }
    : unknownClosing
      ? { requestId: sequence.closing!.request_id, name: "closing note" }
      : null;
  async function action(
    kind: "resume" | "recover" | "assume",
    sequenceId: string,
    requestId?: string,
  ) {
    if (!permission.current || running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    setConfirm(null);
    try {
      await api(
        `/seasons/${encodeURIComponent(seasonId)}/manage-bridge/${pool}/sequence/${kind}`,
        "POST",
        kind === "assume"
          ? {
              sequence_id: sequenceId,
              version: sequence?.version,
              channel_id: sequence?.channel_id,
              confirm_no_pings: true,
            }
          : kind === "resume"
            ? { sequence_id: sequenceId }
            : {
                sequence_id: sequenceId,
                request_id: requestId,
                confirm_duplicate: true,
              },
      );
      if (mounted.current) {
        await onRefresh();
        setShowResult(true);
        setNotice("");
      }
    } catch (caught) {
      if (mounted.current)
        setError(
          caught instanceof Error
            ? caught.message
            : "Could not continue the post. Refresh status.",
        );
    } finally {
      running.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  function closeResult() {
    setShowResult(false);
    onResultClose?.();
    setNotice(
      sequence?.status === "complete"
        ? `Post complete · ${channelName}`
        : "Posting status is shown below.",
    );
  }
  return (
    <div className="announcement-sequence">
      {notice && <p role="status">{notice}</p>}
      {(showResult || resultOpen) && canSend && (
        <ConfirmDialog
          heading={
            sequence.status === "complete"
              ? "Done"
              : sequence.status === "stopped"
                ? "Posting stopped"
                : "Posting"
          }
          text={
            sequence.status === "complete"
              ? `Done · ${messageUrl ? "1 announcement, " : ""}${sent} clan images and the closing note posted to ${channelName}${messageUrl ? "" : " · announcement confirmation unavailable"}`
              : sequence.status === "stopped"
                ? `Stopped at ${stopped?.name || "closing note"}. ${sequence.error || "Review before continuing."}`
                : `Posting ${sent} of ${sequence.clans.length} clan images to ${channelName}…`
          }
          confirmLabel="Close"
          hideCancel
          onCancel={closeResult}
          onConfirm={closeResult}
        >
          {statusStale && (
            <p role="status" aria-live="polite">
              Status is not up to date. Trying again…
            </p>
          )}
          {messageUrl &&
            /^https:\/\/discord\.com\/channels\/\d+\/\d+\/\d+$/.test(
              messageUrl,
            ) && (
              <a
                className="announcement-result-link"
                href={messageUrl}
                target="_blank"
                rel="noreferrer"
              >
                Open in Discord
              </a>
            )}
          {sequence.status === "stopped" && sequence.announcement_confirmed && (
            <Button
              disabled={busy || statusUnavailable}
              onClick={() => {
                closeResult();
                unknown
                  ? setConfirm({
                      sequenceId: sequence.sequence_id!,
                      ...unknown,
                    })
                  : setResumeReview(true);
              }}
            >
              {unknown ? "Check first" : "Resume"}
            </Button>
          )}
        </ConfirmDialog>
      )}
      {!compact && (
        <p role="status">
          {sequence.status === "complete"
            ? "Clan images and closing note posted"
            : sequence.status === "awaiting_announcement"
              ? "Images wait for the announcement to be confirmed"
              : sequence.status === "stopped"
                ? sequence.announcement_confirmed
                  ? `Stopped at ${stopped?.name || "closing note"}`
                  : "Stopped before the announcement was confirmed"
                : `Posting clan images · ${sent} of ${sequence.clans.length}`}
        </p>
      )}
      {sequence.status === "complete" && sequence.closing?.error && (
        <p>{sequence.closing.error}</p>
      )}
      {!compact && sequence.status === "stopped" && sequence.error && (
        <p className="notice error">{sequence.error}</p>
      )}
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      {canSend &&
        sequence.status === "stopped" &&
        sequence.announcement_confirmed &&
        (unknown ? (
          <Button
            disabled={busy || statusUnavailable}
            onClick={() =>
              setConfirm({ sequenceId: sequence.sequence_id!, ...unknown })
            }
          >
            {compact ? "Open Discord" : "Check first"}
          </Button>
        ) : (
          <Button
            disabled={busy || statusUnavailable}
            onClick={() => setResumeReview(true)}
          >
            Resume
          </Button>
        ))}
      {canSend &&
        announcementSent &&
        !sequence.announcement_confirmed &&
        (sequence.status === "stopped" ||
          (sequence.status === "awaiting_announcement" && waitExpired)) && (
          <>
            <p>
              Announcement shows as sent, but its message could not be
              confirmed.
            </p>
            <Button
              disabled={busy || statusUnavailable}
              onClick={() => setAssumeReview(true)}
            >
              Post clan images now
            </Button>
          </>
        )}
      {assumeReview && (
        <ConfirmDialog
          heading="Post clan images now"
          text={`Posts to ${channelName}: ${sequence.clans.length} clan images then the closing note · No pings. The announcement will not be sent again.`}
          confirmLabel="Post clan images now"
          disabled={busy || statusUnavailable}
          onCancel={() => setAssumeReview(false)}
          onConfirm={() => {
            setAssumeReview(false);
            void action("assume", sequence.sequence_id!);
          }}
        >
          <ol>
            {sequence.clans.map((clan) => (
              <li key={clan.tag}>{clan.name}</li>
            ))}
          </ol>
        </ConfirmDialog>
      )}
      {resumeReview && (
        <ConfirmDialog
          heading="Resume clan images"
          disabled={busy || statusUnavailable}
          text={`Continue with ${stopped?.name || "the closing note"}? The announcement will not be posted or pinged again.`}
          confirmLabel="Resume"
          onCancel={() => setResumeReview(false)}
          onConfirm={() => {
            setResumeReview(false);
            void action("resume", sequence.sequence_id!);
          }}
        />
      )}
      {confirm && (
        <ConfirmDialog
          heading="Check Discord first"
          disabled={busy || statusUnavailable}
          text={`${confirm.name} may already have posted. Check the channel before continuing. Posting again may create a duplicate.`}
          confirmLabel="Post again anyway"
          onCancel={() => setConfirm(null)}
          onConfirm={() =>
            void action("recover", confirm.sequenceId, confirm.requestId)
          }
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
    </div>
  );
}
