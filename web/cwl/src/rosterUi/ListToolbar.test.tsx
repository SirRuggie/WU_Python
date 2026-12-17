// @vitest-environment happy-dom
import { readFileSync } from "node:fs";
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ActionPanel from "../ActionPanel";
import SectionTabs from "../SectionTabs";
import AppliedFilters from "./AppliedFilters";
import { Chip, Input } from "./primitives";
import FiltersTrigger from "./FiltersTrigger";
import ListToolbar from "./ListToolbar";
import SortTrigger from "./SortTrigger";

let host: HTMLDivElement, root: Root;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/fixture");
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockImplementation(
    function (this: HTMLElement) {
      return this.isConnected
        ? ([new DOMRect(0, 0, 44, 44)] as unknown as DOMRectList)
        : ([] as unknown as DOMRectList);
    },
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

it("keeps scope, Filters, Sort and actions in reading order, with optional slots", async () => {
  await act(async () =>
    root.render(
      <ListToolbar
        search={<Input type="search" aria-label="Find fixture" />}
        scope={
          <SectionTabs
            mode="segmented"
            label="Scope"
            value="all"
            items={[
              { id: "all", label: "All" },
              { id: "main", label: "Main" },
            ]}
            onChange={() => {}}
          />
        }
        filters={<FiltersTrigger count={2} open={false} />}
        sort={<SortTrigger label="Name" />}
        actions={<button>Existing action</button>}
      />,
    ),
  );
  const toolbar = host.querySelector(".list-toolbar")!;
  expect(
    toolbar.firstElementChild
      ?.querySelector('input[type="search"]')
      ?.getAttribute("aria-label"),
  ).toBe("Find fixture");
  const controls = [...host.querySelectorAll("button")];
  expect(
    controls.map(
      (button) => button.getAttribute("aria-label") || button.textContent,
    ),
  ).toEqual([
    "All",
    "Main",
    "Filters, 2 active",
    "Sort: Name",
    "Existing action",
  ]);
  expect(host.querySelector('[aria-label="Scope"]')?.getAttribute("role")).toBe(
    "group",
  );
  expect(controls[0].getAttribute("aria-pressed")).toBe("true");
  expect(controls[2].getAttribute("aria-expanded")).toBe("false");
  await act(async () =>
    root.render(
      <ListToolbar filters={<FiltersTrigger count={0} open={false} />} />,
    ),
  );
  expect(host.querySelectorAll("button")).toHaveLength(1);
  expect(host.textContent).toBe("");
  expect(host.querySelector("button")?.getAttribute("aria-label")).toBe(
    "Filters",
  );
});

it("opens the existing ActionPanel, traps Tab and returns focus after native Escape cancel", async () => {
  function Harness() {
    const [open, setOpen] = useState(false);
    const [trigger, setTrigger] = useState<HTMLElement | null>(null);
    return (
      <>
        <ListToolbar
          filters={
            <FiltersTrigger
              count={1}
              open={open}
              onClick={(event) => {
                setTrigger(event.currentTarget);
                setOpen(true);
              }}
            />
          }
        />
        {open && (
          <ActionPanel
            title="Filter fixture"
            trigger={trigger}
            onClose={() => setOpen(false)}
          >
            <button>Filter option</button>
          </ActionPanel>
        )}
      </>
    );
  }
  await act(async () => root.render(<Harness />));
  const trigger = host.querySelector<HTMLButtonElement>("button")!;
  await act(async () => trigger.click());
  const dialog = document.querySelector<HTMLDialogElement>("dialog")!;
  expect(dialog.open).toBe(true);
  expect(trigger.getAttribute("aria-expanded")).toBe("true");
  const option = [...dialog.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent === "Filter option",
  )!;
  option.focus();
  await act(async () =>
    option.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: "Tab",
        bubbles: true,
        cancelable: true,
      }),
    ),
  );
  expect(document.activeElement).toBe(
    dialog.querySelector('[aria-label="Close panel"]'),
  );
  await act(async () =>
    dialog.dispatchEvent(
      new Event("cancel", { bubbles: false, cancelable: true }),
    ),
  );
  await act(
    async () =>
      new Promise<void>((resolve) => requestAnimationFrame(() => resolve())),
  );
  expect(document.querySelector("dialog")).toBeNull();
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(trigger);
});

it("allows a scope and actions without a Filters slot", async () => {
  await act(async () =>
    root.render(
      <ListToolbar
        scope={<button>Main</button>}
        actions={<button>Add signup</button>}
      />,
    ),
  );
  expect(
    [...host.querySelectorAll("button")].map((item) => item.textContent),
  ).toEqual(["Main", "Add signup"]);
});

it("owns the icon-only filter name, tooltip and positive count badge", async () => {
  await act(async () =>
    root.render(
      <FiltersTrigger
        count={2}
        open={false}
        aria-label="Old page label"
        title="Old tooltip"
      />,
    ),
  );
  const button = host.querySelector("button")!;
  expect(button.textContent).toBe("");
  expect(button.querySelector("svg")).not.toBeNull();
  expect(button.getAttribute("aria-label")).toBe("Filters, 2 active");
  expect(button.title).toBe("Filters, 2 active");
  expect(button.dataset.filterCount).toBe("2");
  await act(async () => root.render(<FiltersTrigger count={0} open={true} />));
  expect(button.getAttribute("aria-label")).toBe("Filters");
  expect(button.title).toBe("Filters");
  expect(button.hasAttribute("data-filter-count")).toBe(false);
  expect(button.getAttribute("aria-expanded")).toBe("true");
});

it("uses one unrotated gold drop for a positive filter count", async () => {
  const css = readFileSync("src/rosterUi/FiltersTrigger.css", "utf8");
  const badgeRules = css.match(
    /\.roster-filters-trigger\[data-filter-count\]::after\s*\{([^}]+)\}/,
  )?.[1];
  expect(badgeRules).toBeDefined();
  expect(badgeRules).toContain("content: attr(data-filter-count)");
  expect(badgeRules).toContain("border-radius: 50% 50% 50% 0");
  expect(badgeRules).toContain("box-sizing: border-box");
  expect(badgeRules).toContain("min-width: 18px");
  expect(badgeRules).toContain("height: 18px");
  expect(badgeRules).toContain("top: -2px");
  expect(badgeRules).toContain("right: -1px");
  expect(badgeRules).toContain("font-weight: 600");
  expect(badgeRules).toContain("pointer-events: none");
  expect(badgeRules).not.toMatch(/transform\s*:/);
  expect(css).not.toContain("::before");

  await act(async () =>
    root.render(<FiltersTrigger count={12} open={false} />),
  );
  const button = host.querySelector("button")!;
  expect(button.dataset.filterCount).toBe("12");
  expect(button.getAttribute("aria-label")).toBe("Filters, 12 active");
  await act(async () =>
    root.render(<FiltersTrigger count={-1} open={false} />),
  );
  expect(button.hasAttribute("data-filter-count")).toBe(false);
});

it("shares the search icon and preserves explicit query and clear handlers", async () => {
  function SearchFixture() {
    const [query, setQuery] = useState("Fixture");
    return (
      <Input
        type="search"
        aria-label="Search fixture"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onClear={() => setQuery("")}
      />
    );
  }
  await act(async () => root.render(<SearchFixture />));
  const input = host.querySelector("input")!;
  expect(host.querySelector(".roster-ui-input-icon")).not.toBeNull();
  expect(input.value).toBe("Fixture");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Clear search"]')!
      .click(),
  );
  expect(input.value).toBe("");
  expect(host.querySelector('[aria-label="Clear search"]')).toBeNull();
});

it("removes one chip and offers Clear all only for two or more chips", async () => {
  function ChipFixture() {
    const [chips, setChips] = useState(["Missing weight", "TH 16"]);
    return (
      <AppliedFilters onClear={() => setChips([])}>
        {chips.map((label) => (
          <Chip
            key={label}
            removeLabel={`Remove ${label}`}
            onRemove={() =>
              setChips((current) => current.filter((value) => value !== label))
            }
          >
            {label}
          </Chip>
        ))}
      </AppliedFilters>
    );
  }
  await act(async () => root.render(<ChipFixture />));
  expect(host.querySelectorAll(".roster-ui-chip")).toHaveLength(2);
  expect(host.textContent).toContain("Clear all");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Remove TH 16"]')!
      .click(),
  );
  expect(host.querySelectorAll(".roster-ui-chip")).toHaveLength(1);
  expect(host.textContent).toContain("Missing weight");
  expect(host.textContent).not.toContain("Clear all");
  await act(async () => root.render(<ChipFixture key="reset" />));
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.textContent === "Clear all")!
      .click(),
  );
  expect(host.querySelector(".applied-filters")).toBeNull();
});

it("ignores empty conditional text when counting applied chips", async () => {
  await act(async () =>
    root.render(
      <AppliedFilters onClear={() => {}}>
        {""}
        {false}
        {null}
      </AppliedFilters>,
    ),
  );
  expect(host.querySelector(".applied-filters")).toBeNull();
  await act(async () =>
    root.render(
      <AppliedFilters onClear={() => {}}>
        {""}
        <Chip onRemove={() => {}}>Missing weight</Chip>
        {false}
      </AppliedFilters>,
    ),
  );
  expect(host.querySelectorAll(".roster-ui-chip")).toHaveLength(1);
  expect(host.textContent).not.toContain("Clear all");
});

it("keeps Filters, Sort and actions in a single wrap unit after search and scope", async () => {
  await act(async () =>
    root.render(
      <ListToolbar
        search={<Input type="search" aria-label="Find fixture" />}
        scope={<button>All clans</button>}
        filters={<FiltersTrigger count={1} open={false} />}
        sort={<SortTrigger label="Name" />}
        actions={<button>Page action</button>}
      />,
    ),
  );
  const toolbar = host.querySelector(".list-toolbar")!;
  expect(toolbar.children).toHaveLength(3);
  expect(toolbar.children[0].querySelector("input")).not.toBeNull();
  expect(toolbar.children[1].textContent).toBe("All clans");
  const tools = toolbar.children[2];
  expect(tools.classList.contains("list-toolbar-tools")).toBe(true);
  expect(
    [...tools.children].map(
      (control) => control.getAttribute("aria-label") || control.textContent,
    ),
  ).toEqual(["Filters, 1 active", "Sort: Name", "Page action"]);
  await act(async () =>
    root.render(<ListToolbar scope={<button>All clans</button>} />),
  );
  expect(host.querySelector(".list-toolbar-tools")).toBeNull();
});
