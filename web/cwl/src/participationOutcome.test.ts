import { describe, expect, it } from "vitest";
import {
  countText,
  matchesOutcome,
  outcomeCounts,
  outcomeLabels,
  outcomeTone,
  participationOutcome,
} from "./participationOutcome";

const lazy = (
  attacks: number | null,
  stars: number | null,
  complete = true,
) => ({
  pool: "lazy" as const,
  attacks,
  stars,
  source_complete: complete,
});
const main = (attacks: number | null, complete = true) => ({
  pool: "main" as const,
  attacks,
  stars: attacks === null ? null : 0,
  source_complete: complete,
});

describe("participation outcome", () => {
  it("applies the Lazy rule: 4 attacks, or 3 attacks and 8 stars", () => {
    expect(participationOutcome(lazy(4, 0), null)).toBe("meets");
    expect(participationOutcome(lazy(7, 21), null)).toBe("meets");
    expect(participationOutcome(lazy(3, 8), null)).toBe("meets");
    expect(participationOutcome(lazy(3, 7), null)).toBe("below");
    expect(participationOutcome(lazy(2, 6), null)).toBe("below");
  });
  it("is Not checked only when nothing was captured", () => {
    expect(participationOutcome(lazy(null, null), null)).toBe("not_checked");
    expect(participationOutcome(lazy(null, null, false), null)).toBe(
      "not_checked",
    );
    expect(participationOutcome(main(null, false), 3)).toBe("not_checked");
  });
  it("is Partial results when some numbers exist but results are incomplete", () => {
    expect(participationOutcome(lazy(5, 12, false), null)).toBe("partial");
    expect(participationOutcome(lazy(3, null), null)).toBe("partial");
    expect(participationOutcome(lazy(null, 4, false), null)).toBe("partial");
    expect(participationOutcome(main(2, false), 3)).toBe("partial");
    expect(outcomeLabels.partial).toBe("Partial results");
    expect(outcomeLabels.not_checked).toBe("Not checked");
  });
  it("shows Did not join, Filler and Not assigned before any rule", () => {
    expect(
      participationOutcome(
        {
          ...lazy(null, null, false),
          assigned_clan_tag: "#PQ",
          did_not_join: true,
        },
        null,
      ),
    ).toBe("did_not_join");
    expect(
      participationOutcome(
        { ...main(null, false), assigned_clan_tag: "#PQ", did_not_join: true },
        null,
      ),
    ).toBe("did_not_join");
    expect(
      participationOutcome(
        {
          ...lazy(null, null, false),
          assigned_clan_tag: null,
          roster_filler: true,
        },
        null,
      ),
    ).toBe("filler");
    expect(
      participationOutcome(
        { ...lazy(null, null, false), assigned_clan_tag: null },
        null,
      ),
    ).toBe("not_assigned");
    // Accounts without an assignment field keep the normal rule.
    expect(participationOutcome(lazy(null, null), null)).toBe("not_checked");
    expect(outcomeTone("did_not_join")).toBe("danger");
    expect(outcomeTone("filler")).toBe("neutral");
    expect(outcomeLabels.did_not_join).toBe("Did not join");
    const counts = outcomeCounts(
      [
        {
          ...lazy(null, null, false),
          assigned_clan_tag: "#PQ",
          did_not_join: true,
        },
        { ...lazy(4, 9), assigned_clan_tag: "#PQ" },
      ],
      null,
    );
    expect(counts).toMatchObject({
      all: 2,
      did_not_join: 1,
      meets: 1,
      not_checked: 0,
    });
  });
  it("uses the saved Main minimum and gives no outcome without one", () => {
    expect(participationOutcome(main(3), 3)).toBe("meets");
    expect(participationOutcome(main(2), 3)).toBe("below");
    expect(participationOutcome(main(0), 0)).toBe("meets");
    expect(participationOutcome(main(7), null)).toBeNull();
    expect(participationOutcome(main(null), undefined)).toBeNull();
  });
  it("maps each outcome to one tone", () => {
    expect(outcomeTone("meets")).toBe("success");
    expect(outcomeTone("below")).toBe("danger");
    expect(outcomeTone("not_checked")).toBe("warning");
    expect(outcomeTone("partial")).toBe("warning");
  });
  it("counts and filters by outcome", () => {
    const rows = [
      lazy(4, 0),
      lazy(3, 7),
      lazy(null, null),
      lazy(3, 9),
      lazy(2, 4, false),
    ];
    expect(outcomeCounts(rows, null)).toEqual({
      in_progress: 0,
      main_failed: 0,
      main_missing: 0,
      all: 5,
      meets: 2,
      below: 1,
      partial: 1,
      not_checked: 1,
      did_not_join: 0,
      filler: 0,
      not_assigned: 0,
    });
    expect(rows.filter((row) => matchesOutcome(row, "below", null))).toEqual([
      rows[1],
    ]);
    expect(rows.filter((row) => matchesOutcome(row, "all", null))).toHaveLength(
      5,
    );
    expect(rows.filter((row) => matchesOutcome(row, "partial", null))).toEqual([
      rows[4],
    ]);
  });
  it("uses singular grammar for one", () => {
    expect(countText(1, "attack")).toBe("1 attack");
    expect(countText(2, "attack")).toBe("2 attacks");
    expect(countText(0, "player")).toBe("0 players");
  });
});

describe("shared current Main outcomes", () => {
  for (const [state, expected, label] of [
    ["in_progress", "in_progress", "In progress"],
    ["meets_rule", "meets", "Meets rule"],
    ["does_not_meet_rule", "main_failed", "Does not meet Main rules"],
    ["missing", "main_missing", "Results missing"],
  ] as const) {
    it(`uses the server's ${state} on both list and step inputs`, () => {
      const account = {
        ...main(1, false),
        main_outcome: {
          state,
          failures: [],
          reasons: [],
          completed_wars: 4,
          total_wars: 7,
          progress_label: "CWL in progress · War 4 of 7",
        },
      };
      expect(participationOutcome(account, 7)).toBe(expected);
      const stepAccount = { ...account, main_rules: { eligible: false } };
      expect(participationOutcome(stepAccount, 6)).toBe(expected);
      expect(outcomeLabels[expected]).toBe(label);
      expect(matchesOutcome(account, expected, 7)).toBe(true);
      expect(outcomeCounts([account], 7)[expected]).toBe(1);
      if (state === "in_progress")
        expect(outcomeTone(expected)).toBe("warning");
      expect(
        participationOutcome(
          {
            ...account,
            pool: "lazy",
            attacks: 4,
            stars: 0,
            source_complete: true,
          },
          7,
        ),
      ).toBe("meets");
    });
  }
});

it("Did not join precedes even a supplied Main outcome and never counts as meets", () => {
  const row = {
    ...main(7),
    did_not_join: true,
    main_outcome: {
      state: "meets_rule" as const,
      failures: [],
      reasons: [],
      completed_wars: 7,
      total_wars: 7,
      progress_label: "",
    },
  };
  expect(participationOutcome(row, 7)).toBe("did_not_join");
  expect(outcomeCounts([row], 7).meets).toBe(0);
  expect(outcomeCounts([row], 7).did_not_join).toBe(1);
  expect(
    matchesOutcome(
      {
        ...row,
        main_outcome: { ...row.main_outcome, state: "does_not_meet_rule" },
      },
      "did_not_join",
      7,
    ),
  ).toBe(true);
});

it.each([
  [8, 24],
  [4.5, 12],
  [4, 13],
  [4, -1],
  [4, 8.5],
  [Infinity, 12],
  [4, NaN],
])("Jan Lazy rejects invalid totals %s/%s", (attacks, stars) => {
  const account = lazy(attacks, stars);
  expect(participationOutcome(account, null, "2027-01")).toBe("partial");
  expect(matchesOutcome(account, "meets", null, "2027-01")).toBe(false);
  expect(outcomeCounts([account], null, "2027-01").meets).toBe(0);
});
it("preserves partial capture and no-show precedence and December fallback", () => {
  expect(participationOutcome(lazy(4, 12, false), null, "2027-01")).toBe(
    "partial",
  );
  expect(
    participationOutcome(
      { ...lazy(4, 12), did_not_join: true },
      null,
      "2027-01",
    ),
  ).toBe("did_not_join");
  expect(participationOutcome(lazy(8, 24), null, "2026-12")).toBe("meets");
  expect(participationOutcome(lazy(4, 12), null, "2027-01")).toBe("meets");
});
