// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikeActivityRoster from "./StrikeActivityRoster";
import {
  activityViewPreset,
  parseActivityFilters,
  visibleActivityAccounts,
} from "./strikeActivityFilters";
import type { ActivityAccount } from "./strikeActivityView";
vi.mock("./useCompactPreview", () => ({ default: () => false }));
const clans = [
  { tag: "#PQQ", name: "North Main", is_fwa: false },
  { tag: "#PRR", name: "South FWA", is_fwa: true },
];
const rows = Array.from({ length: 4 }, (_, index) => ({
  player_tag: ["#PYY", "#PQQ", "#PRR", "#PJJ"][index],
  player_name: `Account ${index}`,
  current_clan_tag: clans[index % 2].tag,
  current_clan_name: clans[index % 2].name,
  is_fwa: index % 2 === 1,
  town_hall: index < 2 ? 17 : 18,
  weight: 150000,
  active_strikes: index,
  total_strikes: index,
  marked_for_replacement: index > 1,
  observed_wars: 3,
  no_attack_wars: 3,
  missed_attacks: 6,
  observed_attacks: 6,
  quiet_days: 14,
  last_seen_at: "2026-12-01T00:00:00Z",
  status: "active",
})) as ActivityAccount[];
let host: HTMLDivElement, root: Root;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/strikes?activity_view=all");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) =>
    setTimeout(() => fn(0), 0),
  );
  vi.stubGlobal("cancelAnimationFrame", clearTimeout);
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            accounts: rows,
            clans,
            town_hall_levels: [19, 18, 17],
          }),
        ),
    ),
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
const press = async (node: HTMLElement) => act(async () => node.click());
const mount = async (query = "?activity_view=all") => {
  history.replaceState({}, "", `/strikes${query}`);
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
};
const clanTrigger = () =>
  host.querySelector<HTMLButtonElement>(".strike-clans-trigger")!;
const dialog = () => document.querySelector<HTMLDialogElement>("dialog[open]")!;
const button = (label: string) =>
  [...dialog().querySelectorAll<HTMLButtonElement>("button")].find(
    (node) => node.textContent === label,
  )!;
const checkbox = (name: string) =>
  [...dialog().querySelectorAll(".roster-filters-options label")]
    .find((node) => node.querySelector("span")?.textContent === name)!
    .querySelector<HTMLInputElement>("input")!;
const type = async (input: HTMLInputElement, value: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
it("applies 0/1/many clan selections and clears clans alone", async () => {
  await mount("?activity_view=all&th=17");
  expect(clanTrigger().textContent).toBe("All clans");
  await press(clanTrigger());
  await press(checkbox("North Main"));
  expect(clanTrigger().textContent).toBe("North Main");
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
  await press(checkbox("South FWA"));
  expect(clanTrigger().textContent).toBe("2 clans");
  expect(new URLSearchParams(location.search).get("clans")).toBe("#PQQ,#PRR");
  await press(button("Clear"));
  expect(new URLSearchParams(location.search).has("clans")).toBe(false);
  expect(new URLSearchParams(location.search).get("th")).toBe("17");
  await press(button("Done"));
  expect(document.querySelector("dialog")).toBeNull();
});
it("searches partial clan names and tags and exposes hidden selected clans", async () => {
  await mount("?activity_view=all&clans=%23PQQ&clan_type=fwa");
  await press(clanTrigger());
  expect(dialog().querySelector("legend")?.textContent).toBe("Selected");
  expect(checkbox("North Main").checked).toBe(true);
  const search = dialog().querySelector<HTMLInputElement>(
    'input[type="search"]',
  )!;
  expect(search.maxLength).toBe(80);
  await type(search, "sOuTh");
  expect(checkbox("South FWA")).toBeTruthy();
  await type(search, "pRr");
  expect(checkbox("South FWA")).toBeTruthy();
  await type(search, "missing");
  expect(dialog().textContent).toContain("No clans match");
  expect(checkbox("North Main").checked).toBe(true);
  await press(
    dialog().querySelector<HTMLButtonElement>(
      '[aria-label="Clear clan search"]',
    )!,
  );
  expect(search.value).toBe("");
  expect(document.activeElement).toBe(search);
  await press(button("Done"));
  const scope = host.querySelector('[aria-label="Clan type"]')!;
  await press(
    [...scope.querySelectorAll("button")].find(
      (node) => node.textContent === "All",
    )!,
  );
  expect(new URLSearchParams(location.search).get("clans")).toBe("#PQQ");
  expect(host.querySelector(".strike-activity-applied")?.textContent).toContain(
    "North Main",
  );
});
it("shows union Town Hall chips with zero-count levels and retains clans on Clear filters", async () => {
  await mount("?activity_view=all&clans=%23PQQ&th=16");
  await press(
    host.querySelector<HTMLButtonElement>(".strike-activity-filters-button")!,
  );
  const chips = [
    ...dialog().querySelectorAll<HTMLButtonElement>(
      ".strike-town-hall-chips button",
    ),
  ];
  expect(chips.map((node) => node.firstChild?.textContent)).toEqual([
    "TH19",
    "TH18",
    "TH17",
    "TH16",
  ]);
  expect(chips[0].textContent).toBe("TH19 0");
  expect(chips[0].disabled).toBe(false);
  expect(chips[3].getAttribute("aria-pressed")).toBe("true");
  expect(dialog().querySelector("details")).toBeNull();
  expect(
    [...dialog().querySelectorAll("legend")].some(
      (node) => node.textContent === "Clans",
    ),
  ).toBe(false);
  await press(button("Clear filters"));
  expect(new URLSearchParams(location.search).get("clans")).toBe("#PQQ");
  expect(new URLSearchParams(location.search).has("th")).toBe(false);
  expect(clanTrigger().textContent).toBe("North Main");
});
it("retains Left-history clan selection and explains the disabled picker", async () => {
  await mount("?activity_view=all&left=left&clans=%23PQQ");
  const trigger = clanTrigger();
  expect(trigger.disabled).toBe(true);
  expect(
    document.getElementById(trigger.getAttribute("aria-describedby")!)
      ?.textContent,
  ).toBe("Clan selection is kept while viewing Left history.");
  expect(new URLSearchParams(location.search).get("clans")).toBe("#PQQ");
});
it.each(["not_attacking", "inactive", "replacements", "all"] as const)(
  "facets keep %s tab and all other filters",
  async (view) => {
    const filters = {
      ...activityViewPreset(parseActivityFilters("?activity_view=all"), view),
      clans: ["#PQQ"],
      townHalls: [17],
      query: "Account",
      clanType: "all" as const,
    };
    const clanFacet = visibleActivityAccounts(rows, { ...filters, clans: [] });
    const hallFacet = visibleActivityAccounts(rows, {
      ...filters,
      townHalls: [],
    });
    for (const clan of clans)
      expect(
        visibleActivityAccounts(rows, { ...filters, clans: [clan.tag] }).length,
      ).toBe(
        clanFacet.filter((row) => row.current_clan_tag === clan.tag).length,
      );
    for (const hall of [17, 18, 19])
      expect(
        visibleActivityAccounts(rows, { ...filters, townHalls: [hall] }).length,
      ).toBe(hallFacet.filter((row) => row.town_hall === hall).length);
    expect(JSON.stringify(rows)).toContain("Account 0");
  },
);
it("panel Back and Escape retain immediate clan selections and one history entry", async () => {
  await mount();
  const push = vi.spyOn(history, "pushState");
  await press(clanTrigger());
  await press(checkbox("North Main"));
  await press(checkbox("South FWA"));
  expect(push).toHaveBeenCalledTimes(1);
  await act(async () => history.back());
  await act(async () => new Promise((resolve) => setTimeout(resolve, 20)));
  expect(document.querySelector("dialog")).toBeNull();
  expect(new URLSearchParams(location.search).get("clans")).toBe("#PQQ,#PRR");
  await press(clanTrigger());
  await act(async () =>
    dialog().dispatchEvent(
      new Event("cancel", { cancelable: true, bubbles: true }),
    ),
  );
  expect(document.querySelector("dialog")).toBeNull();
  expect(
    vi
      .mocked(fetch)
      .mock.calls.every(
        ([, options]) => !options || (options as RequestInit).method === "GET",
      ),
  ).toBe(true);
});

it("empty Clear and Back from an untouched picker retain pagination and selected accounts", async () => {
  vi.mocked(fetch).mockResolvedValue(
    new Response(
      JSON.stringify({
        accounts: Array.from({ length: 30 }, (_, index) => ({
          ...rows[0],
          player_tag: `#P${index}`,
          player_name: `Account ${index}`,
        })),
        clans,
      }),
    ),
  );
  history.replaceState({}, "", "/strikes?activity_view=all&page=1");
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} canManage />),
  );
  await press(
    host.querySelector<HTMLButtonElement>(
      '[aria-label="Actions for Activity"]',
    )!,
  );
  await press(
    [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
      (node) => node.textContent === "Select accounts",
    )!,
  );
  await press(
    host.querySelector<HTMLInputElement>('input[aria-label^="Select "]')!,
  );
  const selectedBefore = [
    ...host.querySelectorAll<HTMLInputElement>(
      'input[aria-label^="Select "]:checked',
    ),
  ].map((node) => node.getAttribute("aria-label"));
  expect(selectedBefore).toHaveLength(1);
  await press(clanTrigger());
  const clear = button("Clear");
  expect(clear.disabled).toBe(true);
  await press(clear);
  expect(new URLSearchParams(location.search).get("page")).toBe("1");
  expect(
    [
      ...host.querySelectorAll<HTMLInputElement>(
        'input[aria-label^="Select "]:checked',
      ),
    ].map((node) => node.getAttribute("aria-label")),
  ).toEqual(selectedBefore);
  await act(async () => history.back());
  await act(async () => new Promise((resolve) => setTimeout(resolve, 20)));
  expect(new URLSearchParams(location.search).get("page")).toBe("1");
  expect(
    [
      ...host.querySelectorAll<HTMLInputElement>(
        'input[aria-label^="Select "]:checked',
      ),
    ].map((node) => node.getAttribute("aria-label")),
  ).toEqual(selectedBefore);
  expect(document.querySelector("dialog")).toBeNull();
});
