import type { RosterAccount, RosterClan } from "./roster";

/** Only active hosting clans with actual placements need setup this month. */
export function clansNeedingSetup(
  accounts: RosterAccount[],
  clans: RosterClan[],
): RosterClan[] {
  const assigned = new Set(
    accounts.map((account) => account.assigned_clan_tag),
  );
  return clans.filter(
    (clan) =>
      clan.capacity === null &&
      !clan.archived &&
      !clan.awaiting &&
      !!clan.pool &&
      assigned.has(clan.tag),
  );
}
