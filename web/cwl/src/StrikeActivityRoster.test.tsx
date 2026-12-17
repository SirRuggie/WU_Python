// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, it, expect, vi } from "vitest";
import StrikeActivityRoster from "./StrikeActivityRoster";
vi.mock("./useCompactPreview", () => ({ default: () => false }));
import type { ActivityAccount } from "./strikeActivityView";

const activityTrigger = () =>
  document.querySelector<HTMLButtonElement>(
    '[aria-label="Actions for Activity"]',
  )!;
async function openActivityMenu() {
  if (!document.querySelector('[role="menu"]'))
    await act(async () => activityTrigger().click());
}
const activityItem = (text: string) =>
  [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
    (item) =>
      (text.startsWith("Filters")
        ? item.getAttribute("aria-label")
        : item.textContent?.trim()) === text,
  );
async function chooseActivity(text: string) {
  await openActivityMenu();
  const item = activityItem(text)!;
  await act(async () => item.click());
}
const row: ActivityAccount = {
  player_tag: "#PYY",
  player_name: "Fixture healthy",
  current_clan_tag: "#PQQ",
  current_clan_name: "Family",
  town_hall: 16,
  weight: 149000,
  active_strikes: 0,
  total_strikes: 0,
  marked_for_replacement: false,
  status: "active",
  quiet_days: 0,
  last_seen_at: "2026-11-01T12:00:00Z",
  missed_attacks: 0,
  observed_attacks: 0,
  no_attack_wars: 0,
  observed_wars: 3,
  attacked_wars: 3,
  skipped_raid_weekends: 0,
};
let host: HTMLDivElement, root: Root;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/strikes?view=all");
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
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            accounts: [
              row,
              {
                ...row,
                player_tag: "#PQQ",
                player_name: "Risk fixture",
                active_strikes: 3,
                total_strikes: 3,
                marked_for_replacement: true,
                status: "risk",
                quiet_days: 14,
                no_attack_wars: 3,
                attacked_wars: 0,
                missed_attacks: 6,
                observed_attacks: 6,
              },
            ],
            clans: [{ tag: "#PQQ", name: "Family" }],
          }),
        ),
    ),
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("keeps known strikes on a cold activity view and fills signals when refresh completes", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch)
    .mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          accounts: [
            {
              ...row,
              active_strikes: 3,
              total_strikes: 5,
              quiet_days: null,
              activity_unavailable: true,
            },
          ],
          clans: [{ tag: "#PQQ", name: "Family" }],
          activity_updating: true,
          activity_warning:
            "Activity unavailable. Strike rows remain available.",
        }),
      ),
    )
    .mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          accounts: [
            { ...row, active_strikes: 3, total_strikes: 5, quiet_days: 7 },
          ],
          clans: [{ tag: "#PQQ", name: "Family" }],
          activity_updating: false,
          activity_checked_at: "2026-11-04T06:00:00Z",
          activity_warning: null,
          activity_as_of: "Activity as of 06:00 UTC",
        }),
      ),
    );
  const choose = vi.fn();
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={choose} />),
  );
  expect(host.querySelector(".strike-activity-as-of")?.textContent).toBe(
    "Loading activity…",
  );
  expect(host.textContent).not.toContain("Activity unavailable");
  expect(host.querySelector(".notice.error")).toBeNull();
  expect(host.querySelector(".strike-activity-tabs small")?.textContent).toBe(
    "…",
  );
  expect(host.textContent).not.toContain("Quiet 0d");
  expect(host.textContent).not.toContain("No activity yet");
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(host.textContent).not.toContain("Activity unavailable");
  expect(host.textContent).toContain("Quiet 7d");
  expect(host.querySelector(".strike-activity-as-of")?.textContent).toBe(
    "Activity as of 06:00 UTC",
  );
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".strike-activity-row")!.click(),
  );
  expect(choose.mock.calls[0][0].active_strikes).toBe(3);
  expect(choose.mock.calls[0][0].total_strikes).toBe(5);
  await act(async () => vi.advanceTimersByTimeAsync(20000));
  expect(fetch).toHaveBeenCalledTimes(2);
});
it("keeps cached activity time and counts visible while its refresh runs", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValueOnce(
    new Response(
      JSON.stringify({
        accounts: [row],
        clans: [{ tag: "#PQQ", name: "Family" }],
        activity_updating: true,
        activity_checked_at: "2026-11-04T06:00:00Z",
        activity_as_of: "Activity as of 06:00 UTC",
        activity_warning: "Activity as of 06:00 UTC",
      }),
    ),
  );
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  expect(host.querySelector(".strike-activity-as-of")?.textContent).toContain(
    "Activity as of 06:00 UTC",
  );
  expect(
    host.querySelector(".strike-activity-freshness [role=status]")?.textContent,
  ).toContain("Refreshing activity…");
  expect(host.textContent).not.toContain("Loading activity…");
  const counts = [...host.querySelectorAll(".strike-activity-tabs small")].map(
    (count) => count.textContent,
  );
  expect(counts).not.toContain("…");
  const all = [...host.querySelectorAll(".strike-activity-tabs button")].find(
    (button) => button.textContent?.startsWith("All"),
  );
  expect(all?.querySelector("small")?.textContent).toBe("1");
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
});

it("shows an activity error after refresh failure rather than a loading notice", async () => {
  vi.mocked(fetch).mockResolvedValueOnce(
    new Response(
      JSON.stringify({
        accounts: [{ ...row, quiet_days: null, activity_unavailable: true }],
        clans: [{ tag: "#PQQ", name: "Family" }],
        activity_updating: false,
        activity_warning: "Activity unavailable. Strike rows remain available.",
      }),
    ),
  );
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  expect(host.querySelector(".notice.error")?.textContent).toBe(
    "Activity unavailable. Strike rows remain available.",
  );
  expect(host.textContent).not.toContain("Loading activity");
});
it("loads the family once, keeps weight tool closed, and row selection only navigates", async () => {
  const choose = vi.fn();
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={choose} />),
  );
  expect(host.textContent).toContain("Showing 2 of 2");
  expect(host.textContent).not.toContain("at risk");
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(2);
  expect(host.textContent).toContain("Quiet 0d");
  expect(host.textContent).toContain("Missed last 3 wars");
  expect(vi.mocked(fetch).mock.calls).toHaveLength(1);
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".strike-activity-row")!.click(),
  );
  expect(choose.mock.calls[0][0].player_name).toBe("Fixture healthy");
  expect(
    vi
      .mocked(fetch)
      .mock.calls.every(
        ([, options]) => !options?.method || options.method === "GET",
      ),
  ).toBe(true);
});
it("replacements alias starts with marked filter and preserves URL changes", async () => {
  history.replaceState({}, "", "/replacements");
  await act(async () =>
    root.render(<StrikeActivityRoster markedDefault onChoose={vi.fn()} />),
  );
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
  const all = [
    ...host.querySelectorAll<HTMLButtonElement>(".strike-activity-tabs button"),
  ].find((b) => b.textContent?.startsWith("All"))!;
  await act(async () => all.click());
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(2);
  expect(new URLSearchParams(location.search).get("marked")).toBe("0");
});
it("permission loss clears loaded protected rows", async () => {
  const denied = vi.fn();
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} onDenied={denied} />),
  );
  vi.mocked(fetch).mockImplementation(
    async () =>
      new Response(JSON.stringify({ error: "No strike access" }), {
        status: 403,
      }),
  );
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('button[aria-label="Refresh"]')!
      .click(),
  );
  expect(denied).toHaveBeenCalledOnce();
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(0);
  expect(host.querySelector("[role=alert]")).not.toBeNull();
});

it("selection controls are manager-only and Select all covers the current filter", async () => {
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} canManage={false} />),
  );
  await openActivityMenu();
  expect(activityItem("Copy list")).toBeDefined();
  expect(activityItem("Select accounts")).toBeUndefined();
  await act(async () =>
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })),
  );
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} canManage />),
  );
  await chooseActivity("Select accounts");
  const all = [...host.querySelectorAll("button")].find(
    (button) => button.textContent === "Select all (2)",
  )!;
  await act(async () => all.click());
  expect(
    host.querySelectorAll('input[aria-label^="Select "]:checked'),
  ).toHaveLength(2);
  expect(host.textContent).toContain("2 selected");
});

it("failure shows unavailable counts instead of a false zero summary", async () => {
  vi.mocked(fetch).mockImplementation(
    async () =>
      new Response(JSON.stringify({ error: "Fixture unavailable" }), {
        status: 503,
        headers: { "X-Read-Retries-Exhausted": "1" },
      }),
  );
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  expect(host.textContent).toContain("Activity unavailable");
  expect(host.textContent).toContain("Fixture unavailable");
});

it("state-driven filters and explicit Discard clear selection", async () => {
  const choose = vi.fn();
  await act(async () =>
    root.render(
      <StrikeActivityRoster state="?view=all" onChoose={choose} canManage />,
    ),
  );
  await chooseActivity("Select accounts");
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((button) => button.textContent === "Select all (2)")!
      .click(),
  );
  expect(host.textContent).toContain("2 selected");
  expect(
    host.querySelector('[aria-label="Selected accounts"]')!.textContent,
  ).toContain("Fixture healthy");
  await act(async () =>
    root.render(
      <StrikeActivityRoster
        state="?view=all&q=Risk"
        onChoose={choose}
        canManage
      />,
    ),
  );
  expect(
    host.querySelector('[aria-label="Mark selected replacements"]'),
  ).toBeNull();
  expect(host.textContent).toContain(
    "Account selection cleared because the filters changed.",
  );
  await chooseActivity("Select accounts");
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((button) => button.textContent === "Select all (1)")!
      .click(),
  );
  await act(async () =>
    root.render(
      <StrikeActivityRoster
        state="?view=all&q=Risk"
        selectionReset={1}
        onChoose={choose}
        canManage
      />,
    ),
  );
  expect(
    host.querySelector('[aria-label="Mark selected replacements"]'),
  ).toBeNull();
});

it("disables oversized Select all and explains how to enable it", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            accounts: Array.from({ length: 125 }, (_, n) => ({
              ...row,
              player_tag: `#P${n}`,
            })),
            clans: [{ tag: "#PQQ", name: "Family" }],
          }),
        ),
    ),
  );
  await act(async () =>
    root.render(
      <StrikeActivityRoster state="?view=all" onChoose={vi.fn()} canManage />,
    ),
  );
  await chooseActivity("Select accounts");
  const selectAll = [...host.querySelectorAll("button")].find(
    (button) => button.textContent === "Select all (125)",
  )!;
  expect(selectAll.disabled).toBe(true);
  expect(host.textContent).toContain("Filter to 50 or fewer to select all.");
});

it("makes a cold Discord-name search find the row without reloading or replacing strike state", async () => {
  vi.useFakeTimers();
  try {
    history.replaceState({}, "", "/strikes?view=all&q=Resolved%20member");
    vi.mocked(fetch)
      .mockReset()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            accounts: [row],
            clans: [],
            identity_updating: true,
            identity_warning: "Names loading",
          }),
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            accounts: [
              { ...row, discord_name: "Resolved member", active_strikes: 99 },
            ],
            clans: [],
            identity_updating: false,
          }),
        ),
      );
    const choose = vi.fn();
    await act(async () =>
      root.render(<StrikeActivityRoster onChoose={choose} />),
    );
    expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(0);
    await act(async () => vi.advanceTimersByTimeAsync(2000));
    expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
    await act(async () =>
      host.querySelector<HTMLButtonElement>(".strike-activity-row")!.click(),
    );
    expect(choose.mock.calls[0][0].discord_name).toBe("Resolved member");
    expect(choose.mock.calls[0][0].active_strikes).toBe(0);
    expect(fetch).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
  }
});

it("defaults to known three-war misses and exposes the threshold chip", async () => {
  history.replaceState({}, "", "/strikes");
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} canManage />),
  );
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
  expect(host.querySelector(".strike-activity-row")!.textContent).toContain(
    "Risk fixture",
  );
  expect(host.querySelector(".strike-activity-rule")!.textContent).toBe(
    "3+ wars without attacking",
  );
  expect(host.textContent).not.toContain("at risk");
  await chooseActivity("Select accounts");
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((button) => button.textContent === "Select all (1)")!
      .click(),
  );
  expect(host.textContent).toContain("1 selected");
  expect(host.querySelector(".strike-activity-rule")).not.toBeNull();
});

it("copies every matching account across pages and reports clipboard refusal", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            accounts: Array.from({ length: 65 }, (_, index) => ({
              ...row,
              player_tag: `#P${index}`,
              player_name: `Account ${index}`,
            })),
            clans: [],
          }),
        ),
    ),
  );
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  expect(host.querySelectorAll("[data-strike-player]")).toHaveLength(25);
  await chooseActivity("Copy list");
  expect(writeText.mock.calls[0][0].split("\n")).toHaveLength(65);
  expect(host.textContent).toContain("Copied 65 accounts");
  writeText.mockRejectedValueOnce(new Error("Denied"));
  await chooseActivity("Copy list");
  expect(host.textContent).toContain("Copy failed");
});

it("table headers change the same sort and direction shown in the toolbar", async () => {
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  const header = host.querySelector<HTMLButtonElement>(
    'button[aria-label="Sort by Strikes"]',
  )!;
  await act(async () => header.click());
  expect(host.querySelector(".roster-sort-trigger")!.textContent).toBe(
    "Strikes",
  );
  expect(host.querySelector("th[aria-sort=descending]")!.textContent).toContain(
    "Strikes",
  );
  expect(host.querySelector("[data-strike-player]")!.textContent).toContain(
    "Risk fixture",
  );
  await act(async () => header.click());
  expect(host.querySelector("th[aria-sort=ascending]")!.textContent).toContain(
    "Strikes",
  );
  expect(host.querySelector("[data-strike-player]")!.textContent).toContain(
    "Fixture healthy",
  );
});
it("keeps Not attacking when applying another filter", async () => {
  history.replaceState({}, "", "/strikes");
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((b) => b.getAttribute("aria-label") === "Filters")!
      .click(),
  );
  const label = [...document.querySelectorAll("dialog label")].find((l) =>
    l.textContent?.startsWith("Strikes"),
  )!;
  await act(async () => {
    const select = label.querySelector("select")!;
    select.value = "1";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("dialog button")]
      .find((b) => b.textContent === "Done")!
      .click(),
  );
  const active = host.querySelector(
    '.strike-activity-tabs [aria-pressed="true"]',
  )!;
  expect(active.textContent).toContain("Not attacking");
  expect(active.textContent).toContain("1");
  expect(host.textContent).toContain("Showing 1 of 2");
});
it("clears Town Hall and Membership panel filters while retaining Clans", async () => {
  history.replaceState(
    {},
    "",
    "/strikes?activity_view=all&clans=%23PQQ&th=18&raids=2&left=all",
  );
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  const press = async (label: string, scope: ParentNode) =>
    act(async () =>
      [...scope.querySelectorAll<HTMLButtonElement>("button")]
        .find(
          (b) =>
            (label.startsWith("Filters")
              ? b.getAttribute("aria-label")
              : b.textContent) === label,
        )!
        .click(),
    );
  const trigger = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.getAttribute("aria-label") === "Filters, 3 active",
  )!;
  expect(trigger).toBeTruthy();
  expect(host.querySelector(".strike-activity-selectors")).toBeNull();
  await act(async () => trigger.click());
  const checked = [
    ...document.querySelectorAll<HTMLInputElement>(
      'dialog .strike-town-hall-chips button[aria-pressed="true"]',
    ),
  ];
  expect(checked).toHaveLength(1);
  await press("Clear filters", document.querySelector("dialog")!);
  await press("Done", document.querySelector("dialog")!);
  const params = new URLSearchParams(location.search);
  expect(params.get("clans")).toBe("#PQQ");
  expect(params.has("th")).toBe(false);
  expect(params.has("left")).toBe(false);
  expect(params.has("raids")).toBe(false);
});
it("clears extra filters without changing the selected All tab", async () => {
  history.replaceState({}, "", "/strikes?activity_view=all&q=Missing");
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(0);
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((b) => b.textContent === "Clear all filters")!
      .click(),
  );
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(2);
  expect(
    host.querySelector('.strike-activity-tabs [aria-pressed="true"]')!
      .textContent,
  ).toContain("All");
});
it("closes the Copy menu and clears a brief toast when filters change", async () => {
  vi.useFakeTimers();
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn().mockResolvedValue(undefined) },
  });
  try {
    await act(async () =>
      root.render(
        <StrikeActivityRoster state="?activity_view=all" onChoose={vi.fn()} />,
      ),
    );
    await chooseActivity("Copy list");
    expect(document.querySelector('[role="menu"]')).toBeNull();
    expect(host.querySelector(".strike-copy-toast")!.textContent).toContain(
      "Copied 2",
    );
    await act(async () =>
      root.render(
        <StrikeActivityRoster
          state="?activity_view=all&q=Risk"
          onChoose={vi.fn()}
        />,
      ),
    );
    expect(host.querySelector(".strike-copy-toast")).toBeNull();
    expect(host.textContent).toContain("Showing 1 of 2");
    await chooseActivity("Copy list");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4001);
    });
    expect(host.querySelector(".strike-copy-toast")).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});
it("empty base tab has no dead Clear filters action", async () => {
  vi.mocked(fetch).mockImplementation(
    async () => new Response(JSON.stringify({ accounts: [row], clans: [] })),
  );
  await act(async () =>
    root.render(
      <StrikeActivityRoster
        state="?activity_view=replacements"
        onChoose={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain(
    "No accounts in the replacements view match these filters.",
  );
  expect(
    [...host.querySelectorAll("button")].some(
      (b) => b.textContent === "Clear filters",
    ),
  ).toBe(false);
});
it("shows a muted unavailable-names status and no failure while loading", async () => {
  vi.mocked(fetch).mockImplementation(
    async () =>
      new Response(
        JSON.stringify({
          accounts: [row],
          clans: [],
          identity_warning: "Names temporarily unavailable",
          identity_updating: false,
        }),
      ),
  );
  await act(async () =>
    root.render(
      <StrikeActivityRoster state="?activity_view=all" onChoose={vi.fn()} />,
    ),
  );
  const status = [...host.querySelectorAll("[role=status]")].find(
    (node) => node.textContent === "Names temporarily unavailable",
  );
  expect(status?.classList.contains("muted")).toBe(true);
  expect(status?.classList.contains("error")).toBe(false);
});

it.each([false, true])(
  "reveals the selected chip on load/change using row-only scrolling (reduced motion %s)",
  async (reduced) => {
    vi.spyOn(window, "matchMedia").mockReturnValue({
      matches: reduced,
      media: "(prefers-reduced-motion: reduce)",
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => true,
    } satisfies MediaQueryList);
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(
      function (this: HTMLElement) {
        return this.classList.contains("strike-activity-tabs") ? 200 : 0;
      },
    );
    vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockImplementation(
      function (this: HTMLElement) {
        return this.classList.contains("strike-activity-tabs") ? 500 : 0;
      },
    );
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        const group = this.closest<HTMLElement>(".strike-activity-tabs");
        const index = group
          ? [...group.querySelectorAll("button")].indexOf(
              this as HTMLButtonElement,
            )
          : -1;
        const left = index >= 0 ? 10 + index * 130 - group!.scrollLeft : 10;
        const width = index >= 0 ? 100 : 200;
        return {
          x: left,
          y: 400,
          left,
          right: left + width,
          top: 400,
          bottom: 444,
          width,
          height: 44,
          toJSON: () => ({}),
        };
      },
    );
    const scroll = vi
      .spyOn(HTMLElement.prototype, "scrollTo")
      .mockImplementation(function (
        this: HTMLElement,
        options: ScrollToOptions | number,
      ) {
        if (typeof options === "object")
          this.scrollLeft = options.left ?? this.scrollLeft;
      });
    await act(async () =>
      root.render(
        <StrikeActivityRoster state="activity_view=all" onChoose={vi.fn()} />,
      ),
    );
    const group = host.querySelector<HTMLElement>(".strike-activity-tabs")!;
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(scroll.mock.instances[0]).toBe(group);
    expect(scroll.mock.calls[0]).toEqual([
      { left: 290, behavior: reduced ? "auto" : "smooth" },
    ]);
    expect(window.scrollTo).not.toHaveBeenCalled();

    // Controlled routes and ordinary rerenders use the same selected-chip path.
    for (const [view, left] of [
      ["not_attacking", 0],
      ["inactive", 30],
      ["replacements", 160],
      ["all", 290],
    ] as const) {
      await act(async () =>
        root.render(
          <StrikeActivityRoster
            state={`activity_view=${view}`}
            onChoose={vi.fn()}
          />,
        ),
      );
      const selected = group.querySelector<HTMLElement>(
        '[aria-pressed="true"]',
      )!;
      const bounds = selected.getBoundingClientRect();
      expect(bounds.left).toBeGreaterThanOrEqual(10);
      expect(bounds.right).toBeLessThanOrEqual(210);
      expect(group.scrollLeft).toBe(left);
    }
    expect(scroll.mock.instances.every((instance) => instance === group)).toBe(
      true,
    );
    const calls = scroll.mock.calls.length;
    await act(async () =>
      root.render(
        <StrikeActivityRoster
          state="activity_view=all"
          reload={1}
          onChoose={vi.fn()}
        />,
      ),
    );
    expect(scroll).toHaveBeenCalledTimes(calls);
    expect(window.scrollTo).not.toHaveBeenCalled();
  },
);

it("cancels an unfinished row reveal when a rapid reverse selection is already visible", async () => {
  vi.spyOn(window, "matchMedia").mockReturnValue({
    matches: false,
    media: "(prefers-reduced-motion: reduce)",
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => true,
  } satisfies MediaQueryList);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("strike-activity-tabs") ? 200 : 0;
    },
  );
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("strike-activity-tabs") ? 500 : 0;
    },
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      const group = this.closest<HTMLElement>(".strike-activity-tabs");
      const index = group
        ? [...group.querySelectorAll("button")].indexOf(
            this as HTMLButtonElement,
          )
        : -1;
      const left = index >= 0 ? 10 + index * 130 - group!.scrollLeft : 10;
      const width = index >= 0 ? 100 : 200;
      return {
        x: left,
        y: 400,
        left,
        right: left + width,
        top: 400,
        bottom: 444,
        width,
        height: 44,
        toJSON: () => ({}),
      };
    },
  );
  let pending: number | undefined;
  const scroll = vi
    .spyOn(HTMLElement.prototype, "scrollTo")
    .mockImplementation(function (
      this: HTMLElement,
      options: ScrollToOptions | number,
    ) {
      if (typeof options !== "object") return;
      if (options.behavior === "smooth") pending = options.left;
      else {
        pending = undefined;
        this.scrollLeft = options.left ?? this.scrollLeft;
      }
    });
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  const group = host.querySelector<HTMLElement>(".strike-activity-tabs")!;
  const buttons = group.querySelectorAll<HTMLButtonElement>("button");
  expect(pending).toBe(290);
  await act(async () => buttons[0].click());
  expect(scroll.mock.calls.at(-1)).toEqual([{ left: 0, behavior: "instant" }]);
  expect(pending).toBeUndefined();
  await act(async () => buttons[2].click());
  expect(pending).toBe(160);
  group.scrollLeft = 60; // The previous smooth animation has advanced partway.
  await act(async () => buttons[1].click());
  expect(scroll.mock.calls.at(-1)).toEqual([{ left: 60, behavior: "instant" }]);
  expect(pending).toBeUndefined();
  const selected = group
    .querySelector<HTMLElement>('[aria-pressed="true"]')!
    .getBoundingClientRect();
  expect(selected.left).toBeGreaterThanOrEqual(10);
  expect(selected.right).toBeLessThanOrEqual(210);
  expect(scroll.mock.instances.every((instance) => instance === group)).toBe(
    true,
  );
  expect(window.scrollTo).not.toHaveBeenCalled();
});

it("keeps Sort, Filters and the actions menu reachable while a query is set", async () => {
  vi.mocked(fetch).mockImplementation(
    async () => new Response(JSON.stringify({ accounts: [row], clans: [] })),
  );
  await act(async () =>
    root.render(
      <StrikeActivityRoster state="?view=all&q=Risk" onChoose={vi.fn()} />,
    ),
  );
  const toolbar = host.querySelector(".strike-activity-toolbar")!;
  expect(toolbar.querySelector(".roster-sort-trigger")).not.toBeNull();
  expect(toolbar.querySelector(".roster-filters-trigger")).not.toBeNull();
  expect(
    toolbar.querySelector('[aria-label="Actions for Activity"]'),
  ).not.toBeNull();
  expect(toolbar.querySelector(".strike-activity-search-button")).toBeNull();
  const search = host.querySelector(".strike-activity-search")!;
  expect(toolbar.contains(search)).toBe(true);
  expect(search.querySelector("input")!.value).toBe("Risk");
});

it("publishes one current read control and clears it when the activity surface leaves", async () => {
  const publish = vi.fn();
  await act(async () =>
    root.render(
      <StrikeActivityRoster onChoose={vi.fn()} onRefreshControl={publish} />,
    ),
  );
  expect(host.querySelector('button[aria-label="Refresh"]')).toBeNull();
  const control = publish.mock.calls.at(-1)![0];
  const reads = vi.mocked(fetch).mock.calls.length;
  await act(async () => control.onRefresh());
  expect(vi.mocked(fetch).mock.calls.length).toBe(reads + 1);
  const current = publish.mock.calls.at(-1)![0];
  await act(async () => root.render(<p>Other page</p>));
  expect(publish).toHaveBeenLastCalledWith(null);
  const afterLeave = vi.mocked(fetch).mock.calls.length;
  await act(async () => current.onRefresh());
  expect(vi.mocked(fetch).mock.calls.length).toBe(afterLeave);
});

it("a late activity read cannot republish its header control after unmount", async () => {
  let finish!: (value: Response) => void;
  vi.mocked(fetch).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const publish = vi.fn();
  await act(async () =>
    root.render(
      <StrikeActivityRoster onChoose={vi.fn()} onRefreshControl={publish} />,
    ),
  );
  await act(async () => root.render(<p>Other page</p>));
  const publications = publish.mock.calls.length;
  await act(async () =>
    finish(new Response(JSON.stringify({ accounts: [row], clans: [] }))),
  );
  expect(publish.mock.calls.length).toBe(publications);
  expect(publish).toHaveBeenLastCalledWith(null);
});

it("keeps visible search and Clan type before Clans, Filters, Sort and the menu", async () => {
  history.replaceState(
    {},
    "",
    "/strikes?activity_view=all&clan_type=fwa&clans=%23PQQ",
  );
  vi.mocked(fetch).mockResolvedValue(
    new Response(
      JSON.stringify({
        accounts: [
          { ...row, is_fwa: true },
          { ...row, player_tag: "#Q2Y", is_fwa: false },
        ],
        clans: [{ tag: "#PQQ", name: "Family" }],
      }),
    ),
  );
  await act(async () =>
    root.render(<StrikeActivityRoster onChoose={vi.fn()} />),
  );
  const toolbar = host.querySelector(".strike-activity-toolbar")!;
  const children = [...toolbar.children];
  expect(children[0].querySelector('input[type="search"]')).not.toBeNull();
  expect(children[1].getAttribute("aria-label")).toBe("Clan type");
  expect(children[2].classList.contains("strike-clans-trigger")).toBe(true);
  expect(children).toHaveLength(4);
  expect(children[3].classList.contains("list-toolbar-tools")).toBe(true);
  const tools = [...children[3].children];
  expect(tools[0].classList.contains("roster-filters-trigger")).toBe(true);
  expect(tools[1].classList.contains("roster-sort-trigger")).toBe(true);
  expect(
    tools[2].querySelector('[aria-label="Actions for Activity"]'),
  ).not.toBeNull();
  const summary = host.querySelector(".strike-activity-status")!;
  const views = host.querySelector('[aria-label="Account views"]')!;
  expect(
    summary.compareDocumentPosition(views) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    views.compareDocumentPosition(toolbar) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(host.querySelector('select[aria-label="View"]')).toBeNull();
  const scope = toolbar.querySelector('[aria-label="Clan type"]')!;
  expect(scope.querySelector('[aria-pressed="true"]')?.textContent).toBe("FWA");
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
  expect(host.textContent).not.toContain("Clan type: FWA");
  expect(children[2].textContent).toBe("Family");
  expect(tools[0].getAttribute("aria-label")).toBe("Filters");
  await act(async () => (tools[0] as HTMLButtonElement).click());
  const panel = document.querySelector("dialog.action-panel")!;
  await act(async () =>
    [...panel.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.textContent === "Clear filters")!
      .click(),
  );
  expect(new URLSearchParams(location.search).get("clans")).toBe("#PQQ");
  expect(new URLSearchParams(location.search).get("clan_type")).toBe("fwa");
  expect(scope.querySelector('[aria-pressed="true"]')?.textContent).toBe("FWA");
  expect(tools[0].getAttribute("aria-label")).toBe("Filters");
  expect(host.querySelectorAll(".strike-activity-row")).toHaveLength(1);
  await act(async () =>
    [...panel.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.textContent === "Done")!
      .click(),
  );
  await act(async () =>
    (scope.querySelector("button") as HTMLButtonElement).click(),
  );
  expect(new URLSearchParams(location.search).has("clan_type")).toBe(false);
  const search = toolbar.querySelector<HTMLInputElement>(
    'input[type="search"]',
  )!;
  expect(search.placeholder).toBe("Name, player tag or Discord ID");
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(search, "Fixture");
    search.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(new URLSearchParams(location.search).get("q")).toBe("Fixture");
  await act(async () =>
    toolbar
      .querySelector<HTMLButtonElement>('[aria-label="Clear search"]')!
      .click(),
  );
  expect(search.value).toBe("");
  expect(document.activeElement).toBe(search);
  expect(new URLSearchParams(location.search).has("q")).toBe(false);
});
