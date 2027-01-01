// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
const api = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./DashboardPermissions", () => ({
  useDashboardPermission: () => true,
}));
import BonusDrawStep from "./BonusDrawStep";
import BonusAnnouncement from "./BonusAnnouncement";
import BonusMainExclusion from "./BonusMainExclusion";
import BonusMainSettings from "./BonusMainSettings";
import BonusWorkspace from "./BonusWorkspace";
import type { RaffleAccount, RafflePreview, SavedDraw } from "./bonusRaffle";
let host: HTMLDivElement;
let root: Root;
const account = {
  tag: "#PYY",
  player_name: "Fixture <winner>",
  pool: "main",
  assigned_clan_tag: "#PQQ",
  attacks: 7,
  stars: 21,
  destruction: 682,
  main_rules: { eligible: true, failures: [], reasons: [], destruction: 682 },
} as unknown as RaffleAccount;
const preview = {
  pool: "main",
  cycle: "2027-01",
  clan_tag: "#PQQ",
  clan_name: "Family",
  minimum: 4,
  rules_version: 2,
  slots: 3,
  available: 3,
  confirmed: 0,
  eligible: [account],
  excluded: [],
  blocking_reasons: [],
  fingerprint: "fixture",
  top_three: [{ ...account, rank: 1 }],
  top_ties: [],
  draw_pool: [],
} as RafflePreview;
const button = (text: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (element) => element.textContent?.trim() === text,
  )!;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  api.mockReset().mockResolvedValue({
    channels: [{ id: "123456789012345678", name: "clan-chat", type: 0 }],
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
it("shows top awards before the remaining draw and saves only on the explicit action", async () => {
  const save = vi.fn();
  await act(async () =>
    root.render(
      <BonusDrawStep
        pool="main"
        gate=""
        blocker=""
        draw={undefined}
        preview={preview}
        busy={false}
        minimum={4}
        canSave
        reasonFix={() => null}
        onDraw={save}
      />,
    ),
  );
  expect(host.textContent).toContain("Top 3");
  expect(host.textContent).toContain("There is no remaining draw.");
  expect(host.textContent).toContain("682% total destruction");
  expect(host.textContent).toContain("Fixture <winner>");
  expect(host.querySelector("winner")).toBeNull();
  expect(save).not.toHaveBeenCalled();
  await act(async () => button("Select and save winners").click());
  expect(save).toHaveBeenCalledTimes(1);
});
it("shows a top-place tie before saving without choosing a winner", async () => {
  await act(async () =>
    root.render(
      <BonusDrawStep
        pool="main"
        gate=""
        blocker=""
        draw={undefined}
        preview={{
          ...preview,
          top_three: [],
          top_ties: [{ spots: 1, accounts: [account] }],
        }}
        busy={false}
        minimum={4}
        canSave
        reasonFix={() => null}
        onDraw={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("1 open top place");
  expect(host.textContent).toContain("when winners are saved");
});
it("blank configured clan chat blocks sending while a configured destination requires review", async () => {
  const send = vi.fn();
  const draw = {
    id: 1,
    delivery: null,
    messages: ["Fixture winners"],
    snapshot: { ...preview, winners: [account] },
  } as SavedDraw;
  await act(async () =>
    root.render(
      <BonusAnnouncement
        draw={draw}
        configuredChannel=""
        disabled={false}
        onSend={send}
      />,
    ),
  );
  expect(host.textContent).toContain("Set the clan chat channel in Settings.");
  expect(button("Send announcement").disabled).toBe(true);
  await act(async () =>
    root.render(
      <BonusAnnouncement
        draw={draw}
        configuredChannel="123456789012345678"
        disabled={false}
        onSend={send}
      />,
    ),
  );
  expect(send).not.toHaveBeenCalled();
  await act(async () =>
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click(),
  );
  await act(async () => button("Send announcement").click());
  expect(send).toHaveBeenCalledWith("123456789012345678");
});
it("requires a reason and supports an explicit undo without an include override", async () => {
  const save = vi.fn().mockResolvedValue(true);
  const config = {
    account,
    trigger: null,
    busy: false,
    readOnly: false,
    error: "",
    onDirty: vi.fn(),
    onCancel: vi.fn(),
    onSave: save,
  };
  await act(async () => root.render(<BonusMainExclusion {...config} />));
  expect(button("Exclude from bonuses").disabled).toBe(true);
  expect(document.body.textContent).not.toContain("Include override");
  expect(save).not.toHaveBeenCalled();
  await act(async () =>
    root.render(
      <BonusMainExclusion
        {...config}
        account={{
          ...account,
          main_exclusion: {
            reason: "Ignoring plans",
            updated_by: "staff",
            updated_at: "2027-01-10",
          },
        }}
      />,
    ),
  );
  await act(async () => button("Undo exclusion").click());
  expect(save).toHaveBeenCalledWith("");
});
it("loads clan channel choices only when the Main settings disclosure opens", async () => {
  const change = vi.fn();
  const save = vi.fn();
  await act(async () =>
    root.render(
      <BonusMainSettings
        rows={[{ tag: "#PQQ", name: "Family", months: 2, channel_id: "" }]}
        drafts={{}}
        disabled={false}
        onChange={change}
        onSave={save}
      />,
    ),
  );
  expect(api).not.toHaveBeenCalled();
  const details = host.querySelector("details")!;
  await act(async () => {
    details.open = true;
    details.dispatchEvent(new Event("toggle", { bubbles: true }));
  });
  expect(api).toHaveBeenCalledWith("/announcement-channels");
  expect(host.textContent).not.toContain("Cooldown after a draw win");
  expect(host.textContent).toContain(
    "Set the clan chat channel before announcing winners.",
  );
  expect(save).not.toHaveBeenCalled();
});

it("saved Main awards retain their Top and draw labels", async () => {
  const top = { ...account, award_type: "top" as const, rank: 1 };
  const drawWinner = {
    ...account,
    tag: "#PQQ",
    player_name: "Draw fixture",
    award_type: "draw" as const,
    eligible_again: "2027-04",
  };
  const draw = {
    id: 1,
    pool: "main",
    clan_tag: "#PQQ",
    cycle: "2027-01",
    created_at: "2027-01-10T00:00:00Z",
    approved_at: null,
    cancelled_at: null,
    cancel_reason: null,
    snapshot: { ...preview, winners: [top, drawWinner] },
    messages: [],
    delivery: null,
  } as SavedDraw;
  await act(async () =>
    root.render(
      <BonusDrawStep
        pool="main"
        gate=""
        blocker=""
        draw={draw}
        preview={null}
        busy={false}
        minimum={4}
        canSave={false}
        reasonFix={() => null}
        onDraw={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("Top 1");
  expect(host.textContent).toContain("Draw winner");
  expect(host.textContent).toContain("Draw cooldown · back 2027-04");
  expect(host.textContent).not.toContain("Select and save winners");
});

it("retains the legacy announce flow for a saved rules-version-1 draw in a new month", async () => {
  localStorage.clear();
  sessionStorage.clear();
  const draw = {
    id: 8,
    pool: "main",
    clan_tag: "#PQQ",
    cycle: "2027-01",
    created_at: "2027-01-01",
    approved_at: "2027-01-02",
    cancelled_at: null,
    cancel_reason: null,
    snapshot: { ...preview, rules_version: 1, winners: [account] },
    messages: ["Legacy winner"],
    delivery: null,
  };
  const data = {
    season_status: "draft",
    cycle: "2027-01",
    revision: 1,
    policies: { main: 4, lazy: null },
    main_rules_version: 2,
    main_settings: [{ tag: "#PQQ", name: "Family", months: 2, channel_id: "" }],
    policy: {},
    clans: [{ tag: "#PQQ", name: "Family", slots: 3 }],
    accounts: [
      { ...account, source_complete: true, source_status: "complete" },
    ],
    draws: [draw],
    history: [],
    cycle_confirmed: [],
    active_other_cycles: [],
    sync: { enabled: false, warning: null, last_checked_at: null },
    publication_version: 1,
  };
  const status = {
    season_id: 1,
    cycle: "2027-01",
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
          allowance_ready: true,
          draw_state: "approved",
        },
      ],
      lazy: [],
    },
  };
  api.mockImplementation(async (route: string) =>
    route === "/announcement-channels"
      ? {
          channels: [
            { id: "123456789012345678", name: "legacy-chat", type: 0 },
          ],
        }
      : route.endsWith("/bonus-status")
        ? status
        : data,
  );
  await act(async () =>
    root.render(
      <BonusWorkspace
        seasonId="1"
        seasons={[
          { id: 1, label: "2027-01", status: "draft", signup_open: false },
        ]}
        onSeasonChange={() => {}}
        urlState="pool=main&clan=%23PQQ&step=announce"
      />,
    ),
  );
  expect(host.textContent).toContain("Announcement channel");
  expect(host.textContent).not.toContain(
    "Set the clan chat channel in Settings.",
  );
  expect(
    api.mock.calls.filter((call) => call[1] && call[1] !== "GET"),
  ).toHaveLength(0);
});

it.each([
  ["draft", 2, "main", "8 players, 5 meet Main rules"],
  ["draft", 1, "main", "8 players, 7 meet rule"],
  ["archived", 2, "main", "8 players, 7 meet rule"],
  ["draft", 2, "lazy", "8 players, 7 meet rule"],
] as const)(
  "uses new Main results eligibility only for the live new flow (%s, %s, %s)",
  async (season_status, main_rules_version, pool, summary) => {
    localStorage.clear();
    sessionStorage.clear();
    const accounts = Array.from({ length: 8 }, (_, index) => ({
      ...account,
      tag: `#P${index}Y`,
      pool,
      player_name: `Fixture ${index}`,
      attacks: index === 7 ? 0 : 7,
      source_complete: true,
      source_status: "complete",
      main_rules: {
        eligible: index < 5,
        failures:
          index < 5 ? [] : [{ code: "range", message: "Attack out of range" }],
        reasons: [],
        destruction: 682,
      },
    }));
    const data = {
      season_status,
      cycle: "2027-01",
      revision: 1,
      policies: { main: 4, lazy: null },
      main_rules_version,
      main_settings: [],
      policy: {},
      clans: [{ tag: "#PQQ", name: "Family", slots: 3 }],
      lazy_hosts: [{ tag: "#PQQ", name: "Family", slots: 3 }],
      accounts,
      draws: [],
      history: [],
      cycle_confirmed: [],
      active_other_cycles: [],
      sync: { enabled: false, warning: null, last_checked_at: null },
      publication_version: 1,
    };
    const status = {
      season_id: 1,
      cycle: "2027-01",
      archived: season_status === "archived",
      main_minimum: 4,
      pools: { main: [], lazy: [] },
    };
    api.mockImplementation(async (route: string) =>
      route.endsWith("/bonus-status") ? status : data,
    );
    await act(async () =>
      root.render(
        <BonusWorkspace
          seasonId="1"
          seasons={[
            {
              id: 1,
              label: "2027-01",
              status: season_status,
              signup_open: false,
            },
          ]}
          onSeasonChange={() => {}}
          urlState={`pool=${pool}&clan=%23PQQ&step=rules`}
        />,
      ),
    );
    expect(host.textContent).toContain(summary);
    if (
      pool === "main" &&
      main_rules_version === 2 &&
      season_status === "draft"
    )
      expect(host.textContent).not.toContain("8 players, 7 meet rule");
  },
);

it("never falls back to the legacy meet count when Main checks are missing", async () => {
  localStorage.clear();
  sessionStorage.clear();
  const { main_rules: _rules, ...unchecked } = account;
  const data = {
    season_status: "draft",
    cycle: "2027-01",
    revision: 1,
    policies: { main: 4, lazy: null },
    main_rules_version: 2,
    main_settings: [],
    policy: {},
    clans: [{ tag: "#PQQ", name: "Family", slots: 3 }],
    accounts: [
      { ...unchecked, source_complete: true, source_status: "complete" },
    ],
    draws: [],
    history: [],
    cycle_confirmed: [],
    active_other_cycles: [],
    sync: { enabled: false, warning: null, last_checked_at: null },
    publication_version: 1,
  };
  api.mockImplementation(async (route: string) =>
    route.endsWith("/bonus-status")
      ? {
          season_id: 1,
          cycle: "2027-01",
          archived: false,
          main_minimum: 4,
          pools: { main: [], lazy: [] },
        }
      : data,
  );
  await act(async () =>
    root.render(
      <BonusWorkspace
        seasonId="1"
        seasons={[
          { id: 1, label: "2027-01", status: "draft", signup_open: false },
        ]}
        onSeasonChange={() => {}}
        urlState="pool=main&clan=%23PQQ&step=rules"
      />,
    ),
  );
  expect(host.textContent).toContain("Main checks unavailable");
  expect(host.textContent).not.toContain("1 player, 1 meet rule");
  expect(host.textContent).toContain("Results not captured");
});

it("shows the new draw chance and enough-for-everyone awards without legacy cooldown text", async () => {
  const winner = {
    ...account,
    award_type: "everyone",
    main_draw_chance: { tickets: 1, prior_winner_cycle: "2027-01" },
  } as RaffleAccount;
  const draw = {
    id: 411,
    snapshot: {
      ...preview,
      rules_version: 5,
      eligible: [winner],
      winners: [winner],
    },
  } as SavedDraw;
  await act(async () =>
    root.render(
      <BonusDrawStep
        pool="main"
        gate=""
        blocker=""
        draw={draw}
        preview={null}
        busy={false}
        minimum={7}
        canSave={false}
        reasonFix={() => null}
        onDraw={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("Bonus · enough for everyone");
  expect(host.textContent).toContain("80% lower chance · won Jan 2027");
  expect(host.textContent).not.toContain("Draw cooldown");
});
it("uses the actual top group instead of three slots for the new preview", async () => {
  const tied = [1, 2, 3, 4, 5].map((n) => ({
    ...account,
    tag: "#P" + n,
    rank: 1,
  }));
  const next = {
    ...preview,
    rules_version: 5,
    available: 6,
    slots: 6,
    eligible: [
      ...tied,
      { ...account, tag: "#OTHER" },
      { ...account, tag: "#THIRD" },
    ],
    top_three: tied,
    draw_pool: [
      { ...account, tag: "#OTHER" },
      { ...account, tag: "#THIRD" },
    ],
  };
  await act(async () =>
    root.render(
      <BonusDrawStep
        pool="main"
        gate=""
        blocker=""
        draw={undefined}
        preview={next}
        busy={false}
        minimum={7}
        canSave={true}
        reasonFix={() => null}
        onDraw={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("Top players");
  expect(host.textContent).not.toContain("first 3 bonuses");
  expect(host.textContent).toContain("80% lower chance");
});
