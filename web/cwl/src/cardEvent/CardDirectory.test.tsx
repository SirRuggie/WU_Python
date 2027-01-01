// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import CardDirectory from "./CardDirectory";
import type { CardGroup, Collection } from "./types";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api }));
const groups: CardGroup[] = [
  {
    id: "common_equipment",
    name: "Common Equipment",
    cards: [
      {
        id: "barbarian-puppet",
        name: "Barbarian Puppet",
        group_id: "common_equipment",
      },
    ],
  },
];
const member: Collection = {
  tag: "#PYY",
  player_name: "Fixture member",
  clan_name: "Family",
  groups: {},
  visible: true,
  visibility_revision: 0,
  updated_at: null,
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const denied = vi.fn();
const button = (name: string) =>
  [...host.querySelectorAll("button")].find(
    (node) =>
      node.textContent === name || node.getAttribute("aria-label") === name,
  )!;
async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 300));
  });
}
async function input(value: string) {
  const search = host.querySelector("input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(search, value);
    search.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await flush();
}
beforeEach(async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  window.history.replaceState({}, "", "/events/cards?tab=everyone");
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api.mockReset();
  denied.mockReset();
  api.mockImplementation(async (url: string) =>
    url.includes("/everyone/%23")
      ? { collection: member }
      : {
          accounts: [member],
          card_results: [{ card: groups[0].cards[0], have_spare: 1, need: 0 }],
          offset: 0,
          limit: 25,
          has_more: false,
        },
  );
  await act(async () =>
    root.render(<CardDirectory groups={groups} onDenied={denied} />),
  );
  await flush();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("shows the selected card and clears it while retaining a later member search", async () => {
  await input("barb");
  await act(async () => button("Barbarian Puppet").click());
  await flush();
  expect(host.textContent).toContain("Card: Barbarian Puppet");
  expect(
    host.querySelector('[aria-label="Selected card filter"]'),
  ).not.toBeNull();
  await input("member");
  let url = String(api.mock.calls.at(-1)![0]);
  expect(url).toContain("card=barbarian-puppet");
  expect(url).toContain("search=member");
  await act(async () => button("Clear card filter").click());
  await flush();
  url = String(api.mock.calls.at(-1)![0]);
  expect(new URL(url, "http://fixture").searchParams.get("card")).toBe("");
  expect(new URL(url, "http://fixture").searchParams.get("search")).toBe(
    "member",
  );
  expect(host.textContent).not.toContain("Card: Barbarian Puppet");
  expect(document.activeElement).toBe(host.querySelector("input"));
});

it("restores keyboard focus to the rendered member button after browser Back", async () => {
  await input("member");
  const origin = button("Fixture member");
  origin.focus();
  await act(async () => origin.click());
  await flush();
  expect(host.textContent).toContain("Fixture member’s cards");
  expect(origin.isConnected).toBe(false);
  await act(async () => {
    window.history.replaceState({}, "", "/events/cards?tab=everyone");
    window.dispatchEvent(new PopStateEvent("popstate", { state: {} }));
  });
  await flush();
  expect(host.querySelector("input")!.value).toBe("member");
  expect(document.activeElement).toBe(button("Fixture member"));
  expect(document.activeElement).not.toBe(origin);
});

async function rerender(active: boolean, refreshKey = 0) {
  await act(async () =>
    root.render(
      <CardDirectory
        groups={groups}
        onDenied={denied}
        active={active}
        refreshKey={refreshKey}
      />,
    ),
  );
  await flush();
}

it("re-reads Everyone on activation and Refresh while keeping search and card filter", async () => {
  await input("barb");
  await act(async () => button("Barbarian Puppet").click());
  await flush();
  await input("member");
  const before = api.mock.calls.length;
  await rerender(false);
  expect(api.mock.calls).toHaveLength(before);
  await rerender(true);
  expect(api.mock.calls).toHaveLength(before + 1);
  expect(host.querySelector("input")!.value).toBe("member");
  expect(host.textContent).toContain("Card: Barbarian Puppet");
  expect(String(api.mock.calls.at(-1)![0])).toContain("card=barbarian-puppet");
  await rerender(true, 1);
  expect(api.mock.calls).toHaveLength(before + 2);
  expect(String(api.mock.calls.at(-1)![0])).toContain("search=member");
});

it("refreshes both filtered list and open member and Back uses fresh results", async () => {
  await input("barb");
  await act(async () => button("Barbarian Puppet").click());
  await flush();
  await input("member");
  await act(async () => button("Fixture member").click());
  await flush();
  const before = api.mock.calls.length;
  await rerender(false);
  await rerender(true);
  expect(api.mock.calls).toHaveLength(before + 2);
  api.mockImplementation(async (url: string) =>
    url.includes("/everyone/%23")
      ? {
          collection: { ...member, player_name: "Updated member" },
        }
      : {
          accounts: [{ ...member, player_name: "Fresh list member" }],
          card_results: [],
          has_more: false,
        },
  );
  await rerender(true, 1);
  expect(api.mock.calls).toHaveLength(before + 4);
  expect(api.mock.calls.slice(-2).map(([url]) => String(url))).toEqual([
    expect.stringContaining("search=member&card=barbarian-puppet"),
    expect.stringContaining("/everyone/%23PYY"),
  ]);
  expect(host.textContent).toContain("Updated member’s cards");
  expect(host.textContent).toContain("Not entered yet");
  await act(async () => {
    window.history.replaceState({}, "", "/events/cards?tab=everyone");
    window.dispatchEvent(new PopStateEvent("popstate", { state: {} }));
  });
  await flush();
  expect(host.querySelector("input")!.value).toBe("member");
  expect(host.textContent).toContain("Card: Barbarian Puppet");
  expect(document.activeElement).toBe(button("Fresh list member"));
});

it.each(["list", "detail"])(
  "retains the successful refresh when %s fails",
  async (failed) => {
    await act(async () => button("Fixture member").click());
    await flush();
    api.mockImplementation(async (url: string) => {
      const detail = url.includes("/everyone/%23");
      if ((failed === "detail") === detail)
        throw new Error(`${failed} unavailable`);
      return detail
        ? { collection: { ...member, player_name: "Updated member" } }
        : {
            accounts: [{ ...member, player_name: "Fresh list member" }],
            card_results: [],
            has_more: false,
          };
    });
    await rerender(true, 1);
    expect(host.textContent).toContain(`${failed} unavailable`);
    expect(host.textContent).toContain(
      failed === "list" ? "Updated member’s cards" : "Fixture member’s cards",
    );
    expect(denied).toHaveBeenCalledTimes(1);
  },
);

it("returns keyboard focus to the member after Back to everyone", async () => {
  await input("member");
  await act(async () => button("Fixture member").click());
  await flush();
  await act(async () => button("Back to everyone").click());
  await flush();
  expect(document.activeElement).toBe(button("Fixture member"));
  expect(host.querySelector("input")!.value).toBe("member");
});

it("waits for the returned list before restoring focus after keyboard Back to everyone", async () => {
  await act(async () => button("Fixture member").click());
  await flush();
  let release: (value: unknown) => void = () => {};
  api.mockImplementation(
    () =>
      new Promise((resolve) => {
        release = resolve;
      }),
  );
  const back = button("Back to everyone");
  back.focus();
  await act(async () =>
    back.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true }),
    ),
  );
  // Native activation is dispatched explicitly in happy-dom.
  await act(async () => back.click());
  await flush();
  expect(host.textContent).toContain("Loading members…");
  expect(document.activeElement).not.toBe(host.querySelector("h2"));
  await act(async () =>
    release({
      accounts: [member],
      card_results: [],
      offset: 0,
      limit: 25,
      has_more: false,
    }),
  );
  await act(async () => new Promise((resolve) => setTimeout(resolve, 30)));
  expect(document.activeElement).toBe(button("Fixture member"));
});
