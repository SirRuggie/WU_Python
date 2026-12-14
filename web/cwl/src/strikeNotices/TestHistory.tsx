import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import ConfirmDialog from "../ConfirmDialog";
import DiscordPreview from "../DiscordPreview";
import { formatDateTime } from "../format";
import { componentsPreview } from "../warFeed/componentsPreview";
import {
  noticeStatus,
  type StrikeNoticeData,
  type StrikeNoticeSettings,
} from "./types";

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
  data: StrikeNoticeData;
  settings: StrikeNoticeSettings;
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
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [urls, setUrls] = useState<string[]>([]);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const sending = useRef(false),
    submission = useRef<{ payload: string; id: string } | null>(null),
    mounted = useRef(true);
  const payload = JSON.stringify({
    settings: { ...settings, enabled: false },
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
  }, [base, payload, disabled, active]);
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
      !active ||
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
  const channelName = channels.get(settings.channel_id);
  const histories = [
    {
      title: "Scheduled notice history",
      receipts: data.history,
      empty: "No notices posted yet.",
    },
    {
      title: "Test history",
      receipts: data.tests,
      empty: "No tests posted yet.",
    },
  ];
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
            Preview a sample strike notice. Send test uses the selected channel,
            including an unsaved channel choice. Tests do not change settings or
            strikes and send no mentions.
          </p>
          {previewError && <p role="alert">{previewError}</p>}
          {loading ? (
            <p role="status">Updating sample preview…</p>
          ) : (
            messages.map((message, index) => (
              <div key={index}>
                <DiscordPreview
                  parts={componentsPreview(message, (text) =>
                    text.replace(/<t:(\d+):f>/g, (_, seconds: string) =>
                      formatDateTime(Number(seconds) * 1000),
                    ),
                  )}
                  label={`Sample strike notice · part ${index + 1} of ${messages.length}`}
                  caption="Sample data · approximate Discord view. Preview controls do not send or open anything."
                />
              </div>
            ))
          )}
          {error && <p role="alert">{error}</p>}
          {urls.length > 0 && (
            <p role="status">
              Test notice sent.{" "}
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
          {histories.map(({ title, receipts, empty }) => (
            <section key={title} aria-label={title}>
              <h4>{title}</h4>
              {receipts.length ? (
                <ul className="war-history">
                  {receipts.map((receipt, index) => (
                    <li key={index}>
                      <strong>{noticeStatus(receipt.status)}</strong>
                      {receipt.at ? ` · ${formatDateTime(receipt.at)}` : ""}
                      {receipt.detail && <p>{receipt.detail}</p>}
                      {receipt.urls.map((url, part) => (
                        <a
                          key={url}
                          href={url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Open part {part + 1} in Discord ↗
                        </a>
                      ))}
                    </li>
                  ))}
                </ul>
              ) : (
                <p>{empty}</p>
              )}
            </section>
          ))}
        </div>
      )}
      {confirmation && (
        <ConfirmDialog
          heading="Send test strike notice"
          text={`Post a sample strike notice to #${channelName}? This sends no mentions.`}
          confirmLabel="Post test"
          onCancel={() => setConfirmation(null)}
          onConfirm={() => void send()}
        />
      )}
    </details>
  );
}
