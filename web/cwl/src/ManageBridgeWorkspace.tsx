import { cwlDialogReturnTarget } from "./cwlDialogFocus";
import { createPortal } from "react-dom";
import ImageUpdateClosingRecovery from "./ImageUpdateClosingRecovery";
import ImageUpdateRetry from "./ImageUpdateRetry";
import RefreshControl, { useRefreshTime } from "./RefreshControl";
import CwlNextLink from "./CwlNextLink";
import AnnouncementPostUpdate from "./AnnouncementPostUpdate";
import AnnouncementDeletedRecovery from "./AnnouncementDeletedRecovery";
import AnnouncementFullTest from "./AnnouncementFullTest";
import AnnouncementSequenceStatus from "./AnnouncementSequenceStatus";
import { announcementPoolLabel as poolLabel } from "./announcementPoolLabel";
import AnnouncementPoolCard from "./AnnouncementPoolCard";
import AnnouncementEditor from "./AnnouncementEditor";
import { Button } from "./rosterUi/primitives";
import { ArrowUpRight, Send } from "lucide-react";
import ChannelCombobox from "./ChannelCombobox";
import { DISCORD_GUILD_ID } from "./discordGuild";
import AnnouncementMonth from "./AnnouncementMonth";
import { announcementMonth, announcementMonthLabel } from "./announcementMonth";
import ConfirmDialog from "./ConfirmDialog";
import "./announcementWorkspace.css";
import AnnouncementSendReview from "./AnnouncementSendReview";
import { useReminderLookup } from "./useReminderLookups";
import {
  announcementPoolStatus,
  announcementPoolComplete,
  announcementPublicationStatus,
} from "./announcementDelivery";
import type { PublicationDraft } from "./publication";
import { useDashboardPermission } from "./DashboardPermissions";
import {
  reconcileAnnouncementSave,
  type AnnouncementDraft,
} from "./announcementDrafts";
import AnnouncementPreviewDialog from "./AnnouncementPreviewDialog";
import DiscordPreview, { type PreviewPart } from "./DiscordMessagePreview";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Pool } from "./api";
import LoadError from "./LoadError";
import { type AnnouncementChannel } from "./announcements";
import {
  canQueueAnnouncement,
  dashboardRosterUrl,
  isSecureOrigin,
  normalizeManageBridge,
  retainSequenceProgress,
  shouldPollBridge,
  type ManageBridge,
} from "./manageBridge";

type Props = {
  refreshTarget?: HTMLElement | null;
  imageTestAttention?: boolean;
  onTestsTarget?: (target: HTMLDivElement | null) => void;
  publication?: Pick<PublicationDraft, "published" | "last_publication">;
  onFinalize?: () => void;
  seasonLabel?: string;
  onDeclaration?: () => void;
  onAnnouncementsComplete?: (complete: boolean) => void;
  onImageRecovery?: (pool: Pool) => void;
  seasonId: string;
  publicationVersion: number | null;
  onDirty?: (dirty: boolean) => void;
  onBusy?: (busy: boolean) => void;
};
type PoolDraft = AnnouncementDraft;
type Notice = { kind: "success" | "error"; text: string } | null;
const pools: Pool[] = ["main", "lazy"];
const emptyDraft = (): Record<Pool, PoolDraft> => ({
  main: { channel_id: "", body: "", roster_url: "" },
  lazy: { channel_id: "", body: "", roster_url: "" },
});
const errorText = (error: unknown) =>
  error instanceof Error
    ? error.message
    : "Manage CWL settings request failed. Try again.";
const draftFrom = (bridge: ManageBridge): Record<Pool, PoolDraft> => ({
  main: {
    channel_id: bridge.pools.main.channel_id || "",
    body: bridge.pools.main.body || "",
    roster_url: bridge.pools.main.roster_url || "",
  },
  lazy: {
    channel_id: bridge.pools.lazy.channel_id || "",
    body: bridge.pools.lazy.body || "",
    roster_url: bridge.pools.lazy.roster_url || "",
  },
});
const safeMessageUrl = (url: string | null | undefined) =>
  !!url && /^https:\/\/(discord\.com|ptb\.discord\.com)\/channels\//.test(url);

export default function ManageBridgeWorkspace({
  refreshTarget,
  onTestsTarget,
  imageTestAttention = false,
  seasonId,
  seasonLabel = "",
  publication,
  onFinalize,
  publicationVersion,
  onDirty,
  onBusy,
  onDeclaration,
  onAnnouncementsComplete,
  onImageRecovery,
}: Props) {
  const canManage = useDashboardPermission("cwl_send");
  const canDeclare = useDashboardPermission("cwl_roster");
  const [confirmation, setConfirmation] = useState<"refresh" | Pool | null>(
    null,
  );
  const [confirmMonth, setConfirmMonth] = useState(false);
  const [deletedPools, setDeletedPools] = useState<Pool[]>([]);
  const previewOpener = useRef<HTMLElement | null>(null);
  const sendResultOpener = useRef<HTMLElement | null>(null);
  const [resultPools, setResultPools] = useState<Pool[]>([]);
  const [sendReview, setSendReview] = useState<Pool[] | null>(null);
  const [testsOpen, setTestsOpen] = useState(false);
  const [testsOpened, setTestsOpened] = useState(false);
  const [testAttention, setTestAttention] = useState<Record<Pool, boolean>>({
    main: false,
    lazy: false,
  });
  const roles = useReminderLookup<{ id: string; name: string }>(
    "/announcement-roles",
    "roles",
  );
  const sending = useRef(false);
  const [bridge, setBridge] = useState<ManageBridge | null>(null);
  const [expandedPreview, setExpandedPreview] = useState<Pool | null>(null);
  const [editor, setEditor] = useState<{
    pool: Pool;
    trigger: HTMLElement;
  } | null>(null);
  const [testChannel, setTestChannel] = useState("");
  const [testUrl, setTestUrl] = useState("");
  const [channels, setChannels] = useState<AnnouncementChannel[]>([]);
  const [drafts, setDrafts] = useState<Record<Pool, PoolDraft>>(emptyDraft);
  const [draftGeneration, setDraftGeneration] = useState<string | null>(null);
  const [cycleInput, setCycleInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [bridgeError, setBridgeError] = useState("");
  const [channelsError, setChannelsError] = useState("");
  const [pollFailures, setPollFailures] = useState(0);
  const [pollStopped, setPollStopped] = useState(false);
  const readQueue = useRef(Promise.resolve());
  const queuedReads = useRef(0);
  const readScope = useRef(0);
  const activeRead = useRef<AbortController | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const requestId = useRef(0);
  const latestBridge = useRef(bridge);
  latestBridge.current = bridge;
  const latestDrafts = useRef(drafts);
  latestDrafts.current = drafts;
  const activeSeason = useRef(seasonId);
  activeSeason.current = seasonId;
  const load = useCallback(
    (resetDraft: boolean | Pool = false, automatic = false) => {
      if (!seasonId || (automatic && queuedReads.current))
        return Promise.resolve();
      const sid = seasonId;
      const scope = readScope.current;
      queuedReads.current += 1;
      const read = readQueue.current
        .then(async () => {
          if (activeSeason.current !== sid || readScope.current !== scope)
            return;
          const id = ++requestId.current;
          setLoading(true);
          const controller = new AbortController();
          activeRead.current = controller;
          const deadline = window.setTimeout(() => controller.abort(), 30000);
          try {
            const result = normalizeManageBridge(
              await Promise.race([
                api<ManageBridge>(
                  `/seasons/${encodeURIComponent(sid)}/manage-bridge`,
                  undefined,
                  undefined,
                  { signal: controller.signal },
                ),
                new Promise<never>((_, reject) => {
                  controller.signal.addEventListener(
                    "abort",
                    () =>
                      reject(
                        new Error(
                          "Status read timed out. Try refreshing again.",
                        ),
                      ),
                    { once: true },
                  );
                }),
              ]),
            );
            if (id !== requestId.current || activeSeason.current !== sid)
              return;
            const previous = latestBridge.current;
            const accepted = retainSequenceProgress(previous, result);
            latestBridge.current = accepted;
            setBridge(accepted);
            setBridgeError("");
            setPollFailures(0);
            setPollStopped(false);
            const initialize = resetDraft === true || previous === null;
            if (resetDraft || initialize) {
              const saved = draftFrom(result);
              const reconciliation =
                initialize || typeof resetDraft !== "string"
                  ? null
                  : reconcileAnnouncementSave(
                      resetDraft,
                      latestDrafts.current,
                      previous ? draftFrom(previous) : null,
                      saved,
                    );
              setDrafts(reconciliation?.drafts || saved);
              if (!reconciliation?.conflict)
                setDraftGeneration(result.generation);
              if (initialize)
                setCycleInput(result.cycle || announcementMonth(seasonLabel));
            }
          } catch (error) {
            if (id === requestId.current && activeSeason.current === sid) {
              setBridgeError(errorText(error));
              setPollFailures((count) => count + 1);
              setPollStopped(
                error instanceof ApiError &&
                  error.status >= 400 &&
                  error.status < 500,
              );
              if (
                error instanceof ApiError &&
                [401, 403].includes(error.status)
              ) {
                setBridge(null);
                setDrafts(emptyDraft());
                setDraftGeneration(null);
              }
            }
          } finally {
            window.clearTimeout(deadline);
            if (activeRead.current === controller) activeRead.current = null;
            if (id === requestId.current && activeSeason.current === sid)
              setLoading(false);
          }
        })
        .finally(() => {
          if (readScope.current === scope) queuedReads.current -= 1;
        });
      readQueue.current = read;
      return read;
    },
    [seasonId, seasonLabel],
  );
  const loadChannels = useCallback(async () => {
    try {
      setChannels(
        (
          await api<{ channels: AnnouncementChannel[] }>(
            "/announcement-channels",
          )
        ).channels,
      );
      setChannelsError("");
    } catch (error) {
      setChannels([]);
      setChannelsError(errorText(error));
    }
  }, []);
  useEffect(() => {
    requestId.current += 1;
    activeSeason.current = seasonId;
    setResultPools([]);
    setDeletedPools([]);
    setSendReview(null);
    setExpandedPreview(null);
    setEditor(null);
    setConfirmMonth(false);
    setConfirmation(null);
    setTestUrl("");
    setBridge(null);
    setDrafts(emptyDraft());
    setDraftGeneration(null);
    setCycleInput("");
    setNotice(null);
    setBridgeError("");
    setChannelsError("");
    setPollFailures(0);
    setPollStopped(false);
    if (seasonId) {
      void load(true);
      void loadChannels();
    }
    return () => {
      requestId.current++;
      readScope.current++;
      activeRead.current?.abort();
      activeRead.current = null;
      readQueue.current = Promise.resolve();
      queuedReads.current = 0;
      activeSeason.current = "";
    };
  }, [seasonId, load, loadChannels]);
  const observedPublication = useRef(publicationVersion);
  useEffect(() => {
    if (observedPublication.current === publicationVersion) return;
    const previousVersion = observedPublication.current;
    observedPublication.current = publicationVersion;
    // Publication refreshes must not replace unsaved message drafts.
    setSendReview(null);
    if (previousVersion !== null)
      setNotice({
        kind: "error",
        text: "The published roster changed. Review the new version before sending; your message edits are retained.",
      });
    void load(false);
  }, [publicationVersion, load]);
  useEffect(() => {
    if (
      !seasonId ||
      busy ||
      sendReview ||
      loading ||
      pollStopped ||
      !shouldPollBridge(bridge)
    )
      return;
    let timer: number | undefined;
    const clear = () => window.clearTimeout(timer);
    const schedule = () => {
      clear();
      if (document.hidden) return;
      const delay = [5000, 10000, 30000][
        Math.min(Math.max(pollFailures - 1, 0), 2)
      ];
      timer = window.setTimeout(() => {
        if (!document.hidden) void load(false, true);
      }, delay);
    };
    const visibilityChanged = () => {
      clear();
      if (!document.hidden) void load(false, true);
    };
    schedule();
    document.addEventListener("visibilitychange", visibilityChanged);
    return () => {
      clear();
      document.removeEventListener("visibilitychange", visibilityChanged);
    };
  }, [
    seasonId,
    bridge,
    load,
    busy,
    sendReview,
    loading,
    pollStopped,
    pollFailures,
  ]);
  const setDraft = (pool: Pool, update: Partial<PoolDraft>) =>
    setDrafts((current) => ({
      ...current,
      [pool]: { ...current[pool], ...update },
    }));
  const unsaved = (pool: Pool) => {
    if (!bridge) return false;
    const saved = draftFrom(bridge)[pool];
    const current = drafts[pool];
    return (
      saved.channel_id !== current.channel_id ||
      saved.body !== current.body ||
      saved.roster_url !== current.roster_url
    );
  };
  const [postDirty, setPostDirty] = useState<Record<Pool, boolean>>({
    main: false,
    lazy: false,
  });
  const handlePostDirty = useCallback((pool: Pool, value: boolean) => {
    setPostDirty((previous) =>
      previous[pool] === value ? previous : { ...previous, [pool]: value },
    );
  }, []);
  const dirty =
    !!bridge &&
    (pools.some(unsaved) ||
      pools.some((pool) => postDirty[pool]) ||
      cycleInput !== (bridge.cycle || announcementMonth(seasonLabel)));
  useEffect(() => {
    onBusy?.(busy || !!sendReview || !!confirmation || confirmMonth);
    return () => onBusy?.(false);
  }, [busy, sendReview, confirmation, confirmMonth, onBusy]);
  useEffect(() => {
    onDirty?.(dirty);
    return () => onDirty?.(false);
  }, [dirty, onDirty]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const refresh = () => {
    setConfirmation(null);
    setNotice(null);
    void load(true);
    void loadChannels();
  };
  const updatedAt = useRefreshTime(loading, !!bridge, bridgeError);
  const reviewRefresh = () => {
    if (dirty) setConfirmation("refresh");
    else refresh();
  };
  const bindCycle = async () => {
    if (
      !canManage ||
      !seasonId ||
      busy ||
      loading ||
      !!bridgeError ||
      !/^\d{4}-(0[1-9]|1[0-2])$/.test(cycleInput)
    ) {
      setNotice({
        kind: "error",
        text: "Select a CWL month in YYYY-MM format.",
      });
      return;
    }
    setConfirmMonth(false);
    const sid = seasonId;
    setBusy(true);
    setNotice(null);
    try {
      await api(
        `/seasons/${encodeURIComponent(sid)}/manage-bridge/bind`,
        "POST",
        { cycle: cycleInput },
      );
      if (activeSeason.current === sid) {
        await load(true);
        setNotice({
          kind: "success",
          text: `This season now uses the Manage CWL settings for ${announcementMonthLabel(cycleInput)}. Review both messages before you send.`,
        });
      }
    } catch (error) {
      if (activeSeason.current === sid)
        setNotice({ kind: "error", text: errorText(error) });
    } finally {
      setBusy(false);
    }
  };
  const save = async (pool: Pool) => {
    if (
      !canManage ||
      loading ||
      bridgeError ||
      !bridge?.generation ||
      !seasonId ||
      busy ||
      draftGeneration !== bridge.generation ||
      !unsaved(pool)
    )
      return;
    const source = drafts[pool];
    if (
      !/^\d{15,22}$/.test(source.channel_id) ||
      !channels.some((channel) => channel.id === source.channel_id)
    ) {
      setNotice({
        kind: "error",
        text: "Select a current Discord guild channel.",
      });
      return;
    }
    if (
      source.channel_id === drafts[pool === "main" ? "lazy" : "main"].channel_id
    ) {
      setNotice({
        kind: "error",
        text: "Main and Lazy announcements need different channels.",
      });
      return;
    }
    if (!/^https:\/\/[^\s]+$/.test(source.roster_url)) {
      setNotice({
        kind: "error",
        text: "Enter an HTTPS roster button URL before saving.",
      });
      return;
    }
    const sid = seasonId;
    setBusy(true);
    setNotice(null);
    try {
      await api(
        `/seasons/${encodeURIComponent(sid)}/manage-bridge/${pool}`,
        "PATCH",
        {
          generation: bridge.generation,
          channel_id: source.channel_id,
          body: source.body,
          roster_url: source.roster_url,
        },
      );
      if (activeSeason.current === sid) {
        await load(pool);
        setNotice({
          kind: "success",
          text: `${poolLabel(pool)} Manage message saved. No announcement was sent.`,
        });
      }
    } catch (error) {
      if (activeSeason.current === sid)
        setNotice({
          kind: "error",
          text:
            error instanceof ApiError && error.status === 409
              ? `${error.message} Manage settings changed. Copy any unsaved text, then refresh and review before retrying.`
              : errorText(error),
        });
    } finally {
      setBusy(false);
    }
  };
  const sendTest = async (pool: Pool) => {
    if (
      !canManage ||
      !bridge ||
      busy ||
      loading ||
      bridgeError ||
      channelsError ||
      draftGeneration !== bridge.generation ||
      sending.current ||
      !channels.some((channel) => channel.id === testChannel)
    ) {
      setConfirmation(null);
      setNotice({
        kind: "error",
        text: "Test not sent: permissions, settings or channel availability changed. Refresh status and review before trying again.",
      });
      return;
    }
    sending.current = true;
    setConfirmation(null);
    const sid = seasonId;
    setBusy(true);
    setNotice(null);
    setTestUrl("");
    try {
      const nonce = Array.from(
        crypto.getRandomValues(new Uint8Array(12)),
        (byte) => byte.toString(16).padStart(2, "0"),
      ).join("");
      const result = await api<{ url: string }>(
        `/seasons/${encodeURIComponent(sid)}/manage-bridge/${pool}/test`,
        "POST",
        {
          channel_id: testChannel,
          request_id: nonce,
          generation: bridge.generation,
          body: drafts[pool].body,
          roster_url: drafts[pool].roster_url,
        },
      );
      if (activeSeason.current === sid) {
        setTestUrl(result.url);
        setNotice({
          kind: "success",
          text: "Test sent. The real announcement is unchanged.",
        });
      }
    } catch (error) {
      if (activeSeason.current === sid)
        setNotice({ kind: "error", text: errorText(error) });
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };
  const readyPools = pools.filter(
    (pool) =>
      canManage &&
      !bridgeError &&
      !!bridge &&
      !busy &&
      !loading &&
      !channelsError &&
      draftGeneration === bridge.generation &&
      channels.some((channel) => channel.id === drafts[pool].channel_id) &&
      canQueueAnnouncement(
        bridge,
        pool,
        drafts[pool].channel_id,
        unsaved(pool),
      ),
  );
  const sendBoth = async (keys: string[]) => {
    const selected = pools.filter((pool) => keys.includes(pool));
    if (sending.current) return;
    if (
      !bridge ||
      !selected.length ||
      selected.length !== keys.length ||
      !selected.every((pool) => readyPools.includes(pool))
    ) {
      setSendReview(null);
      setNotice({
        kind: "error",
        text: "The selected pools are no longer ready. Review the current status before sending.",
      });
      return;
    }
    sending.current = true;
    setSendReview(null);
    const sid = seasonId;
    setBusy(true);
    setNotice(null);
    const results: string[] = [];
    for (const pool of selected) {
      if (activeSeason.current !== sid) break;
      try {
        await api(
          `/seasons/${encodeURIComponent(sid)}/manage-bridge/${pool}/send`,
          "POST",
          {
            generation: bridge.generation,
            channel_id: drafts[pool].channel_id,
            version: bridge.published_version,
          },
        );
        results.push(`${poolLabel(pool)} send requested.`);
      } catch (error) {
        results.push(`${poolLabel(pool)}: ${errorText(error)}`);
      }
    }
    if (activeSeason.current === sid) {
      setNotice({
        kind: results.every((result) => result.endsWith(" send requested."))
          ? "success"
          : "error",
        text: results.join(" "),
      });
      await load(false);
      setResultPools(selected);
    }
    sending.current = false;
    setBusy(false);
  };
  const preview = (pool: Pool) =>
    bridge ? (
      <DiscordPreview
        parts={[
          {
            type: "container",
            children: [
              {
                type: "text",
                text: "## " + (bridge.pools[pool].title || "Untitled"),
              },
              { type: "text", text: drafts[pool].body },
              ...(bridge.pools[pool].role_ids.length
                ? [
                    {
                      type: "text",
                      text: bridge.pools[pool].role_ids
                        .map((id) => `<@&${id}>`)
                        .join(" "),
                    } as PreviewPart,
                  ]
                : []),
              ...(bridge.pools[pool].media_url
                ? [
                    {
                      type: "media",
                      items: [
                        {
                          url: bridge.pools[pool].media_url,
                          description: "Roster announcement image",
                        },
                      ],
                    } as PreviewPart,
                  ]
                : []),
              {
                type: "row",
                children: bridge.pools[pool].buttons.map((button, index) => ({
                  type: "button",
                  label: button.label,
                  emoji: button.emoji,
                  url:
                    index === 0 && drafts[pool].roster_url
                      ? drafts[pool].roster_url
                      : button.url,
                })),
              },
            ],
          },
        ]}
      />
    ) : null;
  const completedPools = pools.filter(
    (pool) =>
      bridge &&
      announcementPoolComplete(
        bridge.pools[pool],
        deletedPools.includes(pool),
        bridge.published_version,
      ),
  );
  const allComplete = completedPools.length === pools.length;
  const completionCallback = useRef(onAnnouncementsComplete);
  completionCallback.current = onAnnouncementsComplete;
  const bothPostsSent =
    !!bridge &&
    !bridgeError &&
    pools.every(
      (pool) =>
        !deletedPools.includes(pool) &&
        bridge.pools[pool].delivery?.status === "sent",
    );
  useEffect(() => {
    completionCallback.current?.(bothPostsSent);
  }, [seasonId, bothPostsSent]);
  const hasSentPost = pools.some(
    (pool) => bridge?.pools[pool].delivery?.status === "sent",
  );
  const testsNeedAttention =
    imageTestAttention ||
    Object.values(testAttention).some(Boolean) ||
    !!testUrl ||
    (!!confirmation && confirmation !== "refresh") ||
    (testsOpen && notice?.kind === "error");
  const refreshControl = (
    <div className="announcement-refresh-area">
      <RefreshControl
        updatedAt={updatedAt}
        busy={loading}
        disabled={busy}
        onRefresh={reviewRefresh}
      />
      {bridgeError && (
        <details className="announcement-refresh-error">
          <summary>Status refresh failed · Details</summary>
          <div role="alert">
            <p>Last status shown; sending paused.</p>
            <p>{bridgeError}</p>
          </div>
        </details>
      )}
    </div>
  );
  return (
    <section
      className="manage-bridge-workspace announcement-workspace"
      aria-label="Announcements"
    >
      {hasSentPost && (
        <p className="announcement-muted">
          Publishing updates clan images for sent announcements. It never pings.
        </p>
      )}
      <header className="announcement-toolbar">
        <span>
          {announcementPublicationStatus(publication)}
          {publication && !publication.published && onFinalize && (
            <>
              {" · "}
              <Button
                disabled={busy || dirty || !!sendReview}
                onClick={onFinalize}
              >
                Finalize roster ›
              </Button>
            </>
          )}
        </span>
        {refreshTarget
          ? createPortal(refreshControl, refreshTarget)
          : refreshControl}
      </header>
      {notice && (
        <div
          className={`notice ${notice.kind}`}
          role={notice.kind === "error" ? "alert" : "status"}
        >
          {notice.text}
        </div>
      )}
      {channelsError && (
        <LoadError
          message="Discord channels are unavailable. Sending is disabled."
          disabled={busy}
          onRetry={() => void loadChannels()}
        />
      )}
      {loading && !bridge && (
        <div role="status">
          <p>Checking announcement settings…</p>
          <p className="announcement-muted">This can take up to 20 seconds.</p>
        </div>
      )}
      {bridge && (
        <>
          {(!bridge.cycle ||
            bridge.cycle !== announcementMonth(seasonLabel)) && (
            <AnnouncementMonth
              key={`${seasonId}:${bridge.cycle}`}
              value={cycleInput}
              linked={bridge.cycle}
              disabled={!canManage || busy || loading || !!bridgeError}
              onChange={setCycleInput}
              onLoad={() => {
                if (bridge.cycle || pools.some(unsaved)) setConfirmMonth(true);
                else void bindCycle();
              }}
            />
          )}
          {bridge.cycle && !bridge.worker_ready && (
            <p className="notice error" role="alert">
              Discord actions are restarting or offline. Refresh status in a
              minute.
            </p>
          )}
          {bridge.cycle && (
            <>
              <div className="announcement-pool-cards">
                {pools.map((pool) => {
                  const entry = bridge.pools[pool],
                    delivery = entry.delivery;
                  const discordDestination = safeMessageUrl(
                    delivery?.message_url,
                  )
                    ? delivery!.message_url!
                    : /^\d+$/.test(entry.channel_id || "")
                      ? `https://discord.com/channels/${DISCORD_GUILD_ID}/${entry.channel_id}`
                      : "";
                  const status = announcementPoolStatus(
                    entry,
                    deletedPools.includes(pool),
                  );
                  const locked =
                    !!delivery &&
                    ["sent", "pending", "sending", "uncertain"].includes(
                      delivery.status,
                    );
                  return (
                    <AnnouncementPoolCard
                      key={pool}
                      pool={pool}
                      showMore={delivery?.status === "sent"}
                      sequence={
                        <>
                          {!entry.image_update &&
                            !(
                              !entry.sequence?.announcement_confirmed &&
                              ["failed", "stale", "uncertain"].includes(
                                delivery?.status || "",
                              )
                            ) && (
                              <AnnouncementSequenceStatus
                                key={`${seasonId}:${pool}`}
                                seasonId={seasonId}
                                pool={pool}
                                sequence={entry.sequence}
                                compact
                                channelId={entry.channel_id}
                                messageUrl={
                                  entry.sequence?.message_url ||
                                  delivery?.message_url
                                }
                                announcementSent={delivery?.status === "sent"}
                                channelName={
                                  channels.find(
                                    (channel) =>
                                      channel.id === entry.sequence?.channel_id,
                                  )?.name
                                    ? `#${channels.find((channel) => channel.id === entry.sequence?.channel_id)!.name}`
                                    : "the reviewed channel"
                                }
                                canSend={canManage && !busy}
                                statusUnavailable={!!bridgeError}
                                statusStale={!!bridgeError && !pollStopped}
                                onRefresh={() => load(false)}
                              />
                            )}
                          {delivery?.status === "sent" && (
                            <AnnouncementDeletedRecovery
                              compactStatus
                              key={`recovery:${seasonId}:${pool}`}
                              seasonId={seasonId}
                              pool={pool}
                              cycle={bridge.cycle || ""}
                              version={bridge.published_version}
                              generation={bridge.generation || ""}
                              channel={drafts[pool].channel_id}
                              channelName={
                                channels.find(
                                  (channel) =>
                                    channel.id === drafts[pool].channel_id,
                                )?.name || "Unknown channel"
                              }
                              roleNames={entry.role_ids.map(
                                (id) =>
                                  roles.items.find((role) => role.id === id)
                                    ?.name ||
                                  (roles.error
                                    ? "Deleted role"
                                    : "Checking role…"),
                              )}
                              firstLine={
                                drafts[pool].body
                                  .split(/\r?\n/)
                                  .find((line) => line.trim()) || entry.title
                              }
                              clans={
                                entry.sequence?.published_clans?.map(
                                  (clan) => ({
                                    ...clan,
                                    status: "not_started",
                                  }),
                                ) || []
                              }
                              preview={preview(pool)}
                              allowed={
                                canManage &&
                                !busy &&
                                !loading &&
                                !bridgeError &&
                                !channelsError &&
                                !unsaved(pool) &&
                                draftGeneration === bridge.generation
                              }
                              onDeleted={(deleted) =>
                                setDeletedPools((items) =>
                                  deleted
                                    ? [...new Set([...items, pool])]
                                    : items.filter((item) => item !== pool),
                                )
                              }
                              onQueued={() => {
                                sendResultOpener.current = null;
                                void load(false).then(() =>
                                  setResultPools([pool]),
                                );
                              }}
                            />
                          )}
                        </>
                      }
                      editAction={
                        delivery?.status === "sent" ? (
                          <AnnouncementPostUpdate
                            triggerLabel="Edit"
                            key={`post-update:${seasonId}:${pool}:${bridge.cycle}`}
                            seasonId={seasonId}
                            pool={pool}
                            cycle={bridge.cycle || ""}
                            generation={bridge.generation || ""}
                            copy={{
                              title: entry.title,
                              body: entry.body,
                              buttons: entry.buttons,
                            }}
                            allowed={
                              canManage &&
                              !busy &&
                              !loading &&
                              !bridgeError &&
                              !unsaved(pool) &&
                              !!bridge.generation &&
                              draftGeneration === bridge.generation
                            }
                            onUpdated={() => void load(false)}
                            onDirty={handlePostDirty}
                          />
                        ) : undefined
                      }
                      enabled={entry.enabled}
                      changed={unsaved(pool)}
                      editable={canManage}
                      editDisabled={busy || loading || !!bridgeError || locked}
                      channel={
                        channels.find(
                          (channel) => channel.id === drafts[pool].channel_id,
                        )?.name
                          ? `#${channels.find((channel) => channel.id === drafts[pool].channel_id)!.name}`
                          : channelsError
                            ? drafts[pool].channel_id
                              ? "Unknown channel"
                              : "No channel"
                            : "Checking channel…"
                      }
                      roles={
                        <>
                          {entry.role_ids.length
                            ? entry.role_ids
                                .map(
                                  (id) =>
                                    roles.items.find((role) => role.id === id)
                                      ?.name ||
                                    (roles.error
                                      ? "Deleted role"
                                      : "Checking role…"),
                                )
                                .join(", ")
                            : "No roles notified"}
                          {roles.error && (
                            <Button onClick={roles.retry}>
                              Retry role names
                            </Button>
                          )}
                        </>
                      }
                      status={status}
                      statusAction={
                        <>
                          {(delivery?.status === "failed" ||
                            delivery?.status === "stale") && (
                            <Button
                              disabled={!readyPools.includes(pool)}
                              onClick={(event) => {
                                sendResultOpener.current = event.currentTarget;
                                setSendReview([pool]);
                              }}
                            >
                              Review and retry
                            </Button>
                          )}
                          {entry.image_update && (
                            <ImageUpdateRetry
                              actionLabel="Resume"
                              seasonId={seasonId}
                              pool={pool}
                              run={entry.image_update}
                              allowed={canManage}
                              disabled={
                                busy ||
                                loading ||
                                !!bridgeError ||
                                !bridge.worker_ready ||
                                !bridge.published_version
                              }
                              onUpdated={() => load(false)}
                            />
                          )}
                          {entry.image_update?.closing_recovery_required && (
                            <ImageUpdateClosingRecovery
                              channelId={entry.channel_id}
                              messageUrl={delivery?.message_url}
                              seasonId={seasonId}
                              pool={pool}
                              run={entry.image_update}
                              channelName={
                                channels.find(
                                  (channel) => channel.id === entry.channel_id,
                                )?.name
                                  ? `#${channels.find((channel) => channel.id === entry.channel_id)!.name}`
                                  : "the reviewed channel"
                              }
                              allowed={canManage}
                              disabled={
                                busy ||
                                loading ||
                                !!bridgeError ||
                                !bridge.worker_ready ||
                                !bridge.published_version
                              }
                              onUpdated={() => load(false)}
                            />
                          )}
                          {canManage &&
                            entry.image_update?.state === "uncertain" &&
                            !entry.image_update.closing_recovery_required &&
                            onImageRecovery && (
                              <Button onClick={() => onImageRecovery(pool)}>
                                Check Discord
                              </Button>
                            )}
                          {((status.tone === "warning" &&
                            delivery?.status === "uncertain" &&
                            !entry.sequence?.announcement_confirmed) ||
                            (status.tone === "success" &&
                              delivery?.status === "sent" &&
                              entry.image_update?.state !== "uncertain" &&
                              !(
                                entry.sequence?.sequence_id &&
                                entry.sequence.status === "stopped"
                              ) &&
                              !!discordDestination)) &&
                            !!discordDestination && (
                              <a
                                className="target-44"
                                href={discordDestination}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                {status.tone === "warning"
                                  ? "Open Discord"
                                  : "View in Discord"}{" "}
                                <ArrowUpRight size={16} aria-hidden="true" />
                              </a>
                            )}
                        </>
                      }
                      onPreview={(event) => {
                        previewOpener.current = event.currentTarget;
                        setExpandedPreview(pool);
                      }}
                      onEdit={(trigger) => {
                        if (
                          isSecureOrigin() &&
                          !locked &&
                          !drafts[pool].roster_url
                        )
                          setDraft(pool, {
                            roster_url: dashboardRosterUrl(
                              window.location.origin,
                              seasonId,
                            ),
                          });
                        setEditor({ pool, trigger });
                        setNotice(null);
                      }}
                    />
                  );
                })}
              </div>
              <div className="announcement-page-action">
                {allComplete ? (
                  <p className="announcement-complete" role="status">
                    ✓ Main and Lazy sent
                  </p>
                ) : (
                  <>
                    <Button
                      icon={Send}
                      variant="primary"
                      disabled={!readyPools.length}
                      onClick={(event) => {
                        sendResultOpener.current = event.currentTarget;
                        setSendReview(readyPools);
                      }}
                    >
                      Review and send
                    </Button>
                    <p className="announcement-muted">
                      {completedPools.length === 1
                        ? `${completedPools[0] === "main" ? "Lazy" : "Main"} not ${bridge.pools[completedPools[0] === "main" ? "lazy" : "main"].delivery?.status === "sent" ? "finished" : "sent"} yet`
                        : !readyPools.length
                          ? "Check publication, message settings and delivery status above."
                          : ""}
                    </p>
                  </>
                )}
              </div>
              <details
                className="announcement-tests"
                open={testsOpen || testsNeedAttention}
                onToggle={(event) => {
                  if (testsNeedAttention) event.currentTarget.open = true;
                  setTestsOpen(event.currentTarget.open);
                  if (event.currentTarget.open) setTestsOpened(true);
                }}
              >
                <summary>Tests</summary>
                {(testsOpened || testsOpen || testsNeedAttention) && (
                  <div ref={onTestsTarget} />
                )}
                {(testsOpened || testsOpen || testsNeedAttention) &&
                  pools.map((pool) => (
                    <section
                      key={`tests:${seasonId}:${pool}`}
                      aria-label={`${poolLabel(pool)} tests`}
                    >
                      <h3>{poolLabel(pool)}</h3>
                      <ChannelCombobox
                        label={`${poolLabel(pool)} test channel`}
                        channels={channels}
                        value={testChannel}
                        disabled={
                          !canManage || busy || loading || !!bridgeError
                        }
                        onChange={setTestChannel}
                      />
                      <Button
                        disabled={
                          !canManage ||
                          busy ||
                          loading ||
                          !!bridgeError ||
                          !testChannel
                        }
                        onClick={() => setConfirmation(pool)}
                      >
                        Send {pool === "main" ? "Main" : "Lazy"} test
                      </Button>
                      {testUrl && (
                        <a href={testUrl} target="_blank" rel="noreferrer">
                          Open test in Discord
                        </a>
                      )}
                      <AnnouncementFullTest
                        seasonId={seasonId}
                        pool={pool}
                        version={bridge.published_version}
                        generation={bridge.generation || ""}
                        draft={drafts[pool]}
                        channels={channels}
                        allowed={canManage}
                        disabled={
                          busy ||
                          loading ||
                          !!bridgeError ||
                          !!channelsError ||
                          draftGeneration !== bridge.generation
                        }
                        clanNames={(
                          bridge.pools[pool].sequence?.published_clans || []
                        ).map((clan) => clan.name)}
                        onAttentionChange={(active) =>
                          setTestAttention((previous) =>
                            previous[pool] === active
                              ? previous
                              : { ...previous, [pool]: active },
                          )
                        }
                      />
                    </section>
                  ))}
              </details>
              {draftGeneration !== bridge.generation && (
                <p className="notice error">
                  Someone else changed the settings. Copy your changes. Then
                  refresh and make them again.
                </p>
              )}
            </>
          )}
        </>
      )}
      {canDeclare &&
        onDeclaration &&
        bridge?.published_version === publicationVersion &&
        pools.some(
          (pool) => bridge?.pools[pool].delivery?.status === "sent",
        ) && (
          <div
            className={allComplete ? "announcement-next-complete" : undefined}
          >
            <CwlNextLink
              label="Declaration check"
              route={{ view: "declaration", season: seasonId }}
              disabled={busy}
              onNext={onDeclaration}
            />
          </div>
        )}
      {resultPools.length > 0 && bridge && (
        <ConfirmDialog
          heading="Announcement results"
          returnFocus={() => cwlDialogReturnTarget(sendResultOpener.current)}
          text={notice?.text || "Posting status is shown below."}
          confirmLabel="Close"
          hideCancel
          onCancel={() => setResultPools([])}
          onConfirm={() => setResultPools([])}
        >
          {resultPools.map((pool) => {
            const entry = bridge.pools[pool];
            const status = announcementPoolStatus(
              entry,
              deletedPools.includes(pool),
            );
            return (
              <section key={pool} aria-label={`${poolLabel(pool)} result`}>
                <h3>{poolLabel(pool)}</h3>
                <p role="status">
                  {announcementPoolComplete(
                    entry,
                    deletedPools.includes(pool),
                    bridge.published_version,
                  )
                    ? "Done"
                    : status.label}
                </p>
                {status.reason && <p>{status.reason}</p>}
                {safeMessageUrl(entry.delivery?.message_url) && (
                  <a
                    className="announcement-result-link"
                    href={entry.delivery!.message_url!}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open in Discord
                  </a>
                )}
              </section>
            );
          })}
        </ConfirmDialog>
      )}
      {sendReview && bridge && (
        <AnnouncementSendReview
          cycle={bridge.cycle || ""}
          version={bridge.published_version}
          pools={sendReview.map((pool) => ({
            key: pool,
            label: poolLabel(pool),
            destination:
              channels.find((channel) => channel.id === drafts[pool].channel_id)
                ?.name || "Unknown channel",
            roleNames: bridge.pools[pool].role_ids.map(
              (id) =>
                roles.items.find((role) => role.id === id)?.name ||
                (roles.error ? "Deleted role" : "Checking role…"),
            ),
            clans: bridge.pools[pool].sequence?.published_clans,
            firstLine:
              drafts[pool].body.split(/\r?\n/).find((line) => line.trim()) ||
              bridge.pools[pool].title,
            postCount:
              (bridge.pools[pool].sequence?.published_clans?.length || 0) + 2,
            preview: preview(pool),
          }))}
          onCancel={() => setSendReview(null)}
          onConfirm={(selectedKeys) => {
            void sendBoth(selectedKeys);
          }}
        />
      )}
      {editor && bridge && (
        <AnnouncementEditor
          key={editor.pool}
          pool={editor.pool}
          trigger={editor.trigger}
          draft={drafts[editor.pool]}
          channels={channels}
          locked={["sent", "pending", "sending", "uncertain"].includes(
            bridge.pools[editor.pool].delivery?.status || "",
          )}
          editable={
            canManage &&
            !busy &&
            !loading &&
            !bridgeError &&
            !channelsError &&
            channels.length > 0 &&
            draftGeneration === bridge.generation &&
            !["sent", "pending", "sending", "uncertain"].includes(
              bridge.pools[editor.pool].delivery?.status || "",
            )
          }
          busy={busy}
          changed={unsaved(editor.pool)}
          showTests={false}
          testAllowed={
            canManage &&
            !busy &&
            !loading &&
            !bridgeError &&
            !channelsError &&
            draftGeneration === bridge.generation
          }
          testChannel={testChannel}
          testUrl={safeMessageUrl(testUrl) ? testUrl : ""}
          onTestChannel={setTestChannel}
          notice={
            notice && (
              <p role={notice.kind === "error" ? "alert" : "status"}>
                {notice.text}
              </p>
            )
          }
          onDraft={(update) => setDraft(editor.pool, update)}
          onClose={() => setEditor(null)}
          onSave={() => void save(editor.pool)}
          onTest={() => setConfirmation(editor.pool)}
        />
      )}
      {confirmation && (
        <ConfirmDialog
          heading={
            confirmation === "refresh" ? "Refresh announcements" : "Send test"
          }
          text={
            confirmation === "refresh"
              ? "Discard unsaved announcement edits and reload?"
              : `Send a ${confirmation === "main" ? "Main" : "Lazy"} test to #${channels.find((channel) => channel.id === testChannel)?.name || "Unknown channel"}? No roles are pinged and the real announcement stays unsent.`
          }
          disabled={busy || loading}
          onCancel={() => setConfirmation(null)}
          onConfirm={() => {
            if (confirmation === "refresh") refresh();
            else void sendTest(confirmation);
          }}
        />
      )}
      {confirmMonth && (
        <ConfirmDialog
          text={`Change this season's Manage CWL settings from ${bridge?.cycle ? announcementMonthLabel(bridge.cycle) : "no month"} to ${announcementMonthLabel(cycleInput)}? Review both pool templates before sending.${pools.some(unsaved) ? " Unsaved message edits will be discarded." : ""}`}
          onCancel={() => setConfirmMonth(false)}
          onConfirm={() => void bindCycle()}
          disabled={busy || loading}
        />
      )}
      {expandedPreview && (
        <AnnouncementPreviewDialog
          title={`${poolLabel(expandedPreview)} preview`}
          opener={previewOpener.current}
          onClose={() => setExpandedPreview(null)}
        >
          {preview(expandedPreview)}
        </AnnouncementPreviewDialog>
      )}
    </section>
  );
}
