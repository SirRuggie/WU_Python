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
  expect(rowNames()).toEqual(["Bob", "Alice"]);
  await act(async () => {
    alice.blur();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(rowNames()).toEqual(["Bob", "Alice"]);
  expect(order).toHaveBeenLastCalledWith(["#B", "#A"]);
});

it.each(["search", "scope", "sort"])(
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
  await act(async () => {
    alice.blur();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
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

it("opens the selected player's Details before applying a pending clan reorder on a tap", async () => {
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
  const bob = button("Bob");
  await act(async () => {
    bob.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    bob.focus();
  });
  expect(rowNames()).toEqual(["Alice", "Bob"]);
  await act(async () => {
    bob.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
    bob.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(props.onEdit).toHaveBeenCalledExactlyOnceWith("#B");
  expect(rowNames()).toEqual(["Bob", "Alice"]);
});

it("keeps the order after refreshing dirty text and applies it after the text is cleared", async () => {
  const source = [
    account("#A", "Alice", "Alpha"),
    account("#B", "Bob", "Bravo"),
  ];
  const props = await render(source);
  await clanSort();
  await type(weight("Alice"), "25000");
  await render(
    [
      { ...source[0], current_clan_name: "Zulu", current_clan_tag: "#ZULU" },
      source[1],
    ],
    props,
  );
  await click(button("Refresh weights"));
  expect(rowNames()).toEqual(["Alice", "Bob"]);
  expect(weight("Alice").value).toBe("25000");
  await type(weight("Alice"), "");
  expect(rowNames()).toEqual(["Bob", "Alice"]);
});

it("finds only checked clanless players when searching for no clan", async () => {
  await render([
    account("#A", "Clanless"),
    account("#B", "Member", "Family"),
    { ...account("#C", "Unknown"), current_clan_checked_at: undefined },
  ]);
  await type(
    host.querySelector<HTMLInputElement>('input[type="search"]')!,
    "no clan",
  );
  expect(rowNames()).toEqual(["Clanless"]);
});

it("applies a waiting reorder after the key that clears the last draft finishes", async () => {
  const source = [
    account("#A", "Alice", "Alpha"),
    account("#B", "Bob", "Bravo"),
  ];
  const props = await render(source);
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
  await act(async () =>
    alice.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Backspace", bubbles: true }),
    ),
  );
  await type(alice, "");
  expect(rowNames()).toEqual(["Alice", "Bob"]);
  await act(async () => {
    alice.dispatchEvent(
      new KeyboardEvent("keyup", { key: "Backspace", bubbles: true }),
    );
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(rowNames()).toEqual(["Bob", "Alice"]);
  expect(weight("Alice").value).toBe("");
});

it("keeps the next keyboard target stable until the Tab press completes", async () => {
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
  const bob = button("Bob");
  await act(async () => {
    alice.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Tab", bubbles: true }),
    );
    bob.focus();
  });
  expect(rowNames()).toEqual(["Alice", "Bob"]);
  await act(async () => {
    bob.dispatchEvent(
      new KeyboardEvent("keyup", { key: "Tab", bubbles: true }),
    );
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(document.activeElement).toBe(bob);
  await click(bob);
  expect(props.onEdit).toHaveBeenCalledExactlyOnceWith("#B");
  expect(rowNames()).toEqual(["Bob", "Alice"]);
});

it("reconciles no-clan search membership during dirty clan ordering", async () => {
  const source = [
    account("#A", "Draft", "Alpha"),
    account("#B", "Stays"),
    account("#C", "Leaves"),
    { ...account("#D", "Arrives"), current_clan_checked_at: undefined },
  ];
  const props = await render(source);
  await clanSort();
  await type(weight("Draft"), "25000");
  await type(host.querySelector('input[type="search"]')!, "no clan");
  expect(rowNames()).toEqual(["Leaves", "Stays"]);
  await render(
    [
      source[0],
      source[1],
      account("#C", "Leaves", "Family"),
      account("#D", "Arrives"),
    ],
    props,
  );
  expect(rowNames()).toEqual(["Stays", "Arrives"]);
  await type(host.querySelector('input[type="search"]')!, "");
  expect(weight("Draft").value).toBe("25000");
  expect(props.onSave).not.toHaveBeenCalled();
});

it("defers search membership changes until the original tap activates", async () => {
  const source = [account("#A", "Draft", "Alpha"), account("#B", "Target")];
  const props = await render(source);
  await clanSort();
  await type(weight("Draft"), "25000");
  await type(host.querySelector('input[type="search"]')!, "no clan");
  const target = button("Target");
  await act(async () =>
    target.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })),
  );
  await render([source[0], account("#B", "Target", "Family")], props);
  expect(button("Target")).toBe(target);
  await act(async () => {
    target.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
    target.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(props.onEdit).toHaveBeenCalledExactlyOnceWith("#B");
  expect(rowNames()).toEqual([]);
});

it("keeps newly matched FWA players in the FWA group during a dirty hold", async () => {
  const source = [
    account("#A", "Draft", "Alpha"),
    {
      ...account("#B", "FWA"),
      current_clan_checked_at: undefined,
      clan_weight_managed: true,
    },
  ];
  const order = vi.fn();
  const props = await render([...source, account("#C", "Stays")], {
    onOrderChange: order,
  });
  await clanSort();
  await type(weight("Draft"), "25000");
  await type(host.querySelector('input[type="search"]')!, "no clan");
  await render(
    [
      source[0],
      { ...source[1], current_clan_checked_at: checked },
      account("#C", "Stays"),
    ],
    props,
  );
  expect(rowNames()).toEqual(["FWA", "Stays"]);
  expect(order).toHaveBeenLastCalledWith(["#B", "#C"]);
  expect(rows()[0].closest("section")?.textContent).toContain("FWA accounts");
});

it("keeps a no-longer-matching input until blur without losing its draft", async () => {
  const source = [account("#A", "Editing"), account("#B", "Stays")];
  const props = await render(source);
  await clanSort();
  await type(host.querySelector('input[type="search"]')!, "no clan");
  const input = weight("Editing");
  await act(async () => input.focus());
  await type(input, "25000");
  await render([account("#A", "Editing", "Family"), source[1]], props);
  expect(weight("Editing")).toBe(input);
  expect(document.activeElement).toBe(input);
  await act(async () => {
    input.blur();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(rowNames()).toEqual(["Stays"]);
  await type(host.querySelector('input[type="search"]')!, "");
  expect(weight("Editing").value).toBe("25000");
});

it("retains a newly matched row when it is focused and later stops matching", async () => {
  const source = [
    account("#A", "Draft", "Alpha"),
    account("#B", "New", "Family"),
  ];
  const props = await render(source);
  await clanSort();
  await type(weight("Draft"), "25000");
  await type(host.querySelector('input[type="search"]')!, "no clan");
  await render([source[0], account("#B", "New")], props);
  const input = weight("New");
  await act(async () => input.focus());
  await type(input, "27000");
  await render(source, props);
  expect(weight("New")).toBe(input);
  expect(document.activeElement).toBe(input);
  await act(async () => {
    input.blur();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(rowNames()).toEqual([]);
  await type(host.querySelector('input[type="search"]')!, "");
  expect(weight("New").value).toBe("27000");
});

it("activates a newly matched row through metadata changes during its tap", async () => {
  const source = [
    account("#A", "Draft", "Alpha"),
    account("#B", "New", "Family"),
  ];
  const props = await render(source);
  await clanSort();
  await type(weight("Draft"), "25000");
  await type(host.querySelector('input[type="search"]')!, "no clan");
  await render([source[0], account("#B", "New")], props);
  const target = button("New");
  await act(async () =>
    target.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })),
  );
  expect(button("New")).toBe(target);
  await render(source, props);
  expect(button("New")).toBe(target);
  await act(async () => {
    target.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
    target.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(props.onEdit).toHaveBeenCalledExactlyOnceWith("#B");
  expect(rowNames()).toEqual([]);
});
