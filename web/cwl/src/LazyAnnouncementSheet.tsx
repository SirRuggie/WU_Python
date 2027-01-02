import { countLabel as plural } from "./countLabel";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import ActionPanel from "./ActionPanel";
import ChannelCombobox from "./ChannelCombobox";
import { api, ApiError } from "./api";
import type { AnnouncementChannel } from "./announcements";
import { exportMonthLabel } from "./exportPreview";
import LoadError from "./LoadError";
import { formatDateTime } from "./format";
import { safeDiscordUrl } from "./serverManagement";
import useConfirmDialog from "./useConfirmDialog";
import {
  loadLazyAnnouncement,
  newRequestId,
  sendLazyAnnouncement,
  type LazyAnnouncementPreview,
  type LazyAnnouncementPost,
  uncertainLazyAnnouncements,
  type LazyAnnouncementResult,
  type LazyAnnouncementScope,
} from "./lazyAnnouncement";
import "./LazyAnnouncement.css";

const DiscordPreview = lazy(() => import("./DiscordPreview"));

type Props = {
  seasonId: string;
  clans: { tag: string; name: string }[];
  /** The Lazy clan open in the page, if any. */
  initialClan: string;
  archived: boolean;
  trigger: HTMLElement | null;
  onClose: () => void;
  onSent: () => void;
};

const errorText = (cause: unknown, fallback: string) =>
  cause instanceof Error && cause.message ? cause.message : fallback;

export default function LazyAnnouncementSheet({
  seasonId,
  clans,
  initialClan,
  archived,
  trigger,
  onClose,
  onSent,
}: Props) {
  const [scope, setScope] = useState<LazyAnnouncementScope>(
    initialClan ? "one" : "all",
  );
  const [clan, setClan] = useState(initialClan || clans[0]?.tag || "");
  const [ping, setPing] = useState(true);
  const [channels, setChannels] = useState<AnnouncementChannel[]>([]);
  const [channelsError, setChannelsError] = useState("");
  const [channelsTry, setChannelsTry] = useState(0);
  const [channel, setChannel] = useState("");
  const [preview, setPreview] = useState<LazyAnnouncementPreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [previewTry, setPreviewTry] = useState(0);
  const [loading, setLoading] = useState(false);
  const [reviewed, setReviewed] = useState(false);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState("");
  const [result, setResult] = useState<LazyAnnouncementResult | null>(null);
  const [stale, setStale] = useState(false);
  const [unknownAttempts, setUnknownAttempts] = useState(() => [
    ...uncertainLazyAnnouncements.values(),
  ]);
  const retireAttempt = (id: string) => {
    uncertainLazyAnnouncements.delete(id);
    if (mounted.current)
      setUnknownAttempts([...uncertainLazyAnnouncements.values()]);
  };
  // One ID per Send. A retry after a lost response reuses it, so the server
  // returns the first result instead of posting again.
  const requestId = useRef(newRequestId());
  const inFlight = useRef(false);
  const decisionPending = useRef(false);
  const context = `${seasonId}:${scope}:${clan}:${ping}:${channel}`;
  const activeContext = useRef(context);
  activeContext.current = context;
  const mounted = useRef(true);
  const { confirm, dialog } = useConfirmDialog(context);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    setChannelsError("");
    api<{ channels: AnnouncementChannel[] }>("/announcement-channels")
      .then((data) => active && setChannels(data.channels))
      .catch(
        (cause) =>
          active &&
          setChannelsError(errorText(cause, "Channels did not load.")),
      );
    return () => {
      active = false;
    };
  }, [channelsTry]);

  useEffect(() => {
    setSendError("");
    setStale(false);
  }, [context, seasonId]);

  useEffect(() => {
    if (scope === "one" && !clan) return;
    const controller = new AbortController();
    setLoading(true);
    setPreviewError("");
    setReviewed(false);
    setResult(null);
    setSending(false);
    requestId.current = newRequestId();
    loadLazyAnnouncement(seasonId, scope, clan, ping, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setPreview(data);
        for (const post of data.previous_posts || []) {
          const attempt = uncertainLazyAnnouncements.get(post.request_id);
          if (attempt?.seasonId === seasonId) retireAttempt(post.request_id);
        }
      })
      .catch((cause) => {
        if (controller.signal.aborted) return;
        setPreview(null);
        setPreviewError(errorText(cause, "The preview did not load."));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [seasonId, scope, clan, ping, previewTry]);

  const previousPosts = preview?.previous_posts || [];
  const priorPosts = previousPosts.filter(
    (post) => post.status === "sent" || post.status === "uncertain",
  );
  const activePost = previousPosts.some((post) => post.status === "sending");
  const repost =
    priorPosts.length > 0 ||
    result?.status === "sent" ||
    result?.status === "uncertain";
  const channelName = channels.find((c) => c.id === channel)?.name;
  const blocked =
    !preview ||
    preview.blockers.length > 0 ||
    !preview.pages.length ||
    activePost;

  const includedTags = preview
    ? preview.clans
        .filter(
          (item) =>
            preview.scope === "all" ||
            item.tag.trim().toUpperCase() ===
              preview.clan_tag?.trim().toUpperCase(),
        )
        .map((item) => item.tag.trim().toUpperCase())
    : [];
  const relevantAttempts = unknownAttempts.filter(
    (attempt) => attempt.seasonId === seasonId,
  );
  const unknownRequest = relevantAttempts.some((attempt) =>
    attempt.clans.some((tag) => includedTags.includes(tag)),
  );
  const pending = relevantAttempts.find(
    (attempt) =>
      !!preview &&
      attempt.scope === preview.scope &&
      attempt.clanTag === preview.clan_tag &&
      attempt.ping === preview.ping &&
      attempt.channelId === channel &&
      attempt.fingerprint === preview.fingerprint,
  );
  const samePendingPayload = !!pending;
  const canSend =
    !archived && !loading && !sending && !blocked && !!channelName && reviewed;
  const locked = sending || !!result;

  async function send(forceRepost = false) {
    // Lock before opening the decision as well as before the request.
    if (!preview || !canSend || inFlight.current || decisionPending.current)
      return;
    const captured = context;
    const isRepost = forceRepost || repost || !!unknownRequest;
    if (isRepost) {
      const selectedTag = preview.clan_tag?.trim().toUpperCase();
      const includedClans =
        preview.scope === "one"
          ? preview.clans.filter(
              (item) => item.tag.trim().toUpperCase() === selectedTag,
            )
          : preview.clans;
      if (!includedClans.length) {
        setSendError(
          "The selected clan is not in this preview. Refresh preview.",
        );
        setStale(true);
        return;
      }
      decisionPending.current = true;
      const uncertain =
        !!unknownRequest ||
        result?.status === "uncertain" ||
        priorPosts.some((post) => post.status === "uncertain");
      const names = includedClans.map((item) => item.name).join(", ");
      const pingCount = preview.ping ? preview.ping_count : 0;
      const accepted = await confirm(
        `Post again for ${names}? ${plural(pingCount, "person", "people")} ${pingCount === 1 ? "gets" : "get"} a ping.${uncertain ? " Check Discord first. The post can be there." : ""}`,
        "Post again",
      );
      decisionPending.current = false;
      if (!accepted || !mounted.current || activeContext.current !== captured)
        return;
      requestId.current = newRequestId();
    }
    if (
      inFlight.current ||
      !mounted.current ||
      activeContext.current !== captured
    )
      return;
    inFlight.current = true;
    setSending(true);
    setSendError("");
    if (result?.status === "failed") requestId.current = newRequestId();
    if (samePendingPayload && pending) requestId.current = pending.requestId;
    const sentRequestId = requestId.current;
    const actualRepost =
      samePendingPayload && pending ? pending.repost : isRepost;
    const sentAttempt = {
      requestId: sentRequestId,
      seasonId,
      scope: preview.scope,
      clanTag: preview.clan_tag,
      ping: preview.ping,
      channelId: channel,
      fingerprint: preview.fingerprint,
      clans: includedTags,
      repost: actualRepost,
    };
    try {
      const sent = await sendLazyAnnouncement(
        seasonId,
        preview,
        channel,
        requestId.current,
        actualRepost,
      );
      retireAttempt(sentRequestId);
      if (!mounted.current || activeContext.current !== captured) return;
      setResult(sent);
      onSent();
    } catch (cause) {
      const response =
        cause instanceof ApiError
          ? (cause.responseData as { code?: string } | undefined)
          : undefined;
      const unclear =
        !(cause instanceof ApiError) ||
        cause.status === 0 ||
        (cause.status >= 500 && response?.code !== "channel_unavailable");
      if (unclear) {
        uncertainLazyAnnouncements.set(sentRequestId, sentAttempt);
        if (mounted.current)
          setUnknownAttempts([...uncertainLazyAnnouncements.values()]);
      } else retireAttempt(sentRequestId);
      if (!mounted.current || activeContext.current !== captured) return;
      setResult(null);
      setSendError(errorText(cause, "Send status is unknown. Check Discord."));
      setStale(cause instanceof ApiError && cause.status === 409);
      if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
        setPreview(null);
        setReviewed(false);
      }
      if (unclear || (cause instanceof ApiError && cause.status === 409)) {
        // Refresh only the read. A different request may have posted meanwhile.
        setReviewed(false);
        setPreviewTry((value) => value + 1);
      }
    } finally {
      inFlight.current = false;
      if (mounted.current && activeContext.current === captured)
        setSending(false);
    }
  }

  function priorPost(post: LazyAnnouncementPost) {
    const date = post.at
      ? formatDateTime(post.at, {
          format: {
            month: "long",
            day: "numeric",
            hour: "numeric",
            minute: "2-digit",
          },
        })
      : "";
    const urls = post.urls
      .map((url) => safeDiscordUrl(url))
      .filter((url): url is string => !!url);
    return (
      <div key={post.request_id} className="notice">
        <p>
          {post.status === "sent"
            ? "Already posted"
            : post.status === "uncertain"
              ? "Post status unknown"
              : post.status === "sending"
                ? "Another post is being sent. Check Discord."
                : "Earlier post failed"}
          {date && ` ${date}`}
          {scope === "all" &&
            post.scope === "one" &&
            ` · ${post.clans.map((tag) => preview?.clans.find((item) => item.tag === tag)?.name || tag).join(", ")}`}
        </p>
        {post.scope === "all" && scope === "one" && post.status === "sent" && (
          <p>Posted with all clans</p>
        )}
        {post.status === "uncertain" && (
          <p>Check Discord first. The post can be there.</p>
        )}
        {urls.map((url, index) => (
          <p key={url}>
            <a href={url} target="_blank" rel="noreferrer">
              View post{urls.length > 1 ? ` ${index + 1}` : ""}
            </a>
          </p>
        ))}
      </div>
    );
  }

  const summary = preview && (
    <p className="lazy-announce-summary">
      {preview.cycle && <strong>{exportMonthLabel(preview.cycle)}</strong>}
      {preview.cycle && " · "}
      {plural(preview.clan_count, "clan")}
      {" · "}
      {plural(preview.winner_count, "winner")}
      {" · "}
      {plural(preview.pages.length, "message")}
    </p>
  );

  const footer = result ? (
    <div className="lazy-announce-footer">
      <button
        type="button"
        disabled={!canSend}
        onClick={() => void send(result.status !== "failed")}
      >
        {result.status === "failed" ? "Try again" : "Post again"}
      </button>
      <button type="button" className="primary" onClick={onClose}>
        Done
      </button>
    </div>
  ) : (
    <div className="lazy-announce-footer">
      <button type="button" disabled={sending} onClick={onClose}>
        Cancel
      </button>
      <button
        type="button"
        className="primary"
        disabled={!canSend}
        onClick={() => void send()}
      >
        {sending
          ? "Sending…"
          : repost
            ? "Post again"
            : channelName
              ? `Send to #${channelName}`
              : "Send announcement"}
      </button>
    </div>
  );

  return (
    <ActionPanel
      title="Lazy bonus announcement"
      className="lazy-announce roster-ui"
      trigger={trigger}
      busy={sending}
      onClose={() => {
        if (sending) return false;
        onClose();
      }}
      footer={footer}
    >
      {dialog}
      {unknownRequest && (
        <p className="notice error" role="alert">
          Check Discord first. The post can be there.
        </p>
      )}
      {archived && <p className="notice">Archived season · Read only</p>}
      {result ? (
        <section className="lazy-announce-result" aria-live="polite">
          <p
            className={`notice lazy-announce-status${result.status === "sent" ? " success" : result.status === "failed" ? " error" : ""}`}
            role={result.status === "sent" ? "status" : "alert"}
          >
            <strong>
              {result.status === "sent"
                ? "Announcement sent"
                : result.status === "failed"
                  ? "Not sent"
                  : "Send status unknown"}
            </strong>
            {result.failure && <span> · {result.failure}</span>}
          </p>
          <p className="small">
            {result.urls.length} of {plural(result.pages, "message")} confirmed
          </p>
          {result.urls.map((link, index) => (
            <p key={link}>
              <a href={link} target="_blank" rel="noreferrer">
                View message {index + 1} in Discord ↗
              </a>
            </p>
          ))}
        </section>
      ) : (
        <>
          <fieldset className="lazy-announce-scope" disabled={locked}>
            <legend>Clans</legend>
            <div className="lazy-announce-segments">
              {(
                [
                  ["all", "All Lazy clans"],
                  ["one", "One clan"],
                ] as const
              ).map(([value, label]) => (
                <label
                  key={value}
                  className={scope === value ? "selected" : ""}
                >
                  <input
                    type="radio"
                    name="lazy-announce-scope"
                    value={value}
                    checked={scope === value}
                    onChange={() => setScope(value)}
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
            {scope === "one" && (
              <label className="lazy-announce-field">
                Clan
                <select
                  name="lazy-announce-clan"
                  value={clan}
                  onChange={(event) => setClan(event.target.value)}
                >
                  {clans.map((item) => (
                    <option key={item.tag} value={item.tag}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </fieldset>

          {loading && <p role="status">Loading preview…</p>}
          {previewError && (
            <p role="alert" className="notice error">
              {previewError}{" "}
              <button type="button" onClick={() => setPreviewTry((n) => n + 1)}>
                Retry preview
              </button>
            </p>
          )}
          {preview && (
            <div
              className="lazy-announce-body"
              aria-busy={loading}
              style={{ opacity: loading ? 0.5 : 1 }}
            >
              {summary}
              {previousPosts.map(priorPost)}
              {preview.blockers.length > 0 && (
                <div className="notice lazy-announce-blockers" role="alert">
                  <ul>
                    {preview.blockers.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
              {preview.unlinked_count > 0 && (
                <p className="small lazy-announce-note">
                  {plural(preview.unlinked_count, "player")} with no linked
                  Discord account show by tag only.
                </p>
              )}
              {preview.pages.length > 0 && (
                <details className="lazy-announce-preview" open>
                  <summary>
                    Preview · {plural(preview.pages.length, "message")}
                  </summary>
                  {preview.pages.map((parts, index) => (
                    <Suspense key={index} fallback={<p>Loading preview…</p>}>
                      <DiscordPreview
                        label={`Message ${index + 1}`}
                        parts={parts}
                        caption={
                          preview.ping
                            ? "Pings this month's winners only. Last month's winners do not get a ping."
                            : "No pings. Player mentions do not notify."
                        }
                      />
                    </Suspense>
                  ))}
                </details>
              )}
            </div>
          )}

          <div className="lazy-announce-send">
            <ChannelCombobox
              label="Channel"
              channels={channels}
              value={channel}
              disabled={locked || archived}
              onChange={(value) => {
                setChannel(value);
                setReviewed(false);
                requestId.current = newRequestId();
              }}
            />
            {channelsError && (
              <LoadError
                message={channelsError}
                onRetry={() => setChannelsTry((n) => n + 1)}
              />
            )}
            <label className="bonus-check">
              <input
                type="checkbox"
                checked={ping}
                disabled={locked || archived}
                onChange={(event) => setPing(event.target.checked)}
              />
              <span>
                Ping this month's winners
                {preview?.ping && ` (${preview.ping_count})`}
              </span>
            </label>
            <label className="bonus-check">
              <input
                type="checkbox"
                checked={reviewed}
                disabled={locked || archived || blocked || !channelName}
                onChange={(event) => setReviewed(event.target.checked)}
              />
              <span>I reviewed the preview and the channel.</span>
            </label>
            {sendError && (
              <p role="alert" className="notice error">
                {sendError}
                {stale && (
                  <>
                    {" "}
                    <button
                      type="button"
                      onClick={() => setPreviewTry((n) => n + 1)}
                    >
                      Refresh preview
                    </button>
                  </>
                )}
              </p>
            )}
          </div>
        </>
      )}
    </ActionPanel>
  );
}
