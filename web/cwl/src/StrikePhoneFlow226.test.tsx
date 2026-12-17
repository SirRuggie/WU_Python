// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, it, expect, vi } from "vitest";
import StrikeActivityRoster from "./StrikeActivityRoster";
import type { ActivityAccount } from "./strikeActivityView";
const viewport = vi.hoisted(() => ({ compact: true }));
vi.mock("./useCompactPreview", () => ({ default: () => viewport.compact }));
const base: ActivityAccount = {
  player_tag: "#P1",
  player_name: "Alpha",
  current_clan_tag: "#PQQ",
  current_clan_name: "Funnies",
  town_hall: 18,
  weight: 150000,
  active_strikes: 3,
  total_strikes: 3,
  marked_for_replacement: true,
  status: "risk",
  quiet_days: 20,
  last_seen_at: "2026-11-01T12:00:00Z",
  missed_attacks: 0,
  observed_attacks: 0,
  no_attack_wars: 4,
  observed_wars: 5,
  attacked_wars: 1,
  skipped_raid_weekends: 0,
  priority: "high",
};
const accounts: ActivityAccount[] = [
  base,
  { ...base, player_tag: "#P2", player_name: "Bravo", town_hall: 17 },
  {
    ...base,
    player_tag: "#P3",
    player_name: "Charlie",
    current_clan_tag: "#PRR",
    current_clan_name: "Atlas",
    town_hall: 17,
    priority: "replace_first",
  },
];
const clans = [
  { tag: "#PQQ", name: "Funnies" },
  { tag: "#PRR", name: "Atlas" },
];
let host: HTMLDivElement, root: Root;
let release: ((response: Response) => void) | null = null;
const payload = (extra = {}) =>
  new Response(JSON.stringify({ accounts, clans, ...extra }));
async function mount(url: string) {
  history.replaceState({}, "", url);
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
}
const select = (label: string) =>
  document.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
const params = () => new URLSearchParams(location.search);
const searchButton = () =>
  host.querySelector<HTMLButtonElement>(
    'button[aria-label="Find account or member"]',
  );
const searchField = () =>
  host.querySelector<HTMLInputElement>('input[type="search"]');
beforeEach(() => {
  viewport.compact = true;
  release = null;
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) =>
    setTimeout(() => fn(0), 0),
  );
  vi.stubGlobal("cancelAnimationFrame", (id: number) => clearTimeout(id));
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => payload()),
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("phones use the underline view group with counts and retain the view URL", async () => {
  await mount("/strikes?activity_view=all");
  expect(select("View")).toBeNull();
  const group = host.querySelector('[aria-label="Account views"]')!;
  expect(group.getAttribute("role")).toBe("group");
  const views = [...group.querySelectorAll<HTMLButtonElement>("button")];
  expect(views.map((button) => button.textContent)).toEqual([
    "Not attacking 3",
    "Inactive 3",
    "Replacements 3",
    "All 3",
  ]);
  expect(views[3].getAttribute("aria-pressed")).toBe("true");
  await act(async () => views[1].click());
  expect(params().get("activity_view")).toBe("inactive");
  expect(views[1].getAttribute("aria-pressed")).toBe("true");
  expect(params().get("quiet")).toBe("14");
});

it("desktop uses the same four underline choices without a View select", async () => {
  viewport.compact = false;
  await mount("/strikes?activity_view=all");
  expect(select("View")).toBeNull();
  expect(
    [...host.querySelectorAll(".strike-activity-tabs button")].map(
      (node) => node.textContent,
    ),
  ).toEqual(["Not attacking 3", "Inactive 3", "Replacements 3", "All 3"]);
});

it("shows … for view counts while activity loads and never a 0", async () => {
  vi.mocked(fetch).mockImplementation(
    () =>
      new Promise<Response>((resolve) => {
        release = resolve;
      }),
  );
  await mount("/strikes?activity_view=all");
  expect(
    [...host.querySelectorAll(".strike-activity-tabs button")].map(
      (button) => button.textContent,
    ),
  ).toEqual(["Not attacking …", "Inactive …", "Replacements …", "All …"]);
  viewport.compact = false;
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  expect(
    [...host.querySelectorAll(".strike-activity-tabs button")].map(
      (node) => node.textContent,
    ),
  ).toEqual(["Not attacking …", "Inactive …", "Replacements …", "All …"]);
  await act(async () => release!(payload()));
  expect(host.querySelector(".strike-activity-tabs")!.textContent).toContain(
    "All 3",
  );
});

it("a failed activity load shows the error and a dash, never a 0", async () => {
  vi.mocked(fetch).mockImplementation(
    async () =>
      new Response(JSON.stringify({ error: "Upstream failed" }), {
        status: 500,
        headers: { "X-Read-Retries-Exhausted": "1" },
      }),
  );
  await mount("/strikes?activity_view=all");
  expect(host.querySelector('[role="alert"]')!.textContent).toContain(
    "Upstream failed",
  );
  const text = [...host.querySelectorAll(".strike-activity-tabs button")].map(
    (button) => button.textContent,
  );
  expect(text).toEqual([
    "Not attacking –",
    "Inactive –",
    "Replacements –",
    "All –",
  ]);
});

it("search is visible immediately and Clear retains the field", async () => {
  await mount("/strikes?activity_view=all");
  expect(searchField()).not.toBeNull();
  expect(searchButton()).toBeNull();
  expect(
    host.querySelector(".strike-activity-toolbar")!.contains(searchField()),
  ).toBe(true);
  expect(host.querySelector(".roster-sort-trigger")).not.toBeNull();
  const calls = vi.mocked(fetch).mock.calls.length;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(searchField(), "bra");
    searchField()!.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(vi.mocked(fetch).mock.calls).toHaveLength(calls);
  expect(params().get("q")).toBe("bra");
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('button[aria-label="Clear search"]')!
      .click(),
  );
  expect(searchField()!.value).toBe("");
  expect(params().get("q")).toBeNull();
  expect(host.querySelector(".roster-sort-trigger")).not.toBeNull();
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(3);
});

it("restores the visible search field from the URL", async () => {
  await mount("/strikes?activity_view=all&q=alp");
  expect(searchField()!.value).toBe("alp");
  expect(searchButton()).toBeNull();
});

const townHall = (label: string) =>
  [
    ...document.querySelectorAll<HTMLButtonElement>(
      "dialog .strike-town-hall-chips button",
    ),
  ].find((node) => node.firstChild?.textContent === label)!;
const openClans = async () =>
  act(async () =>
    host.querySelector<HTMLButtonElement>(".strike-clans-trigger")!.click(),
  );
const clanCheckbox = (label: string) =>
  [...document.querySelectorAll("dialog .roster-filters-options label")]
    .find((node) => node.querySelector("span")?.textContent === label)!
    .querySelector<HTMLInputElement>("input")!;
it("toolbar Clans and Town Hall chips apply instantly and preserve multi selection", async () => {
  await mount("/strikes?activity_view=all");
  await openClans();
  await act(async () => clanCheckbox("Funnies").click());
  expect(params().get("clans")).toBe("#PQQ");
  await applyFilters();
  await openFilters();
  expect(document.querySelector("dialog details")).toBeNull();
  await act(async () => townHall("TH17").click());
  expect(params().get("th")).toBe("17");
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
  await act(async () => townHall("TH18").click());
  expect(params().get("th")).toBe("17,18");
  expect(townHall("TH17").getAttribute("aria-pressed")).toBe("true");
  expect(townHall("TH18").getAttribute("aria-pressed")).toBe("true");
  await applyFilters();
});
it("URL clan and Town Hall selections remain editable", async () => {
  await mount("/strikes?activity_view=all&clans=%23PQQ,%23PRR&th=17,18");
  await openClans();
  expect(clanCheckbox("Atlas").checked).toBe(true);
  expect(clanCheckbox("Funnies").checked).toBe(true);
  await act(async () => clanCheckbox("Funnies").click());
  expect(params().get("clans")).toBe("#PRR");
  expect(params().get("th")).toBe("17,18");
  await applyFilters();
  await openFilters();
  expect(townHall("TH17").getAttribute("aria-pressed")).toBe("true");
  expect(townHall("TH18").getAttribute("aria-pressed")).toBe("true");
});

const applyFilters = async () => {
  await act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("dialog button")]
      .find((node) => node.textContent === "Done")!
      .click(),
  );
};
const openFilters = async () => {
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((node) => node.getAttribute("aria-label")?.startsWith("Filters"))!
      .click(),
  );
  return document.querySelector<HTMLElement>("dialog .strike-activity-more")!;
};

it("the Filters panel puts Membership and Town Hall first and keeps the remaining decided order", async () => {
  await mount("/strikes?activity_view=all");
  const more = await openFilters();
  const text = document.querySelector("dialog")!.textContent!;
  expect(text).toContain("Accounts");
  expect(
    [...more.querySelectorAll(".strike-filter-scope select")].map((node) =>
      node.getAttribute("aria-label"),
    ),
  ).toEqual(["Membership"]);
  expect(select("Membership").value).toBe("current");
  const scope = more.querySelector(".strike-filter-scope")!;
  expect(
    [...scope.children].map((node) =>
      node.matches("label")
        ? node.querySelector("select")?.getAttribute("aria-label")
        : node.matches(".strike-town-hall-filter")
          ? "Town Hall"
          : node.textContent,
    ),
  ).toEqual(["Accounts", "Membership", "Town Hall"]);
  const heading = (node: Element) =>
    node.matches(".strike-filter-scope")
      ? "Accounts"
      : node.matches(".strike-filter-priority")
        ? "Priority"
        : node.matches(".strike-member-select")
          ? "Member"
          : node.matches(".strike-filter-weights")
            ? "Weight"
            : node.querySelector("input[type=checkbox]")
              ? `Checkbox: ${node.textContent}`
              : node.firstChild!.textContent!.trim();
  expect([...more.children].map(heading)).toEqual([
    "Accounts",
    "Priority",
    "Strikes",
    "Raid weekends without attacking",
    "Member",
    "Weight",
    "Checkbox: Include eligible 1–2 strikes",
    "Checkbox: No activity yet",
  ]);
  const weight = more.querySelector(".strike-filter-weights")!;
  expect(weight.querySelectorAll("input[inputmode=numeric]")).toHaveLength(2);
});

it("Priority is four chips with counts and stays multi-select", async () => {
  await mount("/strikes?activity_view=all");
  const more = await openFilters();
  const chips = [
    ...more.querySelectorAll<HTMLButtonElement>(
      ".strike-filter-priority button",
    ),
  ];
  expect(chips.map((chip) => chip.textContent)).toEqual([
    "Chopping block 1",
    "High 2",
    "Normal 0",
    "None 0",
  ]);
  await act(async () => chips[0].click());
  await act(async () => chips[1].click());
  expect(chips.map((chip) => chip.getAttribute("aria-pressed"))).toEqual([
    "true",
    "true",
    "false",
    "false",
  ]);
  await act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("dialog button")]
      .find((node) => node.textContent === "Done")!
      .click(),
  );
  expect(params().get("priority")).toBe("high,replace_first");
  const again = await openFilters();
  await act(async () =>
    again
      .querySelectorAll<HTMLButtonElement>(".strike-filter-priority button")[0]
      .click(),
  );
  expect(
    again
      .querySelectorAll(".strike-filter-priority button")[1]
      .getAttribute("aria-pressed"),
  ).toBe("true");
});
