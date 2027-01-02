import type { LazyAnnouncementPost } from "./lazyAnnouncement";
import { api, type Pool } from "./api";
import { countText } from "./participationOutcome";

export type BonusDrawState =
  | "none"
  | "saved"
  | "approved"
  | "sent"
  | "cancelled";
export type BonusClanProgress = {
  results_missing: boolean;
  progress_label: string;
  completed_wars: number;
  total_wars: number;
};
export type BonusStatusClan = {
  tag: string;
  name: string;
  active: boolean;
  candidates: number;
  meets_rule: number | null;
  eligible?: number | null;
  winners?: number;
  progress?: BonusClanProgress | null;
  results_state: "captured" | "partial" | "not_checked";
  allowance_ready: boolean;
  draw_state: BonusDrawState;
  posted_with_all?: boolean;
  shared_post?: LazyAnnouncementPost | null;
};
export type BonusStatus = {
  season_id: number;
  cycle: string | null;
  archived: boolean;
  main_minimum: number | null;
  pools: Record<Pool, BonusStatusClan[]>;
};

/** Light read for the step bar and clan cards. It never waits on Discord or Clash. */
export async function loadBonusStatus(seasonId: string): Promise<BonusStatus> {
  const result = await api<BonusStatus>(
    `/seasons/${encodeURIComponent(seasonId)}/bonus-status`,
  );
  if (
    !result ||
    !Array.isArray(result.pools?.main) ||
    !Array.isArray(result.pools?.lazy)
  )
    throw new Error("Status unavailable");
  return result;
}

export type BonusStatusReader = ((
  seasonId: string,
  force?: boolean,
) => Promise<BonusStatus>) & {
  invalidate?: (seasonId: string) => void;
};

/** Keep status within one mounted, authorized Results page. Writes force a read. */
export function createBonusStatusReader(): BonusStatusReader {
  const reads = new Map<
    string,
    { at: number; value?: BonusStatus; pending?: Promise<BonusStatus> }
  >();
  const read: BonusStatusReader = (seasonId, force = false) => {
    const previous = reads.get(seasonId);
    if (!force && previous) {
      if (previous.pending) return previous.pending;
      if (previous.value && Date.now() - previous.at < 30_000)
        return Promise.resolve(previous.value);
    }
    const entry: {
      at: number;
      value?: BonusStatus;
      pending?: Promise<BonusStatus>;
    } = { at: 0 };
    const pending = loadBonusStatus(seasonId).then(
      (value) => {
        if (reads.get(seasonId) === entry) {
          entry.value = value;
          entry.at = Date.now();
          delete entry.pending;
        }
        return value;
      },
      (cause) => {
        if (reads.get(seasonId) === entry) reads.delete(seasonId);
        throw cause;
      },
    );
    entry.pending = pending;
    reads.set(seasonId, entry);
    return pending;
  };
  read.invalidate = (seasonId) => {
    reads.delete(seasonId);
  };
  return read;
}

export type BonusStep = "results" | "rules" | "draw" | "approve" | "announce";
export const bonusSteps: { id: BonusStep; label: string }[] = [
  { id: "results", label: "Results" },
  { id: "rules", label: "Rules & count" },
  { id: "draw", label: "Draw" },
  { id: "approve", label: "Approve" },
  { id: "announce", label: "Announce & award" },
];
export type BonusStepState = "done" | "current" | "blocked" | "todo";
export type BonusStepView = {
  id: BonusStep;
  label: string;
  state: BonusStepState;
  reason: string;
};
/** The page knows more than the status read: it passes what it computed. */
export type BonusStepInput = {
  done?: Record<BonusStep, boolean>;
  reasons?: Partial<Record<BonusStep, string>>;
};

/** Step states for one hosting clan; the page can override from its full data. */
export function bonusStepStates(
  clan: BonusStatusClan | null | undefined,
  pool: Pool,
  mainMinimum: number | null,
  input: BonusStepInput = {},
): BonusStepView[] {
  const drawn = ["saved", "approved", "sent"].includes(clan?.draw_state || "");
  const done: Record<BonusStep, boolean> = input.done || {
    results: drawn || clan?.results_state === "captured",
    rules:
      drawn ||
      (!!clan?.active &&
        (pool !== "main" || mainMinimum !== null) &&
        !!clan.allowance_ready),
    draw: drawn,
    approve: ["approved", "sent"].includes(clan?.draw_state || ""),
    announce: clan?.draw_state === "sent",
  };
  const fallback: Record<BonusStep, string> = {
    results:
      clan?.results_state === "not_checked" ? "Results not captured" : "",
    rules: !clan?.active
      ? "Inactive host"
      : pool === "main" && mainMinimum === null
        ? "Set the Main minimum"
        : !clan.allowance_ready
          ? "Enter the bonus count"
          : "",
    draw: "",
    approve: "",
    announce: "",
  };
  const known = !!clan || !!input.done;
  const first = known ? bonusSteps.findIndex((step) => !done[step.id]) : -1;
  return bonusSteps.map((step, index) => {
    const reason = input.done
      ? input.reasons?.[step.id] || ""
      : fallback[step.id];
    const state: BonusStepState = !known
      ? "todo"
      : done[step.id]
        ? "done"
        : index === first
          ? reason
            ? "blocked"
            : "current"
          : "todo";
    return {
      ...step,
      state,
      reason: state === "blocked" ? reason : "",
    };
  });
}

/** Card state on Results & bonuses: Draft, Draw saved, Approved, Sent or Inactive. */
export function bonusClanState(clan: BonusStatusClan) {
  if (clan.shared_post?.status === "sending") return "Posting";
  if (clan.shared_post?.status === "uncertain") return "Check Discord";
  if (clan.shared_post?.status === "sent")
    return clan.shared_post.scope === "all"
      ? "Posted with all clans"
      : "Already posted";
  if (clan.posted_with_all && clan.draw_state === "sent")
    return "Posted with all clans";
  if (clan.draw_state === "sent") return "Sent";
  if (clan.draw_state === "approved") return "Approved";
  if (clan.draw_state === "saved") return "Draw saved";
  if (!clan.active) return "Inactive";
  return "Draft";
}

/** Card line: the meet count shows before a draw; a draw replaces it. */
export function bonusClanCardText(clan: BonusStatusClan) {
  if (
    bonusClanState(clan) === (clan.active ? "Draft" : "Inactive") &&
    !["saved", "approved", "sent"].includes(clan.draw_state) &&
    clan.progress?.progress_label
  )
    return clan.progress.results_missing ? "Results missing" : "In progress";
  if (clan.eligible != null && clan.meets_rule !== null)
    return `${clan.eligible} eligible · ${bonusClanState(clan)}`;
  if (["saved", "approved", "sent"].includes(clan.draw_state))
    return bonusClanState(clan);
  const count =
    clan.meets_rule === null
      ? countText(clan.candidates, "candidate")
      : `${clan.meets_rule} of ${clan.candidates} meet`;
  return `${count} · ${bonusClanState(clan)}`;
}
