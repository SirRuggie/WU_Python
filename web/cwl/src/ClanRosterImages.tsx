import { createPortal } from "react-dom";
import ImageUpdateClosingRecovery from "./ImageUpdateClosingRecovery";
import ImageUpdateRetry from "./ImageUpdateRetry";
import { rosterImageDimensions } from "./rosterImageDimensions";
import { ArrowUpRight } from "lucide-react";
import { DISCORD_GUILD_ID } from "./discordGuild";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Pool } from "./api";
import { useDashboardPermission } from "./DashboardPermissions";
import { Button } from "./rosterUi/primitives";
import type { AnnouncementChannel } from "./announcements";
import ConfirmDialog from "./ConfirmDialog";
import { hiddenPublicationStatus } from "./publicationStatus";
import RosterImagesTestPanel from "./RosterImagesTestPanel";
import SingleClanRosterTest from "./SingleClanRosterTest";
import {
  imageConfirm,
  imageUpdateActive,
  imageJobs,
  imagePoolStatus,
  imageRowStatus,
  runImageJobs,
  type ImageData,
  type ImageJob,
} from "./rosterImagePosting";
import "./RosterImagePosting.css";

export default function ClanRosterImages({
  seasonId,
  version,
  recoveryPool,
  testsTarget,
  embeddedTests = false,
  onTestAttentionChange,
}: {
  seasonId: string;
  version: number | null;
  recoveryPool?: Pool | null;
  testsTarget?: HTMLElement | null;
  embeddedTests?: boolean;
  onTestAttentionChange?: (attention: boolean) => void;
}) {
  const canSend = useDashboardPermission("cwl_send");
  const [data, setData] = useState<ImageData | null>(null),
    [channels, setChannels] = useState<AnnouncementChannel[]>([]);
  const [error, setError] = useState(""),
    [progress, setProgress] = useState(""),
    [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<{
    jobs: ImageJob[];
    text: string;
    beforeSend?: () => Promise<void>;
  } | null>(null);
  const [result, setResult] = useState<{
    status: "posting" | "complete" | "stopped";
    count: number;
    total: number;
    url: string | null;
    test: boolean;
    channel: string;
  } | null>(null);
  const [singleAttention, setSingleAttention] = useState(false);
  const [singleTest, setSingleTest] = useState(false);
  const [testAll, setTestAll] = useState(false);
  const testActive = useRef(false);
  const active = useRef(0),
    running = useRef(false),
    permission = useRef(canSend);
  permission.current = canSend;
  const readGeneration = useRef(0),
    pollPending = useRef(false);
  async function reload(generation = active.current) {
    const read = ++readGeneration.current;
    try {
      const result = await api<ImageData>(
        `/seasons/${seasonId}/roster-image-posts`,
      );
      if (active.current === generation && read === readGeneration.current) {
        setData(result);
        setError("");
      }
    } catch (caught) {
      if (
        active.current === generation &&
        read === readGeneration.current &&
        caught instanceof ApiError &&
        [401, 403].includes(caught.status)
      )
        setData(null);
      throw caught;
    }
  }
  useEffect(() => {
    const generation = ++active.current;
    running.current = false;
    setBusy(false);
    setData(null);
    setConfirm(null);
    setResult(null);
    setTestAll(false);
    setSingleTest(false);
    setError("");
    setProgress("");
    void reload(generation).catch((e) => {
      if (active.current === generation) setError(e.message);
    });
    if (canSend)
      void api<{ channels: AnnouncementChannel[] }>("/announcement-channels")
        .then((choices) => {
          if (active.current !== generation) return;
          setChannels(choices.channels);
        })
        .catch((e) => {
          if (active.current === generation) setError(e.message);
        });
    return () => {
      active.current++;
    };
  }, [seasonId, version, canSend]);
  useEffect(() => {
    if (
      !data ||
      busy ||
      !Object.values(data.image_updates || {}).some(imageUpdateActive)
    )
      return;
    const timer = setInterval(() => {
      if (document.hidden || pollPending.current) return;
      pollPending.current = true;
      const generation = active.current;
      void reload(generation)
        .catch((e) => {
          if (active.current === generation)
            setError(
              e instanceof Error
                ? e.message
                : "Could not refresh image status.",
            );
        })
        .finally(() => {
          pollPending.current = false;
        });
    }, 5000);
    return () => clearInterval(timer);
  }, [data, busy, seasonId]);
  const automaticBusy = Object.values(data?.image_updates || {}).some(
    imageUpdateActive,
  );
  async function start() {
    if (
      !permission.current ||
      automaticBusy ||
      running.current ||
      !confirm ||
      !data?.published
    )
      return;
    const beforeSend = confirm.beforeSend;
    const jobs = confirm.jobs,
      generation = active.current;
    running.current = true;
    setBusy(true);
    setConfirm(null);
    setError("");
    setResult({
      status: "posting",
      count: 0,
      total: jobs.length,
      url: null,
      test: jobs[0]?.operation === "test",
      channel:
        channels.find((c) => c.id === jobs[0]?.channel)?.name ||
        (jobs[0]?.channel ? "Unknown channel" : "the reviewed channels"),
    });
    try {
      await beforeSend?.();
      if (generation !== active.current || !permission.current) return;
      await runImageJobs(seasonId, jobs, {
        active: () =>
          generation === active.current &&
          permission.current &&
          (jobs[0]?.operation !== "test" || testActive.current),
        progress: (t) => {
          if (generation === active.current) setProgress(t);
        },
        completed: () => reload(generation),
        delivered: (url) =>
          setResult((previous) =>
            previous
              ? {
                  ...previous,
                  count: previous.count + 1,
                  url: previous.url || url,
                }
              : null,
          ),
      });
      if (jobs[0]?.operation !== "test") {
        for (const pool of new Set(jobs.map((job) => job.clan.pool))) {
          if (generation !== active.current || !permission.current) break;
          const closing = data.closings?.[pool];
          if (closing)
            await api(
              `/seasons/${seasonId}/manage-bridge/${pool}/sequence/closing/update`,
              "POST",
              closing,
            );
        }
      }
      if (
        generation === active.current &&
        permission.current &&
        (jobs[0]?.operation !== "test" || testActive.current)
      )
        setResult((previous) =>
          previous ? { ...previous, status: "complete" } : null,
        );
    } catch (e) {
      if (generation === active.current) {
        setResult((previous) =>
          previous ? { ...previous, status: "stopped" } : null,
        );
        setError((e as Error).message);
        await reload(generation).catch(() => {});
      }
    } finally {
      if (generation === active.current) {
        running.current = false;
        setBusy(false);
      }
    }
  }
  function open(
    jobs: ImageJob[],
    text: string,
    beforeSend?: () => Promise<void>,
  ) {
    if (canSend && !running.current && jobs.length)
      setConfirm({
        jobs,
        beforeSend,
        text:
          jobs[0]?.operation === "test"
            ? text
            : text +
              " The closing note will also be checked; if Discord confirms it was deleted, it will be reposted without pings.",
      });
  }
  const testAttention =
    singleAttention ||
    testAll ||
    !!(
      result?.test &&
      (result.status === "posting" || result.status === "stopped")
    ) ||
    !!(confirm?.jobs[0]?.operation === "test");
  useEffect(() => {
    onTestAttentionChange?.(testAttention);
  }, [testAttention, onTestAttentionChange]);
  useEffect(
    () => () => onTestAttentionChange?.(false),
    [onTestAttentionChange],
  );
  const renderTests = () =>
    data?.published ? (
      <>
        {canSend && (
          <Button
            disabled={busy || automaticBusy}
            onClick={() => {
              testActive.current = true;
              setTestAll(true);
            }}
          >
            Test all…
          </Button>
        )}
        {canSend && testAll && (
          <RosterImagesTestPanel
            canSend={canSend}
            data={data}
            channels={channels}
            busy={busy || automaticBusy}
            progress={progress}
            error={error}
            onClose={() => {
              testActive.current = false;
              setTestAll(false);
              setConfirm(null);
              void reload().catch((e) => setError(e.message));
            }}
            onConfirm={open}
          />
        )}
        {canSend && (
          <details
            open={singleTest || singleAttention}
            onToggle={(e) => {
              if (singleAttention) e.currentTarget.open = true;
              else setSingleTest(e.currentTarget.open);
            }}
          >
            <summary>Single-clan test</summary>
            {singleTest && (
              <SingleClanRosterTest
                onAttentionChange={setSingleAttention}
                seasonId={seasonId}
                version={data.published.version}
                disabled={busy || automaticBusy}
                acquire={() => {
                  if (running.current || automaticBusy) return null;
                  const generation = active.current;
                  running.current = true;
                  setBusy(true);
                  return () => {
                    if (generation !== active.current) return;
                    running.current = false;
                    setBusy(false);
                  };
                }}
              />
            )}
          </details>
        )}
      </>
    ) : null;
  return (
    <section className="roster-image-posting roster-ui">
      <h2>Clan roster images</h2>
      {error && <p role="alert">{error}</p>}
      {progress && <p role="status">{progress}</p>}
      {!data ? (
        <p>Loading image status…</p>
      ) : !data.published ? (
        <p>
          {data.last_publication?.withdrawn_at
            ? hiddenPublicationStatus({
                ...data.last_publication,
                withdrawn_at: data.last_publication.withdrawn_at || null,
                joining_instructions:
                  data.last_publication.joining_instructions || "",
              })
            : "Publish the roster first"}{" "}
          ·{" "}
          <a href={`/cwl/publish?season=${seasonId}&step=review`}>
            Finalize roster ›
          </a>
        </p>
      ) : (
        <>
          {(["main", "lazy"] as Pool[]).map((pool) => {
            const destination = data.destinations?.[pool];
            const config = destination?.channel_id
              ? {
                  channel_id: destination.channel_id,
                  channel_name:
                    channels.find(
                      (channel) => channel.id === destination.channel_id,
                    )?.name || "Unknown channel",
                }
              : undefined;
            const status = imagePoolStatus(data, pool);
            const jobs = imageJobs(
              data,
              pool,
              config?.channel_id || "",
              status.failedOnly,
            );
            const clans = data.clans.filter((c) => c.pool === pool);
            const rows = [
              ...clans,
              ...data.posts
                .filter(
                  (p) =>
                    p.pool === pool && !clans.some((c) => c.tag === p.clan_tag),
                )
                .map((p) => ({
                  tag: p.clan_tag,
                  name: p.clan_name || p.clan_tag,
                  pool,
                  pages: 0,
                  count: 0,
                })),
            ];
            return (
              <section className="image-pool" key={pool}>
                <h3>{pool === "main" ? "Main CWL" : "Lazy CWL"}</h3>
                <p className="image-muted">
                  Images follow the roster announcement in its channel. Existing
                  messages stay in their original channels.
                </p>
                {destination?.reason && <p>{destination.reason}</p>}
                <p role="status">{status.label}</p>
                {data.image_updates?.[pool] && (
                  <ImageUpdateRetry
                    seasonId={seasonId}
                    pool={pool}
                    run={data.image_updates[pool]}
                    allowed={canSend}
                    disabled={busy || automaticBusy}
                    onUpdated={() => reload()}
                  />
                )}
                {data.image_updates?.[pool]?.closing_recovery_required && (
                  <ImageUpdateClosingRecovery
                    seasonId={seasonId}
                    pool={pool}
                    run={data.image_updates[pool]!}
                    channelName={
                      config?.channel_name
                        ? `#${config.channel_name}`
                        : "the reviewed channel"
                    }
                    allowed={canSend}
                    disabled={busy || automaticBusy}
                    onUpdated={() => reload()}
                  />
                )}
                {canSend &&
                  status.action &&
                  !status.action.startsWith("Post ") && (
                    <Button
                      variant="primary"
                      disabled={
                        busy ||
                        automaticBusy ||
                        !jobs.length ||
                        jobs.some((j) => !j.channel)
                      }
                      onClick={() =>
                        open(
                          jobs,
                          imageConfirm(jobs, config?.channel_name || ""),
                        )
                      }
                    >
                      {status.action}
                    </Button>
                  )}
                <details open={recoveryPool === pool || undefined}>
                  <summary>Clans · {rows.length}</summary>
                  <ul className="image-clan-list">
                    {rows.map((clan) => {
                      const post = data.posts.find(
                        (p) => p.pool === pool && p.clan_tag === clan.tag,
                      );
                      const uncertain = post?.status === "uncertain";
                      const removed = clan.pages === 0;
                      const dismiss =
                        uncertain && post.operation === "post" && removed;
                      const recoveryOperation = dismiss
                        ? "dismiss"
                        : post?.operation === "update" && removed
                          ? "drop"
                          : post?.operation === "drop" && !removed
                            ? "update"
                            : post?.operation;
                      return (
                        <li key={clan.tag}>
                          <strong>{clan.name}</strong>
                          <span>{imageRowStatus(post?.status)}</span>
                          {post?.error && <p>{post.error}</p>}
                          {dismiss && (
                            <p>
                              Check Discord for {clan.name}'s post. It's no
                              longer in the roster.
                            </p>
                          )}
                          {post?.message_id && (
                            <a
                              target="_blank"
                              rel="noopener noreferrer"
                              className="target-44"
                              href={`https://discord.com/channels/${DISCORD_GUILD_ID}/${post.channel_id}/${post.message_id}`}
                            >
                              View in Discord{" "}
                              <ArrowUpRight size={16} aria-hidden="true" />
                            </a>
                          )}
                          {canSend &&
                            post?.status === "failed" &&
                            post.error === "Message was deleted in Discord" &&
                            clan.pages > 0 && (
                              <Button
                                disabled={
                                  busy || automaticBusy || !post.channel_id
                                }
                                onClick={() =>
                                  open(
                                    [
                                      {
                                        clan,
                                        operation: "post",
                                        channel: post.channel_id,
                                        version: data.published!.version,
                                      },
                                    ],
                                    imageConfirm(
                                      [
                                        {
                                          clan,
                                          operation: "post",
                                          channel: post.channel_id,
                                          version: data.published!.version,
                                        },
                                      ],
                                      config?.channel_name || "Unknown channel",
                                    ),
                                  )
                                }
                              >
                                Post again
                              </Button>
                            )}
                          {canSend && uncertain && (
                            <Button
                              disabled={busy || automaticBusy}
                              onClick={() =>
                                open(
                                  [
                                    {
                                      clan,
                                      operation: recoveryOperation!,
                                      channel: post.channel_id,
                                      version: data.published!.version,
                                      confirmDuplicate:
                                        recoveryOperation === "post",
                                    },
                                  ],
                                  dismiss
                                    ? `Mark the post for ${clan.name} as checked? This removes the warning on the dashboard. It does not change anything in Discord.`
                                    : recoveryOperation === "drop" &&
                                        post.operation === "update"
                                      ? `Edit the existing message to say ${clan.name} is no longer hosting? This will not create a new message.`
                                      : post.operation === "post"
                                        ? "This can create a duplicate message if the first one did post."
                                        : `Retry the edit on the same message with version ${data.published!.version}? This will not create a new message.`,
                                )
                              }
                            >
                              {dismiss
                                ? "Mark as checked"
                                : recoveryOperation === "drop" &&
                                    post.operation === "update"
                                  ? `Mark as no longer hosting · version ${data.published!.version}`
                                  : post.operation === "post"
                                    ? `Post again anyway · version ${data.published!.version}`
                                    : `Retry the edit with version ${data.published!.version}`}
                            </Button>
                          )}
                          {canSend && clan.pages > 0 && (
                            <ImagePreview
                              season={seasonId}
                              version={data.published!.version}
                              clan={clan}
                            />
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </details>
              </section>
            );
          })}
          {testsTarget
            ? createPortal(renderTests(), testsTarget)
            : embeddedTests
              ? null
              : renderTests()}
        </>
      )}
      {result && canSend && (
        <ConfirmDialog
          heading={
            result.status === "complete"
              ? "Done"
              : result.status === "stopped"
                ? "Posting stopped"
                : "Posting images"
          }
          text={
            result.status === "complete"
              ? `${result.test ? "TEST posted" : "Images updated"} · ${result.count} clan messages in #${result.channel} · no pings`
              : result.status === "stopped"
                ? `Stopped after ${result.count} of ${result.total} clan messages. ${error}`
                : progress || "Preparing images…"
          }
          confirmLabel="Close"
          hideCancel
          onCancel={() => {
            setResult(null);
          }}
          onConfirm={() => {
            setProgress(
              result.status === "complete"
                ? "Done · image posting complete"
                : "Check image status before continuing.",
            );
            setResult(null);
          }}
        >
          {result.url &&
            /^https:\/\/discord\.com\/channels\/\d+\/\d+\/\d+$/.test(
              result.url,
            ) && (
              <a
                className="announcement-result-link"
                href={result.url}
                target="_blank"
                rel="noreferrer"
              >
                Open in Discord
              </a>
            )}
        </ConfirmDialog>
      )}
      {confirm && (
        <ConfirmDialog
          heading="Post roster images"
          text={confirm.text}
          confirmLabel="Confirm"
          disabled={busy || automaticBusy}
          onCancel={() => setConfirm(null)}
          onConfirm={() => void start()}
        >
          <ul>
            {confirm.jobs.map((j) => (
              <li key={`${j.clan.pool}:${j.clan.tag}`}>
                {j.clan.name} · #
                {channels.find((c) => c.id === j.channel)?.name ||
                  "Unknown channel"}
              </li>
            ))}
          </ul>
        </ConfirmDialog>
      )}
    </section>
  );
}
function ImagePages({
  season,
  version,
  clan,
}: {
  season: string;
  version: number;
  clan: { name: string; tag: string; pages: number; count: number };
}) {
  return (
    <>
      {Array.from({ length: clan.pages }, (_, i) => {
        const src = `/api/cwl/seasons/${season}/roster-images/${encodeURIComponent(clan.tag)}.png?version=${version}&page=${i + 1}`;
        return (
          <div key={i}>
            <img
              loading={i === 0 ? "eager" : "lazy"}
              {...rosterImageDimensions(clan.count, i)}
              src={src}
              alt={`${clan.name} roster page ${i + 1}`}
            />
            <a href={src} download>
              Download page {i + 1}
            </a>
          </div>
        );
      })}
    </>
  );
}

function ImagePreview(props: Parameters<typeof ImagePages>[0]) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Preview + Download</summary>
      {open && <ImagePages {...props} />}
    </details>
  );
}
