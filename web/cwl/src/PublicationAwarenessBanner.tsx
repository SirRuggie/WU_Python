import type { ReactNode } from "react";
import { formatDate } from "./format";
import type { PublicationDraft, PublicationMeta } from "./publication";
import { publicationReviewLabel } from "./publicationAwareness";
import "./publicationAwareness.css";
const shortDate = (value: string) =>
  formatDate(new Date(value), { format: { month: "short", day: "numeric" } });
export default function PublicationAwarenessBanner({
  published,
  lastPublication = null,
  changed,
  canPublish,
  onReview,
  disabled = false,
  hiddenLabel = "Hidden from members",
  compactHeader = false,
  beforeReview,
}: {
  published: PublicationMeta | null;
  lastPublication?: PublicationDraft["last_publication"];
  changed: boolean;
  canPublish: boolean;
  onReview?: () => void;
  disabled?: boolean;
  hiddenLabel?: string;
  compactHeader?: boolean;
  beforeReview?: ReactNode;
}) {
  const label = publicationReviewLabel(canPublish, !!onReview);
  const status = published
    ? changed
      ? `Members see v${published.version} ${shortDate(published.published_at)} · Draft changes unpublished`
      : `Published · v${published.version} · ${shortDate(published.published_at)} · Members can see it`
    : lastPublication?.withdrawn_at
      ? `${hiddenLabel} · v${lastPublication.version} ${shortDate(lastPublication.published_at)}`
      : "Draft · not published yet";
  return (
    <aside
      className="publication-awareness"
      aria-label="Placement publication status"
      data-header-state={
        compactHeader
          ? published || lastPublication?.withdrawn_at
            ? "long"
            : "draft"
          : undefined
      }
    >
      <span className="publication-awareness-status">
        {compactHeader && status === "Draft · not published yet" ? (
          <>
            <span className="roster-status-full">{status}</span>
            <span className="roster-status-short" aria-hidden="true">
              Draft
            </span>
          </>
        ) : (
          status
        )}
      </span>
      {beforeReview}
      {changed || !published ? (
        label ? (
          <button
            type="button"
            onClick={onReview}
            disabled={disabled}
            aria-label={label}
          >
            Review ›
          </button>
        ) : (
          <span>Ask a staff member with publish access.</span>
        )
      ) : null}
    </aside>
  );
}
