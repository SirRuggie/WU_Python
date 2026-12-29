import { expect, it } from "vitest";
import {
  capacityState,
  poolChangeReason,
  rangeImpact,
  settingsWeight,
  weightKeystroke,
  clanRulesDraft,
  validateClanRules,
  sameClanRulesDraft,
} from "./clanSettingsModel";
import { comparisonWeightRange } from "./comparePresentation";
import type { RosterAccount } from "./roster";
it("accepts only digits and a single decimal point, with exact 0.001k precision", () => {
  for (const value of ["1e3", "-1", "+1", "1.2.3", " "])
    expect(weightKeystroke(value)).toBe(false);
  for (const value of ["", "1", "1.", ".5", "174.001"])
    expect(weightKeystroke(value)).toBe(true);
  expect(settingsWeight("174.001")).toEqual({ value: 174001, error: "" });
  expect(settingsWeight("1.0001").error).not.toBe("");
  expect(settingsWeight("1000000.001").error).not.toBe("");
  expect(settingsWeight("0").error).toBe(
    "Enter a weight above 0, or leave blank for no limit.",
  );
  expect(settingsWeight("")).toEqual({ value: null, error: "" });
});
it("shares all four Compare range wordings and capacity states", () => {
  expect(
    comparisonWeightRange({ min_weight: 150000, max_weight: 170000 }),
  ).toBe("150k–170k");
  expect(comparisonWeightRange({ min_weight: 150000, max_weight: null })).toBe(
    "150k+",
  );
  expect(comparisonWeightRange({ min_weight: null, max_weight: 170000 })).toBe(
    "up to 170k",
  );
  expect(
    comparisonWeightRange({ min_weight: null, max_weight: null }) ||
      "Any weight",
  ).toBe("Any weight");
  expect(capacityState(16, 15)).toBe("over");
  expect(capacityState(15, 15)).toBe("full");
  expect(capacityState(14, 15)).toBe("room");
  expect(capacityState(14, null)).toBe("room");
});
it("counts only assigned, known weights outside inclusive min and max", () => {
  const accounts = [149999, 150000, 169999, 170000, 170001, null].map(
    (effective_weight, index) => ({
      tag: String(index),
      assigned_clan_tag: "A",
      effective_weight,
    }),
  ) as RosterAccount[];
  accounts.push({
    tag: "other",
    assigned_clan_tag: "B",
    effective_weight: 190000,
  } as RosterAccount);
  expect(rangeImpact(accounts, "A", 150000, 170000).map((a) => a.tag)).toEqual([
    "0",
    "4",
  ]);
  expect(rangeImpact(accounts, "A", null, null)).toEqual([]);
});

it("pool-change guidance uses singular assigned-player wording", () => {
  expect(
    poolChangeReason(
      {
        pool: "main",
        assigned_count: 1,
      } as import("./roster").RosterClan,
      "lazy",
    ),
  ).toBe(
    "Cannot move to Lazy CWL: 1 player is assigned here. Assign them elsewhere first.",
  );
});

it("shares Full weight syntax and exact precision without applying Loot conversion", () => {
  for (const text of ["155", "155k", "155K", "155000", "155,000"])
    expect(settingsWeight(text)).toEqual({ value: 155000, error: "" });
  expect(settingsWeight(".5")).toEqual({ value: 500, error: "" });
  expect(settingsWeight("1.")).toEqual({ value: 1000, error: "" });
  expect(settingsWeight("1.001k")).toEqual({ value: 1001, error: "" });
  expect(settingsWeight("1000")).toEqual({ value: 1000, error: "" });
  expect(settingsWeight("1000000k")).toEqual({ value: 1000000000, error: "" });
  for (const text of [
    "1e3",
    "-1",
    "0k",
    "1,55",
    "155000.1",
    "1.0001k",
    "1000001k",
    "NaN",
    "Infinity",
  ])
    expect(settingsWeight(text).error, text).not.toBe("");
});

it("round-trips saved large limits and keeps range ordering validation", () => {
  const draft = clanRulesDraft({
    pool: "main",
    capacity: 15,
    min_weight: 1000000,
    max_weight: 1000000000,
  } as import("./roster").RosterClan);
  expect(settingsWeight(draft.min).value).toBe(1000000);
  expect(settingsWeight(draft.max).value).toBe(1000000000);
  expect(
    validateClanRules({ ...draft, min: "155000", max: "155k" }).rangeError,
  ).toContain("maximum weight must be more");
  expect(validateClanRules({ ...draft, min: "", max: "" }).invalid).toBe(false);
});

it("compares saved and typed rules by exact weight while preserving invalid draft distinctions", () => {
  const saved = { pool: "main", capacity: "15", min: "155k", max: "174.001k" };
  for (const min of ["155", "155k", "155000", "155,000"])
    expect(sameClanRulesDraft(saved, { ...saved, min })).toBe(true);
  for (const min of ["154k", "", "1e3", "0k", "155000.1", "155.0001k"])
    expect(sameClanRulesDraft(saved, { ...saved, min })).toBe(false);
  expect(
    sameClanRulesDraft({ ...saved, min: "bad" }, { ...saved, min: "bad" }),
  ).toBe(true);
  expect(
    sameClanRulesDraft({ ...saved, min: "bad" }, { ...saved, min: "" }),
  ).toBe(false);
  expect(sameClanRulesDraft(saved, { ...saved, pool: "lazy" })).toBe(false);
  expect(sameClanRulesDraft(saved, { ...saved, capacity: "30" })).toBe(false);
});
