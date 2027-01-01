import type { ManagePool } from "./manageBridge";
import type { PublicationDraft } from "./publication";
import { publicationDate, hiddenPublicationStatus } from "./publicationStatus";
export function announcementPublicationStatus(
  publication:
    | Pick<PublicationDraft, "published" | "last_publication">
    | undefined,
): string {
  if (!publication) return "Checking publication status…";
  if (publication.published)
    return `Members see roster version ${publication.published.version} · Published ${publicationDate(publication.published.published_at)}`;
  if (publication.last_publication?.withdrawn_at)
    return hiddenPublicationStatus(publication.last_publication);
  return "Publish the roster before announcing";
}
export type AnnouncementStatus = {
  label: string;
  tone: "neutral" | "info" | "success" | "warning" | "danger";
  reason?: string;
};

/** Completion includes the announcement, all clan images and the closing note. */
export function announcementPoolComplete(
  entry: ManagePool,
  deleted = false,
  publishedVersion?: number | null,
): boolean {
  if (deleted || entry.delivery?.status !== "sent") return false;
  if (entry.image_update)
    return (
      entry.image_update.state === "complete" &&
      (publishedVersion === undefined ||
        entry.image_update.target_version === publishedVersion)
    );
  const sequence = entry.sequence;
  return (
    !!sequence &&
    sequence.status === "complete" &&
    (publishedVersion === undefined || sequence.version === publishedVersion) &&
    sequence.announcement_confirmed &&
    sequence.clans.every((clan) => clan.status === "posted") &&
    sequence.closing?.status === "posted"
  );
}

export function announcementPoolStatus(
  entry: ManagePool,
  deleted = false,
): AnnouncementStatus {
  if (deleted)
    return {
      label: "Post deleted",
      tone: "danger",
      reason: "Review before sending again.",
    };
  const announcement = entry.delivery;
  if (
    !entry.sequence?.announcement_confirmed &&
    announcement &&
    ["uncertain", "failed", "stale"].includes(announcement.status)
  ) {
    return announcement.status === "uncertain"
      ? {
          label: "Check Discord",
          tone: "warning",
          reason: "The announcement may already have posted.",
        }
      : {
          label: "Failed",
          tone: "danger",
          reason:
            announcement.error ||
            (announcement.status === "stale"
              ? "Message settings changed. Review before retrying."
              : undefined),
        };
  }
  const run = entry.image_update;
  if (run?.state === "queued" || run?.state === "running")
    return { label: `Posting ${run.step} of ${run.total}`, tone: "info" };
  if (run?.state === "stopped")
    return {
      label: `Stopped at ${run.current_clan || "clan images"}`,
      tone: "danger",
      reason: run.error || undefined,
    };
  if (run?.state === "uncertain")
    return {
      label: "Check Discord",
      tone: "warning",
      reason: `${run.current_clan || "A message"} may already have posted.`,
    };
  const sequence = entry.sequence;
  if (!run && sequence?.sequence_id && sequence.status !== "not_started") {
    const next = sequence.clans.find((clan) => clan.status !== "posted");
    const uncertain =
      sequence.clans.some((clan) =>
        ["sending", "uncertain"].includes(clan.status),
      ) || ["sending", "uncertain"].includes(sequence.closing?.status || "");
    if (sequence.status === "stopped")
      return uncertain
        ? {
            label: "Check Discord",
            tone: "warning",
            reason: `${next?.name || "The closing note"} may already have posted.`,
          }
        : {
            label: `Stopped at ${next?.name || "closing note"}`,
            tone: "danger",
            reason: sequence.error || undefined,
          };
    if (sequence.status !== "complete") {
      const sent =
        sequence.clans.filter((clan) => clan.status === "posted").length +
        Number(sequence.announcement_confirmed);
      return {
        label: `Posting ${sent} of ${sequence.clans.length + 2}`,
        tone: "info",
      };
    }
  }
  const delivery = entry.delivery;
  if (!delivery) return { label: "Not sent", tone: "neutral" };
  if (delivery.status === "pending" || delivery.status === "sending")
    return { label: "Posting…", tone: "info" };
  if (delivery.status === "uncertain")
    return {
      label: "Check Discord",
      tone: "warning",
      reason: "The announcement may already have posted.",
    };
  if (delivery.status === "failed" || delivery.status === "stale")
    return {
      label: "Failed",
      tone: "danger",
      reason:
        delivery.error ||
        (delivery.status === "stale"
          ? "Message settings changed. Review before retrying."
          : undefined),
    };
  const stamp = delivery.sent_at || delivery.updated_at;
  const date =
    stamp && Number.isFinite(Date.parse(stamp))
      ? ` ${publicationDate(stamp)}`
      : "";
  return { label: `Sent${date}`, tone: "success" };
}
