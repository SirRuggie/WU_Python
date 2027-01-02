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
import { outcomeCounts } from "./participationOutcome";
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

for (const mode of ["main", "lazy", "legacy"] as const) {
  it(`matches status and step meet counts with eligibility metadata: ${mode}`, async () => {
    const pool = mode === "lazy" ? "lazy" : "main";
    const totals = [
      [4, 0],
      [3, 8],
      [4, 12],
      [null, null],
    ];
    const accounts = totals.map(([attacks, stars], i) => ({
      tag: `#P${i}Y`,
      player_name: `Player ${i}`,
      pool,
      assigned_clan_tag: "#PQQ",
      assigned_clan_name: "Family",
      attacks,
      stars,
      source_complete: attacks !== null,
      source_status: "complete",
      ...(i === 0
        ? { bonus_review: { flags: ["missed_sync"], override_reason: "" } }
        : i === 1
          ? { three_cycle_cooldown: true }
          : i === 2
            ? { already_confirmed_this_cycle: true }
            : {
                bonus_review: { flags: [], override_reason: "Staff exception" },
              }),
      ...(mode === "main"
        ? {
            main_outcome: {
              state: i < 3 ? "meets_rule" : "missing",
              failures: [],
              reasons: [],
              completed_wars: 7,
              total_wars: 7,
              progress_label: "",
            },
          }
        : {}),
    }));
    const meets = outcomeCounts(
      accounts as Parameters<typeof outcomeCounts>[0],
      3,
    ).meets;
    expect(meets).toBe(3);
    const data = {
      season_status: "draft",
      cycle: mode === "legacy" ? "2026-12" : "2027-01",
      revision: 1,
      policies: { main: 3, lazy: null },
      policy: {},
      clans: [{ tag: "#PQQ", name: "Family", slots: 5 }],
      lazy_hosts: [{ tag: "#PQQ", name: "Family", slots: 5 }],
      accounts,
      draws: [],
      history: [],
      cycle_confirmed: [],
      active_other_cycles: [],
      sync: { enabled: false, warning: null, last_checked_at: null },
      publication_version: 1,
    };
    const row = {
      tag: "#PQQ",
      name: "Family",
      active: true,
      candidates: 4,
      meets_rule: meets,
      eligible: 0,
      winners: 1,
      results_state: "captured",
      allowance_ready: false,
      draw_state: "none",
    };
    const status = {
      season_id: 1,
      cycle: data.cycle,
      archived: false,
      main_minimum: 3,
      pools: {
        main: mode === "main" ? [row] : [],
        lazy: mode === "lazy" ? [row] : [],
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
          urlState={`pool=${pool}&clan=%23PQQ&step=rules&view=steps`}
          onSeasonChange={() => {}}
        />,
      ),
    );
    const countRow = [...host.querySelectorAll('[role="status"]')].find(
      (item) => item.textContent === "3meet rule",
    );
    expect(countRow).toBeDefined();
    expect(host.textContent).not.toContain("1 winners");
    if (mode !== "legacy") expect(host.textContent).toContain("1winner");
  });
}
