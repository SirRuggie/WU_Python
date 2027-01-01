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
