// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";
import BonusResultsStep from "./BonusResultsStep";
import {
  participationOutcome,
  outcomeLabels,
  type MainOutcome,
} from "./participationOutcome";
import type { RaffleAccount } from "./bonusRaffle";

describe("shared Main outcome cards", () => {
  for (const state of [
    "in_progress",
    "meets_rule",
    "does_not_meet_rule",
    "missing",
  ] as const) {
    it(`renders the same ${state} result as list filters`, () => {
      const issue = {
        code: "ended_war_missed",
        message: "Missed an attack in war 2",
      };
      const outcome: MainOutcome = {
        state,
        completed_wars: 4,
        total_wars: 7,
        progress_label: "CWL in progress · War 4 of 7",
        failures: state === "does_not_meet_rule" ? [issue] : [],
        reasons:
          state === "missing"
            ? [{ code: "missing", message: "Ended war results missing" }]
            : [],
      };
      const account: RaffleAccount = {
        tag: "#P2Y",
        player_name: "Fixture",
        pool: "main",
        assigned_clan_tag: "#C2Y",
        assigned_clan_name: "Main",
        town_hall: 16,
        attacks: 3,
        stars: 9,
        main_outcome: outcome,
        source_status: "complete",
        source_warning: null,
        source_complete: true,
        last_confirmed_bonus: null,
        recommended: null,
        eligibility_reason: null,
        already_confirmed_this_cycle: false,
        selected: false,
        reason: "",
        main_rules: {
          eligible: false,
          failures: [],
          reasons: [{ code: "old", message: "Old missing round list" }],
          destruction: 0,
        },
      };
      const element = document.createElement("div");
      const root = createRoot(element);
      act(() =>
        root.render(
          <BonusResultsStep
            accounts={[account]}
            lines={[]}
            fix={() => null}
            minimum={7}
            mainRules
            busy={false}
            progressLabel={outcome.progress_label}
          />,
        ),
      );
      expect(element.querySelector(".bonus-outcome")?.textContent).toBe(
        outcomeLabels[participationOutcome(account, 7)!],
      );
      expect(element.textContent).toContain(outcome.progress_label);
      expect(element.textContent).not.toContain("Old missing round list");
      if (state === "does_not_meet_rule")
        expect(element.textContent).toContain(issue.message);
      if (state === "missing")
        expect(element.textContent).toContain("Ended war results missing");
      act(() => root.unmount());
    });
  }
});
