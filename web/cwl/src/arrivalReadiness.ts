import {
  comparisonLocation,
  type ComparisonLocation,
} from "./comparisonLocation";
export type ArrivalAccount = ComparisonLocation & {
  didnt_join?: boolean;
  tag: string;
  assigned_clan_tag: string | null;
  assigned_clan_name?: string | null;
};
export function summarizeArrivalReadiness(
  accounts: readonly ArrivalAccount[],
  options: {
    now: number;
    capacity: number | null;
    fillers?: readonly ArrivalAccount[];
  },
) {
  const assigned = accounts.filter((a) => a.assigned_clan_tag && !a.didnt_join);
  const assignedTags = new Set(accounts.map((a) => a.tag));
  const fillers = [
    ...new Map(
      (options.fillers || [])
        .filter((a) => a.assigned_clan_tag && !assignedTags.has(a.tag))
        .map((a) => [a.tag, a]),
    ).values(),
  ];
  const inClan = (a: ArrivalAccount) =>
    comparisonLocation(
      a,
      a.assigned_clan_tag!,
      options.now,
      a.assigned_clan_name || undefined,
    ).state === "arrived";
  const rosteredArrived = assigned.filter(inClan);
  const arrived = [...rosteredArrived, ...fillers.filter(inClan)];
  const fresh = (a: ArrivalAccount) =>
    options.now - Date.parse(a.current_clan_checked_at || "") <= 300000;
  const rosteredFreshCount = rosteredArrived.filter(fresh).length;
  const freshCount = arrived.filter(fresh).length;
  const rosteredMissingCount = assigned.length - rosteredArrived.length;
  const allRosteredFresh = rosteredFreshCount === assigned.length;
  const capacity =
    options.capacity === 15 || options.capacity === 30
      ? options.capacity
      : null;
  return {
    assignedCount: assigned.length,
    arrivedCount: arrived.length,
    freshCount,
    rosteredMissingCount,
    rosteredFreshCount,
    ready: capacity !== null && allRosteredFresh && freshCount >= capacity,
    refreshToConfirm:
      capacity !== null &&
      rosteredMissingCount === 0 &&
      arrived.length >= capacity &&
      (!allRosteredFresh || freshCount < capacity),
    needed:
      capacity === null
        ? null
        : Math.max(rosteredMissingCount, capacity - arrived.length),
  };
}
