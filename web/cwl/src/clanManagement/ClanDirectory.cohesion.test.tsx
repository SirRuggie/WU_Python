// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanDirectory from "./ClanDirectory";
vi.mock("../clanLogs/useClanLogs", () => ({
  useClanLogs: () => ({ rows: [], loading: false, failures: [] }),
}));
const clans = [
  { tag: "#AAA", name: "North", type: "FWA", logo: "" },
  { tag: "#BBB", name: "South", type: "Tactical", logo: "" },
  { tag: "#CCC", name: "Paused", type: "Awaiting", logo: "" },
];
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const onAdd = vi.fn();
function Harness() {
  const [query, onQuery] = useState(""),
    [clanType, onType] = useState("");
  return (
    <ClanDirectory
      clans={clans}
      query={query}
      onQuery={onQuery}
      clanType={clanType}
      onType={onType}
      disabled={false}
      loading={false}
      error=""
      onRetry={() => {}}
      onSelect={() => {}}
      onAdd={onAdd}
    />
  );
}
beforeEach(async () => {
  onAdd.mockReset();
  vi.spyOn(HTMLDialogElement.prototype, "showModal").mockImplementation(
    function (this: HTMLDialogElement) {
      this.open = true;
    },
  );
  vi.spyOn(HTMLDialogElement.prototype, "close").mockImplementation(function (
    this: HTMLDialogElement,
  ) {
    this.open = false;
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(<Harness />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
async function click(text: string, inPanel = false) {
  await act(async () =>
    [
      ...document.querySelectorAll<HTMLButtonElement>(
        inPanel ? "dialog button" : ".clan-directory-page button",
      ),
    ]
      .find(
        (button) =>
          (text.startsWith("Filters")
            ? button.getAttribute("aria-label")
            : button.textContent?.trim()) === text,
      )!
      .click(),
  );
}
it("defaults to active and keeps Awaiting as its counted separate scope", async () => {
  expect(host.querySelectorAll(".clan-directory-card")).toHaveLength(2);
  expect(host.textContent).toContain("2 active");
  expect(host.querySelector('button[aria-pressed="true"]')?.textContent).toBe(
    "Active",
  );
  await click("Awaiting 1");
  expect(host.querySelectorAll(".clan-directory-card")).toHaveLength(1);
  expect(host.querySelector(".clan-directory-card")?.textContent).toContain(
    "Paused",
  );
  expect(host.textContent).toContain("1 awaiting");
});
it("applies clan type from Filters and exposes a removable filter chip", async () => {
  await click("Filters");
  const fwa = document.querySelector<HTMLInputElement>(
    'dialog input[value="FWA"]',
  )!;
  await act(async () => fwa.click());
  expect(host.querySelectorAll(".clan-directory-card")).toHaveLength(2);
  await click("Apply", true);
  expect(host.querySelectorAll(".clan-directory-card")).toHaveLength(1);
  expect(host.textContent).toContain("1 of 2 active");
  expect(host.querySelector(".clan-directory-card")?.textContent).toContain(
    "North",
  );
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Clear clan type"]')!
      .click(),
  );
  expect(host.querySelectorAll(".clan-directory-card")).toHaveLength(2);
});
it("puts Add clan last and keeps its shared primary style and icon", async () => {
  const toolbar = host.querySelector(".list-toolbar")!;
  const last = toolbar.querySelector(".list-toolbar-tools")!.lastElementChild!;
  expect(last.textContent).toBe("Add clan");
  expect(last.classList.contains("is-primary")).toBe(true);
  expect(last.querySelector("svg")).not.toBeNull();
  await click("Add clan");
  expect(onAdd).toHaveBeenCalledOnce();
});

it("clears a search without leaving the Awaiting scope", async () => {
  await click("Awaiting 1");
  expect(
    [...host.querySelectorAll("button")].some(
      (button) => button.textContent === "Clear filters",
    ),
  ).toBe(false);
  await act(async () => {
    const search = host.querySelector<HTMLInputElement>(
      'input[type="search"]',
    )!;
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(search, "Paused");
    search.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("Clear filters");
  expect(host.querySelector('button[aria-pressed="true"]')?.textContent).toBe(
    "Awaiting 1",
  );
  expect(host.querySelectorAll(".clan-directory-card")).toHaveLength(1);
});

it("keeps the compact Filters trigger named and reports its active count", async () => {
  const trigger = host.querySelector<HTMLButtonElement>(
    ".roster-filters-trigger",
  )!;
  expect(trigger.getAttribute("aria-label")).toBe("Filters");
  expect(trigger.title).toBe("Filters");
  expect(trigger.hasAttribute("data-filter-count")).toBe(false);
  expect(trigger.querySelector("svg")).not.toBeNull();
  await click("Filters");
  await act(async () =>
    document
      .querySelector<HTMLInputElement>('dialog input[value="FWA"]')!
      .click(),
  );
  await click("Apply", true);
  expect(trigger.getAttribute("aria-label")).toBe("Filters, 1 active");
  expect(trigger.title).toBe("Filters, 1 active");
  expect(trigger.getAttribute("aria-description")).toBe(
    "1 active clan type filter",
  );
  expect(trigger.dataset.filterCount).toBe("1");
});
