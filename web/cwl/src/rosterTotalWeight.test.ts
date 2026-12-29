import { describe, expect, it } from "vitest";
import { averageRosterWeight } from "./rosterTotalWeight";
import { buildRosterClanChipSummaries } from "./RosterClanChips";
import { clanSummary } from "./compare";
import type { RosterAccount, RosterClan } from "./roster";

const clan = {
  tag: "#CLAN",
  name: "Clan",
  pool: "main",
  capacity: 30,
} as RosterClan;
const account = (weight: number | null, filler = false) =>
  ({
    tag: `#${weight}${filler}`,
    assigned_clan_tag: clan.tag,
    effective_weight: weight,
    roster_filler: filler,
  }) as RosterAccount;

describe("shared clan average weight", () => {
  it.each([
    ["all known", [account(170000), account(180000)], "Avg 175k"],
    ["some missing", [account(170000), account(null)], "Avg 170k"],
    ["none known", [account(null)], null],
    ["no accounts", [], null],
    ["round down", [account(152450)], "Avg 152k"],
    ["round half up", [account(152500)], "Avg 153k"],
    ["unrounded sum", [account(152490), account(152490)], "Avg 152k"],
    ["known filler", [account(170000), account(180000, true)], "Avg 175k"],
    ["known zero", [account(0), account(null)], "Avg 0k"],
    [
      "malformed weight",
      [account(Number.NaN), account(Infinity), account(170000)],
      "Avg 170k",
    ],
  ] as const)(
    "%s uses the same assigned accounts in Build and Compare",
    (_name, rows, expected) => {
      const accounts = [
        ...rows,
        { ...account(900000), assigned_clan_tag: "#OTHER" },
      ];
      const before = structuredClone(accounts);
      const build = buildRosterClanChipSummaries(accounts, [clan], "main")[0];
      const compare = clanSummary(accounts, clan.tag);
      expect(
        averageRosterWeight(build.totalWeight, build.knownWeightCount),
      ).toBe(expected);
      expect(
        averageRosterWeight(compare.totalWeight, compare.knownWeights),
      ).toBe(expected);
      expect(accounts).toEqual(before);
    },
  );
  it("does not manufacture an average from a missing total or denominator", () => {
    expect(averageRosterWeight(null, 2)).toBeNull();
    expect(averageRosterWeight(100000, 0)).toBeNull();
    expect(averageRosterWeight(100000, Number.NaN)).toBeNull();
  });
});
