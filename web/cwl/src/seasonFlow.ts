import { loadLifecycleReadiness } from "./seasonLifecycle";
import { api, ApiError, type Season } from "./api";
import { seasonMonth, seasonMonthLabel } from "./seasonLabels";
export type SeasonState = {
  seasons: Season[];
  member_season: { season_id: number | null; revision: number };
};
export type SignupAction = "open" | "close" | "fix";
export function signupPlan(
  season: Season,
  state: SeasonState,
  action: SignupAction,
) {
  const hidden = state.member_season.season_id !== season.id;
  const fix = action === "fix" && season.signup_open;
  const close = action === "close";
  return {
    show: hidden && !close,
    patch: !fix,
    opened: !close,
    label: close
      ? "Close signups"
      : fix
        ? "Show to members"
        : hidden
          ? "Show and open signups"
          : "Open signups",
    text: close
      ? `Close Main and Lazy signups for ${season.label}? Existing signups will stay saved. The season stays ${hidden ? "hidden from" : "visible to"} members.`
      : fix
        ? `Signups for ${season.label} are open, but members cannot see the season. Show it to members?`
        : hidden
          ? `Members cannot see ${season.label} yet. Show it to members and open signups?`
          : `Open Main and Lazy signups for ${season.label}?`,
  };
}
export async function applySignupPlan(
  season: Season,
  state: SeasonState,
  action: SignupAction,
) {
  const plan = signupPlan(season, state, action);
  let shown = false;
  if (plan.show) {
    await api("/member-season", "PUT", {
      season_id: season.id,
      revision: state.member_season.revision,
    });
    shown = true;
  }
  if (plan.patch) {
    try {
      await api(`/seasons/${season.id}`, "PATCH", {
        signup_open: plan.opened,
        expected_signup_open: !plan.opened,
      });
    } catch (error) {
      if (!(error instanceof ApiError) || error.status <= 0)
        throw new Error(
          plan.opened
            ? "Signups may not have opened. Refreshing to check…"
            : "Signups may not have closed. Refreshing to check…",
        );
      if (shown)
        throw new Error(
          `Shown to members; signups not opened: ${error instanceof Error ? error.message : "Request failed."}`,
        );
      throw error;
    }
  }
}
export function createSeasonConfirmation(label: string, first: boolean) {
  return first
    ? `${label} will start with no hosting clans. Signups start empty.`
    : `${label} will start with the hosting clans and their settings from the previous season. Signups start empty.`;
}
export function createdSeasonMessage(label: string, count: number) {
  return `${label} created with ${count} hosting clans and their settings. Signups start empty.`;
}

/**
 * Create the next month season (if missing), show it to members, optionally
 * open its signups. State is re-read first so a retry skips finished steps; each
 * step runs only after the previous one succeeded.
 */
export async function finishMonth(
  cycle: string,
  openSignups: boolean,
  seen: { season_id: number | null; revision: number },
): Promise<number> {
  const name = seasonMonthLabel({ label: cycle });
  const create = `create ${name}`;
  const show = `show ${name} to members`;
  const open = `open ${name} signups`;
  const lock = "lock the previous month";
  const done: string[] = [];
  let steps = [create, show, ...(openSignups ? [open] : []), lock];
  const stale = new Error("Changed by someone else. Refresh and try again.");
  try {
    let state = await api<SeasonState>("/seasons");
    const old = state.seasons.find((season) => season.id === seen.season_id);
    if (!old)
      throw new Error(
        "Member season unavailable. Refresh before starting next month.",
      );
    if (old.status !== "archived") {
      const readiness = await loadLifecycleReadiness(old.id);
      if (readiness.blockers.length)
        throw new Error(
          `Finish these first: ${readiness.blockers.join(", ")}.`,
        );
    }
    let next = state.seasons.find((item) => seasonMonth(item) === cycle);
    const shown = state.member_season.season_id;
    if (shown !== seen.season_id && shown !== next?.id) throw stale;
    if (next) steps = steps.slice(1);
    else {
      await api("/seasons", "POST", { label: name, signup_open: false });
      done.push(create);
      state = await api<SeasonState>("/seasons");
      next = state.seasons.find((item) => seasonMonth(item) === cycle);
      if (!next) throw new Error("The new season was not found.");
    }
    if (state.member_season.season_id !== next.id)
      await api("/member-season", "PUT", {
        season_id: next.id,
        revision: seen.revision,
      });
    done.push(show);
    if (openSignups && !next.signup_open) {
      await api(`/seasons/${next.id}`, "PATCH", {
        signup_open: true,
        expected_signup_open: false,
      });
    }
    if (openSignups) done.push(open);
    const finalState = await api<SeasonState>("/seasons");
    if (finalState.member_season.season_id !== next.id) throw stale;
    const prior = finalState.seasons.find((season) => season.id === old.id);
    if (!prior) throw stale;
    if (prior.status !== "archived") {
      const readiness = await loadLifecycleReadiness(old.id);
      if (readiness.blockers.length)
        throw new Error(
          `Finish these first: ${readiness.blockers.join(", ")}.`,
        );
      await api(`/seasons/${old.id}`, "PATCH", { status: "archived" });
    }
    done.push(lock);
    return next.id;
  } catch (cause) {
    if (cause === stale && done.length === 0) throw cause;
    const reason = cause instanceof Error ? cause.message : "Request failed.";
    const left = steps.filter((step) => !done.includes(step));
    throw new Error(
      `${reason} Done: ${done.join(", ") || "nothing"}. Not done: ${left.join(", ")}.`,
    );
  }
}
