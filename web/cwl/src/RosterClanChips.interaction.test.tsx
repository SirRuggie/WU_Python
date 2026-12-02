// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import RosterClanChips from "./RosterClanChips";
import { assignmentOptions, type RosterSnapshot } from "./roster";
it("hides empty clans, reveals the correct count, preserves assign options, and resets on season", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const roster = {
    revision: 1,
    undo: null,
    accounts: [],
    clans: [
      {
        tag: "#P",
        name: "Empty One",
        pool: "main",
        archived: false,
        capacity: 15,
      },
      {
        tag: "#Q",
        name: "Empty Two",
        pool: "main",
        archived: false,
        capacity: 15,
      },
    ],
  } as unknown as RosterSnapshot;
  const render = (season: string) =>
    root.render(
      <RosterClanChips
        key={season}
        roster={roster}
        pool="main"
        selectedTags={[]}
        onSelect={() => {}}
        disabled={false}
      />,
    );
  try {
    await act(async () => render("1"));
    expect(host.textContent).toContain("No clans have players yet");
    expect(host.textContent).toContain("+2 clans with no players");
    expect(host.textContent).not.toContain("Empty One");
    expect(assignmentOptions(roster.clans).map((clan) => clan.tag)).toEqual([
      "#P",
      "#Q",
    ]);
    await act(async () => host.querySelector("button")!.click());
    expect(host.textContent).toContain("Empty One");
    expect(host.textContent).toContain("Empty Two");
    await act(async () => render("2"));
    expect(host.textContent).not.toContain("Empty One");
  } finally {
    act(() => root.unmount());
    host.remove();
  }
});
it("the Assign panel still offers an empty hosting clan", async () => {
  const { default: AssignPanel } = await import("./RosterAssignPanel");
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const roster = {
    revision: 1,
    undo: null,
    accounts: [
      {
        tag: "#QG02CY8LG",
        player_name: "Aurora",
        pool: "main",
        assigned_clan_tag: null,
        effective_weight: 170000,
      },
    ],
    clans: [
      {
        tag: "#P",
        name: "Empty One",
        pool: "main",
        archived: false,
        capacity: 15,
        assigned_count: 0,
      },
    ],
  } as unknown as RosterSnapshot;
  try {
    await act(async () =>
      root.render(
        <AssignPanel
          roster={roster}
          selectedAccounts={roster.accounts}
          hiddenTags={[]}
          busy={false}
          trigger={null}
          onClose={() => {}}
          onAssign={async () => true}
        />,
      ),
    );
    const destination = [
      ...document.querySelectorAll<HTMLButtonElement>("dialog button"),
    ].find((button) => button.textContent?.includes("Empty One"));
    expect(destination).toBeTruthy();
    expect(destination!.disabled).toBe(false);
  } finally {
    act(() => root.unmount());
    host.remove();
  }
});
it("uses singular for one empty clan", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () =>
      root.render(
        <RosterClanChips
          roster={
            {
              accounts: [],
              clans: [
                {
                  tag: "#P",
                  name: "Empty",
                  pool: "main",
                  archived: false,
                  capacity: 15,
                },
              ],
            } as unknown as RosterSnapshot
          }
          pool="main"
          selectedTags={[]}
          onSelect={() => {}}
          disabled={false}
        />,
      ),
    );
    expect(host.querySelector("button")?.textContent).toBe(
      "+1 clan with no players",
    );
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

describe("desktop clan scrolling", () => {
  let host: HTMLDivElement;
  let root: Root;
  let desktop: boolean;
  let reduced: boolean;
  let mediaChange: (() => void) | undefined;
  const select = vi.fn();
  const roster = {
    accounts: [
      { tag: "#A", assigned_clan_tag: "#P", effective_weight: 170000 },
      { tag: "#B", assigned_clan_tag: "#Q", effective_weight: 170000 },
      { tag: "#C", assigned_clan_tag: "#R", effective_weight: 170000 },
    ],
    clans: [
      { tag: "#P", name: "Main clan", pool: "main", capacity: 15 },
      { tag: "#Q", name: "Lazy one", pool: "lazy", capacity: 15 },
      { tag: "#R", name: "Lazy two", pool: "lazy", capacity: 15 },
      { tag: "#S", name: "Empty clan", pool: "lazy", capacity: 15 },
    ],
  } as unknown as RosterSnapshot;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    desktop = true;
    reduced = false;
    mediaChange = undefined;
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query) =>
        ({
          get matches() {
            return query.includes("prefers-reduced-motion") ? reduced : desktop;
          },
          addEventListener: (_type: string, listener: () => void) => {
            mediaChange = listener;
          },
          removeEventListener() {},
        }) as unknown as MediaQueryList,
    );
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    vi.restoreAllMocks();
    select.mockReset();
  });

  async function render({ overflow = true, busy = false } = {}) {
    await act(async () =>
      root.render(
        <RosterClanChips
          roster={roster}
          pool="all"
          selectedTags={[]}
          onSelect={select}
          disabled={busy}
        />,
      ),
    );
    const row = host.querySelector<HTMLDivElement>(".roster-clan-chips")!;
    Object.defineProperties(row, {
      clientWidth: { configurable: true, value: 500 },
      scrollWidth: { configurable: true, value: overflow ? 1100 : 500 },
    });
    row.getBoundingClientRect = () => ({ left: 100 }) as DOMRect;
    // These starts cross from Main to Lazy and end at the empty-clan control.
    const offsets = [0, 264, 512, 760];
    row
      .querySelectorAll<HTMLElement>(
        ".roster-clan-chip, .roster-clan-empty-reveal",
      )
      .forEach((card, index) => {
        card.getBoundingClientRect = () =>
          ({ left: 102 + offsets[index] - row.scrollLeft }) as DOMRect;
      });
    row.scrollTo = vi.fn((options?: ScrollToOptions | number) => {
      row.scrollLeft =
        typeof options === "number"
          ? options
          : (options?.left ?? row.scrollLeft);
      row.dispatchEvent(new Event("scroll"));
    });
    await act(async () => row.dispatchEvent(new Event("scroll")));
    return row;
  }

  const arrow = (direction: "previous" | "next") =>
    host.querySelector<HTMLButtonElement>(
      `[aria-label="Scroll to ${direction} clan"]`,
    );

  it("names the group and steps card starts across groups without selecting", async () => {
    const row = await render();
    expect(row.getAttribute("role")).toBe("group");
    expect(row.getAttribute("aria-label")).toBe("Hosting clan filters");
    expect(arrow("previous")!.disabled).toBe(true);
    expect(arrow("next")!.disabled).toBe(false);
    expect(row.contains(arrow("next"))).toBe(false);
    const next = arrow("next")!;
    next.focus();
    await act(async () =>
      next.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 })),
    );
    expect(row.scrollTo).toHaveBeenLastCalledWith({
      left: 264,
      behavior: "smooth",
    });
    expect(document.activeElement).toBe(next);
    expect(select).not.toHaveBeenCalled();
    expect(arrow("previous")!.disabled).toBe(false);
    await act(async () =>
      arrow("next")!.dispatchEvent(
        new MouseEvent("click", { bubbles: true, detail: 1 }),
      ),
    );
    expect(row.scrollTo).toHaveBeenLastCalledWith({
      left: 512,
      behavior: "smooth",
    });
    await act(async () => arrow("next")!.click());
    // The final empty-clan button is clamped to the actual end of the strip.
    expect(row.scrollTo).toHaveBeenLastCalledWith({
      left: 600,
      behavior: "instant",
    });
    expect(arrow("next")!.disabled).toBe(true);
    await act(async () => arrow("previous")!.click());
    expect(row.scrollTo).toHaveBeenLastCalledWith({
      left: 512,
      behavior: "instant",
    });
    await act(async () =>
      host.querySelector<HTMLButtonElement>(".roster-clan-chip")!.click(),
    );
    expect(select).toHaveBeenCalledExactlyOnceWith("#P");
  });

  it.each(["reduced motion", "keyboard"])(
    "scrolls instantly for %s",
    async (mode) => {
      reduced = mode === "reduced motion";
      const row = await render();
      await act(async () =>
        arrow("next")!.dispatchEvent(
          new MouseEvent("click", {
            bubbles: true,
            detail: mode === "keyboard" ? 0 : 1,
          }),
        ),
      );
      expect(row.scrollTo).toHaveBeenCalledWith({
        left: 264,
        behavior: "instant",
      });
    },
  );

  it("omits navigation when the cards fit", async () => {
    await render({ overflow: false });
    expect(arrow("previous")).toBeNull();
    expect(arrow("next")).toBeNull();
  });

  it("omits navigation at phone widths and responds to width changes", async () => {
    desktop = false;
    await render();
    expect(window.matchMedia).toHaveBeenCalledWith("(min-width: 651px)");
    expect(arrow("next")).toBeNull();
    desktop = true;
    await act(async () => mediaChange!());
    expect(arrow("next")).not.toBeNull();
    desktop = false;
    await act(async () => mediaChange!());
    expect(arrow("next")).toBeNull();
  });

  it("shows overflow arrows at desktop width when pointer and hover are unavailable", async () => {
    vi.mocked(window.matchMedia).mockImplementation(
      (query) =>
        ({
          matches: query === "(min-width: 651px)",
          addEventListener() {},
          removeEventListener() {},
        }) as unknown as MediaQueryList,
    );
    await render();
    expect(window.matchMedia("(hover: hover)").matches).toBe(false);
    expect(window.matchMedia("(pointer: fine)").matches).toBe(false);
    expect(arrow("previous")).not.toBeNull();
    expect(arrow("next")).not.toBeNull();
  });

  it("keeps scroll controls usable while clan filtering is busy", async () => {
    const row = await render({ busy: true });
    expect(
      host.querySelector<HTMLButtonElement>(".roster-clan-chip")!.disabled,
    ).toBe(true);
    expect(arrow("next")!.disabled).toBe(false);
    await act(async () => arrow("next")!.click());
    expect(row.scrollTo).toHaveBeenCalledWith({
      left: 264,
      behavior: "instant",
    });
    expect(select).not.toHaveBeenCalled();
  });
});
