// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const pingCallbacks = vi.hoisted(() => ({ value: null as any }));
const state = vi.hoisted(() => ({ value: null as any }));
const extraState = vi.hoisted(() => ({
  useRealPing: false,
  useRealExtras: false,
  currentExtras: null as any,
  allowPingDirty: false,
  waitForSaves: null as null | ((signal: AbortSignal) => Promise<void>),
  value: {
    data: undefined as any,
    loading: true,
    error: "",
    refresh: vi.fn(),
  } as any,
}));
vi.mock("./useDeclarationData", () => ({ default: () => state.value }));
vi.mock("./useDeclarationExtras", async () => {
  const actual = await vi.importActual<typeof import("./useDeclarationExtras")>(
    "./useDeclarationExtras",
  );
  return {
    default: (...args: Parameters<typeof actual.default>) => {
      extraState.waitForSaves = args[4] as typeof extraState.waitForSaves;
      const result = extraState.useRealExtras
        ? actual.default(...args)
        : extraState.value;
      extraState.currentExtras = result;
      return result;
    },
  };
});
vi.mock("./DeclarationPingPanel", async () => {
  const actual = await vi.importActual<typeof import("./DeclarationPingPanel")>(
    "./DeclarationPingPanel",
  );
  return {
    default: (props: any) => {
      if (extraState.useRealPing) return <actual.default {...props} />;
      pingCallbacks.value = props;
      const { missing, locationStatus, onDirty } = props;
      return (
        <div data-ping-count={missing}>
          {extraState.allowPingDirty && (
            <button onClick={() => onDirty?.(true)}>
              Edit local ping channel
            </button>
          )}
          {locationStatus
            ? locationStatus === "checking"
              ? "Checking locations…"
              : "Locations unavailable"
            : `Ping ${missing} missing`}
        </div>
      );
    },
  };
});
import ArrivalCheck from "./ArrivalCheck";
import { clanDeepLink } from "./publication";
import { staffDetailsEvent } from "./staffDetailsRequest";
let root: ReturnType<typeof createRoot>, host: HTMLDivElement;
const now = Date.now();
function makeData() {
  const accounts = Array.from({ length: 33 }, (_, i) => ({
    tag: `#P000${i}`,
    player_name: `Player ${i}`,
    town_hall: 18,
    pool: "main",
    hosting_pool: "main",
    assigned_clan_tag: i < 16 ? "#A" : "#B",
    assigned_clan_name: i < 16 ? "Amber" : "Blaze",
    user_id: i === 0 ? "" : "505227988229554179",
    current_clan_tag: i === 0 ? "#ELSE" : i < 16 ? "#A" : "#B",
    current_clan_name: i === 0 ? "Elsewhere" : i < 16 ? "Amber" : "Blaze",
    current_clan_checked_at: new Date(now).toISOString(),
    outside_family: i === 0,
  }));
  return {
    arrival: {
      source: "published",
      publication_available: true,
      publication_outdated: false,
      version: 1,
      accounts,
    },
    roster: {
      revision: 1,
      accounts: [],
      clans: [
        { tag: "#A", capacity: 15 },
        { tag: "#B", capacity: 30 },
      ],
    },
    publication: { published: { version: 1 }, last_publication: null },
  };
}
beforeEach(() => {
  extraState.useRealExtras = false;
  extraState.currentExtras = null;
  extraState.useRealPing = false;
  extraState.allowPingDirty = false;
  extraState.allowPingDirty = false;
  extraState.value = {
    data: undefined,
    loading: true,
    error: "",
    refresh: vi.fn(),
  };
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  localStorage.clear();
  vi.spyOn(window, "matchMedia").mockImplementation(
    () =>
      ({
        matches: true,
        addEventListener() {},
        removeEventListener() {},
      }) as any,
  );
  Element.prototype.scrollIntoView = vi.fn();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  const data = makeData();
  state.value = {
    data,
    records: Object.fromEntries(data.arrival.accounts.map((a) => [a.tag, a])),
    now,
    checkedAt: now,
    refresh: vi.fn(),
    error: "",
    checking: false,
  };
});

it("filters extra-member clans without changing the pool-wide ping count", async () => {
  const accounts = state.value.data.arrival.accounts;
  for (const account of accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  state.value.records[accounts[20].tag] = {
    ...state.value.records[accounts[20].tag],
    current_clan_tag: "#ELSE",
    current_clan_name: "Elsewhere",
  };
  const make = (tag: string, name: string, count: number) => ({
    tag,
    name,
    capacity: 15,
    status: "current",
    checked_at: new Date(now).toISOString(),
    count,
    extras: Array.from({ length: count }, (_, i) => ({
      tag: `#V${i}Y`,
      name: `Extra ${i}`,
      town_hall: 16,
      context: "Not signed up",
      assigned_clan_tag: null,
    })),
  });
  extraState.value = {
    data: {
      source: "published",
      basis: 1,
      clans: [make("#A", "Amber", 1), make("#B", "Blaze", 0)],
    },
    loading: false,
    error: "",
    refresh: vi.fn(),
  };
  await render();
  const lazy = [...host.querySelectorAll("button")].find((b) =>
    b.textContent?.match(/^Lazy(?: ·|$)/),
  )!;
  await act(async () => lazy.click());
  expect(toggles()).toHaveLength(2);
  const count = host
    .querySelector("[data-ping-count]")
    ?.getAttribute("data-ping-count");
  expect(count).toBe("2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) =>
        button.getAttribute("aria-label")?.startsWith("Filters"),
      )!
      .click(),
  );
  const filter = [...document.querySelectorAll("dialog label")]
    .find((label) =>
      label.textContent?.includes(
        "Clans with players who are not on the roster",
      ),
    )!
    .querySelector<HTMLInputElement>("input")!;
  await act(async () => filter.click());
  expect(toggles()).toHaveLength(1);
  expect(toggles()[0].textContent).toContain("Amber");
  expect(
    host.querySelector("[data-ping-count]")?.getAttribute("data-ping-count"),
  ).toBe(count);
  expect(host.textContent).toContain("1 player not on the roster");
});

it("renders ordinary roster rows before a slow extra-members read completes", async () => {
  await render();
  expect(toggles()).toHaveLength(2);
  expect(host.textContent).not.toContain("Checking clan members…");
  expect(host.textContent).not.toContain("0 players not on the roster");
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
const render = async (onFinalize?: () => void) =>
  act(async () =>
    root.render(<ArrivalCheck seasonId="1" onFinalize={onFinalize} />),
  );
const toggles = () => [
  ...host.querySelectorAll<HTMLButtonElement>(".declaration-clan-toggle"),
];
it("opens the clan in Clash without toggling its card", async () => {
  await render();
  const clan = host.querySelector('[data-declaration-clan="#A"]')!;
  const toggle = clan.querySelector<HTMLButtonElement>(
    ".declaration-clan-toggle",
  )!;
  const link = clan.querySelector<HTMLAnchorElement>(".declaration-clan-open")!;
  expect(link.href).toBe(clanDeepLink("#A"));
  expect(link.textContent).toBe("Open in game ");
  expect(link.getAttribute("aria-label")).toBe("Open Amber in Clash of Clans");
  expect(link.target).toBe("_blank");
  expect(link.rel).toBe("noopener noreferrer");
  expect(link.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  expect(link.closest("button, summary")).toBeNull();
  expect([
    ...clan.querySelectorAll(
      ".declaration-clan-heading button, .declaration-clan-heading a",
    ),
  ]).toEqual([toggle, link]);
  const bubbled = vi.fn();
  document.addEventListener("click", bubbled);
  link.addEventListener("click", (event) => event.preventDefault());
  const selected = new MouseEvent("click", { bubbles: true, cancelable: true });
  await act(async () => link.dispatchEvent(selected));
  expect(bubbled).not.toHaveBeenCalled();
  document.removeEventListener("click", bubbled);
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  await act(async () => toggle.click());
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  await act(async () =>
    link.dispatchEvent(
      new MouseEvent("click", { bubbles: true, cancelable: true }),
    ),
  );
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
});

it("omits the clan link for unplaced players", async () => {
  state.value.data.arrival.accounts[0].assigned_clan_tag = null;
  state.value.data.arrival.accounts[0].assigned_clan_name = null;
  await render();
  expect(
    host.querySelector(".is-unassigned .declaration-clan-open"),
  ).toBeNull();
  expect(host.querySelectorAll(".declaration-clan-open")).toHaveLength(2);
});

it.each(["PREPARATION", "INWAR", "WAR", "ENDED"])(
  "retains the clan link for %s clans",
  async (savedState) => {
    state.value.data.arrival.cwl_clans = [
      {
        clan_tag: "#B",
        state: savedState,
        observed_at: new Date(now).toISOString(),
      },
    ];
    await render();
    const link = host.querySelector<HTMLAnchorElement>(
      '[data-declaration-clan="#B"] .declaration-clan-open',
    )!;
    expect(link.href).toBe(clanDeepLink("#B"));
    expect(link.getAttribute("aria-label")).toBe(
      "Open Blaze in Clash of Clans",
    );
  },
);
it("filters ready clans without changing pool-wide ready counts and exposes a counted ActionPanel", async () => {
  state.value.records["#P0000"] = {
    ...state.value.records["#P0000"],
    current_clan_tag: "#A",
  };
  await render();
  expect(toggles()).toHaveLength(2);
  const pools = host.querySelector('[aria-label="CWL pool"]')!;
  const beforeCounts = pools.textContent;
  expect(pools.getAttribute("role")).toBe("group");
  const toolbar = host.querySelector(".declaration-toolbar")!;
  expect(
    toolbar.firstElementChild?.querySelector('input[type="search"]'),
  ).not.toBeNull();
  expect(
    pools.compareDocumentPosition(
      toolbar.querySelector(".roster-filters-trigger")!,
    ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  const trigger = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.getAttribute("aria-label") === "Filters",
  )!;
  await act(async () => trigger.click());
  const checkbox = [...document.querySelectorAll("dialog label")]
    .find((label) => label.textContent === "Not ready only")!
    .querySelector<HTMLInputElement>("input")!;
  await act(async () => checkbox.click());
  expect(toggles()).toHaveLength(1);
  expect(toggles()[0].textContent).toContain("Blaze");
  expect(pools.textContent).toBe(beforeCounts);
  expect(trigger.getAttribute("aria-label")).toBe("Filters, 1 active");
  expect(document.querySelector("dialog")?.textContent).not.toContain(
    "Clans with players who are not on the roster",
  );
});
it("starts collapsed, counts overfilled ready clans, opens one phone clan and preserves late players", async () => {
  await render();
  expect(host.querySelectorAll(".declaration-player")).toHaveLength(0);
  expect(host.querySelector(".declaration-pools")?.textContent).toContain(
    "0/2 ready",
  );
  await act(async () => toggles()[0].click());
  expect(host.querySelectorAll(".declaration-player")).toHaveLength(1);
  expect(host.querySelector(".declaration-player")?.className).toContain(
    "missing",
  );
  expect(
    host.querySelector<HTMLButtonElement>(".declaration-copy button")?.disabled,
  ).toBe(true);
  await act(async () => toggles()[1].click());
  expect(toggles()[0].getAttribute("aria-expanded")).toBe("false");
  expect(host.querySelectorAll(".declaration-player")).toHaveLength(0);
});
it("desktop permits multiple open clans; search opens and highlights a match", async () => {
  vi.mocked(window.matchMedia).mockReturnValue({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  } as any);
  await render();
  await act(async () => {
    toggles()[0].click();
    toggles()[1].click();
  });
  expect(host.querySelectorAll(".declaration-player")).toHaveLength(1);
  const input = host.querySelector<HTMLInputElement>('input[type="search"]')!;
  expect(
    input.closest(".roster-ui-input")?.querySelector(".roster-ui-input-icon"),
  ).not.toBeNull();
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "Player 20");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(host.querySelector(".is-match")?.textContent).toContain("Player 20");
});
it.each(["hidden", "never"])(
  "%s has no player list and links to Finalize",
  async (kind) => {
    state.value.data.publication.published = null;
    state.value.data.arrival.publication_available = false;
    if (kind === "hidden")
      state.value.data.publication.last_publication = {
        version: 2,
        published_at: new Date(now).toISOString(),
        withdrawn_at: new Date(now).toISOString(),
      };
    await render(vi.fn());
    expect(host.textContent).toContain(
      kind === "hidden"
        ? "Hidden from members · last published version 2"
        : "Go to Finalize roster ›",
    );
    expect(host.querySelectorAll(".declaration-clan")).toHaveLength(0);
    const finalize = [...host.querySelectorAll("button")].find(
      (button) => button.textContent === "Go to Finalize roster ›",
    );
    expect(finalize).toBeDefined();
    expect(host.querySelector("a")).toBeNull();
  },
);
it("draft changed remains ready; names open read-only snapshot Details with clan order", async () => {
  state.value.data.arrival.publication_outdated = true;
  const open = vi.fn();
  window.addEventListener(staffDetailsEvent, open);
  await render();
  await act(async () => toggles()[0].click());
  const name = host.querySelector<HTMLButtonElement>(".roster-player-name")!;
  await act(async () => name.click());
  const request = (open.mock.calls[0][0] as CustomEvent).detail;
  expect(request.viewOnly).toBe("declaration");
  expect(request.publishedSnapshot.version).toBe(1);
  expect(request.order).toHaveLength(16);
  expect(host.querySelector(".declaration-pools")?.textContent).toContain(
    "0/2 ready",
  );
  expect(
    [...host.querySelectorAll("button")].some(
      (b) => b.textContent === "Details",
    ),
  ).toBe(false);
  window.removeEventListener(staffDetailsEvent, open);
});
it("no result is red, no clan is never Outside family, and no weight or action menu is rendered", async () => {
  const accounts = state.value.data.arrival.accounts;
  delete state.value.records[accounts[0].tag];
  state.value.records[accounts[1].tag] = {
    current_clan_tag: null,
    current_clan_name: null,
    current_clan_checked_at: new Date(now).toISOString(),
    outside_family: true,
  };
  await render();
  await act(async () => toggles()[0].click());
  expect(host.querySelectorAll(".compare-account-missing")).toHaveLength(2);
  expect(host.textContent).toContain("Checking…");
  expect(host.textContent).not.toContain("Outside family");
  expect(host.textContent).not.toContain("No weight");
  expect(host.querySelector('[aria-label^="Actions for"]')).toBeNull();
  expect(
    host.querySelectorAll(".compare-account-arrived .discord-contact"),
  ).toHaveLength(0);
});
it("Copy mentions deduplicates, lists unlinked players and falls back to selectable text", async () => {
  const a = state.value.data.arrival.accounts;
  for (const row of a)
    state.value.records[row.tag] = { ...row, current_clan_tag: "#ELSE" };
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
  });
  await render();
  await act(async () =>
    toggles()
      .find((button) => button.textContent?.includes("Amber"))!
      .click(),
  );
  const copy = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent === "Copy mentions",
  )!;
  expect(host.textContent).toContain("Cannot mention: Player 0");
  await act(async () => copy.click());
  expect(host.querySelector("textarea")?.value).toBe("<@505227988229554179>");
  vi.mocked(navigator.clipboard.writeText).mockResolvedValue();
  await act(async () => copy.click());
  expect(host.textContent).toContain("Copied 1 mentions");
});
it("keeps the draft-changed notice muted without blocking readiness", async () => {
  state.value.data.arrival.publication_outdated = true;
  await render();
  expect(host.querySelector(".declaration-help")?.textContent).toBe(
    "Checking published version 1 · the draft has changes members cannot see yet",
  );
  expect(host.querySelector(".declaration-pools")?.textContent).toContain(
    "0/2 ready",
  );
});
it("excludes awaiting placement from late totals and gives it a neutral section", async () => {
  state.value.data.arrival.accounts[0].assigned_clan_tag = null;
  state.value.data.arrival.accounts[0].assigned_clan_name = null;
  await render();
  expect(host.querySelector(".declaration-summary")?.textContent).not.toContain(
    "not in their clan",
  );
  expect(host.querySelector(".is-unassigned")?.textContent).toContain(
    "Unplaced",
  );
  expect(host.querySelector(".is-unassigned")?.className).not.toContain(
    "is-not-ready",
  );
});
it("leaves readiness help to the page header", async () => {
  await render();
  expect(host.textContent).not.toContain("Ready = clan is full");
  expect(host.querySelector('[aria-label="About readiness"]')).toBeNull();
});

it("does not turn pending locations into zero ping or in-clan counts, then shows loaded results", async () => {
  const accounts = state.value.data.arrival.accounts;
  state.value = {
    ...state.value,
    records: {},
    data: {
      ...state.value.data,
      arrival: { ...state.value.data.arrival, updating: true },
    },
  };
  await act(async () => root.render(<ArrivalCheck seasonId="1" />));
  expect(host.querySelector(".declaration-summary")?.textContent).toContain(
    "Checking locations…",
  );
  expect(host.querySelector(".declaration-clan-state")?.textContent).toBe(
    "Checking…",
  );
  expect(pingCallbacks.value.locationStatus).toBe("checking");
  expect(host.querySelector(".declaration-clan.is-ready")).toBeNull();
  expect(host.textContent).not.toContain("Ping 0 missing");
  expect(host.textContent).not.toMatch(/0\/(15|30) in clan/);
  expect(host.textContent).not.toContain("needs 30");
  state.value = {
    ...state.value,
    records: Object.fromEntries(accounts.map((a: any) => [a.tag, a])),
    data: {
      ...state.value.data,
      arrival: { ...state.value.data.arrival, updating: false },
    },
  };
  await act(async () => root.render(<ArrivalCheck seasonId="1" />));
  expect(host.textContent).toContain("Ping 1 missing");
  expect(host.textContent).toContain("15/15 in clan");
  expect(host.textContent).not.toContain("Checking locations…");
});

it("keeps confirmed counts during refresh and calls incomplete settled locations unavailable", async () => {
  state.value = { ...state.value, checking: true };
  await act(async () => root.render(<ArrivalCheck seasonId="1" />));
  expect(host.textContent).toContain("Ping 1 missing");
  state.value = {
    ...state.value,
    checking: false,
    records: {},
    data: {
      ...state.value.data,
      arrival: { ...state.value.data.arrival, updating: false },
    },
  };
  await act(async () => root.render(<ArrivalCheck seasonId="1" />));
  expect(host.textContent).toContain("Locations unavailable");
  expect(host.textContent).not.toContain("Ping 0 missing");
  expect(host.textContent).not.toMatch(/0\/(15|30) in clan/);
});

it("uses only the selected pool for Ping availability while another pool is still checking", async () => {
  const accounts = state.value.data.arrival.accounts;
  for (const a of accounts)
    if (a.assigned_clan_tag === "#B") {
      a.pool = "lazy";
      a.hosting_pool = "lazy";
    }
  state.value = {
    ...state.value,
    records: Object.fromEntries(
      accounts
        .filter((a: any) => a.assigned_clan_tag === "#A")
        .map((a: any) => [a.tag, a]),
    ),
    data: {
      ...state.value.data,
      arrival: { ...state.value.data.arrival, updating: true },
    },
  };
  await act(async () => root.render(<ArrivalCheck seasonId="1" />));
  expect(host.querySelector("[data-ping-count]")?.textContent).toBe(
    "Ping 1 missing",
  );
  const lazy = [...host.querySelectorAll("button")].find((b) =>
    b.textContent?.match(/^Lazy(?: ·|$)/),
  )!;
  await act(async () => lazy.click());
  expect(host.querySelector("[data-ping-count]")?.textContent).toBe(
    "Checking locations…",
  );
});

it("offers revision-bound Undo after a declaration filler mark and guards double tap", async () => {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  const transport = vi
    .spyOn(await import("./api"), "api")
    .mockImplementation(async (path: string) =>
      path.includes("roster-filler")
        ? ({
            revision: 2,
            roster_filler: true,
            mark_revision: 1,
            undo: { id: 77, label: "Change filler mark", revision: 2 },
          } as any)
        : ({
            revision: 3,
            tag: "#EXTRA",
            roster_filler: false,
            mark_revision: 2,
          } as any),
    );
  for (const a of state.value.data.arrival.accounts) {
    a.pool = "lazy";
    a.hosting_pool = "lazy";
  }
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now).toISOString(),
          count: 1,
          extras: [
            {
              tag: "#EXTRA",
              name: "Extra account",
              town_hall: 16,
              context: "Not signed up",
              assigned_clan_tag: null,
              roster_filler: false,
              roster_filler_revision: 0,
            },
          ],
        },
      ],
    },
  };
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: ["cwl_roster"] }}
      >
        <ArrivalCheck seasonId="7" />
      </DashboardPermissions.Provider>,
    ),
  );
  await act(async () =>
    toggles()
      .find((button) => button.textContent?.includes("Amber"))!
      .click(),
  );
  const box = host.querySelector<HTMLInputElement>(
    'input[aria-label="Filler: Extra account"]',
  )!;
  expect(box).toBeTruthy();
  await act(async () => box.click());
  expect(host.textContent).toContain("Undo available: Change filler mark");
  const undo = [...host.querySelectorAll("button")].find(
    (b) => b.textContent === "Undo",
  )!;
  await act(async () => {
    undo.click();
    undo.click();
  });
  expect(
    transport.mock.calls.filter((c) => c[0].endsWith("/roster/undo")),
  ).toHaveLength(1);
  expect(
    transport.mock.calls.find((c) => c[0].endsWith("/roster/undo"))?.[2],
  ).toEqual({ revision: 2, undo_id: 77 });
  expect(state.value.refresh).not.toHaveBeenCalled();
  expect(extraState.value.refresh).not.toHaveBeenCalled();
});

it("keeps open extra lists and observations while marking five rows without live rechecks", async () => {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  const { patchDeclarationMark } = await import("./declarationMarks");
  const transport = vi.spyOn(await import("./api"), "api");
  let revision = 1;
  transport.mockImplementation(
    async (path: string, _method?: unknown, body?: any) => {
      expect(body.revision).toBe(revision);
      return {
        tag: decodeURIComponent(path.split("/").at(-1)!),
        revision: ++revision,
        roster_filler: true,
        mark_revision: body.mark_revision + 1,
      } as any;
    },
  );
  for (const a of state.value.data.arrival.accounts) {
    a.pool = "lazy";
    a.hosting_pool = "lazy";
  }
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          status: "current",
          checked_at: new Date(now).toISOString(),
          capacity: 15,
          count: 5,
          extras: Array.from({ length: 5 }, (_, i) => ({
            tag: `#EXTRA${i}`,
            name: i < 2 ? "Duplicate name" : `Extra ${i}`,
            town_hall: 16,
            context: "Not signed up",
            assigned_clan_tag: null,
            assigned_here: false,
          })),
        },
      ],
    },
  };
  (extraState.value as any).applyMark = vi.fn((saved: any) => {
    extraState.value.data = patchDeclarationMark(extraState.value.data, saved);
  });
  (extraState.value as any).applyMarks = vi.fn((saved: any[]) => {
    extraState.value.data = saved.reduce(
      (data, mark) => patchDeclarationMark(data, mark),
      extraState.value.data,
    );
  });
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ArrivalCheck seasonId="1" />
      </DashboardPermissions.Provider>,
    ),
  );
  const toggle = toggles().find((button) =>
    button.textContent?.includes("Amber"),
  )!;
  await act(async () => toggle.click());
  for (let i = 0; i < 5; i++) {
    const checkbox = host.querySelector<HTMLInputElement>(
      `[data-declaration-account="#EXTRA${i}"] input`,
    )!;
    checkbox.focus();
    await act(async () => checkbox.click());
    expect(
      document.activeElement?.closest<HTMLElement>("[data-declaration-account]")
        ?.dataset.declarationAccount,
    ).toBe(`#EXTRA${i}`);
    if (i < 4) {
      expect(toggle.getAttribute("aria-expanded")).toBe("true");
      expect(host.querySelector("details.declaration-extras")).toBeNull();
    }
  }
  expect(transport).toHaveBeenCalledTimes(5);
  expect(state.value.refresh).not.toHaveBeenCalled();
  expect(extraState.value.refresh).not.toHaveBeenCalled();
  expect(extraState.value.data.clans[0].checked_at).toBe(
    new Date(now).toISOString(),
  );
  expect(extraState.value.data.clans[0].count).toBe(0);
});
it("hides marks on archived seasons and Ping uses the shared observed filler location", async () => {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  for (const a of state.value.data.arrival.accounts) {
    a.pool = "lazy";
    a.hosting_pool = "lazy";
  }
  state.value.data.arrival.season_archived = true;
  const account = state.value.data.arrival.accounts[0];
  account.roster_filler = true;
  state.value.records[account.tag] = {
    ...account,
    current_clan_tag: "#OLD",
    current_clan_checked_at: new Date(now - 1000).toISOString(),
  };
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          status: "current",
          checked_at: new Date(now).toISOString(),
          capacity: 15,
          count: 1,
          extras: [
            {
              tag: "#E",
              name: "Extra",
              town_hall: 16,
              context: "Not signed up",
              assigned_clan_tag: null,
            },
          ],
          fillers: [
            {
              tag: account.tag,
              name: account.player_name,
              town_hall: 16,
              assigned_here: true,
              assigned_clan_tag: "#A",
              context: "Assigned to Amber",
              roster_filler: true,
            },
          ],
        },
      ],
    },
  };
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ArrivalCheck seasonId="1" />
      </DashboardPermissions.Provider>,
    ),
  );
  expect(host.querySelector('[aria-label^="Filler:"]')).toBeNull();
  expect(
    host.querySelector("[data-ping-count]")?.getAttribute("data-ping-count"),
  ).toBe("0");
});
it("two rapid confirmed marks retain both overlays and send the newest revision next", async () => {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  const { staffDetailsPageEvent } = await import("./useStaffDetailsPage");
  let page: any;
  const capture = (e: Event) => {
    page = (e as CustomEvent).detail;
  };
  window.addEventListener(staffDetailsPageEvent, capture);
  try {
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          <ArrivalCheck seasonId="1" />
        </DashboardPermissions.Provider>,
      ),
    );
    const [a, b] = state.value.data.arrival.accounts;
    await act(async () => {
      page.onFillerChanged({
        tag: a.tag,
        revision: 2,
        roster_filler: true,
        mark_revision: 5,
      });
      page.onFillerChanged({
        tag: b.tag,
        revision: 3,
        roster_filler: true,
        mark_revision: 6,
      });
    });
    const saved = page.publishedSnapshot.roster;
    expect(saved.revision).toBe(3);
    expect(saved.accounts.find((r: any) => r.tag === a.tag)).toMatchObject({
      roster_filler: true,
      roster_filler_revision: 5,
    });
    expect(saved.accounts.find((r: any) => r.tag === b.tag)).toMatchObject({
      roster_filler: true,
      roster_filler_revision: 6,
    });
    expect(state.value.refresh).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener(staffDetailsPageEvent, capture);
  }
});
it("does not offer filler controls without roster permission", async () => {
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  for (const a of state.value.data.arrival.accounts) {
    a.pool = "lazy";
    a.hosting_pool = "lazy";
  }
  const extrasView = vi.spyOn(await import("./DeclarationExtras"), "default");
  const { DashboardPermissions } = await import("./DashboardPermissions");
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          status: "current",
          count: 1,
          extras: [
            {
              tag: "#EX",
              name: "Extra",
              town_hall: 16,
              assigned_clan_tag: null,
            },
          ],
        },
      ],
    },
  };
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: ["cwl_declaration"] }}
      >
        <ArrivalCheck seasonId="1" />
      </DashboardPermissions.Provider>,
    ),
  );
  await act(async () =>
    toggles()
      .find((button) => button.textContent?.includes("Amber"))!
      .click(),
  );
  expect(host.querySelector('[aria-label^="Filler:"]')).toBeNull();
  expect(extrasView).toHaveBeenCalled();
  expect(extrasView.mock.calls.at(-1)?.[0].markControl).toBeUndefined();
  extrasView.mockRestore();
});
it("allows a linked late mention when the war is ready or another location is unavailable", async () => {
  state.value.data.arrival.accounts[0].user_id = "505227988229554179";
  await render();
  await act(async () => toggles()[0].click());
  expect(
    host.querySelector<HTMLButtonElement>(".declaration-copy button")?.disabled,
  ).toBe(false);
  // A partial check must not prevent copying the known late player's mention.
  state.value.records = {
    ...state.value.records,
    "#P0001": {
      ...state.value.records["#P0001"],
      current_clan_checked_at: undefined,
    },
  };
  await render();
  expect(host.textContent).toContain("Locations unavailable");
  expect(
    host.querySelector<HTMLButtonElement>(".declaration-copy button")?.disabled,
  ).toBe(false);
});
it("copies only confirmed elsewhere accounts and excludes unknown linked and unlinked accounts", async () => {
  const a = state.value.data.arrival.accounts;
  for (const row of a) {
    row.user_id = "123456789012345678";
    state.value.records[row.tag] = {
      ...row,
      current_clan_checked_at: undefined,
    };
  }
  a[0].user_id = "234567890123456789";
  a[1].user_id = "";
  a[2].user_id = "";
  state.value.records[a[0].tag] = {
    ...a[0],
    current_clan_tag: "#ELSE",
    current_clan_checked_at: new Date(now).toISOString(),
  };
  state.value.records[a[1].tag] = {
    ...a[1],
    current_clan_tag: "#ELSE",
    current_clan_checked_at: new Date(now).toISOString(),
  };
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn().mockResolvedValue(undefined) },
  });
  await render();
  await act(async () => toggles()[0].click());
  const copy = host.querySelector<HTMLButtonElement>(
    ".declaration-copy button",
  )!;
  expect(copy.disabled).toBe(false);
  await act(async () => copy.click());
  expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
    "<@234567890123456789>",
  );
  expect(host.textContent).toContain("Cannot mention: Player 1");
  expect(host.textContent).not.toContain("Player 1, Player 2");
  state.value.records = Object.fromEntries(
    a.map((row: any) => [
      row.tag,
      { ...row, current_clan_checked_at: undefined },
    ]),
  );
  await render();
  expect(
    host.querySelector<HTMLButtonElement>(".declaration-copy button")?.disabled,
  ).toBe(true);
  expect(host.textContent).not.toContain("Cannot mention:");
});
it("includes unpublished-only clans in both extras filters and the separate top-line count", async () => {
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  for (const a of state.value.data.arrival.accounts) {
    a.pool = "lazy";
    a.hosting_pool = "lazy";
  }
  const extra = (tag: string, name: string, n: number) => ({
    tag,
    name,
    capacity: 15,
    status: "current",
    checked_at: new Date(now).toISOString(),
    count: 0,
    extras: [],
    unpublished_count: n,
    unpublished: Array.from({ length: n }, (_, i) => ({
      tag: `${tag}${i}`,
      name: `Moved ${name} ${i}`,
      town_hall: 16,
      context: `Assigned to ${name}`,
      assigned_clan_tag: tag,
      not_published_yet: true,
    })),
  });
  extraState.value = {
    data: {
      source: "published",
      basis: 1,
      clans: [
        extra("#A", "Amber", 1),
        extra("#B", "Blaze", 0),
        extra("#C", "Unpublished only host", 2),
      ],
    },
    loading: false,
    error: "",
    refresh: vi.fn(),
  };
  await render();
  expect(host.querySelector(".declaration-summary")?.textContent).toContain(
    "3 not published yet",
  );
  const ping = host
    .querySelector("[data-ping-count]")
    ?.getAttribute("data-ping-count");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) =>
        button.getAttribute("aria-label")?.startsWith("Filters"),
      )!
      .click(),
  );
  const filter = [...document.querySelectorAll("dialog label")]
    .find((label) =>
      label.textContent?.includes(
        "Clans with players who are not on the roster",
      ),
    )!
    .querySelector<HTMLInputElement>("input")!;
  await act(async () => filter.click());
  expect(toggles()).toHaveLength(1);
  expect(toggles()[0].textContent).toContain("Amber");
  expect(host.querySelector(".declaration-extra-only")?.textContent).toContain(
    "Unpublished only host",
  );
  expect(host.querySelectorAll(".declaration-extra-only")).toHaveLength(1);
  expect(
    host.querySelector("[data-ping-count]")?.getAttribute("data-ping-count"),
  ).toBe(ping);
});

it("uses guarded in-app Finalize and one read-only Next to Results", async () => {
  const finalize = vi.fn(),
    results = vi.fn();
  await act(async () =>
    root.render(
      <ArrivalCheck seasonId="1" onFinalize={finalize} onResults={results} />,
    ),
  );
  expect(host.querySelectorAll(".cwl-next-cue")).toHaveLength(1);
  await act(async () =>
    (host.querySelector(".cwl-next-cue") as HTMLButtonElement).click(),
  );
  expect(results).toHaveBeenCalledOnce();
  state.value.data.publication.published = null;
  state.value.data.arrival.publication_available = false;
  await act(async () =>
    root.render(
      <ArrivalCheck seasonId="1" onFinalize={finalize} onResults={results} />,
    ),
  );
  expect(host.querySelector(".cwl-next-cue")).toBeNull();
  const button = [...host.querySelectorAll("button")].find(
    (b) => b.textContent === "Go to Finalize roster ›",
  )!;
  await act(async () => button.click());
  expect(finalize).toHaveBeenCalledOnce();
  expect(host.querySelector("a")).toBeNull();
});

it("hides unavailable Finalize and Results destinations rather than showing disabled links", async () => {
  state.value.data.publication.published = null;
  state.value.data.arrival.publication_available = false;
  await render();
  expect(host.textContent).not.toContain("Go to Finalize roster ›");
  expect(host.textContent).toContain("Roster not published yet");
  state.value.data = makeData();
  await render();
  expect(host.querySelector(".cwl-next-cue")).toBeNull();
});

it("148 keeps a second row tappable during a held background poll and save", async () => {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  const transport = vi
    .spyOn(await import("./api"), "api")
    .mockImplementation(() => new Promise<any>(() => {}));
  for (const a of state.value.data.arrival.accounts) {
    a.pool = "lazy";
    a.hosting_pool = "lazy";
  }
  extraState.value = {
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now).toISOString(),
          count: 2,
          extras: [0, 5].map((n) => ({
            tag: `#X${n}`,
            name: `Extra ${n}`,
            town_hall: 16,
            context: "Not signed up",
            assigned_clan_tag: null,
            roster_filler: false,
            roster_filler_revision: 0,
          })),
        },
      ],
    },
    loading: false,
    error: "",
    refresh: vi.fn(),
  };
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  const render = () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: ["cwl_roster"] }}
      >
        <ArrivalCheck seasonId="7" />
      </DashboardPermissions.Provider>,
    );
  await act(async () => render());
  await act(async () =>
    toggles()
      .find((button) => button.textContent?.includes("Amber"))!
      .click(),
  );
  await act(async () =>
    host
      .querySelector<HTMLInputElement>('input[aria-label="Filler: Extra 0"]')!
      .click(),
  );
  expect(transport).toHaveBeenCalledTimes(1);
  state.value = { ...state.value, checking: true };
  await act(async () => render());
  const second = host.querySelector<HTMLInputElement>(
    'input[aria-label="Filler: Extra 5"]',
  )!;
  await act(async () => second.click());
  expect(second.disabled).toBe(false);
  expect(second.checked).toBe(true);
  expect(transport).toHaveBeenCalledTimes(1);
});

async function queue148Page(
  wire: (...args: any[]) => Promise<any>,
  callbacks: {
    onWorking?: (v: boolean) => void;
    onDirty?: (v: boolean) => void;
  } = {},
) {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  const transport = vi
    .spyOn(await import("./api"), "api")
    .mockImplementation(wire as any);
  for (const a of state.value.data.arrival.accounts) {
    a.pool = "lazy";
    a.hosting_pool = "lazy";
  }
  let rosterId = 0,
    extrasId = 0;
  state.value.refresh = vi.fn(() => ++rosterId);
  extraState.value = {
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now).toISOString(),
          count: 2,
          extras: [0, 5].map((n) => ({
            tag: `#X${n}`,
            name: `Extra ${n}`,
            town_hall: 16,
            context: "Not signed up",
            assigned_clan_tag: null,
            roster_filler: false,
            roster_filler_revision: 0,
          })),
        },
      ],
    },
    loading: false,
    error: "",
    refresh: vi.fn(() => ++extrasId),
  };
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  const render = () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: ["cwl_roster"] }}
      >
        <ArrivalCheck seasonId="7" {...callbacks} />
      </DashboardPermissions.Provider>,
    );
  await act(async () => render());
  await act(async () =>
    toggles()
      .find((button) => button.textContent?.includes("Amber"))!
      .click(),
  );
  return {
    transport,
    render,
    box: (n: number) =>
      host.querySelector<HTMLInputElement>(
        `input[aria-label="Filler: Extra ${n}"]`,
      )!,
    refreshButton: () =>
      [...host.querySelectorAll<HTMLButtonElement>("button")].find(
        (b) => b.getAttribute("aria-label") === "Refresh",
      )!,
  };
}

it("148 list Undo is gated mid-queue and submits the newest revision", async () => {
  let finish!: (saved: any) => void;
  const page = await queue148Page(async (_path, method) => {
    if (method === "PATCH")
      return await new Promise((resolve) => (finish = resolve));
    return { tag: "#X5", revision: 21, roster_filler: false, mark_revision: 2 };
  });
  await act(async () => page.box(0).click());
  expect(page.refreshButton().disabled).toBe(true);
  await act(async () =>
    finish({
      tag: "#X0",
      revision: 2,
      roster_filler: true,
      mark_revision: 1,
      undo: { id: 80, label: "Change filler mark" },
    }),
  );
  await act(async () => page.box(5).click());
  const oldUndo = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent === "Undo",
  )!;
  expect(oldUndo.disabled).toBe(true);
  await act(async () => oldUndo.click());
  expect(page.transport.mock.calls.filter((c) => c[1] === "POST")).toHaveLength(
    0,
  );
  await act(async () =>
    finish({
      tag: "#X5",
      revision: 3,
      roster_filler: true,
      mark_revision: 1,
      undo: { id: 85, label: "Change filler mark" },
    }),
  );
  state.value = {
    ...state.value,
    data: {
      ...state.value.data,
      roster: { ...state.value.data.roster, revision: 20 },
    },
  };
  await act(async () => page.render());
  state.value = {
    ...state.value,
    data: {
      ...state.value.data,
      roster: { ...state.value.data.roster, revision: 1 },
    },
  };
  await act(async () => page.render());
  expect(host.textContent).toContain("Change filler mark · Extra 5");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((b) => b.textContent === "Undo")!
      .click(),
  );
  expect(
    page.transport.mock.calls.find((c) => c[1] === "POST")?.slice(0, 3),
  ).toEqual(["/seasons/7/roster/undo", "POST", { revision: 20, undo_id: 85 }]);
});

it("148 failed explicit data read cannot be rescued by a later background poll", async () => {
  const { ApiError } = await import("./api");
  const page = await queue148Page(async () => {
    throw new ApiError("Conflict", 409);
  });
  await act(async () => page.box(0).click());
  expect(host.textContent).toContain("1 not saved");
  await act(async () => page.refreshButton().click());
  expect(page.box(5).disabled).toBe(true);
  state.value = {
    ...state.value,
    checking: true,
    refreshResult: { id: 1, status: "pending" },
  };
  extraState.value = {
    ...extraState.value,
    loading: true,
    refreshResult: { id: 1, status: "pending" },
  };
  await act(async () => page.render());
  state.value = {
    ...state.value,
    checking: false,
    error: "Read failed",
    refreshResult: { id: 1, status: "failed" },
  };
  extraState.value = {
    ...extraState.value,
    data: { ...extraState.value.data },
    loading: false,
    refreshResult: { id: 1, status: "success" },
  };
  await act(async () => page.render());
  state.value = {
    ...state.value,
    data: { ...state.value.data },
    error: "",
    checking: false,
  };
  await act(async () => page.render());
  expect(host.textContent).toContain("1 not saved");
  expect(page.box(5).disabled).toBe(true);
  await act(async () => page.refreshButton().click());
  state.value = {
    ...state.value,
    data: { ...state.value.data },
    refreshResult: { id: 2, status: "success" },
  };
  await act(async () => page.render());
  expect(host.textContent).toContain("1 not saved"); // extras is still the first attempt.
  extraState.value = {
    ...extraState.value,
    data: { ...extraState.value.data },
    refreshResult: { id: 2, status: "success" },
  };
  await act(async () => page.render());
  expect(host.textContent).not.toContain("1 not saved");
  expect(page.box(5).disabled).toBe(false);
});

it("148 unmount clears page guards and late save cannot turn them back on", async () => {
  let finish!: (saved: any) => void;
  const working = vi.fn(),
    dirty = vi.fn();
  const page = await queue148Page(
    () => new Promise((resolve) => (finish = resolve)),
    { onWorking: working, onDirty: dirty },
  );
  await act(async () => page.box(0).click());
  expect(working).toHaveBeenLastCalledWith(true);
  expect(dirty).toHaveBeenLastCalledWith(true);
  await act(async () => root.render(null));
  expect(working).toHaveBeenLastCalledWith(false);
  expect(dirty).toHaveBeenLastCalledWith(false);
  await act(async () =>
    finish({ tag: "#X0", revision: 2, roster_filler: true, mark_revision: 1 }),
  );
  expect(working).toHaveBeenLastCalledWith(false);
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(page.transport).toHaveBeenCalledTimes(1);
});

it("puts the clan list immediately after its compact overview and before pings", async () => {
  await render();
  const overview = host.querySelector(".declaration-overview")!;
  expect(
    overview.nextElementSibling?.classList.contains("declaration-clan"),
  ).toBe(true);
  const clans = [...host.querySelectorAll(".declaration-clan")];
  expect(
    clans
      .at(-1)!
      .compareDocumentPosition(host.querySelector("[data-ping-count]")!) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

it("labels in-progress ready counts as partial rather than a final fraction", async () => {
  state.value.checking = true;
  await render();
  const summary = host.querySelector(".declaration-summary")!;
  expect(summary.textContent).not.toMatch(/\d+ \/ 2 clans ready to declare/);
  expect(host.querySelector(".declaration-pools")?.textContent).toContain(
    "Checking…",
  );
});

it("withholds ready totals until all clan locations finish checking", async () => {
  const counts = [15, 15, 15, 12, 12, 12, 11, 11, 11, 11];
  const accounts = counts.flatMap((count, clan) =>
    Array.from({ length: count }, (_, index) => ({
      tag: `#LOCAL${clan}X${index}`,
      player_name: `Local ${clan}-${index}`,
      town_hall: 18,
      pool: "main",
      hosting_pool: "main",
      assigned_clan_tag: `#CLAN${clan}`,
      assigned_clan_name: `Local clan ${clan}`,
      user_id: "",
      current_clan_tag: clan < 3 ? `#CLAN${clan}` : null,
      current_clan_name: clan < 3 ? `Local clan ${clan}` : null,
      current_clan_checked_at: clan < 3 ? new Date(now).toISOString() : null,
      outside_family: false,
    })),
  );
  state.value.data.arrival.accounts = accounts;
  state.value.data.arrival.updating = true;
  state.value.data.roster.clans = counts.map((_, clan) => ({
    tag: `#CLAN${clan}`,
    capacity: 15,
  }));
  state.value.records = Object.fromEntries(
    accounts.map((account) => [account.tag, account]),
  );
  state.value.checking = true;
  await render();
  expect(host.querySelector(".declaration-pools")?.textContent).toContain(
    "Main · Checking…",
  );
  expect(host.querySelector(".declaration-pools")?.textContent).not.toContain(
    "3 of 10",
  );
  expect(host.querySelector(".declaration-summary")?.textContent).not.toContain(
    "3 / 10",
  );
});

it("keeps unavailable locations visible in summary and clan rows while preserving unknown readiness", async () => {
  const accounts = state.value.data.arrival.accounts;
  state.value.records = Object.fromEntries(
    accounts.map((account: any) => [
      account.tag,
      {
        ...account,
        current_clan_tag: null,
        current_clan_checked_at: null,
        current_clan_status: "unavailable",
      },
    ]),
  );
  state.value.data.arrival.updating = false;
  await render();
  const text = [
    ...host.querySelectorAll(
      ".declaration-summary,.declaration-pools,.declaration-clan-toggle",
    ),
  ]
    .map((node) => node.textContent)
    .join(" ");
  expect(text.match(/Locations unavailable/g)).toHaveLength(3);
  expect(pingCallbacks.value.locationStatus).toBe("unavailable");
  expect(host.querySelector(".declaration-clan.is-ready")).toBeNull();
  expect(host.textContent).not.toMatch(/0\/(15|30) in clan/);
  expect(host.querySelectorAll(".declaration-clan")).toHaveLength(2);
  expect(host.querySelector(".declaration-clan-toggle")?.textContent).toContain(
    "Amber",
  );
  expect(
    host.querySelector(".declaration-clan-toggle")?.textContent,
  ).not.toContain("Not ready");
});

it("integrates moved Ping callbacks and pool discard without clearing held filler guards", async () => {
  let finish!: (saved: any) => void;
  const working = vi.fn(),
    dirty = vi.fn();
  const page = await queue148Page(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
    { onWorking: working, onDirty: dirty },
  );
  await act(async () => page.box(0).click());
  expect(working).toHaveBeenLastCalledWith(true);
  expect(dirty).toHaveBeenLastCalledWith(true);
  await act(async () => {
    pingCallbacks.value.onWorking(false);
    pingCallbacks.value.onDirty(false);
  });
  expect(working).toHaveBeenLastCalledWith(true);
  expect(dirty).toHaveBeenLastCalledWith(true);
  await act(async () => pingCallbacks.value.onDirty(true));
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const main = () =>
    [
      ...host.querySelectorAll<HTMLButtonElement>(".declaration-pools button"),
    ].find((b) => b.textContent?.trim().startsWith("Main"))!;
  const dialogButton = (label: string) =>
    [
      ...document.querySelectorAll<HTMLButtonElement>(".confirm-dialog button"),
    ].find(
      (b) =>
        (label.startsWith("Filters")
          ? b.getAttribute("aria-label")
          : b.textContent?.trim()) === label,
    )!;
  await act(async () => main().click());
  await act(async () => dialogButton("Cancel").click());
  expect(main().getAttribute("aria-pressed")).toBe("false");
  expect(dirty).toHaveBeenLastCalledWith(true);
  await act(async () => main().click());
  await act(async () => dialogButton("Discard channel change").click());
  expect(main().getAttribute("aria-pressed")).toBe("true");
  expect(dirty).toHaveBeenLastCalledWith(true);
  expect(working).toHaveBeenLastCalledWith(true);
  await act(async () =>
    finish({ tag: "#X0", revision: 2, roster_filler: true, mark_revision: 1 }),
  );
  expect(working).toHaveBeenLastCalledWith(false);
  expect(dirty).toHaveBeenLastCalledWith(false);
});

it("pool discard Cancel keeps the pool and confirmation changes it without a write", async () => {
  extraState.allowPingDirty = true;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const transport = vi.spyOn(await import("./api"), "api");
  await act(async () => root.render(<ArrivalCheck seasonId="1" />));
  const button = (name: string, within: ParentNode = document) =>
    [...within.querySelectorAll<HTMLButtonElement>("button")].find(
      (b) =>
        (name.startsWith("Filters")
          ? b.getAttribute("aria-label")
          : b.textContent?.trim()) === name,
    )!;
  await act(async () => button("Edit local ping channel").click());
  const pools = host.querySelector('[aria-label="CWL pool"]')!;
  const lazy = [...pools.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.startsWith("Lazy"),
  )!;
  const main = [...pools.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.startsWith("Main"),
  )!;
  await act(async () => lazy.click());
  expect(main.getAttribute("aria-pressed")).toBe("true");
  await act(async () =>
    button("Cancel", document.querySelector(".confirm-dialog")!).click(),
  );
  expect(main.getAttribute("aria-pressed")).toBe("true");
  await act(async () => {
    lazy.click();
    lazy.click();
  });
  await act(async () => {
    const confirm = button(
      "Discard channel change",
      document.querySelector(".confirm-dialog")!,
    );
    confirm.click();
    confirm.click();
  });
  expect(lazy.getAttribute("aria-pressed")).toBe("true");
  expect(
    transport.mock.calls.filter((call) => call[1] && call[1] !== "GET"),
  ).toEqual([]);
});

it("marks the Refresh icon busy and prevents duplicate reads", async () => {
  extraState.value.loading = false;
  const props = { seasonId: "1" };
  await act(async () => root.render(<ArrivalCheck {...props} />));
  const refresh = () =>
    [
      ...host.querySelectorAll<HTMLButtonElement>(
        'button[aria-label="Refresh"]',
      ),
    ][0]!;
  expect(refresh().hasAttribute("aria-busy")).toBe(false);
  state.value.checking = true;
  await act(async () => root.render(<ArrivalCheck {...props} />));
  expect(refresh().getAttribute("aria-label")).toBe("Refresh");
  expect(refresh().getAttribute("aria-busy")).toBe("true");
  expect(refresh().disabled).toBe(true);
  state.value.checking = false;
  extraState.value.loading = true;
  await act(async () => root.render(<ArrivalCheck {...props} />));
  expect(refresh().getAttribute("aria-busy")).toBe("true");
  extraState.value.loading = false;
  await act(async () => root.render(<ArrivalCheck {...props} />));
  expect(refresh().hasAttribute("aria-busy")).toBe(false);
});

it("publishes a read-only current control, clears it on unmount and rejects stale control invocation", async () => {
  extraState.value.loading = false;
  const publish = vi.fn();
  const oldRefresh = state.value.refresh;
  await act(async () =>
    root.render(
      <ArrivalCheck key="old" seasonId="1" onRefreshControl={publish} />,
    ),
  );
  expect(host.querySelector('button[aria-label="Refresh"]')).toBeNull();
  const oldControl = publish.mock.calls.at(-1)![0];
  const currentRefresh = vi.fn(() => 22);
  state.value = { ...state.value, refresh: currentRefresh };
  await act(async () =>
    root.render(
      <ArrivalCheck key="new" seasonId="2" onRefreshControl={publish} />,
    ),
  );
  const currentControl = publish.mock.calls.at(-1)![0];
  await act(async () => oldControl.onRefresh());
  expect(oldRefresh).not.toHaveBeenCalled();
  expect(currentRefresh).not.toHaveBeenCalled();
  await act(async () => currentControl.onRefresh());
  expect(currentRefresh).toHaveBeenCalledTimes(1);
  await act(async () => root.render(<p>Other page</p>));
  expect(publish).toHaveBeenLastCalledWith(null);
  await act(async () => currentControl.onRefresh());
  expect(currentRefresh).toHaveBeenCalledTimes(1);
});

it.each(["PREPARATION", "INWAR", "WAR", "ENDED"])(
  "keeps %s status in one clan row and excludes it from Not ready only",
  async (savedState) => {
    state.value.data.arrival.cwl_clans = [
      {
        clan_tag: "#B",
        state: savedState,
        observed_at: new Date(now - 120000).toISOString(),
      },
    ];
    state.value.records["#P00020"].current_clan_tag = "#ELSE";
    await render();
    expect(host.querySelector(".declaration-spin-status")).toBeNull();
    const button = toggles().find((button) =>
      button.textContent?.includes("Blaze"),
    )!;
    expect(button.textContent).toContain(
      savedState === "ENDED" ? "CWL ended" : "CWL started",
    );
    expect(button.textContent).toContain("updated 2m ago");
    expect(button.textContent).not.toMatch(/Needs|Ready/);
    expect(host.querySelector(".declaration-summary")?.textContent).toContain(
      "1 player not in their clan",
    );
    expect(
      host.querySelector("[data-ping-count]")?.getAttribute("data-ping-count"),
    ).toBe("1");
    await act(async () => button.click());
    expect(
      host.querySelector('[data-declaration-clan="#B"] .declaration-player')
        ?.textContent,
    ).toContain("Player 20");
    const present = host.querySelector<HTMLButtonElement>(
      '[data-declaration-clan="#B"] .declaration-in-clan > button',
    )!;
    expect(present.getAttribute("aria-expanded")).toBe("false");
    await act(async () => present.click());
    expect(
      host.querySelectorAll('[data-declaration-clan="#B"] .declaration-player'),
    ).toHaveLength(17);
    await act(async () =>
      [...host.querySelectorAll<HTMLButtonElement>("button")]
        .find((button) => button.getAttribute("aria-label") === "Filters")!
        .click(),
    );
    await act(async () =>
      [...document.querySelectorAll("dialog label")]
        .find((label) => label.textContent === "Not ready only")!
        .querySelector<HTMLInputElement>("input")!
        .click(),
    );
    expect(host.querySelector('[data-declaration-clan="#B"]')).toBeNull();
  },
);

it("keeps clan order through locations-only follow-ups and reorders on a full read", async () => {
  await render();
  expect(
    toggles().map((button) =>
      button.textContent?.includes("Amber") ? "Amber" : "Blaze",
    ),
  ).toEqual(["Amber", "Blaze"]);
  for (const account of state.value.data.arrival.accounts)
    state.value.records[account.tag] = {
      ...account,
      current_clan_tag: account.assigned_clan_tag,
    };
  state.value.records["#P00020"].current_clan_tag = "#ELSE";
  state.value.records = { ...state.value.records };
  state.value.data = {
    ...state.value.data,
    arrival: { ...state.value.data.arrival },
  };
  await render();
  expect(toggles()[0].textContent).toContain("Amber");
  state.value.data = {
    ...state.value.data,
    roster: { ...state.value.data.roster },
  };
  await render();
  expect(toggles()[0].textContent).toContain("Blaze");
});

it("keeps empty hosts and pool denominators in the single section list", async () => {
  state.value.data.roster.clans.push({
    tag: "#EMPTY",
    name: "Empty",
    pool: "main",
    capacity: 15,
    archived: false,
  });
  await render();
  expect(toggles()).toHaveLength(3);
  expect(
    toggles().find((button) => button.textContent?.includes("Empty"))
      ?.textContent,
  ).toContain("Needs 15");
  expect(host.querySelector(".declaration-pools")?.textContent).toContain(
    "0/3 ready",
  );
  expect(
    host.querySelector("[data-ping-count]")?.getAttribute("data-ping-count"),
  ).toBe("1");
});

it("uses one count per filler tag and hides zero extras parts", async () => {
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  const filler = {
    tag: "#FILLER",
    name: "Small filler",
    town_hall: 9,
    roster_filler: true,
    context: "Filler",
    assigned_clan_tag: null,
  };
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now).toISOString(),
          count: 0,
          extras: [],
          low_th: [filler],
          fillers: [filler],
        },
      ],
    },
  };
  await render();
  const toggle = toggles().find((button) =>
    button.textContent?.includes("Amber"),
  )!;
  expect(toggle.textContent).toContain("1 filler");
  expect(toggle.textContent).not.toMatch(/0 fillers|0 not on roster|low TH/);
  await act(async () => toggle.click());
  expect(host.querySelectorAll(".declaration-member-account")).toHaveLength(1);
  expect(host.querySelector("details.declaration-extras")).toBeNull();
});

it("opens a direct linked in-clan account inside its collapsed player list", async () => {
  const previous = location.href;
  history.replaceState(null, "", "?account=%23P00020");
  try {
    await render();
    const clan = host.querySelector('[data-declaration-clan="#B"]')!;
    expect(
      clan
        .querySelector(".declaration-clan-toggle")
        ?.getAttribute("aria-expanded"),
    ).toBe("true");
    expect(
      clan
        .querySelector(".declaration-in-clan > button")
        ?.getAttribute("aria-expanded"),
    ).toBe("true");
    expect(
      clan.querySelector(".declaration-player.is-match")?.textContent,
    ).toContain("Player 20");
  } finally {
    history.replaceState(null, "", previous);
  }
});

it("keeps a newer missing rostered filler above extras and in Copy mentions", async () => {
  const account = state.value.data.arrival.accounts[0];
  account.user_id = "505227988229554179";
  for (const row of state.value.data.arrival.accounts) {
    row.pool = "lazy";
    row.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  state.value.records[account.tag] = {
    ...account,
    current_clan_tag: "#ELSE",
    current_clan_checked_at: new Date(now).toISOString(),
  };
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now - 60000).toISOString(),
          count: 0,
          extras: [],
          fillers: [
            {
              tag: account.tag,
              name: account.player_name,
              town_hall: 18,
              roster_filler: true,
              context: "Filler",
              assigned_clan_tag: "#A",
            },
          ],
        },
      ],
    },
  };
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn().mockResolvedValue(undefined) },
  });
  await render();
  const toggle = toggles().find((button) =>
    button.textContent?.includes("Amber"),
  )!;
  expect(toggle.textContent).toContain("Needs 1");
  expect(toggle.textContent).toContain("1 missing");
  expect(toggle.textContent).not.toContain("1 filler");
  await act(async () => toggle.click());
  const section = host.querySelector('[data-declaration-clan="#A"]')!;
  expect(section.querySelector(".declaration-player")?.textContent).toContain(
    account.player_name,
  );
  expect(section.querySelectorAll(".declaration-member-account")).toHaveLength(
    0,
  );
  await act(async () =>
    section
      .querySelector<HTMLButtonElement>(".declaration-copy button")!
      .click(),
  );
  expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
    "<@505227988229554179>",
  );
});

it("settles initial full-read extras before freezing the clan order", async () => {
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  const account = state.value.data.arrival.accounts[0];
  await render();
  expect(toggles()[0].textContent).toContain("Amber");
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now + 1000).toISOString(),
          count: 0,
          extras: [],
          fillers: [
            {
              tag: account.tag,
              name: account.player_name,
              town_hall: 18,
              roster_filler: true,
              context: "Filler",
              assigned_clan_tag: "#A",
            },
          ],
        },
      ],
    },
  };
  await render();
  expect(toggles()[0].textContent).toContain("Blaze");
  extraState.value.data = { ...extraState.value.data, clans: [] };
  await render();
  expect(toggles()[0].textContent).toContain("Blaze");
});

it("reveals a deep linked rostered filler in its flat filler row", async () => {
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  const account = state.value.data.arrival.accounts[1];
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now + 1000).toISOString(),
          count: 0,
          extras: [],
          fillers: [
            {
              tag: account.tag,
              name: account.player_name,
              town_hall: 18,
              roster_filler: true,
              context: "Filler",
              assigned_clan_tag: "#A",
            },
          ],
        },
      ],
    },
  };
  const previous = location.href;
  history.replaceState(null, "", `?account=${encodeURIComponent(account.tag)}`);
  try {
    await render();
    expect(
      host
        .querySelector(".declaration-member-account.is-match")
        ?.getAttribute("data-declaration-account"),
    ).toBe(account.tag);
    expect(
      host
        .querySelector('[data-declaration-clan="#A"] .declaration-clan-toggle')
        ?.getAttribute("aria-expanded"),
    ).toBe("true");
  } finally {
    history.replaceState(null, "", previous);
  }
});

it("announces an assigned filler moving into collapsed rostered players after unmark", async () => {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  const { patchDeclarationMark } = await import("./declarationMarks");
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  const account = state.value.data.arrival.accounts[1];
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now + 1000).toISOString(),
          count: 0,
          extras: [],
          fillers: [
            {
              tag: account.tag,
              name: account.player_name,
              town_hall: 18,
              roster_filler: true,
              context: "Filler",
              assigned_here: true,
              assigned_clan_tag: "#A",
            },
          ],
        },
      ],
    },
    applyMark: (saved: any) => {
      extraState.value.data = patchDeclarationMark(
        extraState.value.data,
        saved,
      );
    },
    applyMarks: (saved: any[]) => {
      extraState.value.data = saved.reduce(
        (data, mark) => patchDeclarationMark(data, mark),
        extraState.value.data,
      );
    },
  };
  vi.spyOn(await import("./api"), "api")
    .mockResolvedValueOnce({
      tag: account.tag,
      revision: 2,
      mark_revision: 1,
      roster_filler: false,
      undo: { id: 77, label: "Change filler mark", revision: 2 },
    })
    .mockResolvedValueOnce({
      tag: account.tag,
      revision: 3,
      mark_revision: 2,
      roster_filler: true,
    });
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ArrivalCheck seasonId="1" />
      </DashboardPermissions.Provider>,
    ),
  );
  const toggle = toggles().find((button) =>
    button.textContent?.includes("Amber"),
  )!;
  await act(async () => toggle.click());
  const input = host.querySelector<HTMLInputElement>(
    `[data-declaration-account="${account.tag}"] input`,
  )!;
  input.focus();
  await act(async () => input.click());
  await act(
    async () =>
      new Promise<void>((resolve) => requestAnimationFrame(() => resolve())),
  );
  expect(document.activeElement).toBe(toggle);
  expect(host.textContent).toContain(
    `Filler mark updated for ${account.player_name}. The previous row is no longer visible. Focus returned to its clan.`,
  );
  expect(
    host.querySelector(
      `.declaration-member-account[data-declaration-account="${account.tag}"]`,
    ),
  ).toBeNull();
  const undo = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent === "Undo",
  )!;
  undo.focus();
  await act(async () => undo.click());
  await act(
    async () =>
      new Promise<void>((resolve) => requestAnimationFrame(() => resolve())),
  );
  expect(document.activeElement).toBe(toggle);
  expect(host.textContent).toContain(
    `Filler mark restored for ${account.player_name}. The previous row is no longer visible. Focus returned to its clan.`,
  );
});

it.each(["main", "lazy"])(
  "hides zero summary parts in the selected %s pool",
  async (pool) => {
    for (const account of state.value.data.arrival.accounts) {
      account.pool = pool;
      account.hosting_pool = pool;
      state.value.records[account.tag] = {
        ...account,
        current_clan_tag: account.assigned_clan_tag,
      };
    }
    localStorage.setItem("wu-staff-cwl-pool", pool);
    extraState.value = {
      loading: false,
      error: "",
      refresh: vi.fn(),
      data: {
        source: "published",
        basis: 1,
        clans: ["#A", "#B"].map((tag) => ({
          tag,
          name: tag,
          status: "current",
          checked_at: new Date(now).toISOString(),
          capacity: 15,
          count: 0,
          extras: [],
        })),
      },
    };
    await render();
    const summary = host.querySelector(".declaration-summary")!.textContent;
    expect(summary).not.toContain("Last checked");
    expect(summary).not.toMatch(
      /0 players|0 not|0 clans|not in their clan|not on the roster/,
    );
  },
);

it("restores filler and Undo focus within the originating clan when an assigned player also appears elsewhere", async () => {
  const { DashboardPermissions } = await import("./DashboardPermissions");
  const { patchDeclarationMark } = await import("./declarationMarks");
  vi.mocked(window.matchMedia).mockReturnValue({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  } as any);
  for (const row of state.value.data.arrival.accounts) {
    row.pool = "lazy";
    row.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  const account = state.value.data.arrival.accounts[0];
  state.value.records[account.tag] = {
    ...account,
    current_clan_tag: "#B",
    current_clan_checked_at: new Date(now).toISOString(),
  };
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      revision: 1,
      clans: [
        {
          tag: "#B",
          name: "Blaze",
          capacity: 30,
          status: "current",
          checked_at: new Date(now + 1000).toISOString(),
          count: 0,
          extras: [],
          fillers: [
            {
              tag: account.tag,
              name: account.player_name,
              town_hall: 18,
              roster_filler: true,
              assigned_here: false,
              assigned_clan_tag: "#A",
              context: "Assigned to Amber",
            },
          ],
        },
      ],
    },
    applyMarks: (marks: any[]) => {
      extraState.value.data = marks.reduce(
        (data, mark) => patchDeclarationMark(data, mark),
        extraState.value.data,
      );
    },
    applyMark: (mark: any) => {
      extraState.value.data = patchDeclarationMark(extraState.value.data, mark);
    },
  };
  let finishUndo!: (value: any) => void;
  vi.spyOn(await import("./api"), "api")
    .mockResolvedValueOnce({
      tag: account.tag,
      revision: 2,
      mark_revision: 1,
      roster_filler: false,
      undo: { id: 77, label: "Change filler mark", revision: 2 },
    })
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishUndo = resolve;
        }),
    );
  const paint = () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ArrivalCheck seasonId="1" />
      </DashboardPermissions.Provider>,
    );
  await act(async () => paint());
  for (const toggle of toggles()) await act(async () => toggle.click());
  const source = host.querySelector('[data-declaration-clan="#B"]')!;
  const assigned = host.querySelector('[data-declaration-clan="#A"]')!;
  expect(
    assigned.querySelector(`[data-declaration-account="${account.tag}"]`),
  ).not.toBeNull();
  const input = source.querySelector<HTMLInputElement>(
    `[data-declaration-account="${account.tag}"] input`,
  )!;
  input.focus();
  await act(async () => input.click());
  await act(
    async () =>
      new Promise<void>((resolve) => requestAnimationFrame(() => resolve())),
  );
  expect(document.activeElement?.closest("[data-declaration-clan]")).toBe(
    source,
  );
  expect(document.activeElement?.tagName).toBe("INPUT");
  const undo = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent === "Undo",
  )!;
  undo.focus();
  await act(async () => undo.click());
  extraState.value.data = { ...extraState.value.data };
  await act(async () => paint());
  await act(async () =>
    finishUndo({
      tag: account.tag,
      revision: 3,
      mark_revision: 2,
      roster_filler: true,
    }),
  );
  await act(
    async () =>
      new Promise<void>((resolve) => requestAnimationFrame(() => resolve())),
  );
  expect(document.activeElement?.closest("[data-declaration-clan]")).toBe(
    source,
  );
  expect(
    document.activeElement?.closest<HTMLElement>("[data-declaration-account]")
      ?.dataset.declarationAccount,
  ).toBe(account.tag);
  expect(document.activeElement?.tagName).toBe("INPUT");
});

it("omits newer departed marked unpublished accounts from every extra display and filter count", async () => {
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  const member = {
    tag: "#DEPARTED",
    name: "Departed pending filler",
    town_hall: 18,
    roster_filler: true,
    not_published_yet: true,
    assigned_clan_tag: "#A",
    context: "Moved here",
  };
  state.value.records[member.tag] = {
    current_clan_tag: "#ELSE",
    current_clan_checked_at: new Date(now + 1000).toISOString(),
  };
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          capacity: 15,
          status: "current",
          checked_at: new Date(now).toISOString(),
          count: 0,
          extras: [],
          fillers: [member],
          unpublished: [member],
          unpublished_count: 1,
        },
      ],
    },
  };
  await render();
  const toggle = toggles().find((button) =>
    button.textContent?.includes("Amber"),
  )!;
  expect(toggle.textContent).not.toMatch(
    /filler|not on roster|not published yet/,
  );
  expect(host.querySelector(".declaration-summary")?.textContent).not.toMatch(
    /not on the roster|not published yet/,
  );
  await act(async () => toggle.click());
  expect(
    host.querySelector('[data-declaration-account="#DEPARTED"]'),
  ).toBeNull();
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.getAttribute("aria-label") === "Filters")!
      .click(),
  );
  const label = [...document.querySelectorAll("dialog label")].find(
    (label) =>
      label.textContent === "Clans with players who are not on the roster",
  )!;
  await act(async () =>
    label.querySelector<HTMLInputElement>("input")!.click(),
  );
  expect(host.querySelector('[data-declaration-clan="#A"]')).toBeNull();
  expect(host.textContent).toContain(
    "No checked clans have players who are not on the roster",
  );
});

it.each([null, {}, [null], [{}]])(
  "keeps malformed unpublished members unavailable without crashing (%j)",
  async (unpublished) => {
    for (const account of state.value.data.arrival.accounts) {
      account.pool = "lazy";
      account.hosting_pool = "lazy";
    }
    localStorage.setItem("wu-staff-cwl-pool", "lazy");
    const malformed = unpublished === null ? [null] : unpublished;
    extraState.value = {
      loading: false,
      error: "",
      refresh: vi.fn(),
      data: {
        source: "published",
        basis: 1,
        clans: [
          {
            tag: "#A",
            name: "Amber",
            capacity: 15,
            status: "current",
            checked_at: new Date(now).toISOString(),
            count: 0,
            extras: [],
            unpublished: malformed,
            unpublished_count: 1,
          },
        ],
      },
    };
    await render();
    const toggle = toggles().find((button) =>
      button.textContent?.includes("Amber"),
    )!;
    expect(toggle.textContent).not.toMatch(/not published yet|not on roster/);
    await act(async () => toggle.click());
    expect(host.textContent).toContain("Could not check clan members");
    expect(host.querySelector(".declaration-member-account")).toBeNull();
  },
);

it("waits for the first Lazy filler read without premature readiness counts", async () => {
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  await render();
  for (const toggle of toggles()) {
    expect(toggle.textContent).toContain("missing");
    expect(toggle.textContent).toContain("Checking fillers…");
    expect(toggle.textContent).not.toMatch(/Needs|Ready|in clan/);
  }
  const tabs = host.querySelector(".declaration-pools")!;
  expect(tabs.textContent).toContain("Lazy · Checking…");
  expect(tabs.textContent).not.toMatch(/Lazy.*\d+\/\d+ ready/);

  extraState.value = { ...extraState.value, loading: false, error: "offline" };
  await render();
  for (const toggle of toggles()) {
    expect(toggle.textContent).toContain("Fillers not checked");
    expect(toggle.textContent).not.toMatch(/Needs|Ready|in clan/);
  }
  const retry = host.querySelector<HTMLButtonElement>(
    'button[aria-label="Refresh"]',
  )!;
  expect(retry).not.toBeNull();
  await act(async () => retry.click());
  expect(extraState.value.refresh).toHaveBeenCalled();
});

it("keeps good Lazy numbers through a later refresh and isolates failed clans", async () => {
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  extraState.value = {
    ...extraState.value,
    loading: false,
    data: {
      source: "published",
      basis: 1,
      clans: [
        {
          tag: "#A",
          name: "Amber",
          status: "current",
          capacity: 15,
          checked_at: new Date(now).toISOString(),
          count: 0,
          extras: [],
          fillers: [],
        },
        {
          tag: "#B",
          name: "Blaze",
          status: "unavailable",
          capacity: 30,
          checked_at: null,
          count: null,
          extras: null,
        },
      ],
    },
  };
  await render();
  const amber = () => toggles().find((b) => b.textContent?.includes("Amber"))!;
  const blaze = () => toggles().find((b) => b.textContent?.includes("Blaze"))!;
  expect(amber().textContent).toContain("Needs");
  expect(blaze().textContent).toContain("Fillers not checked");
  expect(blaze().textContent).not.toMatch(/Needs|Ready|in clan/);
  const good = amber().textContent;
  extraState.value = { ...extraState.value, loading: true };
  await render();
  expect(amber().textContent).toBe(good);
  expect(host.querySelector(".declaration-pools")?.textContent).toContain(
    "Lazy · Checking…",
  );
});

it("excludes started-clan unknown locations from ping availability", async () => {
  state.value.data.arrival.cwl_clans = [{ clan_tag: "#b", state: "WAR" }];
  delete state.value.records["#P00020"];
  await render();
  expect(pingCallbacks.value.missing).toBe(1);
  expect(pingCallbacks.value.locationStatus).toBeUndefined();
  expect(pingCallbacks.value.allStarted).toBe(false);
  state.value.data.arrival.cwl_clans.push({
    clan_tag: "#a",
    state: "PREPARATION",
  });
  state.value.data = {
    ...state.value.data,
    arrival: { ...state.value.data.arrival },
  };
  await render();
  expect(pingCallbacks.value.missing).toBe(0);
  expect(pingCallbacks.value.allStarted).toBe(true);
});

it("keeps Lazy clans in Not ready only until their fillers are confirmed", async () => {
  state.value.data.arrival.accounts = state.value.data.arrival.accounts.slice(
    1,
    16,
  );
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  await render();
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.getAttribute("aria-label") === "Filters")!
      .click(),
  );
  const filter = [...document.querySelectorAll<HTMLLabelElement>("label")]
    .find((label) => label.textContent?.includes("Not ready only"))!
    .querySelector<HTMLInputElement>("input")!;
  await act(async () => filter.click());
  expect(toggles()).toHaveLength(1);
  expect(toggles()[0].textContent).toContain("Checking fillers…");
});

it("keeps Lazy Unplaced independent of pending and failed filler checks", async () => {
  for (const account of state.value.data.arrival.accounts) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
    account.assigned_clan_tag = null;
    account.assigned_clan_name = null;
  }
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  await render();
  const unplaced = () =>
    toggles().find((toggle) => toggle.textContent?.includes("Unplaced"))!;
  expect(unplaced().textContent).toContain("33 unplaced players");
  expect(unplaced().textContent).not.toMatch(
    /Checking fillers|Fillers not checked|Needs|Ready|in clan/,
  );
  extraState.value = { ...extraState.value, loading: false, error: "offline" };
  await render();
  expect(unplaced().textContent).toContain("33 unplaced players");
  expect(unplaced().textContent).not.toMatch(
    /Checking fillers|Fillers not checked|Needs|Ready|in clan/,
  );
});

it("clears search on the selected pool while restoring the prior open clans", async () => {
  for (const account of state.value.data.arrival.accounts.slice(16)) {
    account.pool = "lazy";
    account.hosting_pool = "lazy";
  }
  await render();
  await act(async () => toggles()[0].click());
  const search = host.querySelector<HTMLInputElement>('input[type="search"]')!;
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!;
    setter.call(search, "Player 20");
    search.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(toggles()).toHaveLength(0);
  expect(host.textContent).toContain("1 match in Lazy");
  expect(host.textContent).not.toContain("No matching players or clans.");
  const button = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent === "1 match in Lazy",
  )!;
  await act(async () => button.click());
  expect(host.querySelector('[data-declaration-clan="#B"]')).not.toBeNull();
  const clear = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent === "Clear search",
  )!;
  await act(async () => clear.click());
  expect(host.querySelector('[data-declaration-clan="#A"]')).toBeNull();
  expect(host.querySelector('[data-declaration-clan="#B"]')).not.toBeNull();
  expect(host.querySelector('[aria-label="CWL pool"]')?.textContent).toContain(
    "Lazy",
  );
});

it("labels an all-started pool without the empty ready tally", async () => {
  state.value.data.arrival.cwl_clans = ["#A", "#B"].map((clan_tag) => ({
    clan_tag,
    state: "PREPARATION",
    observed_at: new Date(now).toISOString(),
  }));
  await render();
  const main = [
    ...host.querySelectorAll<HTMLButtonElement>(
      '[aria-label="CWL pool"] button',
    ),
  ].find((b) => b.textContent?.startsWith("Main"))!;
  expect(main.textContent).toContain("CWL started");
  expect(main.textContent).not.toContain("0/0");
});

async function searchFor(value: string) {
  const search = host.querySelector<HTMLInputElement>('input[type="search"]')!;
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!;
    setter.call(search, value);
    search.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
function namedButton(label: string, within: ParentNode = document) {
  return [...within.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent?.trim() === label,
  )!;
}
async function selectDeclarationFilter(label: string) {
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".roster-filters-trigger")!.click(),
  );
  const input = [...document.querySelectorAll<HTMLLabelElement>("dialog label")]
    .find(
      (row) =>
        row.textContent ===
        (label === "Players not on roster"
          ? "Clans with players who are not on the roster"
          : label),
    )!
    .querySelector<HTMLInputElement>("input")!;
  await act(async () => input.click());
}
it.each(["Not ready only", "Players not on roster"])(
  "explains a search match hidden by %s and restores it with Clear filters",
  async (filter) => {
    extraState.value = {
      ...extraState.value,
      loading: false,
      data: { source: "published", basis: 1, clans: [] },
    };
    if (filter === "Not ready only") {
      state.value.records["#P0000"] = {
        ...state.value.records["#P0000"],
        current_clan_tag: "#A",
      };
    } else {
      for (const account of state.value.data.arrival.accounts) {
        account.pool = "lazy";
        account.hosting_pool = "lazy";
      }
      localStorage.setItem("wu-staff-cwl-pool", "lazy");
      extraState.value.data.clans = ["#A", "#B"].map((tag) => ({
        tag,
        name: tag,
        capacity: 15,
        status: "current",
        checked_at: new Date(now).toISOString(),
        count: 0,
        extras: [],
        fillers: [],
      }));
    }
    state.value.data.arrival.accounts[2].player_name = "Unique filter player";
    await render();
    await searchFor("Unique filter player");
    await selectDeclarationFilter(filter);
    expect(toggles()).toHaveLength(0);
    expect(host.textContent).toContain("1 match hidden by filters");
    expect(host.textContent).not.toContain("No matching players or clans.");
    await act(async () => namedButton("Clear filters").click());
    expect(toggles()).toHaveLength(1);
    expect(host.textContent).not.toContain("match hidden by filters");
  },
);
it.each(["unsaved", "working"])(
  "Clear search retains its current pool with a %s ping",
  async (guard) => {
    for (const account of state.value.data.arrival.accounts.slice(16)) {
      account.pool = "lazy";
      account.hosting_pool = "lazy";
    }
    await render();
    await searchFor("#P00020");
    await act(async () => namedButton("1 match in Lazy").click());
    await act(async () =>
      guard === "unsaved"
        ? pingCallbacks.value.onDirty(true)
        : pingCallbacks.value.onWorking(true),
    );
    await act(async () => namedButton("Clear search").click());
    const lazy = host.querySelector(
      '[aria-label="CWL pool"] button[aria-pressed="true"]',
    );
    expect(lazy?.textContent).toMatch(/^Lazy/);
    expect(host.querySelector('[data-declaration-clan="#B"]')).not.toBeNull();
    expect(document.querySelector(".confirm-dialog")).toBeNull();
  },
);
it.each([
  { guard: "unsaved", extraOnly: false },
  { guard: "working", extraOnly: false },
  { guard: "unsaved", extraOnly: true },
  { guard: "working", extraOnly: true },
])(
  "Show preserves the view for $guard ping, extra-only clan $extraOnly",
  async ({ guard, extraOnly }) => {
    const { ApiError } = await import("./api");
    const page = await queue148Page(async () => {
      throw new ApiError("Conflict", 409);
    });
    await act(async () => page.box(0).click());
    expect(host.textContent).toContain("1 not saved");
    if (extraOnly) {
      state.value = {
        ...state.value,
        data: {
          ...state.value.data,
          arrival: {
            ...state.value.data.arrival,
            accounts: state.value.data.arrival.accounts.filter(
              (account: any) => account.assigned_clan_tag !== "#A",
            ),
          },
        },
      };
      await act(async () => page.render());
    }
    const main = host.querySelector<HTMLButtonElement>(
      '[aria-label="CWL pool"] button',
    )!;
    await act(async () => main.click());
    await searchFor("unmatched fixture query");
    await act(async () =>
      guard === "unsaved"
        ? pingCallbacks.value.onDirty(true)
        : pingCallbacks.value.onWorking(true),
    );
    await act(async () => namedButton("Show").click());
    if (guard === "unsaved") {
      expect(document.querySelector(".confirm-dialog")).not.toBeNull();
      await act(async () =>
        namedButton(
          "Cancel",
          document.querySelector(".confirm-dialog")!,
        ).click(),
      );
    }
    expect(
      host.querySelector('[aria-label="CWL pool"] button[aria-pressed="true"]')
        ?.textContent,
    ).toMatch(/^Main/);
    expect(
      host.querySelector<HTMLInputElement>('input[type="search"]')?.value,
    ).toBe("unmatched fixture query");
  },
);

it("explains a filler-only clan search hidden by the extra-player filter", async () => {
  localStorage.setItem("wu-staff-cwl-pool", "lazy");
  extraState.value = {
    loading: false,
    error: "",
    refresh: vi.fn(),
    data: {
      source: "published",
      basis: 1,
      clans: [
        {
          tag: "#EXTRA",
          name: "Filler-only clan",
          capacity: 15,
          status: "current",
          checked_at: new Date(now).toISOString(),
          count: 0,
          extras: [],
          fillers: [
            {
              tag: "#XX",
              name: "Unique synthetic filler",
              town_hall: 15,
              context: "Roster filler",
              assigned_clan_tag: null,
              roster_filler: true,
            },
          ],
        },
      ],
    },
  };
  await render();
  await searchFor("Unique synthetic filler");
  expect(host.textContent).toContain("Filler-only clan");
  await selectDeclarationFilter("Players not on roster");
  expect(host.textContent).not.toContain("Filler-only clan");
  expect(host.textContent).toContain("1 match hidden by filters");
  await act(async () => namedButton("Clear filters").click());
  expect(host.textContent).toContain("Filler-only clan");
});

it("reports Declare complete only when every existing hosting-clan observation started", async () => {
  const complete = vi.fn();
  const render = async () => {
    state.value.data = {
      ...state.value.data,
      arrival: { ...state.value.data.arrival },
    };
    await act(async () =>
      root.render(<ArrivalCheck seasonId="1" onComplete={complete} />),
    );
  };
  await render();
  expect(complete).toHaveBeenLastCalledWith(false);
  state.value.data.arrival.cwl_clans = [
    { clan_tag: "#A", state: "PREPARATION" },
  ];
  await render();
  expect(complete).toHaveBeenLastCalledWith(false);
  state.value.data.arrival.cwl_clans.push({ clan_tag: "#B", state: "INWAR" });
  await render();
  expect(complete).toHaveBeenLastCalledWith(true);
  state.value.error = "Unavailable";
  await render();
  expect(complete).toHaveBeenLastCalledWith(false);
  expect(state.value.refresh).not.toHaveBeenCalled();
});

it.each([true, false])(
  "keeps location explanations visible without send permission (checking %s)",
  async (checking) => {
    const { DashboardPermissions } = await import("./DashboardPermissions");
    extraState.useRealPing = true;
    state.value.records = {};
    state.value.data.arrival.updating = checking;
    vi.spyOn(await import("./api"), "api").mockResolvedValue({
      revision: 1,
      channel: null,
      channels: [],
      can_send: false,
      active: null,
      history: [],
      cooldown_until: 0,
      test_running: false,
      sent_this_season: false,
      test_channel: null,
    });
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider
          value={{ owner: false, permissions: ["cwl_view"] }}
        >
          <ArrivalCheck seasonId="1" />
        </DashboardPermissions.Provider>,
      ),
    );
    expect(host.querySelector(".declaration-summary")?.textContent).toContain(
      checking ? "Checking locations…" : "Locations unavailable",
    );
    expect(host.querySelector(".declaration-clan-state")?.textContent).toBe(
      checking ? "Checking…" : "Locations unavailable",
    );
    expect(host.querySelector(".declaration-ping-action button")).toBeNull();
    expect(host.querySelector(".declaration-clan.is-ready")).toBeNull();
    expect(host.textContent).not.toMatch(/0\/(15|30) in clan/);
  },
);

it("413 waits for the last queued filler confirmation before a member repeat", async () => {
  const finishes: ((saved: unknown) => void)[] = [];
  const page = await queue148Page(
    () => new Promise((resolve) => finishes.push(resolve)),
  );
  await act(async () => page.box(0).click());
  await act(async () => page.box(5).click());
  const controller = new AbortController();
  const drained = vi.fn();
  const waiting = extraState.waitForSaves!(controller.signal).then(drained);
  expect(page.transport).toHaveBeenCalledTimes(1);
  expect(drained).not.toHaveBeenCalled();
  await act(async () =>
    finishes[0]({
      tag: "#X0",
      revision: 2,
      roster_filler: true,
      mark_revision: 1,
    }),
  );
  expect(page.transport).toHaveBeenCalledTimes(2);
  expect(drained).not.toHaveBeenCalled();
  await act(async () =>
    finishes[1]({
      tag: "#X5",
      revision: 3,
      roster_filler: true,
      mark_revision: 1,
    }),
  );
  await waiting;
  expect(drained).toHaveBeenCalledTimes(1);
  expect(page.box(0).checked).toBe(true);
  expect(page.box(5).checked).toBe(true);
  expect(page.transport.mock.calls.map((call) => call.slice(0, 3))).toEqual([
    [
      "/seasons/7/roster-filler/%23X0",
      "PATCH",
      { revision: 1, roster_filler: true, mark_revision: 0 },
    ],
    [
      "/seasons/7/roster-filler/%23X5",
      "PATCH",
      { revision: 2, roster_filler: true, mark_revision: 0 },
    ],
  ]);
});

it("413 cancels waiting for marks without sending or repeating a write", async () => {
  let finish!: (saved: unknown) => void;
  const page = await queue148Page(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await act(async () => page.box(0).click());
  const controller = new AbortController();
  const result = extraState.waitForSaves!(controller.signal).catch(
    (cause) => cause,
  );
  controller.abort();
  expect((await result).name).toBe("AbortError");
  await act(async () =>
    finish({
      tag: "#X0",
      revision: 2,
      roster_filler: true,
      mark_revision: 1,
    }),
  );
  expect(page.transport).toHaveBeenCalledTimes(1);
});

it.each(["success", "failed"])(
  "413 keeps a halted queue through the second member read until its %s result",
  async (status) => {
    const { ApiError } = await import("./api");
    const page = await queue148Page(async () => {
      throw new ApiError("Conflict", 409);
    });
    await act(async () => page.box(0).click());
    expect(host.textContent).toContain("1 not saved");
    await act(async () => page.refreshButton().click());
    state.value = {
      ...state.value,
      checking: false,
      refreshResult: { id: 1, status: "success" },
    };
    extraState.value = {
      ...extraState.value,
      loading: true,
      refreshResult: { id: 1, status: "pending" },
    };
    await act(async () => page.render());
    expect(host.textContent).toContain("1 not saved");
    expect(page.refreshButton().disabled).toBe(true);
    extraState.value = {
      ...extraState.value,
      loading: false,
      error: status === "failed" ? "Could not check clan members" : "",
      refreshResult: { id: 1, status },
    };
    await act(async () => page.render());
    if (status === "success") {
      expect(host.textContent).not.toContain("1 not saved");
      expect(page.box(5).disabled).toBe(false);
    } else {
      expect(host.textContent).toContain("1 not saved");
      expect(page.box(5)).toBeNull();
    }
  },
);

it("413 real member conflict retry waits for both actual filler saves and keeps their receipts", async () => {
  const { ApiError } = await import("./api");
  extraState.useRealExtras = true;
  const finishes: ((saved: unknown) => void)[] = [];
  let reads = 0;
  const page = await queue148Page(async (_path, method) => {
    if (method === "PATCH")
      return new Promise((resolve) => finishes.push(resolve));
    reads++;
    if (reads === 2) throw new ApiError("Roster changed", 409);
    const result = structuredClone(extraState.value.data);
    if (reads > 2) {
      result.revision = 3;
      result.clans[0].fillers = result.clans[0].extras.map((row: any) => ({
        ...row,
        roster_filler: true,
        roster_filler_revision: 1,
      }));
      result.clans[0].extras = [];
      result.clans[0].count = 0;
      result.clans[0].filler_count = 2;
    }
    return result;
  });
  await act(async () => page.box(0).click());
  await act(async () => page.box(5).click());
  await act(async () => extraState.currentExtras.refresh());
  expect(reads).toBe(2);
  expect(extraState.currentExtras.loading).toBe(true);
  expect(extraState.currentExtras.error).toBe("");
  await act(async () =>
    finishes[0]({
      tag: "#X0",
      revision: 2,
      roster_filler: true,
      mark_revision: 1,
    }),
  );
  expect(reads).toBe(2);
  await act(async () =>
    finishes[1]({
      tag: "#X5",
      revision: 3,
      roster_filler: true,
      mark_revision: 1,
    }),
  );
  expect(reads).toBe(3);
  expect(extraState.currentExtras.loading).toBe(false);
  expect(extraState.currentExtras.data.revision).toBe(3);
  expect(
    extraState.currentExtras.data.clans[0].fillers.map((row: any) => row.tag),
  ).toEqual(["#X0", "#X5"]);
  expect(
    page.transport.mock.calls.filter((call) => call[1] === "PATCH"),
  ).toHaveLength(2);
  expect(
    page.transport.mock.calls
      .filter((call) => call[1] === "GET")
      .map((call) => call[0]),
  ).toEqual([
    "/seasons/7/declaration-extras?source=published&basis=1",
    "/seasons/7/declaration-extras?source=published&basis=1&refresh=1",
    "/seasons/7/declaration-extras?source=published&basis=1",
  ]);
});
