import { expect, it } from "vitest";
import {
  assignmentOptions,
  mergeRosterMetadata,
  rosterEligibilityUnavailable,
  type RosterClan,
} from "./roster";
import { buildRosterClanChipSummaries } from "./RosterClanChips";
import { settingsClans } from "./clanSettingsModel";
const active: RosterClan = {
  tag: "#A",
  name: "Active",
  archived: false,
  pool: "main",
  capacity: 15,
  effective_capacity: 15,
  min_weight: null,
  max_weight: null,
  assigned_count: 2,
};
it("keeps Awaiting hosts and assignment counts in snapshots while omitting new destinations", () => {
  const awaiting = { ...active, tag: "#B", awaiting: true, assigned_count: 3 };
  const clans = [active, awaiting];
  expect(assignmentOptions(clans).map((c) => c.tag)).toEqual(["#A"]);
  expect(settingsClans(clans, "main").map((c) => c.tag)).toEqual(["#A"]);
  expect(
    buildRosterClanChipSummaries([], clans, "all").map((row) => row.clan.tag),
  ).toEqual(["#A"]);
  expect(clans[1].assigned_count).toBe(3);
  expect(clans).toHaveLength(2);
});

it("blocks new destinations during eligibility failure and clears the guard only with a current snapshot", () => {
  const known = { revision: 4, accounts: [], clans: [active], undo: null };
  const unknown = {
    ...known,
    clan_eligibility_unavailable: true,
    clans: [{ ...active, eligibility_unavailable: true }],
  };
  expect(assignmentOptions(unknown.clans)).toEqual([]);
  expect(assignmentOptions(known.clans, undefined, true)).toEqual([]);
  const updated = mergeRosterMetadata(known, unknown);
  expect(rosterEligibilityUnavailable(updated)).toBe(true);
  expect(updated.clans[0].eligibility_unavailable).toBe(true);
  expect(
    rosterEligibilityUnavailable(mergeRosterMetadata(updated, known)),
  ).toBe(false);
  expect(
    rosterEligibilityUnavailable(
      mergeRosterMetadata(known, { ...unknown, revision: 5 }),
    ),
  ).toBe(true);
  expect(updated.accounts).toEqual(known.accounts);
});
