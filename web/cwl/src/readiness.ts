import type { RosterAccount, RosterClan } from "./roster";
import { clanCapacity } from "./rosterCapacity";
export type ReadinessFilter =
  | "all"
  | "unassigned"
  | "missing_weight"
  | "over_capacity"
  | "under_capacity";
export function readinessAccounts(
  accounts: RosterAccount[],
  clans: RosterClan[],
  filter: ReadinessFilter,
) {
  const over = new Set(
    clans
      .filter(
        (c) =>
          clanCapacity(
            accounts,
            c.tag,
            c.capacity === null ? null : c.effective_capacity,
          ).over,
      )
      .map((c) => c.tag),
  );
  const under = new Set(
    clans
      .filter((clan) => {
        if (!clan.pool || clan.capacity == null) return false;
        const count = clanCapacity(accounts, clan.tag, clan.capacity).count;
        return count > 0 && count < clan.capacity;
      })
      .map((clan) => clan.tag),
  );
  return accounts.filter(
    (a) =>
      filter === "all" ||
      (filter === "unassigned"
        ? !a.assigned_clan_tag
        : filter === "missing_weight"
          ? a.effective_weight == null
          : !!a.assigned_clan_tag &&
            (filter === "under_capacity" ? under : over).has(
              a.assigned_clan_tag,
            )),
  );
}
