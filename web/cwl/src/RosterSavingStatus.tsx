import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { LoaderCircle } from "lucide-react";
import "./RosterSavingStatus.css";

/** One visual vocabulary for roster writes; callers own the single live region. */
export default function RosterSavingStatus({
  label = "",
  startedAt,
  announce = true,
  undo = false,
}: {
  label?: string;
  startedAt?: number;
  announce?: boolean;
  undo?: boolean;
}) {
  const [mountedAt] = useState(() => Date.now());
  const start = startedAt ?? mountedAt;
  const [elapsedStart, setElapsedStart] = useState<number | null>(null);
  const longWait = elapsedStart === start || Date.now() - start >= 10_000;
  useEffect(() => {
    const timer = setTimeout(
      () => setElapsedStart(start),
      Math.max(0, 10_000 - (Date.now() - start)),
    );
    return () => clearTimeout(timer);
  }, [start]);
  const visual = useRef<HTMLSpanElement>(null);
  const [announcementHost, setAnnouncementHost] = useState<Element | null>(
    null,
  );
  useLayoutEffect(() => {
    const element = visual.current;
    const busy = element?.closest('[aria-busy="true"]');
    let host: Element | null = null;
    if (announce && element && busy) {
      const modal = element.closest("dialog");
      if (modal && !modal.closest('[aria-busy="true"]')) host = modal;
      else if (!modal) {
        host = busy.parentElement;
        while (host?.closest('[aria-busy="true"]')) {
          host = host.closest('[aria-busy="true"]')!.parentElement;
        }
      }
    }
    setAnnouncementHost((current) => (current === host ? current : host));
  }, [announce]);
  const message = `${undo ? "Undoing…" : longWait ? "Still saving…" : "Saving…"}${label ? ` ${label}` : ""}`;
  const liveHere = announce && !announcementHost;
  return (
    <>
      <span
        ref={visual}
        className="roster-saving-status"
        role={liveHere ? "status" : undefined}
        aria-live={liveHere ? "polite" : undefined}
        data-roster-save-announcement={liveHere ? "" : undefined}
      >
        <LoaderCircle aria-hidden="true" />
        <span>{message}</span>
      </span>
      {announce &&
        announcementHost &&
        createPortal(
          <span
            className="roster-saving-announcement"
            role="status"
            aria-live="polite"
            data-roster-save-announcement=""
          >
            {message}
          </span>,
          announcementHost,
        )}
    </>
  );
}
