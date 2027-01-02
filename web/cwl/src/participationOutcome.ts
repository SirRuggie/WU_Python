import { formatDateTime, formatTime } from "./format";
import { countLabel } from "./countLabel";
import { lazyQualifies } from "./lazyRule";
import type { Pool } from "./api";
import type { StatusTone } from "./rosterUi/primitives";

export type MainRuleIssue = { code: string; message: string };
export type MainOutcome = {
  state: "in_progress" | "meets_rule" | "does_not_meet_rule" | "missing";
  failures: MainRuleIssue[];
  reasons: MainRuleIssue[];
  completed_wars: number;
  total_wars: number;
  progress_label: string;
};

/** One CWL participation outcome, shared by Results and Bonus medals. */
export type ParticipationOutcome =
  | "in_progress"
  | "main_failed"
  | "main_missing"
  | "meets"
  | "below"
  | "partial"
  | "not_checked"
  | "did_not_join"
  | "filler"
  | "not_assigned";
export type OutcomeFilter = "all" | ParticipationOutcome;

type OutcomeAccount = {
  pool: Pool;
  /** UI-only season context for the Jan 2027 result contract. */
  outcome_cycle?: string | null;
  main_outcome?: MainOutcome;
  attacks: number | null;
  stars: number | null;
  source_complete?: boolean;
  assigned_clan_tag?: string | null;
  did_not_join?: boolean;
  roster_filler?: boolean;
};

export const outcomeLabels: Record<ParticipationOutcome, string> = {
  in_progress: "In progress",
  main_failed: "Does not meet Main rules",
  main_missing: "Results missing",
  meets: "Meets rule",
  below: "Below rule",
  partial: "Partial results",
  not_checked: "Not checked",
  did_not_join: "Did not join",
  filler: "Filler",
  not_assigned: "Not assigned",
};

/** Filter order; the last three show only when an account has them. */
export const outcomeOrder = [
  "in_progress",
  "main_failed",
  "main_missing",
  "meets",
  "below",
  "partial",
  "not_checked",
  "did_not_join",
  "filler",
  "not_assigned",
] as const;

const tones: Record<ParticipationOutcome, StatusTone> = {
  in_progress: "warning",
  main_failed: "danger",
  main_missing: "warning",
  meets: "success",
  below: "danger",
  partial: "warning",
  not_checked: "warning",
  did_not_join: "danger",
  filler: "neutral",
  not_assigned: "neutral",
};

/**
 * Lazy: the shared lazyRule threshold. Main: the saved minimum
 * attacks; with no saved minimum there is no outcome. Nothing captured is Not
 * checked (a bonus review reason can cover it); some numbers without complete
 * results are Partial results (a reason cannot cover them). An assigned
 * account missing from a finished CWL is Did not join. An unassigned account
 * is Filler when staff marked it, otherwise Not assigned.
 */
export function participationOutcome(
  account: OutcomeAccount,
  mainMinimum: number | null | undefined,
  cycle?: string | null,
): ParticipationOutcome | null {
  if (account.did_not_join === true) return "did_not_join";
  if (account.pool === "main" && account.main_outcome) {
    return {
      in_progress: "in_progress",
      meets_rule: "meets",
      does_not_meet_rule: "main_failed",
      missing: "main_missing",
    }[account.main_outcome.state] as ParticipationOutcome;
  }
  if (account.assigned_clan_tag === null)
    return account.roster_filler === true ? "filler" : "not_assigned";
  if (account.pool === "main" && (mainMinimum ?? null) === null) return null;
  if (account.attacks === null && account.stars === null) return "not_checked";
  if (account.attacks === null || account.source_complete !== true)
    return "partial";
  if (account.pool === "main")
    return account.attacks >= mainMinimum! ? "meets" : "below";
  if (account.stars === null) return "partial";
  if (
    (cycle ?? account.outcome_cycle ?? "") >= "2027-01" &&
    (!Number.isInteger(account.attacks) ||
      !Number.isInteger(account.stars) ||
      account.attacks < 0 ||
      account.attacks > 7 ||
      account.stars < 0 ||
      account.stars > account.attacks * 3)
  )
    return "partial";
  return lazyQualifies(account.attacks, account.stars) ? "meets" : "below";
}

export function outcomeTone(outcome: ParticipationOutcome): StatusTone {
  return tones[outcome];
}

export function outcomeCounts(
  accounts: OutcomeAccount[],
  mainMinimum: number | null | undefined,
  cycle?: string | null,
): Record<OutcomeFilter, number> {
  const counts = {
    all: accounts.length,
    in_progress: 0,
    main_failed: 0,
    main_missing: 0,
    meets: 0,
    below: 0,
    partial: 0,
    not_checked: 0,
    did_not_join: 0,
    filler: 0,
    not_assigned: 0,
  };
  for (const account of accounts) {
    const outcome = participationOutcome(account, mainMinimum, cycle);
    if (outcome) counts[outcome] += 1;
  }
  return counts;
}

export function matchesOutcome(
  account: OutcomeAccount,
  filter: OutcomeFilter,
  mainMinimum: number | null | undefined,
  cycle?: string | null,
): boolean {
  return (
    filter === "all" ||
    participationOutcome(account, mainMinimum, cycle) === filter
  );
}

export function countText(count: number, one: string, many = `${one}s`) {
  return countLabel(count, one, many);
}

/** The one date format on Results and Bonus medals. */
export function resultDateText(value: string) {
  return formatDateTime(value);
}
export function resultTimeText(value: string) {
  return formatTime(value);
}
