// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, it, expect, vi } from "vitest";
const api = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./DashboardPermissions", () => ({
  useDashboardPermission: () => true,
}));
import BonusWorkspace from "./BonusWorkspace";
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  localStorage.clear();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
for (const mode of [
  "ongoing",
  "gap",
  "gap_first",
  "excluded_gap",
  "legacy",
  "failure_first",
  "failure_last",
] as const) {
  it(`uses all clan accounts for the Results blocker: ${mode}`, async () => {
    const progress = {
      completed_wars: 3,
      total_wars: 7,
      progress_label: "CWL in progress · War 4 of 7",
    };
    const make = (tag: string, gap: boolean, failed = false) => ({
      tag,
      player_name: tag,
      pool: "main",
      assigned_clan_tag: "#PQQ",
      assigned_clan_name: "Family",
      town_hall: 16,
      attacks: 3,
      stars: 9,
      source_status: "partial",
      source_complete: false,
      main_rules: {
        eligible: false,
        failures: [],
        reasons: [{ code: "future", message: "Future rounds incomplete" }],
        destruction: 0,
      },
      ...(mode === "legacy"
        ? {}
        : {
            main_outcome: {
              ...progress,
              state: failed ? "does_not_meet_rule" : "in_progress",
              failures: failed
                ? [
                    {
                      code: "missed_attack",
                      message: "Missed an ended war attack",
                    },
                  ]
                : [],
              reasons: [],
              ...(gap
                ? {
                    state: "missing",
                    reasons: [
                      {
                        code: "missing_members",
                        message: "Ended war member details missing",
                      },
                    ],
                  }
                : {}),
            },
          }),
      ...(gap && mode === "excluded_gap"
        ? {
            main_exclusion: {
              reason: "Excluded",
              updated_by: "staff",
              updated_at: "2027-01-01",
            },
          }
        : {}),
    });
    const data = {
      season_status: "draft",
      cycle: mode === "legacy" ? "2026-12" : "2027-01",
      revision: 1,
      main_rules_version: 5,
      main_settings: [],
      policies: { main: 7, lazy: null },
      policy: {},
      clans: [{ tag: "#PQQ", name: "Family", slots: 5 }],
      accounts: [
        make("#PYY", mode === "gap_first", mode === "failure_first"),
        make(
          "#PYQ",
          mode === "gap" || mode === "excluded_gap" || mode === "legacy",
          mode === "failure_last",
        ),
      ],
      draws: [],
      history: [],
      cycle_confirmed: [],
      active_other_cycles: [],
      sync: { enabled: false, warning: null, last_checked_at: null },
      publication_version: 1,
    };
    const status = {
      season_id: 1,
      cycle: data.cycle,
      archived: false,
      main_minimum: 7,
      pools: {
        main: [
          {
            tag: "#PQQ",
            name: "Family",
            active: true,
            candidates: 2,
            meets_rule: 0,
            results_state: "partial",
            allowance_ready: false,
            draw_state: "none",
            ...(mode === "legacy"
              ? {}
              : {
                  progress: {
                    ...progress,
                    results_missing: mode === "gap" || mode === "gap_first",
                  },
                }),
          },
        ],
        lazy: [],
      },
    };
    api
      .mockReset()
      .mockImplementation((path: string) =>
        Promise.resolve(path.endsWith("/bonus-status") ? status : data),
      );
    await act(async () =>
      root.render(
        <BonusWorkspace
          seasonId="1"
          seasons={[
            { id: 1, label: "Fixture", status: "draft", signup_open: true },
          ]}
          urlState="pool=main&clan=%23PQQ&step=results&view=steps"
          onSeasonChange={() => {}}
        />,
      ),
    );
    const blocker = host.querySelector(".bonus-blockers")?.textContent || "";
    if (mode === "gap" || mode === "gap_first" || mode === "legacy")
      expect(blocker).toContain("Results not captured");
    else expect(blocker).not.toContain("Results not captured");
    if (mode === "gap" || mode === "gap_first")
      expect(host.textContent).toContain("Ended war member details missing");
    if (mode !== "legacy") {
      expect(host.textContent).toContain(progress.progress_label);
      expect(
        host.querySelector('select[name="clan"] option[value="#PQQ"]')
          ?.textContent,
      ).toBe(
        mode === "gap" || mode === "gap_first"
          ? "Family · Results missing"
          : "Family · In progress",
      );
    }
    if (mode === "failure_first" || mode === "failure_last")
      expect(host.textContent).toContain("Missed an ended war attack");
    expect(
      api.mock.calls.filter((call) => call[1] && call[1] !== "GET"),
    ).toHaveLength(0);
  });
}
