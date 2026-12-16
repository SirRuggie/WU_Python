// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const api = vi.hoisted(() => vi.fn());
const permission = vi.hoisted(() => ({ value: true }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./DashboardPermissions", () => ({
  useDashboardPermission: () => permission.value,
}));
import BonusWorkspace from "./BonusWorkspace";
let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  localStorage.clear();
  sessionStorage.clear();
  permission.value = true;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
it.each([
  ["2026-12", "main", true, true],
  ["2026-11", "main", true, false],
  ["2027-01", "main", true, false],
  ["2026-12", "lazy", true, false],
  ["2026-12", "main", false, false],
] as const)(
  "shows preview only for authorized December Main (%s, %s, %s)",
  async (cycle, pool, allowed, visible) => {
    permission.value = allowed;
    const data = {
      season_status: "draft",
      cycle,
      revision: 1,
      policies: { main: 4, lazy: null },
      policy: {},
      clans: [{ tag: "#PQQ", name: "Family", slots: 5 }],
      lazy_hosts: [{ tag: "#PQQ", name: "Family", slots: 5 }],
      accounts: [
        {
          tag: "#PYY",
          player_name: "Fixture",
          pool,
          assigned_clan_tag: "#PQQ",
          assigned_clan_name: "Family",
          town_hall: 16,
          attacks: 7,
          stars: 21,
          source_status: "complete",
          source_complete: true,
        },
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
      cycle,
      archived: false,
      main_minimum: 4,
      pools: {
        main: [
          {
            tag: "#PQQ",
            name: "Family",
            active: true,
            candidates: 1,
            meets_rule: 1,
            results_state: "captured",
            allowance_ready: false,
            draw_state: "none",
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
            { id: 1, label: "December", status: "draft", signup_open: true },
          ]}
          urlState={`pool=${pool}&clan=%23PQQ&step=results&view=steps`}
          onSeasonChange={() => {}}
        />,
      ),
    );
    expect(!!host.querySelector(".main-rules-preview")).toBe(visible);
    expect(
      api.mock.calls.some((call) => call[0].includes("/main-rules-preview")),
    ).toBe(false);
  },
);
