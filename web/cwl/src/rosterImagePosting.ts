import { DISCORD_GUILD_ID } from "./discordGuild";
import { ApiError, api, type Pool } from "./api";
import { publicationDate } from "./publicationStatus";
export type ImageUpdate = {
  state: "queued" | "running" | "stopped" | "uncertain" | "complete";
  target_version: number;
  step: number;
  total: number;
  current_clan: string | null;
  closing_recovery_required?: boolean;
  recovery_revision?: string | null;
  error: string | null;
};
export const imageUpdateActive = (run?: ImageUpdate | null) =>
  !!run && ["queued", "running"].includes(run.state);
export function imageUpdateStatus(run: ImageUpdate): string {
  if (imageUpdateActive(run))
    return `Updating images for version ${run.target_version} · ${run.step} of ${run.total}`;
  if (run.state === "stopped")
    return `Stopped at ${run.current_clan || "clan images"}: ${run.error || "Could not finish updating images."}`;
  if (run.state === "uncertain")
    return `Check Discord: ${run.current_clan || "clan images"} may have posted`;
  return run.state === "complete"
    ? `Discord shows version ${run.target_version}`
    : "Image update status unavailable";
}
export type ImageClan = {
  tag: string;
  name: string;
  pool: Pool;
  count: number;
  pages: number;
};
export type ImagePost = {
  clan_tag: string;
  clan_name?: string;
  pool: Pool;
  channel_id: string;
  message_id: string | null;
  status:
    "sending" | "posted" | "failed" | "uncertain" | "dropped" | "dismissed";
  posted_version: number | null;
  target_version?: number;
  posted_at: string | null;
  error?: string;
  operation: "post" | "update" | "drop";
};
export type ImageData = {
  image_updates?: Partial<Record<Pool, ImageUpdate | null>>;
  closings?: Partial<Record<Pool, { sequence_id: string; message_id: string }>>;
  destinations?: Partial<
    Record<Pool, { channel_id: string | null; reason?: string }>
  >;
  posts: ImagePost[];
  clans: ImageClan[];
  published: { version: number; published_at: string } | null;
  last_publication: {
    version: number;
    published_at: string;
    withdrawn_at?: string | null;
    joining_instructions?: string;
  } | null;
};

export function imageRowStatus(status?: ImagePost["status"]): string {
  const labels = {
    posted: "Posted",
    dropped: "No longer hosting",
    failed: "Failed",
    uncertain: "Needs checking",
    sending: "Posting…",
    dismissed: "Checked",
  };
  return status ? labels[status] : "Not posted";
}
export type ImageChannel = {
  pool: Pool;
  channel_id: string;
  channel_name: string;
};
export type ImageJob = {
  clan: ImageClan;
  operation: "post" | "update" | "drop" | "test" | "dismiss";
  channel: string;
  version: number;
  confirmDuplicate?: boolean;
};
export function imageJobs(
  data: ImageData,
  pool: Pool,
  channel: string,
  failedOnly = false,
): ImageJob[] {
  if (!data.published) return [];
  const version = data.published.version;
  const clans = data.clans.filter((c) => c.pool === pool);
  const jobs: ImageJob[] = [];
  for (const clan of clans) {
    const old = data.posts.find(
      (p) => p.pool === pool && p.clan_tag === clan.tag,
    );
    if (
      old?.status === "uncertain" ||
      (old?.status === "posted" && old.posted_version === version)
    )
      continue;
    if (failedOnly && old?.status !== "failed") continue;
    const operation =
      old?.message_id && old.error !== "Message was deleted in Discord"
        ? "update"
        : "post";
    jobs.push({
      clan,
      operation,
      channel:
        operation === "update" || old?.status === "failed"
          ? old!.channel_id
          : channel,
      version,
    });
  }
  for (const old of data.posts.filter(
    (p) => p.pool === pool && !clans.some((c) => c.tag === p.clan_tag),
  )) {
    if (
      !old.message_id ||
      old.status === "dropped" ||
      old.status === "uncertain" ||
      (failedOnly && old.status !== "failed")
    )
      continue;
    jobs.push({
      clan: { tag: old.clan_tag, name: old.clan_tag, pool, count: 0, pages: 0 },
      operation: "drop",
      channel: old.channel_id,
      version,
    });
  }
  return jobs;
}
export function imagePoolStatus(
  data: ImageData,
  pool: Pool,
): {
  label: string;
  action: "" | "Retry failed" | "Resume" | "Post Main" | "Post Lazy";
  failedOnly: boolean;
} {
  const run = data.image_updates?.[pool];
  if (run)
    return { label: imageUpdateStatus(run), action: "", failedOnly: false };
  const clans = data.clans.filter((c) => c.pool === pool);
  const posts = data.posts.filter((p) => p.pool === pool);
  const failed = posts.filter((p) => p.status === "failed").length;
  const uncertain = posts.filter((p) => p.status === "uncertain").length;
  if (uncertain) {
    const remaining = imagePoolStatus(
      {
        ...data,
        posts: data.posts.filter(
          (p) => p.pool !== pool || p.status !== "uncertain",
        ),
      },
      pool,
    );
    return {
      ...remaining,
      label: `${uncertain} needs checking · ${remaining.label}`,
    };
  }
  if (failed)
    return {
      label: `${failed} failed to post`,
      action: "Retry failed",
      failedOnly: true,
    };
  const outdated = posts.filter(
    (p) =>
      p.status === "posted" && p.posted_version !== data.published?.version,
  ).length;
  if (outdated)
    return {
      label: `Version ${data.published?.version} published · ${outdated} images show an older version`,
      action: "",
      failedOnly: false,
    };
  const done = posts.filter(
    (p) =>
      p.status === "posted" &&
      p.posted_version === data.published?.version &&
      clans.some((c) => c.tag === p.clan_tag),
  );
  if (done.length && done.length === clans.length) {
    const date = done
      .map((p) => p.posted_at || "")
      .sort()
      .at(-1)!;
    return {
      label: `Posted ${date ? publicationDate(date.endsWith("Z") ? date : date.replace(" ", "T") + "Z") : ""} for version ${data.published?.version} · ${done.length} clans`,
      action: "",
      failedOnly: false,
    };
  }
  if (done.length)
    return {
      label: `${done.length} of ${clans.length} posted · Resume`,
      action: "Resume",
      failedOnly: false,
    };
  return {
    label: "Not posted yet",
    action: `Post ${pool === "main" ? "Main" : "Lazy"}`,
    failedOnly: false,
  };
}
export function imageConfirm(jobs: ImageJob[], channelName: string) {
  const updates = jobs.filter((j) => j.operation === "update").length,
    drops = jobs.filter((j) => j.operation === "drop").length;
  if (updates || drops)
    return `Update ${updates} posted messages to version ${jobs[0]?.version}, post ${jobs.filter((j) => j.operation === "post").length} new clan, and mark ${drops} clan as no longer hosting?`;
  return `Post ${jobs.length} clans to #${channelName}? No pings.`;
}
export function imageRequestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}
export async function runImageJobs(
  season: string,
  jobs: ImageJob[],
  options: {
    active: () => boolean;
    progress: (text: string) => void;
    completed: () => Promise<void>;
    delivered?: (url: string | null) => void;
    send?: typeof api;
    wait?: (ms: number) => Promise<void>;
  },
) {
  const send = options.send || api,
    wait =
      options.wait ||
      ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  for (let i = 0; i < jobs.length && options.active(); i++) {
    const job = jobs[i];
    const verb = job.operation === "dismiss" ? "Checking" : "Posting";
    options.progress(`${verb} ${i + 1} of ${jobs.length}… ${job.clan.name}`);
    while (options.active()) {
      try {
        const test = job.operation === "test";
        const result = await send<{
          url?: string;
          message_url?: string;
          post?: { channel_id?: string; message_id?: string };
        }>(
          `/seasons/${encodeURIComponent(season)}/${test ? "roster-images" : "roster-image-posts"}/${encodeURIComponent(job.clan.tag)}${test ? "/test" : job.operation === "post" ? "" : "/" + job.operation}`,
          "POST",
          test
            ? {
                version: job.version,
                channel_id: job.channel,
                request_id: imageRequestId(),
              }
            : {
                pool: job.clan.pool,
                version: job.version,
                request_id: imageRequestId(),
                ...(job.operation === "post" && job.confirmDuplicate
                  ? { confirm_duplicate: true }
                  : {}),
              },
        );
        if (options.active()) {
          const post = result?.post;
          const url =
            post?.channel_id &&
            post?.message_id &&
            /^\d+$/.test(post.channel_id) &&
            /^\d+$/.test(post.message_id)
              ? `https://discord.com/channels/${DISCORD_GUILD_ID}/${post.channel_id}/${post.message_id}`
              : null;
          options.delivered?.(result?.url || result?.message_url || url);
          options.progress(
            `${verb} ${i + 1} of ${jobs.length}… ✓ ${job.clan.name}`,
          );
          await options.completed();
        }
        break;
      } catch (error) {
        if (
          error instanceof ApiError &&
          error.status === 429 &&
          error.retryAfter !== undefined
        ) {
          options.progress(
            `Discord is slow · wait ${error.retryAfter} seconds`,
          );
          await wait(error.retryAfter * 1000);
          continue;
        }
        throw new Error(
          `${job.clan.name}: ${error instanceof Error ? error.message : "Could not confirm delivery. Check Discord."}`,
        );
      }
    }
  }
}
