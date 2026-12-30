import { Button } from "./rosterUi/primitives";
import PublicationFirstPreview from "./PublicationFirstPreview";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "./api";
import type { PublicationDraft } from "./publication";
import {
  publicationChanges,
  type PublishedAccount,
} from "./publicationAwareness";
import "./publicationAwareness.css";
export type ComparisonStatus = "loading" | "ready" | "error";
export default function PublicationChanges({
  seasonId,
  draft,
  onReady,
  onStatus,
  archived = false,
}: {
  seasonId: string;
  draft: PublicationDraft;
  onReady: (ready: boolean) => void;
  onStatus?: (status: ComparisonStatus) => void;
  archived?: boolean;
}) {
  const [result, setResult] = useState<ReturnType<
    typeof publicationChanges
  > | null>(null);
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const focusAfterToggle = useRef(false);
  useLayoutEffect(() => {
    if (!focusAfterToggle.current) return;
    focusAfterToggle.current = false;
    if (document.activeElement !== toggle.current) return;
    if (expanded)
      list.current
        ?.querySelector<HTMLElement>("li:nth-child(5)")
        ?.focus({ preventScroll: true });
    else toggle.current?.focus({ preventScroll: true });
  }, [expanded]);
  useEffect(() => {
    let active = true;
    setResult(null);
    setExpanded(false);
    setError("");
    onReady(false);
    onStatus?.("loading");
    if (!draft.published) {
      setResult({ lines: [] });
      onReady(true);
      onStatus?.("ready");
      return;
    }
    void api<{
      rows: PublishedAccount[];
      summary: { published_version: number };
    }>(
      `/seasons/${encodeURIComponent(seasonId)}/export-preview?kind=accounts&basis=published`,
    )
      .then((snapshot) => {
        if (!active) return;
        if (snapshot.summary.published_version !== draft.published?.version)
          throw new Error(
            "Published version changed. Refresh Finalize roster before reviewing.",
          );
        setResult(publicationChanges(draft, snapshot.rows));
        onReady(true);
        onStatus?.("ready");
      })
      .catch((cause) => {
        if (active) {
          onStatus?.("error");
          setError(
            cause instanceof Error
              ? cause.message
              : "Could not load placement changes.",
          );
        }
      });
    return () => {
      active = false;
    };
  }, [seasonId, draft, onReady, onStatus]);
  return (
    <section
      className="publication-change-list"
      aria-label="Changes to publish"
    >
      {archived ? (
        <p className="inline-reason">
          This season is archived. Its roster cannot be published or
          republished.
        </p>
      ) : (
        <h2>
          {draft.next_version == null
            ? "Publishing creates a new version"
            : `Publishing creates version ${draft.next_version}`}
        </h2>
      )}
      <p>
        For Main and Lazy ·{" "}
        {draft.announced_pools?.length
          ? "sent announcements update their clan images"
          : draft.image_update_confirmation_pending_pools?.length
            ? "Discord image confirmation pending; verified announcements may update their clan images"
            : "no Discord message is sent"}
      </p>
      {error ? (
        <p role="alert">{error} Use Refresh draft to try again.</p>
      ) : !result ? (
        <p role="status">Loading changes…</p>
      ) : !draft.published ? (
        <PublicationFirstPreview draft={draft} />
      ) : (
        <>
          <ul ref={list}>
            {(expanded ? result.lines : result.lines.slice(0, 4)).map(
              (line) => (
                <li key={line.tag} tabIndex={-1}>
                  <strong>{line.name}</strong> <span>{line.text}</span>
                </li>
              ),
            )}
          </ul>
          {result.lines.length > 4 && (
            <Button
              onClick={(event) => {
                toggle.current = event.currentTarget;
                event.currentTarget.focus({ preventScroll: true });
                focusAfterToggle.current = true;
                setExpanded((value) => !value);
              }}
            >
              {expanded
                ? "Show fewer"
                : `Show all ${result.lines.length} changes ›`}
            </Button>
          )}
          {draft.draft_changed && (
            <p className="publication-change-caveat">
              Also included: any weight or signup-detail changes not listed
              above.
            </p>
          )}
          {!result.lines.length && !draft.draft_changed && (
            <p>No placement changes.</p>
          )}
        </>
      )}
    </section>
  );
}
