import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import ConfirmDialog from "../ConfirmDialog";
import DiscordPreview from "../DiscordPreview";
import goldFooter from "../assets/gold-footer.png";
import { formatDateTime } from "../format";
import { componentsPreview } from "./componentsPreview";
import { feedBoardStatus, type FeedData, type FeedSettings } from "./types";

export default function TestHistory({
  base,
  data,
  settings,
  channels,
  active,
  disabled,
  onBusy,
  onDelivered,
}: {
  base: string;
  data: FeedData;
  settings: FeedSettings;
  channels: Map<string, string>;
  active: boolean;
  disabled: boolean;
  onBusy: (busy: boolean) => void;
  onDelivered: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false),
    [messages, setMessages] = useState<unknown[]>([]),
    [previewError, setPreviewError] = useState(""),
    [loading, setLoading] = useState(false);
  const [event, setEvent] = useState("battle"),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [urls, setUrls] = useState<string[]>([]);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const sending = useRef(false),
    submission = useRef<{ payload: string; id: string } | null>(null),
    mounted = useRef(true);
  const payload = JSON.stringify({
    settings: { ...settings, enabled: false },
    event,
  });
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    onBusy(busy || !!confirmation);
    return () => onBusy(false);
  }, [busy, confirmation, onBusy]);
  useEffect(() => {
    setConfirmation(null);
  }, [base, payload, disabled]);
  useEffect(() => {
    if (!open || !active) return;
    let current = true;
    setLoading(true);
    setPreviewError("");
    setMessages([]);
    const timer = setTimeout(() => {
      api<{ messages: unknown[] }>(
        base + "/preview",
        "POST",
        JSON.parse(payload),
      )
        .then((result) => {
          if (current) setMessages(result.messages);
        })
        .catch((e) => {
          if (current)
            setPreviewError(
              e instanceof Error ? e.message : "Preview unavailable.",
            );
        })
        .finally(() => {
          if (current) setLoading(false);
        });
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [base, payload, open, active]);
  async function send() {
    if (
      !confirmation ||
      confirmation !== payload ||
      sending.current ||
      disabled
    ) {
      setConfirmation(null);
      return;
    }
    sending.current = true;
    setBusy(true);
    setConfirmation(null);
    setError("");
    setUrls([]);
    if (!submission.current || submission.current.payload !== payload)
      submission.current = { payload, id: crypto.randomUUID() };
    try {
      const result = await api<{ url: string; urls?: string[] }>(
        base + "/test",
        "POST",
        {
          ...JSON.parse(payload),
          revision: data.revision,
          request_id: submission.current.id,
        },
      );
      submission.current = null;
      if (mounted.current) setUrls(result.urls || [result.url]);
      await onDelivered().catch(() => {});
    } catch (e) {
      if (mounted.current)
        setError(
          e instanceof Error
            ? e.message
            : "Could not confirm delivery. Check the channel before retrying.",
        );
    } finally {
      sending.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  const channelName = channels.get(
    event === "cwl" ? settings.cwl_channel_id : settings.channel_id,
  );
  return (
    <details
      className="war-disclosure"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary
        onClick={(e) => {
          if (busy || confirmation) e.preventDefault();
        }}
      >
        Test &amp; history
      </summary>
      {open && (
        <div>
          <p>
            Sample board only. Previewing sends nothing and does not use a live
            war. Tests never enable the feed or enter its scheduled boards. No
            mentions are sent.
          </p>
          <label>
            Preview board{" "}
            <select
              disabled={disabled || busy || !!confirmation}
              value={event}
              onChange={(e) => setEvent(e.target.value)}
            >
              <option value="preparation">Preparation</option>
              <option value="battle">Battle day</option>
              <option value="part2">Second part started</option>
              <option value="full">100 attacks · four parts</option>
              <option value="cwl">CWL round</option>
              <option value="ended">War ended</option>
            </select>
          </label>
          {previewError && <p role="alert">{previewError}</p>}
          {loading ? (
            <p role="status">Updating sample preview…</p>
          ) : (
            messages.map((message, index) => (
              <div key={index}>
                <DiscordPreview
                  parts={componentsPreview(message)}
                  label={`Sample war board · part ${index + 1} of ${messages.length}`}
                  caption="Sample data · approximate Discord view. Preview controls do not send or open anything."
                />
                {message !== null &&
                  typeof message === "object" &&
                  "footer" in message &&
                  message.footer === true && (
                    <img
                      className="discord-preview-image"
                      src={goldFooter}
                      alt="Gold footer · end of board"
                    />
                  )}
              </div>
            ))
          )}
          {error && <p role="alert">{error}</p>}
          {urls.length > 0 && (
            <p role="status">
              Test board sent.{" "}
              {urls.map((url, index) => (
                <a key={url} href={url} target="_blank" rel="noreferrer">
                  Open part {index + 1} in Discord ↗{" "}
                </a>
              ))}
            </p>
          )}
          <button
            disabled={
              disabled ||
              busy ||
              !!confirmation ||
              !channelName ||
              loading ||
              !!previewError ||
              !messages.length
            }
            onClick={() => setConfirmation(payload)}
          >
            {busy ? "Sending…" : "Send test to selected channel"}
          </button>
          <h4>Recent board history</h4>
          {data.history.length ? (
            <ul className="war-history">
              {data.history.map((receipt, index) => (
                <li key={index}>
                  <strong>{feedBoardStatus(receipt.status)}</strong>
                  {receipt.test ? " · Test" : " · Board"} ·{" "}
                  {formatDateTime(new Date(receipt.at))}
                  {receipt.detail && <p>{receipt.detail}</p>}
                  {(receipt.urls || (receipt.url ? [receipt.url] : [])).map(
                    (url, i) => (
                      <a key={url} href={url} target="_blank" rel="noreferrer">
                        Open part {i + 1} in Discord ↗{" "}
                      </a>
                    ),
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p>No boards posted yet.</p>
          )}
        </div>
      )}
      {confirmation && (
        <ConfirmDialog
          heading="Send test war board"
          text={`Post a sample war board to #${channelName}? This sends no mentions.`}
          confirmLabel="Post test"
          onCancel={() => setConfirmation(null)}
          onConfirm={() => void send()}
        />
      )}
    </details>
  );
}
