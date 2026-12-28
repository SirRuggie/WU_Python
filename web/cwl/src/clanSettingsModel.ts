import { rosterCapacity } from "./rosterCapacity";
import { outsideComparisonRange } from "./comparePresentation";
import type { Pool } from "./api";
import { weightInputText, type RosterAccount, type RosterClan } from "./roster";

export type ClanRules = {
  pool: Pool;
  capacity: number;
  min_weight: number | null;
  max_weight: number | null;
};

export function settingsClans(clans: RosterClan[], pool: Pool) {
  return clans.filter(
    (clan) =>
      !clan.archived && !clan.awaiting && (!clan.pool || clan.pool === pool),
  );
}

export function assignedPlayersReason(count: number) {
  return `${count} ${count === 1 ? "player is" : "players are"} assigned here. Assign them elsewhere first.`;
}

export function poolChangeReason(clan: RosterClan, pool: Pool) {
  return clan.pool && clan.pool !== pool && clan.assigned_count > 0
    ? `Cannot move to ${pool === "main" ? "Main" : "Lazy"} CWL: ${assignedPlayersReason(clan.assigned_count)}`
    : "";
}

export function weightKeystroke(value: string) {
  return /^\d*(?:\.\d*)?$/.test(value);
}

export function settingsWeight(value: string): {
  value: number | null;
  error: string;
} {
  if (value === "") return { value: null, error: "" };
  if (!weightKeystroke(value) || !/\d/.test(value))
    return {
      value: null,
      error: "Enter a weight using digits and one decimal point.",
    };
  if (Number(value) === 0)
    return {
      value: null,
      error: "Enter a weight above 0, or leave blank for no limit.",
    };
  const [whole, fraction = ""] = value.split(".");
  const weight = Number(whole || "0") * 1000 + Number(fraction.padEnd(3, "0"));
  if (
    fraction.length > 3 ||
    !Number.isSafeInteger(weight) ||
    weight > 1_000_000_000
  )
    return {
      value: null,
      error:
        "Use up to 3 decimal places and a weight no greater than 1000000k.",
    };
  return { value: weight, error: "" };
}

export function capacityState(
  count: number,
  capacity: number | null,
  fillers = 0,
) {
  return rosterCapacity(count, fillers, capacity).state;
}

export function rangeImpact(
  accounts: RosterAccount[],
  tag: string,
  min: number | null,
  max: number | null,
) {
  return accounts.filter(
    (account) =>
      account.assigned_clan_tag === tag &&
      outsideComparisonRange(account.effective_weight, {
        min_weight: min,
        max_weight: max,
      }),
  );
}

export type ClanRulesDraft = {
  pool: string;
  capacity: string;
  min: string;
  max: string;
};

export function hasClanRules(clan: RosterClan) {
  return (
    clan.pool !== null ||
    clan.capacity !== null ||
    clan.min_weight !== null ||
    clan.max_weight !== null
  );
}

export function clanRulesDraft(
  clan: RosterClan,
  defaultPool: Pool | "" = "",
): ClanRulesDraft {
  return {
    pool: clan.pool || (hasClanRules(clan) ? "" : defaultPool),
    capacity: clan.capacity === null ? "" : String(clan.capacity),
    min: weightInputText(clan.min_weight),
    max: weightInputText(clan.max_weight),
  };
}

export function validateClanRules(draft: ClanRulesDraft) {
  const min = settingsWeight(draft.min);
  const max = settingsWeight(draft.max);
  const rangeError =
    !min.error &&
    !max.error &&
    min.value !== null &&
    max.value !== null &&
    min.value >= max.value
      ? "The maximum weight must be more than the minimum weight."
      : "";
  const invalid =
    !!(min.error || max.error || rangeError) ||
    !["main", "lazy"].includes(draft.pool) ||
    !["15", "30"].includes(draft.capacity);
  return { min, max, rangeError, invalid };
}
