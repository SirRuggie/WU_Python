// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import WeightQueue from "./WeightQueue";
import type { RosterAccount } from "./roster";

vi.mock("./DashboardPermissions", () => ({
  useDashboardPermission: () => true,
}));
const now = Date.parse("2026-12-28T18:00:00Z");
const checked = "2026-12-28T17:58:00Z";
function account(
  tag: string,
  name: string,
  clan?: string,
  th = 16,
): RosterAccount {
  return {
    tag,
    player_name: name,
    town_hall: th,
    pool: "main",
    effective_weight: null,
    manual_weight: null,
    source_status: "missing",
    current_clan_tag: clan ? `#${clan}` : null,
    current_clan_name: clan || null,
    current_clan_checked_at: checked,
    current_clan_status: "current",
  } as RosterAccount;
}
let host: HTMLDivElement;
let root: Root;
const rows = () => [
  ...host.querySelectorAll<HTMLFormElement>(".weight-queue-row"),
];
const rowNames = () =>
  rows().map(
    (row) => row.querySelector(".weight-queue-name button")?.textContent,
  );
const weight = (name: string) =>
  host.querySelector<HTMLInputElement>(`input[aria-label="Loot for ${name}"]`)!;
const button = (name: string, scope: ParentNode = host) =>
  [...scope.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) =>
      node.textContent === name || node.getAttribute("aria-label") === name,
  )!;
async function click(node: HTMLElement) {
  await act(async () => node.click());
}
async function type(node: HTMLInputElement, value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(node, value);
    node.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function render(
  items: RosterAccount[],
  overrides: Partial<Parameters<typeof WeightQueue>[0]> = {},
) {
  const props = {
    busy: false,
    onEdit: vi.fn(),
    onSave: vi.fn().mockResolvedValue(true),
    onRefresh: vi.fn(),
    ...overrides,
    accounts: items,
  };
  await act(async () => root.render(<WeightQueue {...props} />));
  return props;
}
async function clanSort() {
  await click(host.querySelector<HTMLButtonElement>(".roster-sort-trigger")!);
  await click(
    button("Current clan A–Z", document.querySelector("dialog[open]")!),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.spyOn(Date, "now").mockReturnValue(now);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

it("shows known, clanless, unknown and old locations without assignment comparison", async () => {
  const known = {
    ...account("#A", "Known", "FifteenCharClan"),
    assigned_clan_tag: "#ASSIGNED",
  };
  const unknown = {
    ...account("#C", "Unknown"),
    current_clan_checked_at: undefined,
  };
  const stale = {
    ...account("#D", "Old", "Old Clan"),
    current_clan_checked_at: "2026-12-28T12:00:00Z",
    current_clan_status: "stale" as const,
  };
  await render([known, account("#B", "Clanless"), unknown, stale]);
  const line = rows()
    .find((row) => row.textContent?.includes("Known"))!
    .querySelector(".weight-queue-location")!;
  expect(line.textContent).toContain("FifteenCharClan");
  expect(line.textContent).toContain("2m");
  expect(line.querySelector(".player-location-pin")).not.toBeNull();
  expect(line.querySelector(".is-elsewhere, .is-in-clan")).toBeNull();
  expect(host.textContent).not.toContain("ASSIGNED");
  expect(host.textContent).toContain("no clan");
  expect(host.textContent).toContain("location not checked yet");
  expect(host.textContent).toContain("6h");
  await render([unknown], { metadataUpdating: true });
  expect(host.querySelector(".weight-queue-location")?.textContent).toBe(
    "Checking…",
  );
  await render([unknown], { metadataUpdating: false });
  expect(host.querySelector(".weight-queue-location")?.textContent).toBe(
    "location not checked yet",
  );
});

it("sorts within FWA groups by current clan, TH and player, then unknown/clanless", async () => {
  const source = [
    account("#A", "Zulu", "Bravo", 18),
    account("#B", "Low", "Alpha", 15),
    account("#C", "High Z", "Alpha", 18),
    account("#D", "High A", "Alpha", 18),
    account("#E", "No clan", undefined, 17),
    {
      ...account("#F", "Unknown", "Zebra", 16),
      current_clan_checked_at: undefined,
    },
    { ...account("#G", "FWA", "Zulu", 15), clan_weight_managed: true },
  ];
  const order = vi.fn();
  await render(source, { onOrderChange: order });
  expect(rowNames()[0]).toBe("FWA");
  await clanSort();
  expect(rowNames()).toEqual([
    "FWA",
    "High A",
    "High Z",
    "Low",
    "Zulu",
    "No clan",
    "Unknown",
  ]);
  expect(order).toHaveBeenLastCalledWith([
    "#G",
    "#D",
    "#C",
    "#B",
    "#A",
    "#E",
    "#F",
  ]);
});

it("searches current clan names and tags and keeps the FWA storage destination distinct", async () => {
  const one = {
    ...account("#A", "Player", "Current Clan"),
    current_clan_tag: "#LIVE",
    current_fwa_clan_tag: "#SAVED",
  };
  const props = await render([one, account("#B", "Other", "Elsewhere")], {
    clans: [{ tag: "#SAVED", name: "Storage Clan" } as never],
  });
  expect(rows()[0].textContent).toContain(
    "Saves to Storage Clan in Clan weights",
  );
  expect(
    rows()[0].querySelector(".weight-queue-location")?.textContent,
  ).toContain("Current Clan");
  const search = host.querySelector<HTMLInputElement>('input[type="search"]')!;
  expect(search.placeholder).toBe("Name, tag or clan");
  await type(search, "current clan");
  expect(rowNames()).toEqual(["Player"]);
  await type(search, "#live");
  expect(rowNames()).toEqual(["Player"]);
  await type(search, "storage clan");
  expect(rows()).toHaveLength(0);
  expect(props.onSave).not.toHaveBeenCalled();
});

it("updates metadata text while retaining focused dirty input and Details ordering", async () => {
  const source = [
    account("#A", "Alice", "Alpha"),
    account("#B", "Bob", "Bravo"),
  ];
  const order = vi.fn();
  const props = await render(source, { onOrderChange: order });
  await clanSort();
  const alice = weight("Alice");
  await act(async () => alice.focus());
  await type(alice, "25000");
  await render(
    [
      { ...source[0], current_clan_name: "Zulu", current_clan_tag: "#ZULU" },
      source[1],
    ],
    props,
  );
  expect(rowNames()).toEqual(["Alice", "Bob"]);
  expect(weight("Alice")).toBe(alice);
  expect(alice.value).toBe("25000");
  expect(document.activeElement).toBe(alice);
  expect(
    rows()[0].querySelector(".weight-queue-location")?.textContent,
  ).toContain("Zulu");
  expect(order).toHaveBeenLastCalledWith(["#A", "#B"]);
  await type(alice, "");
  expect(rowNames()).toEqual(["Alice", "Bob"]);
  await act(async () => alice.blur());
  expect(rowNames()).toEqual(["Bob", "Alice"]);
  expect(order).toHaveBeenLastCalledWith(["#B", "#A"]);
});

it.each(["search", "scope", "refresh", "sort"])(
  "applies metadata order on explicit %s while retaining account-keyed text",
  async (action) => {
    const source = [
      account("#A", "Alice", "Alpha"),
      account("#B", "Bob", "Bravo"),
    ];
    const props = await render(source);
    await clanSort();
    await type(weight("Alice"), "25000");
    const updated = [
      { ...source[0], current_clan_name: "Zulu", current_clan_tag: "#ZULU" },
      source[1],
    ];
    await render(updated, props);
    expect(rowNames()).toEqual(["Alice", "Bob"]);
    if (action === "search")
      await type(host.querySelector('input[type="search"]')!, "a");
    if (action === "scope") {
      const main = [
        ...host.querySelectorAll<HTMLButtonElement>(
          '[aria-label="Missing weight pool"] button',
        ),
      ].find((node) => node.textContent?.startsWith("Main "))!;
      await click(main);
    }
    if (action === "refresh") await click(button("Refresh weights"));
    if (action === "sort") await clanSort();
    expect(rowNames()).toEqual(["Bob", "Alice"]);
    expect(weight("Alice").value).toBe("25000");
    expect(props.onSave).not.toHaveBeenCalled();
  },
);

it("does not move an empty focused box when metadata arrives", async () => {
  const source = [
    account("#A", "Alice", "Alpha"),
    account("#B", "Bob", "Bravo"),
  ];
  const props = await render(source);
  await clanSort();
  const alice = weight("Alice");
  await act(async () => alice.focus());
  await render(
    [
      { ...source[0], current_clan_name: "Zulu", current_clan_tag: "#ZULU" },
      source[1],
    ],
    props,
  );
  expect(rowNames()).toEqual(["Alice", "Bob"]);
  expect(document.activeElement).toBe(alice);
  await act(async () => alice.blur());
  expect(rowNames()).toEqual(["Bob", "Alice"]);
});

it("saves the entered weight for the original account after a metadata refresh", async () => {
  const source = [
    account("#A", "Alice", "Alpha"),
    account("#B", "Bob", "Bravo"),
  ];
  const save = vi.fn().mockResolvedValue(true);
  const props = await render(source, { onSave: save });
  await clanSort();
  await type(weight("Alice"), "25000");
  await render(
    [
      { ...source[0], current_clan_name: "Zulu", current_clan_tag: "#ZULU" },
      source[1],
    ],
    props,
  );
  await click(button("Save", rows()[0]));
  expect(save).toHaveBeenCalledExactlyOnceWith("#A", 125000);
});
