import { describe, expect, it } from "vitest";
import { readinessAccounts } from "./readiness";
import type { RosterAccount, RosterClan } from "./roster";
const accounts = [
  { tag: "#A", assigned_clan_tag: "#CLAN", effective_weight: 100 },
  { tag: "#B", assigned_clan_tag: "#CLAN", effective_weight: null },
  { tag: "#C", assigned_clan_tag: null, effective_weight: 0 },
] as RosterAccount[];
const clans = [
  { tag: "#CLAN", effective_capacity: 1, assigned_count: 0 },
] as RosterClan[];
describe("roster readiness", () => {
  it("uses effective weight and keeps zero distinct from missing", () => {
    expect(
      readinessAccounts(accounts, clans, "missing_weight").map((a) => a.tag),
    ).toEqual(["#B"]);
    expect(
      readinessAccounts(accounts, clans, "unassigned").map((a) => a.tag),
    ).toEqual(["#C"]);
  });
  it("counts current placements across both pools instead of trusting cached counts", () => {
    expect(
      readinessAccounts(accounts, clans, "over_capacity").map((a) => a.tag),
    ).toEqual(["#A", "#B"]);
    expect(
      readinessAccounts(
        accounts,
        [{ ...clans[0], effective_capacity: 2 }],
        "over_capacity",
      ),
    ).toEqual([]);
    expect(
      readinessAccounts(accounts.slice(1), clans, "over_capacity"),
    ).toEqual([]);
  });
});

it("finds occupied under-size clans using filler seats and skips empty clans", () => {
  const underClans = [
    { ...clans[0], pool: "main", capacity: 3, effective_capacity: 3 },
    { tag: "#EMPTY", pool: "main", capacity: 15, effective_capacity: 15 },
  ] as RosterClan[];
  const withFiller = [{ ...accounts[0], roster_filler: true }, accounts[1]];
  expect(
    readinessAccounts(withFiller, underClans, "under_capacity").map(
      (a) => a.tag,
    ),
  ).toEqual(["#A", "#B"]);
  expect(
    readinessAccounts(
      withFiller,
      [{ ...clans[0], pool: "main", capacity: 2, effective_capacity: 2 }],
      "under_capacity",
    ),
  ).toEqual([]);
});
