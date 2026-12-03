import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { api } from "../api";
import goldFooter from "../assets/gold-footer.png";
import ConfirmDialog from "../ConfirmDialog";
import { reminderPreviewText } from "../warReminderPreview";
import {
  timeLabel,
  type ReminderMessage,
  type ReminderSettings,
} from "./types";

const DiscordText = lazy(() =>
  import("../DiscordPreview").then((module) => ({
    default: module.DiscordText,
  })),
);

type Props = {
  active?: boolean;
  clanTag?: string;
  channelName: string;
  base: string;
  settings: ReminderSettings;
  disabled: boolean;
  onDelivered: () => Promise<void>;
  onBusy?: (busy: boolean) => void;
};

export default function TestPanel({
  base,
  channelName,
  settings,
  disabled,
  onDelivered,
  onBusy,
  active = true,
  clanTag,
}: Props) {
  const [event, setEvent] = useState("60");
  const [mentionMe, setMentionMe] = useState(true);
  const [useMyAccounts, setUseMyAccounts] = useState(false);
  const [messages, setMessages] = useState<ReminderMessage[]>([]);
  const [previewError, setPreviewError] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [error, setError] = useState("");
  const [urls, setUrls] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [confirmation, setConfirmation] = useState<{
    payload: string;
    base: string;
    channelName: string;
  } | null>(null);
  useEffect(() => {
    onBusy?.(busy || !!confirmation);
    return () => onBusy?.(false);
  }, [busy, !!confirmation, onBusy]);
  const sending = useRef(false);
  const mounted = useRef(true);
  const submission = useRef<{ fingerprint: string; id: string } | null>(null);
  const payload = JSON.stringify(
    clanTag !== undefined
      ? {
          settings: {
            enabled: false,
            channel_id: settings.channel_id,
            minutes: settings.minutes,
            war_started: settings.war_started,
          },
          clan_tag: clanTag,
          event,
          mine: useMyAccounts,
          mention_me: mentionMe,
        }
      : {
          settings: { ...settings, enabled: false },
          event,
          mention_me: mentionMe,
          use_my_accounts: useMyAccounts,
        },
  );

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (!active || clanTag === "") return;
    let current = true;
    setPreviewLoading(true);
    setPreviewError("");
    const timer = setTimeout(() => {
      api<{ messages: ReminderMessage[] }>(
        base + "/preview",
        "POST",
        JSON.parse(payload),
      )
        .then((result) => {
          if (current) setMessages(result.messages);
        })
        .catch((e) => {
          if (current) {
            setMessages([]);
            setPreviewError(e.message);
          }
        })
        .finally(() => {
          if (current) setPreviewLoading(false);
        });
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [base, payload, active]);

  async function sendTest() {
    if (
      !confirmation ||
      confirmation.payload !== payload ||
      confirmation.base !== base ||
      disabled ||
      sending.current
    ) {
      setConfirmation(null);
      return;
    }
    setConfirmation(null);
    sending.current = true;
    setBusy(true);
    setError("");
    setUrls([]);
    if (!submission.current || submission.current.fingerprint !== payload) {
      submission.current = { fingerprint: payload, id: crypto.randomUUID() };
    }
    try {
      const result = await api<{
        url?: string;
        urls?: string[];
        status?: string;
        detail?: string;
      }>(base + "/test", "POST", {
        ...JSON.parse(payload),
        ...(clanTag !== undefined
          ? { submission_id: submission.current.id }
          : { request_id: submission.current.id }),
      });
      if (clanTag !== undefined && result.status && result.status !== "sent") {
        if (mounted.current) {
          setUrls(result.urls || []);
          setError(
            result.detail ||
              "Delivery is unconfirmed. Check the channel before sending another test.",
          );
        }
      } else {
        submission.current = null;
        if (mounted.current)
          setUrls(result.urls || (result.url ? [result.url] : []));
      }
      // A history refresh failure must not turn a successful send into a retry prompt.
      await onDelivered().catch(() => {});
    } catch (e) {
      if (mounted.current)
        setError(e instanceof Error ? e.message : "Could not send test.");
    } finally {
      sending.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  const locked = disabled || busy || !!confirmation;
  const events = [
    ...new Set([
      ...settings.minutes,
      60,
      ...(event === "start" ? [] : [Number(event)]),
    ]),
  ].sort((a, b) => b - a);

  return (
    <section className="war-test">
      <p>
        Test in the channel above without enabling reminders. Each Discord user
        is mentioned once, with their accounts grouped underneath. The message
        heading includes the clan and time left. Tests also include a fictional
        unlinked account. Counts show attacks used out of those available; test
        counts are simulated.
      </p>
      <div className="war-test-controls">
        <label>
          Preview reminder
          <select
            disabled={locked}
            value={event}
            onChange={(e) => setEvent(e.target.value)}
          >
            <option value="start">War started</option>
            {events.map((minutes) => (
              <option key={minutes} value={String(minutes)}>
                {timeLabel(minutes)} before end
              </option>
            ))}
          </select>
        </label>
        <label className="war-toggle">
          <input
            type="checkbox"
            disabled={locked}
            checked={useMyAccounts}
            onChange={(e) => setUseMyAccounts(e.target.checked)}
          />
          Use my accounts in this clan (up to 5)
        </label>
        <label className="war-toggle">
          <input
            type="checkbox"
            disabled={locked}
            checked={mentionMe}
            onChange={(e) => setMentionMe(e.target.checked)}
          />
          Mention me to test notifications
        </label>
      </div>
      {previewError && <p role="alert">{previewError}</p>}
      {previewLoading ? (
        <p role="status">Updating preview…</p>
      ) : (
        <Suspense fallback={<p>Loading preview…</p>}>
          <div className="war-discord-preview">
            <div className="war-bot-name">
              WU Wizard <span>APP</span>
              <small>Sample preview</small>
            </div>
            {messages.map((message, index) => (
              <div className="war-preview-message" key={index}>
                {messages.length > 1 && (
                  <small className="war-preview-part">
                    Message {index + 1} of {messages.length}
                  </small>
                )}
                <DiscordText text={reminderPreviewText(message.content)} />
                {message.footer && (
                  <img
                    className="discord-preview-image"
                    src={goldFooter}
                    alt="Gold footer · end of reminder set"
                  />
                )}
              </div>
            ))}
            {mentionMe && (
              <small>
                Your Discord mention is at the top of your account group. It
                starts the test notification.
              </small>
            )}
          </div>
        </Suspense>
      )}
      {error && <p role="alert">{error}</p>}
      {urls.length > 0 && (
        <p role="status">
          {error ? "Recorded delivery parts." : "Test reminder sent."}{" "}
          {urls.map((url, index) => (
            <a key={url} href={url} target="_blank" rel="noreferrer">
              Open{index ? ` part ${index + 1}` : ""} in Discord ↗{" "}
            </a>
          ))}
        </p>
      )}
      <button
        disabled={
          locked ||
          clanTag === "" ||
          !settings.channel_id ||
          !channelName ||
          previewLoading ||
          !!previewError
        }
        onClick={() => setConfirmation({ payload, base, channelName })}
      >
        {busy ? "Sending…" : "Send test to selected channel"}
      </button>
      {confirmation && (
        <ConfirmDialog
          heading="Send test reminder"
          text={`Post a test reminder to #${confirmation.channelName}?`}
          confirmLabel="Post test"
          onCancel={() => setConfirmation(null)}
          onConfirm={() => void sendTest()}
        />
      )}
    </section>
  );
}
