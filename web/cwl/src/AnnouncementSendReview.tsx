import { announcementMonthLabel } from "./announcementMonth";
import { Button } from "./rosterUi/primitives";
import { countLabel } from "./countLabel";
import { Send } from "lucide-react";
import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import "./AnnouncementSendReview.css";

type ReviewPool = {
  key: string;
  resend?: boolean;
  label: string;
  destination: string;
  roleNames: string[];
  preview: ReactNode;
  firstLine?: string;
  postCount?: number;
  clans?: { tag: string; name: string; pages: number }[];
};

export default function AnnouncementSendReview({
  cycle,
  version,
  pools,
  onCancel,
  onConfirm,
}: {
  cycle: string;
  version: number | null;
  pools: ReviewPool[];
  onCancel: () => void;
  onConfirm: (selectedKeys: string[]) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef(document.activeElement);
  const submitted = useRef(false);
  const title = useId();
  const emptyReason = useId();
  const [selected, setSelected] = useState(() => pools.map((pool) => pool.key));
  const [sending, setSending] = useState(false);
  const [openPreviews, setOpenPreviews] = useState<string[]>([]);
  const selectedPools = pools.filter((pool) => selected.includes(pool.key));
  const selectedNames = selectedPools.map((pool) =>
    pool.key === "main" ? "Main" : pool.key === "lazy" ? "Lazy" : pool.label,
  );
  const sendLabel = selectedNames.length
    ? `Send ${selectedNames.join(" and ")}`
    : "Send";
  useLayoutEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    modal
      .querySelector<HTMLButtonElement>("[data-review-cancel]")
      ?.focus({ preventScroll: true });
    return () => {
      modal.close();
      if (opener.current instanceof HTMLElement && opener.current.isConnected)
        opener.current.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(
    <dialog
      ref={dialog}
      className="announcement-send-review is-pool-selection"
      aria-labelledby={title}
      onCancel={(event) => {
        event.preventDefault();
        onCancel();
      }}
      onKeyDown={(event) => {
        if (event.key !== "Tab") return;
        const controls = Array.from(
          dialog.current!.querySelectorAll<HTMLElement>(
            'button:not(:disabled), input:not(:disabled), summary, a[href], [tabindex="0"]',
          ),
        ).filter((control) => {
          const closedDetails = control.closest("details:not([open])");
          return (
            !closedDetails || control === closedDetails.querySelector("summary")
          );
        });
        const first = controls[0],
          last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }}
    >
      <header>
        <div>
          <h2 id={title}>
            Review roster announcement{pools.length > 1 ? "s" : ""}
          </h2>
          <p>
            {announcementMonthLabel(cycle)} · Published version {version}
          </p>
        </div>
      </header>
      <div className="announcement-send-review-body">
        <p className="announcement-review-warning">
          Selected roles will be notified. Cancel sends nothing.
        </p>
        {pools.map((pool) => (
          <section key={pool.key} aria-label={`${pool.label} send review`}>
            <label className="announcement-review-pool-choice">
              <input
                type="checkbox"
                value={pool.key}
                checked={selected.includes(pool.key)}
                disabled={sending}
                onChange={(event) => {
                  const checked = event.currentTarget.checked;
                  setSelected((current) =>
                    checked
                      ? [...current, pool.key]
                      : current.filter((key) => key !== pool.key),
                  );
                }}
              />
              <strong>{pool.label}</strong>
            </label>
            {pool.resend && (
              <p role="alert">
                Someone deleted the earlier announcement. If you send again, the
                set roles are pinged again. New clan images and a closing note
                follow. The earlier image posts stay in Discord.
              </p>
            )}
            <p className="announcement-review-destination">
              #{pool.destination} ·{" "}
              {countLabel(
                pool.postCount ?? (pool.clans?.length || 0) + 2,
                "post",
              )}
            </p>
            <p>
              <strong>Roles notified: </strong>
              {pool.roleNames.length ? pool.roleNames.join(", ") : "None"}
            </p>
            <p>
              Posts to #{pool.destination}: 1 announcement
              {pool.roleNames.length
                ? ` (pings ${pool.roleNames.map((name) => `@${name}`).join(", ")})`
                : " (no pings)"}
              , then {pool.clans?.length || 0} clan{" "}
              {pool.clans?.length === 1 ? "image" : "images"} in order (no
              pings), then a closing note (no pings).
            </p>
            {!!pool.clans?.length && (
              <details>
                <summary>Clan image order ({pool.clans.length})</summary>
                <ol>
                  {pool.clans.map((clan) => (
                    <li key={clan.tag}>
                      {clan.name}
                      {clan.pages > 1
                        ? ` · ${clan.pages} pages in one message`
                        : ""}
                    </li>
                  ))}
                </ol>
              </details>
            )}
            <details
              className="announcement-review-preview"
              onToggle={(event) => {
                const open = event.currentTarget.open;
                setOpenPreviews((current) =>
                  open
                    ? current.includes(pool.key)
                      ? current
                      : [...current, pool.key]
                    : current.filter((key) => key !== pool.key),
                );
              }}
            >
              <summary>
                <span>Preview</span>
                {pool.firstLine && (
                  <span className="announcement-review-first-line">
                    {pool.firstLine}
                  </span>
                )}
              </summary>
              {openPreviews.includes(pool.key) && pool.preview}
            </details>
          </section>
        ))}
      </div>
      <footer>
        {!selectedPools.length && (
          <p id={emptyReason}>Select at least one pool to send.</p>
        )}
        <div className="announcement-review-actions">
          <Button
            data-review-cancel
            autoFocus
            disabled={sending}
            onClick={onCancel}
          >
            Cancel
          </Button>
          <Button
            icon={Send}
            variant="primary"
            disabled={!selectedPools.length || sending}
            aria-describedby={!selectedPools.length ? emptyReason : undefined}
            onClick={() => {
              if (submitted.current || !selectedPools.length) return;
              submitted.current = true;
              setSending(true);
              onConfirm(selectedPools.map((pool) => pool.key));
            }}
          >
            {sendLabel}
          </Button>
        </div>
      </footer>
    </dialog>,
    document.body,
  );
}
