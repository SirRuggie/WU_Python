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
it("retains an older failed-clan warning inside the open preview and uses the existing refresh action", async () => {
  const data = {
    season_status: "draft",
    cycle: "2026-12",
    revision: 1,
    policies: { main: 4, lazy: null },
    policy: {},
    clans: [{ tag: "#PQQ", name: "Family", slots: 5 }],
    lazy_hosts: [],
    accounts: [
      {
        tag: "#PYY",
        player_name: "Fixture",
        pool: "main",
        assigned_clan_tag: "#PQQ",
        assigned_clan_name: "Family",
        town_hall: 16,
        attacks: 7,
        stars: 21,
        source_status: "stale",
        source_complete: true,
        display_status: {
          code: "stale",
          label: "Last saved results",
          warning: "Clan failed to refresh",
          failed_clan: true,
          last_check_failed: true,
          round: null,
        },
      },
    ],
    draws: [],
    history: [],
    cycle_confirmed: [],
    active_other_cycles: [],
    sync: {
      enabled: true,
      warning: null,
      status: "stale",
      last_checked_at: "2026-12-01T01:00:00Z",
    },
    publication_version: 1,
  };
  const preview = {
    season_id: 1,
    cycle: "2026-12",
    clan_tag: "#PQQ",
    clan_name: "Family",
    minimum: 4,
    bonus_count: 5,
    bonus_count_source: "staff",
    complete: true,
    partial: false,
    top_three: [],
    top_ties: [],
    draw_pool: [],
    failed_accounts: [],
    incomplete_accounts: [],
    unavailable_wars: [],
    blocking_reasons: [],
    refresh_warning: "Older generic API warning",
  };
  api.mockReset().mockImplementation((path: string) =>
    Promise.resolve(
      path.includes("/main-rules-preview")
        ? preview
        : path.endsWith("/bonus-status")
          ? {
              season_id: 1,
              cycle: "2026-12",
              archived: false,
              main_minimum: 4,
              pools: { main: [], lazy: [] },
            }
          : data,
    ),
  );
  await act(async () =>
    root.render(
      <BonusWorkspace
        seasonId="1"
        seasons={[
          { id: 1, label: "December", status: "draft", signup_open: true },
        ]}
        urlState="pool=main&clan=%23PQQ&step=results&open=steps"
        onSeasonChange={() => {}}
      />,
    ),
  );
  await act(async () => {
    const details = host.querySelector<HTMLDetailsElement>(
      ".main-rules-preview",
    )!;
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  const panel = host.querySelector(".main-rules-preview")!;
  expect(panel.textContent).toContain("1 clan could not refresh: Family.");
  expect(panel.textContent).toContain(
    "Showing last saved results for 1 account in this view.",
  );
  expect(panel.textContent).not.toContain("Older generic API warning");
  expect(panel.querySelectorAll(".bonus-blockers")).toHaveLength(1);
  const refresh = [...panel.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent === "Check Clash now",
  )!;
  expect(refresh.disabled).toBe(false);
  await act(async () => refresh.click());
  expect(
    api.mock.calls.filter((call) => call[0].endsWith("/refresh-results")),
  ).toHaveLength(1);
  expect(
    api.mock.calls
      .find((call) => call[0].endsWith("/refresh-results"))
      ?.slice(1, 3),
  ).toEqual(["POST", {}]);

  data.accounts[0].display_status.failed_clan = false;
  data.accounts[0].display_status.last_check_failed = false;
  data.accounts[0].display_status.warning =
    "These results have not been checked recently.";
  preview.refresh_warning = "";
  await act(async () =>
    root.render(
      <BonusWorkspace
        key="ordinary-stale-results"
        seasonId="1"
        seasons={[
          { id: 1, label: "December", status: "draft", signup_open: true },
        ]}
        urlState="pool=main&clan=%23PQQ&step=results&open=steps"
        onSeasonChange={() => {}}
      />,
    ),
  );
  await act(async () => {
    const details = host.querySelector<HTMLDetailsElement>(
      ".main-rules-preview",
    )!;
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  const stalePanel = host.querySelector(".main-rules-preview")!;
  expect(stalePanel.textContent).not.toContain("could not refresh");
  expect(stalePanel.textContent).not.toContain(
    "These results have not been checked recently.",
  );
  expect(stalePanel.querySelector("button")).toBeNull();
});
