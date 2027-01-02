import { describe, expect, it } from "vitest";
import {
  bonusClanCardText,
  bonusStepStates,
  type BonusStatusClan,
} from "./bonusStatus";

const clan = (patch: Partial<BonusStatusClan> = {}): BonusStatusClan => ({
  tag: "#2YQ",
  name: "Lazy One",
  active: true,
  candidates: 8,
  meets_rule: 5,
  results_state: "captured",
  allowance_ready: true,
  draw_state: "none",
  ...patch,
});

describe("clan card text", () => {
  it("shows the meet count before a draw", () => {
    expect(bonusClanCardText(clan())).toBe("5 of 8 meet · Draft");
    expect(bonusClanCardText(clan({ draw_state: "cancelled" }))).toBe(
      "5 of 8 meet · Draft",
    );
    expect(bonusClanCardText(clan({ meets_rule: null }))).toBe(
      "8 candidates · Draft",
    );
    expect(bonusClanCardText(clan({ active: false }))).toBe(
      "5 of 8 meet · Inactive",
    );
  });
  it("hides the meet count once a draw is saved, approved or sent", () => {
    expect(bonusClanCardText(clan({ draw_state: "saved" }))).toBe("Draw saved");
    expect(bonusClanCardText(clan({ draw_state: "approved" }))).toBe(
      "Approved",
    );
    expect(bonusClanCardText(clan({ draw_state: "sent" }))).toBe("Sent");
  });
});

describe("step states from the page", () => {
  const done = {
    results: true,
    rules: false,
    draw: false,
    approve: false,
    announce: false,
  };
  it("uses the page's own done map and reasons over the status read", () => {
    const steps = bonusStepStates(clan(), "lazy", 3, {
      done: { ...done, results: false },
      reasons: { results: "2 not checked · Review" },
    });
    expect(steps.map((step) => step.state)).toEqual([
      "blocked",
      "todo",
      "todo",
      "todo",
      "todo",
    ]);
    expect(steps[0].reason).toBe("2 not checked · Review");
    // With no clan in the status, the page's data still gives states.
    expect(
      bonusStepStates(null, "lazy", null, { done }).map((step) => step.state),
    ).toEqual(["done", "current", "todo", "todo", "todo"]);
  });
});

it("identifies only current sent draws covered by an all-clan post", () => {
  expect(
    bonusClanCardText(clan({ draw_state: "sent", posted_with_all: true })),
  ).toBe("Posted with all clans");
  expect(
    bonusClanCardText(clan({ draw_state: "approved", posted_with_all: true })),
  ).toBe("Approved");
});

it.each(["saved", "approved", "sent"] as const)(
  "retains the %s state next to eligibility",
  (draw_state) => {
    const value = clan({ draw_state, eligible: 3 });
    expect(bonusClanCardText(value)).toBe(
      `3 eligible · ${draw_state === "saved" ? "Draw saved" : draw_state === "approved" ? "Approved" : "Sent"}`,
    );
  },
);
it("uses progress and unset minimum without a zero eligibility claim", () => {
  expect(
    bonusClanCardText(
      clan({
        eligible: 0,
        progress: {
          results_missing: false,
          completed_wars: 0,
          total_wars: 7,
          progress_label: "Before the first war",
        },
      }),
    ),
  ).toBe("In progress");
  expect(bonusClanCardText(clan({ eligible: 0, meets_rule: null }))).toBe(
    "8 candidates · Draft",
  );
});

it.each([
  ["sent", "one", "Already posted"],
  ["sent", "all", "Posted with all clans"],
  ["uncertain", "one", "Check Discord"],
] as const)(
  "keeps shared post %s/%s beside the count",
  (status, scope, label) => {
    expect(
      bonusClanCardText(
        clan({
          draw_state: "approved",
          eligible: 3,
          shared_post: {
            request_id: "a",
            status,
            scope,
            at: null,
            clans: ["#2YQ"],
            channel_id: null,
            urls: [],
            message_ids: [],
            failure: null,
          },
        }),
      ),
    ).toBe(`3 eligible · ${label}`);
  },
);

it.each([false, true])(
  "preserves lifecycle precedence with clan missing results %s",
  (results_missing) => {
    const progress = {
      results_missing,
      completed_wars: 1,
      total_wars: 7,
      progress_label: "War 1 of 7",
    };
    expect(
      bonusClanCardText(clan({ active: false, eligible: 0, progress })),
    ).toBe(results_missing ? "Results missing" : "In progress");
    expect(bonusClanCardText(clan({ active: false, eligible: 0 }))).toBe(
      "0 eligible · Inactive",
    );
    expect(
      bonusClanCardText(
        clan({
          active: false,
          eligible: 0,
          progress: null,
        }),
      ),
    ).toBe("0 eligible · Inactive");
    for (const [status, label] of [
      ["sending", "Posting"],
      ["uncertain", "Check Discord"],
      ["sent", "Already posted"],
    ] as const) {
      const shared_post = {
        request_id: "a",
        status,
        scope: "one" as const,
        at: null,
        clans: ["#2YQ"],
        channel_id: null,
        urls: [],
        message_ids: [],
        failure: null,
      };
      expect(
        bonusClanCardText(clan({ eligible: 3, progress, shared_post })),
      ).toBe(`3 eligible · ${label}`);
    }
  },
);

it("shows clan result gaps while preserving saved draw and post states", () => {
  const progress = {
    completed_wars: 3,
    total_wars: 7,
    progress_label: "CWL in progress · War 4 of 7",
    results_missing: true,
  };
  expect(bonusClanCardText(clan({ eligible: 0, progress }))).toBe(
    "Results missing",
  );
  expect(
    bonusClanCardText(clan({ eligible: 0, active: false, progress })),
  ).toBe("Results missing");
  for (const [draw_state, label] of [
    ["saved", "Draw saved"],
    ["approved", "Approved"],
    ["sent", "Sent"],
  ] as const) {
    expect(bonusClanCardText(clan({ eligible: 0, progress, draw_state }))).toBe(
      `0 eligible · ${label}`,
    );
  }
});
