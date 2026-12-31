// @vitest-environment happy-dom
import { act, useEffect, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import RosterWorkspace from "./RosterWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
import { ApiError } from "./api";
import type { RosterAccount, RosterSnapshot } from "./roster";
const state = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: state.api,
}));
vi.mock("./RosterHeader", () => ({
  default: ({
    onSeasonChange,
    onAutoPlace,
    onRefresh,
  }: {
    onSeasonChange: (season: string) => void;
    onRefresh: () => Promise<void>;
    onAutoPlace: (trigger: HTMLElement) => void;
  }) => (
    <>
      <h1 tabIndex={-1}>Roster heading</h1>
      <button onClick={() => void onRefresh()}>Fixture refresh</button>
      <button onClick={() => onSeasonChange("2")}>Next fixture season</button>
      <button onClick={(event) => onAutoPlace(event.currentTarget)}>
        Auto-place
      </button>
    </>
  ),
}));
vi.mock("./SignupActivity", () => ({ default: () => null }));
vi.mock("./RosterAccountCard", () => ({
  default: ({
    account,
    selected,
    onToggle,
    onAssign,
    onDetails,
    onSignup,
  }: {
    account: RosterAccount;
    selected: boolean;
    onToggle: () => void;
    onAssign: (trigger: HTMLElement) => void;
    onDetails: () => void;
    onSignup: (trigger: HTMLElement) => void;
  }) => (
    <div>
      <button aria-pressed={selected} onClick={onToggle}>
        Select {account.tag}
      </button>
      <button onClick={(event) => onAssign(event.currentTarget)}>
        Row {account.tag}
      </button>
      <button onClick={onDetails}>Details {account.tag}</button>
      <button onClick={(event) => onSignup(event.currentTarget)}>
        Signup {account.tag}
      </button>
    </div>
  ),
}));
vi.mock("./RosterAssignPanel", () => ({
  default: ({
    onAssign,
    onClose,
    error,
    recoveryRequired,
    onRefresh,
  }: {
    recoveryRequired?: boolean;
    onRefresh?: () => Promise<void>;
    onAssign: (destination: string | null) => Promise<boolean>;
    onClose: () => void;
    error?: string;
  }) => {
    useEffect(
      () => () => {
        document.querySelector<HTMLHeadingElement>("h1")?.focus();
      },
      [],
    );
    return (
      <div>
        {error && <p role="alert">{error}</p>}
        {recoveryRequired && (
          <button onClick={() => void onRefresh?.()}>
            Check saved assignment
          </button>
        )}
        <button
          onClick={async () => {
            if (await onAssign("#CLAN")) onClose();
          }}
        >
          Confirm assign
        </button>
        <button
          onClick={async () => {
            if (await onAssign(null)) onClose();
          }}
        >
          Confirm unassign
        </button>
      </div>
    );
  },
}));
vi.mock("./RosterPlayerDialog", () => ({
  default: ({
    onSave,
    onPoolChange,
    onRemove,
    onReload,
    assignmentRecoveryRequired,
    onCheckAssignment,
    undo,
    onClose,
    error,
  }: {
    error?: string;
    onReload: () => Promise<void>;
    assignmentRecoveryRequired?: boolean;
    onCheckAssignment?: () => Promise<boolean>;
    onSave: (body: Record<string, unknown>) => Promise<boolean>;
    onPoolChange: (pool: "main" | "lazy") => Promise<boolean>;
    onRemove: () => Promise<boolean>;
    undo: ReactNode;
    onClose: () => void;
  }) => (
    <div role="dialog" aria-label="Account details">
      {error && <p role="alert">{error}</p>}
      <button
        onClick={() => void onSave({ assigned_clan_tag: "#CLAN", kept: true })}
      >
        Details assign
      </button>
      <button
        onClick={() => void onSave({ assigned_clan_tag: null, kept: false })}
      >
        Details unassign
      </button>
      <button onClick={() => void onPoolChange("lazy")}>Details switch</button>
      <button onClick={() => void onRemove()}>Details remove</button>
      <button
        onClick={() =>
          void onSave({ manual_weight: 149000, manual_note: "Fixture" })
        }
      >
        Details save
      </button>
      <button onClick={() => void onSave({ kept: true })}>Details lock</button>
      <button onClick={() => void onReload()}>Details refresh</button>
      {assignmentRecoveryRequired && (
        <button onClick={() => void onCheckAssignment?.()}>
          Check saved assignment
        </button>
      )}
      <button onClick={onClose}>Close Details</button>
      {undo}
    </div>
  ),
}));
vi.mock("./ActionPanel", () => ({
  default: ({
    children,
    footer,
  }: {
    children: ReactNode;
    footer?: ReactNode;
  }) => (
    <section>
      {children}
      {footer}
    </section>
  ),
}));
const accounts = Array.from({ length: 55 }, (_, index) => ({
  tag: `#P${String(index).padStart(2, "0")}`,
  user_id: String(index),
  player_name: `Player ${index}`,
  pool: "main",
  town_hall: 16,
  source_weight: 150000,
  source_status: "current",
  source_name: "fixture",
  effective_weight: 150000,
  assigned_clan_tag: null,
  kept: false,
})) as RosterAccount[];
let snapshot: RosterSnapshot;
let reloadFailure: Error | null;
let undoAvailable: boolean;
let root: ReturnType<typeof createRoot>;
let host: HTMLDivElement;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 0;
  });
  HTMLElement.prototype.scrollIntoView = vi.fn();
  sessionStorage.clear();
  localStorage.clear();
  history.replaceState(null, "", "/cwl/roster");
  snapshot = {
    revision: 1,
    accounts: structuredClone(accounts),
    clans: [],
    undo: null,
    metadata_updating: false,
  };
  reloadFailure = null;
  undoAvailable = true;
  state.api.mockImplementation(
    async (path: string, method = "GET", body?: Record<string, unknown>) => {
      if (method === "POST" && path.endsWith("/staff-signup-changes")) {
        const tags = body?.tags as string[];
        const count = snapshot.accounts.filter(
          (account) =>
            tags.includes(account.tag) &&
            (body?.action === "remove" || account.pool !== body?.action),
        ).length;
        snapshot = {
          ...snapshot,
          revision: snapshot.revision + 1,
          accounts: snapshot.accounts.flatMap((account) =>
            !tags.includes(account.tag)
              ? [account]
              : body?.action === "remove"
                ? []
                : [
                    {
                      ...account,
                      pool: body?.action as "main" | "lazy",
                      assigned_clan_tag: null,
                      kept: false,
                    },
                  ],
          ),
        };
        return { count };
      }
      if (method === "POST" && path.endsWith("/auto-preview")) {
        return {
          revision: snapshot.revision,
          placements: [{ tag: "#P00", assigned_clan_tag: "#CLAN" }],
          unassigned: [{ tag: "#P01", reason: "missing_weight" }],
        };
      }
      if (method === "POST" && path.endsWith("/auto-apply")) {
        snapshot = {
          ...snapshot,
          revision: snapshot.revision + 1,
          accounts: snapshot.accounts.map((account) =>
            account.tag === "#P00"
              ? { ...account, assigned_clan_tag: "#CLAN" }
              : account,
          ),
          undo: {
            id: 2,
            revision: snapshot.revision + 1,
            label: "Placements applied",
          },
        };
        return { applied: 1 };
      }
      if (method === "PATCH") {
        const tags = (body?.tags as string[] | undefined) ?? [
          decodeURIComponent(path.split("/").at(-1)!),
        ];
        snapshot = {
          ...snapshot,
          revision: snapshot.revision + 1,
          accounts: snapshot.accounts.map((account) =>
            tags.includes(account.tag)
              ? {
                  ...account,
                  assigned_clan_tag: body?.assigned_clan_tag as string | null,
                  kept: !!body?.assigned_clan_tag,
                }
              : account,
          ),
        };
        snapshot.undo = undoAvailable
          ? ({
              id: 1,
              revision: snapshot.revision,
              label: "Accounts moved",
            } as RosterSnapshot["undo"])
          : null;
        return {};
      }
      if (method === "POST" && path.endsWith("/undo")) {
        snapshot = {
          ...snapshot,
          revision: snapshot.revision + 1,
          accounts: structuredClone(accounts),
          undo: null,
        };
        return {};
      }
      if (path.includes("/roster")) {
        if (reloadFailure) throw reloadFailure;
        return structuredClone(snapshot);
      }
      return {};
    },
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  state.api.mockReset();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
async function mount(extra: Record<string, unknown> = {}) {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <RosterWorkspace
          seasonId="1"
          seasons={[]}
          onSeasonChange={() => {}}
          {...extra}
        />
      </DashboardPermissions.Provider>,
    ),
  );
}
function button(text: string) {
  const result = [
    ...document.querySelectorAll<HTMLButtonElement>("button"),
  ].find((item) => item.textContent?.trim() === text);
  expect(result, text).toBeDefined();
  return result!;
}
async function click(text: string) {
  await act(async () => button(text).click());
}
async function select(...tags: string[]) {
  for (const tag of tags) await click(`Select ${tag}`);
}
async function assign(unassign = false) {
  await click("Assign");
  await click(unassign ? "Confirm unassign" : "Confirm assign");
}
function writes() {
  return state.api.mock.calls.filter(([, method]) => method === "PATCH");
}
function selected(tag: string) {
  return button(`Select ${tag}`).getAttribute("aria-pressed") === "true";
}
it("clears assigned accounts leaving loaded rows and sends only the next selection", async () => {
  await mount();
  await select("#P00");
  await assign();
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.textContent).not.toContain("Select #P00");
  expect(document.activeElement).toBe(
    host.querySelector(".roster-list-heading"),
  );
  await select("#P01");
  await assign();
  expect(writes().map(([, , body]) => body.tags)).toEqual([["#P00"], ["#P01"]]);
  expect(host.querySelectorAll(".roster-undo-toast")).toHaveLength(1);
  expect(host.querySelector(".roster-undo-toast")?.textContent).toContain(
    "1 assigned",
  );
  expect(host.querySelector(".notice.success")).toBeNull();
});
it("clears three assigned and then three unassigned request tags", async () => {
  snapshot.accounts = snapshot.accounts.slice(0, 6);
  await mount();
  await select("#P00", "#P01", "#P02");
  await assign();
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  await select("#P00", "#P01", "#P02");
  await assign(true);
  expect(writes().map(([, , body]) => body.tags)).toEqual([
    ["#P00", "#P01", "#P02"],
    ["#P00", "#P01", "#P02"],
  ]);
  expect(host.querySelector(".roster-undo-toast")?.textContent).toContain(
    "3 unplaced",
  );
});
it.each(["row", "details"])(
  "%s assignment removes only that account",
  async (path) => {
    await mount();
    await select("#P00", "#P01", "#P02");
    await click(`${path === "row" ? "Row" : "Details"} #P00`);
    await click(path === "row" ? "Confirm assign" : "Details assign");
    expect(host.textContent).toContain("2 selected");
    expect(selected("#P01")).toBe(true);
    expect(selected("#P02")).toBe(true);
    expect(writes()).toHaveLength(1);
    expect(host.querySelector(".notice.success")).toBeNull();
  },
);
it.each([409, 500, 0])(
  "keeps selection on failed status %s",
  async (status) => {
    await mount();
    await select("#P00", "#P01");
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      method === "PATCH"
        ? Promise.reject(
            new ApiError(
              status === 409
                ? "This hosting clan is unavailable."
                : "Write failed",
              status,
            ),
          )
        : original(path, method, body),
    );
    await assign();
    expect(selected("#P00")).toBe(true);
    expect(selected("#P01")).toBe(true);
    expect(host.textContent).toContain(
      status === 409
        ? "The roster changed; review the selected accounts and try again."
        : "Write failed",
    );
  },
);
it("clears confirmed tags when reload fails and preserves the existing error", async () => {
  await mount();
  await select("#P00");
  reloadFailure = new Error("Offline");
  await assign();
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.textContent).toContain(
    "Accounts assigned. Placements locked. · Draft only The latest roster could not be loaded: Offline",
  );
});
it("keeps tags selected during a pending save", async () => {
  await mount();
  await select("#P00");
  const original = state.api.getMockImplementation()!;
  let complete!: () => void;
  state.api.mockImplementation((path, method, body) =>
    method === "PATCH"
      ? new Promise((resolve) => {
          complete = () => {
            void original(path, method, body).then(resolve);
          };
        })
      : original(path, method, body),
  );
  await click("Assign");
  await click("Confirm assign");
  await select("#P01");
  await act(async () => complete());
  expect(selected("#P01")).toBe(true);
  expect(host.textContent).toContain("1 selected");
  expect(writes()[0][2].tags).toEqual(["#P00"]);
});
it("shows one result without Undo when no receipt exists", async () => {
  undoAvailable = false;
  await mount();
  await select("#P00");
  await assign();
  expect(host.querySelectorAll(".roster-undo-toast")).toHaveLength(1);
  expect(host.querySelector(".roster-undo-toast")?.textContent).toContain(
    "1 assigned",
  );
  expect(
    [...host.querySelectorAll("button")].some(
      (item) => item.textContent === "Undo",
    ),
  ).toBe(false);
  expect(host.querySelector(".notice.success")).toBeNull();
});
it("undo restores placements without selection and sends the original receipt revision", async () => {
  await mount();
  await select("#P00");
  await assign();
  await click("Undo");
  expect(selected("#P00")).toBe(false);
  expect(snapshot.accounts[0].assigned_clan_tag).toBeNull();
  expect(snapshot.accounts[0].kept).toBe(false);
  expect(
    state.api.mock.calls.find(([path]) => path.endsWith("/undo"))?.[2],
  ).toEqual({ revision: 2, undo_id: 1 });
});

it("clears a selected tag hidden by search", async () => {
  await mount();
  await select("#P00");
  const input = host.querySelector<HTMLInputElement>(
    'input[placeholder="Name, player tag or Discord ID"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "Player 1");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(host.textContent).toContain("1 hidden by filters");
  await assign();
  expect(writes()[0][2].tags).toEqual(["#P00"]);
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
});
it("clears selection when Unplaced filter hides the assigned account", async () => {
  sessionStorage.setItem(
    "wu-roster-1-release-v1",
    JSON.stringify({ statuses: ["unplaced"] }),
  );
  await mount();
  await select("#P00");
  await assign();
  expect(host.textContent).not.toContain("Select #P00");
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  await select("#P01");
  await assign();
  expect(writes()[1][2].tags).toEqual(["#P01"]);
});
it("a conflicting Undo preserves a later edit and keeps accounts unselected", async () => {
  await mount();
  await select("#P00");
  await assign();
  snapshot = {
    ...snapshot,
    revision: 3,
    undo: null,
    accounts: snapshot.accounts.map((a) =>
      a.tag === "#P00" ? { ...a, assigned_clan_tag: "#LATER", kept: true } : a,
    ),
  };
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation((path, method, body) =>
    path.endsWith("/undo")
      ? Promise.reject(new ApiError("Changed by another staff member", 409))
      : original(path, method, body),
  );
  await click("Undo");
  expect(snapshot.accounts[0].assigned_clan_tag).toBe("#LATER");
  expect(snapshot.accounts[0].kept).toBe(true);
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.textContent).toContain("Undo no longer available");
});

it.each(["assign", "unassign"])(
  "keeps Details open after its last selected account is %s",
  async (action) => {
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      frames.push(callback);
      return frames.length;
    });
    await mount();
    await select("#P00");
    await click("Details #P00");
    expect(host.querySelector('[role="dialog"]')).not.toBeNull();
    await act(async () => button(`Details ${action}`).focus());
    await click(`Details ${action}`);
    expect(host.querySelector('[role="dialog"]')).not.toBeNull();
    expect(
      host.querySelector('[role="dialog"]')?.contains(document.activeElement),
    ).toBe(true);
    expect(host.querySelector(".roster-selection-dock")).toBeNull();
    await click("Close Details");
    await act(async () => {
      while (frames.length) frames.shift()!(0);
    });
    expect(document.activeElement).toBe(
      host.querySelector(".roster-list-heading"),
    );
  },
);
it("keeps Details and the visible error when confirmed assignment reload fails", async () => {
  await mount();
  await select("#P00");
  await click("Details #P00");
  reloadFailure = new Error("Offline");
  await click("Details assign");
  expect(host.querySelector('[role="dialog"]')).not.toBeNull();
  expect(
    [...host.querySelectorAll('[role="dialog"] [role="alert"]')].some(
      (notice) =>
        notice.textContent?.includes(
          "The latest roster could not be loaded: Offline",
        ),
    ),
  ).toBe(true);
});
it("keeps Details open when no selection bar was open", async () => {
  await mount();
  await click("Details #P00");
  await click("Details assign");
  expect(host.querySelector('[role="dialog"]')).not.toBeNull();
});
it("does not focus the heading after a new selection appears during the frame delay", async () => {
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push(callback);
    return frames.length;
  });
  await mount();
  await select("#P00");
  await click("Details #P00");
  await click("Details assign");
  await click("Close Details");
  await select("#P01");
  await act(async () => button("Select #P01").focus());
  await act(async () => {
    while (frames.length) frames.shift()!(0);
  });
  expect(document.activeElement).toBe(button("Select #P01"));
});
it("conflict refresh removes deleted signups and keeps remaining valid selections", async () => {
  await mount();
  await select("#P00", "#P01");
  snapshot.accounts = snapshot.accounts.filter(
    (account) => account.tag !== "#P00",
  );
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation((path, method, body) =>
    method === "PATCH"
      ? Promise.reject(new ApiError("Roster changed", 409))
      : original(path, method, body),
  );
  await assign();
  expect(host.textContent).toContain("1 selected");
  expect(selected("#P01")).toBe(true);
  expect(host.textContent).not.toContain("Select #P00");
});

it("does not restore assignment focus after the view changes", async () => {
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push(callback);
    return frames.length;
  });
  await mount();
  await select("#P00");
  await click("Details #P00");
  await click("Details assign");
  await click("Close Details");
  await click("Hosting clans");
  await act(async () => button("Hosting clans").focus());
  await act(async () => {
    while (frames.length) frames.shift()!(0);
  });
  expect(document.activeElement).toBe(button("Hosting clans"));
});

it("returns focus without scroll after Undo from the global result", async () => {
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push(callback);
    return frames.length;
  });
  await mount();
  await select("#P00");
  await assign();
  await act(async () => {
    while (frames.length) frames.shift()!(0);
  });
  await act(async () => button("Undo").focus());
  const focus = vi.spyOn(HTMLElement.prototype, "focus");
  await click("Undo");
  await act(async () => {
    while (frames.length) frames.shift()!(0);
  });
  expect(document.activeElement).toBe(
    host.querySelector(".roster-list-heading"),
  );
  expect(focus).toHaveBeenCalledWith({ preventScroll: true });
});

it("keeps Finalize reachable and names unplaced accounts", async () => {
  const next = vi.fn();
  await mount({ onReviewPublication: next });
  const link = host.querySelector<HTMLAnchorElement>(
    ".roster-finalize-cue .cwl-next-cue",
  );
  expect(link?.textContent).toContain("Finalize roster");
  expect(link?.parentElement?.textContent).toContain("55 unplaced");
  await act(async () => link!.click());
  expect(next).toHaveBeenCalledOnce();
});

it("clears selection on a tab change without marking it as unsaved work", async () => {
  const dirty = vi.fn();
  await mount({ onDirty: dirty });
  await select("#P00");
  expect(dirty).toHaveBeenLastCalledWith(false);
  const unload = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(unload);
  expect(unload.defaultPrevented).toBe(false);
  await click("Hosting clans");
  expect(host.querySelector(".confirm-dialog")).toBeNull();
  await click("Accounts & signups");
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
});

it("removes the previous result and Undo when a later assignment starts and fails", async () => {
  await mount();
  await select("#P00");
  await assign();
  expect(button("Undo")).toBeDefined();
  await select("#P01");
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation((path, method, body) =>
    method === "PATCH"
      ? Promise.reject(new ApiError("Second assign failed", 500))
      : original(path, method, body),
  );
  await assign();
  expect(host.textContent).toContain("Second assign failed");
  expect(host.querySelector(".roster-undo-toast")).toBeNull();
  expect(snapshot.accounts[0].assigned_clan_tag).toBe("#CLAN");
});

it("keeps the result immediately after the list heading in keyboard order", async () => {
  await mount();
  await select("#P00");
  await assign();
  const heading = host.querySelector(".roster-list-heading")!;
  expect(
    heading.nextElementSibling?.classList.contains("roster-undo-toast"),
  ).toBe(true);
  expect(heading.nextElementSibling?.querySelector("button")?.textContent).toBe(
    "Undo",
  );
});

it("changes season without a discard prompt for selected accounts alone", async () => {
  const changeSeason = vi.fn();
  await mount({ onSeasonChange: changeSeason });
  await select("#P00");
  await click("Next fixture season");
  expect(changeSeason).toHaveBeenCalledExactlyOnceWith("2");
  expect(host.querySelector(".confirm-dialog")).toBeNull();
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
});

async function switchSignup(pool: "main" | "lazy", rowTag?: string) {
  await click(rowTag ? `Signup ${rowTag}` : "Signup");
  const action = [
    ...document.querySelectorAll<HTMLButtonElement>("button"),
  ].find((node) =>
    node.textContent?.startsWith(
      `Switch to ${pool === "main" ? "Main" : "Lazy"} CWL ·`,
    ),
  )!;
  await act(async () => action.click());
  await click(`Confirm switch to ${pool === "main" ? "Main" : "Lazy"} CWL`);
}
function signupWrites() {
  return state.api.mock.calls.filter(
    ([path, method]) =>
      method === "POST" && path.endsWith("/staff-signup-changes"),
  );
}
it("clears both signup switch directions and submits only the next selection", async () => {
  snapshot.accounts = snapshot.accounts.slice(0, 6);
  await mount();
  await select("#P00", "#P01");
  await switchSignup("lazy");
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.querySelectorAll(".roster-undo-toast")).toHaveLength(1);
  expect(host.querySelector(".roster-undo-toast")?.textContent).toContain(
    "2 switched to Lazy",
  );
  expect(host.querySelector(".notice.success")).toBeNull();
  expect(
    [...host.querySelectorAll("button")].some((b) => b.textContent === "Undo"),
  ).toBe(false);
  expect(document.activeElement).toBe(
    host.querySelector(".roster-list-heading"),
  );
  await select("#P00", "#P01");
  await switchSignup("main");
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.querySelector(".roster-undo-toast")?.textContent).toContain(
    "2 switched to Main",
  );
  await select("#P02");
  await switchSignup("lazy");
  expect(signupWrites().map(([, , body]) => body.tags)).toEqual([
    ["#P00", "#P01"],
    ["#P00", "#P01"],
    ["#P02"],
  ]);
});
it("clears switched accounts even when the Main view removes their rows", async () => {
  sessionStorage.setItem(
    "wu-roster-1-release-v1",
    JSON.stringify({ pool: "main" }),
  );
  await mount();
  await select("#P00", "#P01");
  await switchSignup("lazy");
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.textContent).not.toContain("Select #P00");
  expect(host.textContent).not.toContain("Select #P01");
  await select("#P02");
  await switchSignup("lazy");
  expect(signupWrites()[1][2].tags).toEqual(["#P02"]);
});
it("clears unchanged and hidden request accounts", async () => {
  snapshot.accounts[1].pool = "lazy";
  await mount();
  await select("#P00", "#P01");

  const input = host.querySelector<HTMLInputElement>(
    'input[placeholder="Name, player tag or Discord ID"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "Player 54");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(host.textContent).toContain("2 hidden by filters");
  await switchSignup("lazy");
  expect(signupWrites()[0][2].tags).toEqual(["#P00", "#P01"]);
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.querySelector(".roster-undo-toast")?.textContent).toContain(
    "1 switched to Lazy",
  );
});
it("clears a confirmed zero-change request and reports its actual count", async () => {
  snapshot.accounts[0].pool = "lazy";
  await mount();
  await select("#P00");
  await click("Details #P00");
  await click("Details switch");
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(
    host.querySelector('[role="dialog"] .roster-undo-toast')?.textContent,
  ).toContain("0 switched to Lazy");
  expect(host.querySelector(".notice.success")).toBeNull();
});
it.each(["row", "details"])(
  "%s signup switch clears only its account and keeps other selected tags",
  async (path) => {
    await mount();
    await select("#P00", "#P01", "#P02");
    if (path === "row") await switchSignup("lazy", "#P00");
    else {
      await click("Details #P00");
      await click("Details switch");
    }
    expect(selected("#P00")).toBe(false);
    expect(selected("#P01")).toBe(true);
    expect(selected("#P02")).toBe(true);
    expect(host.textContent).toContain("2 selected");
    expect(signupWrites()[0][2].tags).toEqual(["#P00"]);
  },
);
it("keeps focus in Details when its switch clears the final selection", async () => {
  await mount();
  await select("#P00");
  await click("Details #P00");
  await act(async () => button("Details switch").focus());
  await click("Details switch");
  expect(
    host.querySelector('[role="dialog"]')?.contains(document.activeElement),
  ).toBe(true);
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  await click("Close Details");
  expect(document.activeElement).toBe(
    host.querySelector(".roster-list-heading"),
  );
});
it.each([409, 500, 0])(
  "keeps signup switch selections on failed status %s",
  async (status) => {
    await mount();
    await select("#P00", "#P01");
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      path.endsWith("/staff-signup-changes")
        ? Promise.reject(new ApiError("Switch failed", status))
        : original(path, method, body),
    );
    await switchSignup("lazy");
    expect(selected("#P00")).toBe(true);
    expect(selected("#P01")).toBe(true);
    expect(host.textContent).toContain("Switch failed");
    if (status !== 409)
      expect(document.activeElement).toBe(
        document.querySelector(".roster-signup-error"),
      );
    expect(
      host.querySelector(".roster-undo-toast")?.textContent || "",
    ).not.toContain("Undo");
    if (status === 409)
      expect(
        host.querySelector(".roster-undo-toast")?.getAttribute("role"),
      ).toBe("alert");
  },
);
it("clears confirmed switch tags when reload fails and keeps its error text", async () => {
  await mount();
  await select("#P00", "#P01");
  reloadFailure = new Error("Offline");
  await switchSignup("lazy");
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.textContent).toContain(
    "2 signups changed to Lazy CWL. Publish again to update the published roster. The latest roster could not be loaded: Offline",
  );
  expect(host.querySelector(".roster-undo-toast")?.getAttribute("role")).toBe(
    "alert",
  );
  expect(host.querySelector(".roster-undo-toast")?.textContent).not.toContain(
    "Undo",
  );
});
it("clears only captured switch tags if a new selection arrives during the save", async () => {
  await mount();
  await select("#P00");
  const original = state.api.getMockImplementation()!;
  let complete!: () => void;
  state.api.mockImplementation((path, method, body) =>
    path.endsWith("/staff-signup-changes")
      ? new Promise((resolve) => {
          complete = () => {
            void original(path, method, body).then(resolve);
          };
        })
      : original(path, method, body),
  );
  await switchSignup("lazy");
  await select("#P01");
  await act(async () => complete());
  expect(selected("#P01")).toBe(true);
  expect(selected("#P00")).toBe(false);
  expect(signupWrites()[0][2].tags).toEqual(["#P00"]);
});
it("removes an earlier placement result when a new signup switch starts and fails", async () => {
  await mount();
  await select("#P00");
  await assign();
  expect(button("Undo")).toBeDefined();
  await select("#P01");
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation((path, method, body) =>
    path.endsWith("/staff-signup-changes")
      ? Promise.reject(new ApiError("Switch failed", 500))
      : original(path, method, body),
  );
  await switchSignup("lazy");
  expect(host.querySelector(".roster-undo-toast")).toBeNull();
  expect(selected("#P01")).toBe(true);
});
function addBalanceClans() {
  snapshot.clans = ["#CLAN", "#OTHER"].map((tag) => ({
    tag,
    name: tag,
    pool: "main",
    capacity: 15,
    effective_capacity: 15,
    archived: false,
    min_weight: null,
    max_weight: null,
    assigned_count: 0,
  }));
}
async function preparePlan(automatic: boolean) {
  await click(automatic ? "Auto-place" : "Balance");
  if (automatic) await click("Main CWL");
  if (!automatic) {
    for (const box of document.querySelectorAll<HTMLInputElement>(
      ".roster-plan-clan input",
    ))
      await act(async () => box.click());
  }
  await click("Preview placements");
  await act(async () => new Promise((resolve) => setTimeout(resolve, 1010)));
}
it.each([false, true])(
  "%s automatic Apply clears its actual scope and keeps Undo",
  async (automatic) => {
    snapshot.accounts = snapshot.accounts.slice(0, 3);
    addBalanceClans();
    await mount();
    await select("#P00", "#P01");
    await preparePlan(automatic);
    await click("Apply 1 move");
    expect(selected("#P00")).toBe(false);
    expect(selected("#P01")).toBe(automatic);
    expect(host.querySelector(".roster-selection-dock") === null).toBe(
      !automatic,
    );
    expect(button("Undo")).toBeDefined();
    if (automatic) {
      expect(host.querySelector(".notice.success")).toBeNull();
      expect(host.querySelector(".roster-undo-toast")?.textContent).toContain(
        "Placements applied. Signups unchanged.",
      );
    }

    const request = state.api.mock.calls.find(([path]) =>
      path.endsWith("/auto-apply"),
    )![2];
    expect(request.placements).toEqual([
      { tag: "#P00", assigned_clan_tag: "#CLAN" },
    ]);
    if (!automatic) expect(request.tags).toEqual(["#P00", "#P01"]);
    else expect(request).not.toHaveProperty("tags");
  },
);
it.each(
  [false, true].flatMap((automatic) =>
    [409, 500, 0].map((status) => ({ automatic, status })),
  ),
)(
  "$automatic automatic failed Apply status $status preserves selection",
  async ({ automatic, status }) => {
    addBalanceClans();
    await mount();
    await select("#P00", "#P01");
    await preparePlan(automatic);
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      path.endsWith("/auto-apply")
        ? Promise.reject(new ApiError("Apply failed", status))
        : original(path, method, body),
    );
    await click("Apply 1 move");
    expect(selected("#P00")).toBe(true);
    expect(selected("#P01")).toBe(true);
    expect(document.body.textContent).toContain("Apply failed");
  },
);

async function searchFor(value: string) {
  const input = host.querySelector<HTMLInputElement>(
    'input[placeholder="Name, player tag or Discord ID"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
it("clears a signup switch request tag outside the loaded portion of the list", async () => {
  await mount();
  await searchFor("Player 54");
  await select("#P54");
  await searchFor("");
  expect(host.textContent).toContain("1 not shown yet");
  await switchSignup("lazy");
  expect(signupWrites()[0][2].tags).toEqual(["#P54"]);
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
});
it("keeps the selection through All, Main and Lazy view filters without a write", async () => {
  await mount();
  await select("#P00", "#P01");
  await click("Main CWL");
  expect(selected("#P00")).toBe(true);
  await click("Lazy CWL");
  expect(host.textContent).toContain("2 selected");
  await click("All accounts");
  expect(selected("#P00")).toBe(true);
  expect(selected("#P01")).toBe(true);
  expect(signupWrites()).toHaveLength(0);
});
it.each([false, true])(
  "%s automatic confirmed Apply clears its scope even when the reload fails",
  async (automatic) => {
    addBalanceClans();
    await mount();
    await select("#P00", "#P01");
    await preparePlan(automatic);
    reloadFailure = new Error("Offline");
    await click("Apply 1 move");
    expect(selected("#P00")).toBe(false);
    expect(selected("#P01")).toBe(automatic);
    expect(host.textContent).toContain(
      "Placements applied. Signups unchanged. · Draft only The latest roster could not be loaded: Offline",
    );
  },
);

it("395 keeps the assignment review open after a conflict", async () => {
  await mount();
  await select("#P00", "#P01");
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation((path, method, body) =>
    method === "PATCH"
      ? Promise.reject(new ApiError("Changed elsewhere", 409))
      : original(path, method, body),
  );
  await assign();
  expect(button("Confirm assign")).toBeTruthy();
  expect(selected("#P00")).toBe(true);
  expect(
    [...host.querySelectorAll(".notice.error")].some((notice) =>
      notice.textContent?.includes("Changed elsewhere"),
    ),
  ).toBe(false);
});

it("395 reconciles a stored assignment after a lost reply without another write", async () => {
  await mount();
  await select("#P00");
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation(async (path, method, body) => {
    if (method === "PATCH") {
      await original(path, method, body);
      throw new ApiError("Reply lost", 0);
    }
    return original(path, method, body);
  });
  await assign();
  expect(host.querySelector(".roster-selection-dock")).toBeNull();
  expect(host.textContent).toContain("already saved");
  expect(writes()).toHaveLength(1);
});

it("395 blocks assignment retry until a failed reconciliation read succeeds", async () => {
  await mount();
  await select("#P00");
  const original = state.api.getMockImplementation()!;
  let readsFail = true;
  state.api.mockImplementation((path, method, body) => {
    if (method === "PATCH") return Promise.reject(new ApiError("Timeout", 0));
    if (path.includes("/roster") && readsFail)
      return Promise.reject(new Error("Offline"));
    return original(path, method, body);
  });
  await assign();
  expect(host.textContent).toContain("The save is not confirmed");
  await click("Confirm assign");
  expect(writes()).toHaveLength(1);
  readsFail = false;
  await click("Check saved assignment");
  expect(host.textContent).toContain("The roster was checked");
  await click("Confirm assign");
  expect(writes()).toHaveLength(2);
});

it("395 conflict removes only absent accounts and preserves the review", async () => {
  await mount();
  await select("#P00", "#P01");
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation((path, method, body) => {
    if (method === "PATCH") {
      snapshot = {
        ...snapshot,
        revision: 2,
        accounts: snapshot.accounts.filter((account) => account.tag !== "#P00"),
      };
      return Promise.reject(new ApiError("Changed elsewhere", 409));
    }
    return original(path, method, body);
  });
  await assign();
  expect(button("Confirm assign")).toBeTruthy();
  expect(selected("#P01")).toBe(true);
  expect(host.textContent).toContain("1 selected");
});

it.each([401, 403])(
  "395 assignment status %s closes the panel and clears the selection",
  async (status) => {
    await mount();
    await select("#P00");
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      method === "PATCH"
        ? Promise.reject(new ApiError("Access expired", status))
        : original(path, method, body),
    );
    await assign();
    expect(host.querySelector(".roster-selection-dock")).toBeNull();
    expect(host.textContent).not.toContain("Confirm assign");
    expect(host.textContent).toContain("Access expired");
  },
);

it.each(["Details switch", "Details unassign", "Details remove"])(
  "395 closes Details for a conflict in %s and puts the reason in the bottom bar",
  async (action) => {
    await mount();
    await click("Details #P00");
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      method && method !== "GET"
        ? Promise.reject(new ApiError("Changed elsewhere", 409))
        : original(path, method, body),
    );
    await click(action);
    expect(host.querySelector('[role="dialog"]')).toBeNull();
    const result = host.querySelector(".roster-undo-toast")!;
    expect(result.textContent).toContain("Changed elsewhere");
    expect(result.getAttribute("role")).toBe("alert");
    expect(result.textContent).not.toContain("Undo");
    expect(
      [...host.querySelectorAll(".notice.error")].some((element) =>
        element.textContent?.includes("Changed elsewhere"),
      ),
    ).toBe(false);
  },
);

it.each([401, 403])(
  "395 closes Details and clears protected state for status %s",
  async (status) => {
    await mount();
    await select("#P00");
    await click("Details #P00");
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      method && method !== "GET"
        ? Promise.reject(new ApiError("Access expired", status))
        : original(path, method, body),
    );
    await click("Details switch");
    expect(host.querySelector('[role="dialog"]')).toBeNull();
    expect(host.querySelector(".roster-selection-dock")).toBeNull();
    expect(host.textContent).toContain("Access expired");
  },
);

it("395 retains an uncertain assignment across the actor's keyed Workspace remount", async () => {
  const attempts = new Map();
  await mount({ assignmentAttempts: attempts });
  await select("#P00");
  const original = state.api.getMockImplementation()!;
  let failReads = true;
  state.api.mockImplementation((path, method, body) => {
    if (method === "PATCH")
      return Promise.reject(new ApiError("Reply lost", 0));
    if (path.includes("/roster") && failReads)
      return Promise.reject(new Error("Offline"));
    return original(path, method, body);
  });
  await assign();
  expect(attempts.size).toBe(1);
  await act(async () => root.unmount());
  root = createRoot(host);
  failReads = false;
  await mount({ assignmentAttempts: attempts });
  await select("#P00");
  await assign();
  expect(writes()).toHaveLength(1);
  await click("Check saved assignment");
  await click("Confirm assign");
  expect(writes()).toHaveLength(2);
});

it("395 never turns a rejected conflict into a saved result after a failed read", async () => {
  await mount();
  await select("#P00");
  const original = state.api.getMockImplementation()!;
  let failReads = true;
  state.api.mockImplementation((path, method, body) => {
    if (method === "PATCH")
      return Promise.reject(new ApiError("Changed elsewhere", 409));
    if (path.includes("/roster") && failReads)
      return Promise.reject(new Error("Offline"));
    return original(path, method, body);
  });
  await assign();
  snapshot = {
    ...snapshot,
    revision: 2,
    accounts: snapshot.accounts.map((account) =>
      account.tag === "#P00"
        ? { ...account, assigned_clan_tag: "#CLAN", kept: true }
        : account,
    ),
  };
  failReads = false;
  await click("Check saved assignment");
  expect(host.textContent).not.toContain("Assignment already saved");
  expect(host.textContent).toContain(
    "The roster changed; review the selected accounts and try again.",
  );
  expect(host.textContent).not.toContain(
    "The roster request failed. Try again.",
  );
  expect(host.textContent).toContain("1 selected");
  expect(writes()).toHaveLength(1);
});

it("395 a superseded assignment read keeps uncertainty until a fresh check", async () => {
  await mount();
  await click("Details #P00");
  const original = state.api.getMockImplementation()!;
  let release!: (value: RosterSnapshot) => void;
  let reads = 0;
  state.api.mockImplementation((path, method, body) => {
    if (method === "PATCH")
      return Promise.reject(new ApiError("Reply lost", 0));
    if (path.includes("/roster") && ++reads === 1)
      return new Promise((resolve) => {
        release = resolve;
      });
    return original(path, method, body);
  });
  await click("Details assign");
  await click("Details refresh");
  await act(async () => release(structuredClone(snapshot)));
  expect(host.textContent).toContain("not confirmed");
  await click("Details assign");
  expect(writes()).toHaveLength(1);
  await click("Check saved assignment");
  await click("Details assign");
  expect(writes()).toHaveLength(2);
});

it.each(["list", "details"])(
  "395 fences the in-flight %s assignment across a Workspace remount",
  async (entry) => {
    const attempts = new Map();
    await mount({ assignmentAttempts: attempts });
    const original = state.api.getMockImplementation()!;
    let rejectPatch!: (error: Error) => void;
    let pending = true;
    state.api.mockImplementation((path, method, body) => {
      if (method === "PATCH" && pending)
        return new Promise((_, reject) => {
          rejectPatch = reject;
        });
      if (method === "PATCH")
        return Promise.reject(new ApiError("Reply lost", 0));
      return original(path, method, body);
    });
    if (entry === "list") {
      await select("#P00");
      await assign();
    } else {
      await click("Details #P00");
      await click("Details assign");
    }
    expect(writes()).toHaveLength(1);
    expect(attempts.get("1").pending).toBe(true);
    await act(async () => root.unmount());
    root = createRoot(host);
    await mount({ assignmentAttempts: attempts });
    if (entry === "list") {
      await select("#P00");
      await assign();
    } else {
      await click("Details #P00");
      await click("Details assign");
    }
    expect(writes()).toHaveLength(1);
    const reads = state.api.mock.calls.filter(
      ([, method]) => !method || method === "GET",
    ).length;
    await click("Check saved assignment");
    expect(
      state.api.mock.calls.filter(([, method]) => !method || method === "GET"),
    ).toHaveLength(reads);
    expect(attempts.has("1")).toBe(true);
    pending = false;
    await act(async () => rejectPatch(new ApiError("Reply lost", 0)));
    expect(attempts.get("1").pending).toBe(false);
    await click("Check saved assignment");
    expect(attempts.has("1")).toBe(false);
    await click(entry === "list" ? "Confirm assign" : "Details assign");
    expect(writes()).toHaveLength(2);
  },
);

it.each(
  [401, 403].flatMap((status) =>
    [false, true].map((single) => ({ status, single })),
  ),
)(
  "direct denied assignments release only their own fence after status $status single=$single",
  async ({ status, single }) => {
    const attempts = new Map();
    await mount({ assignmentAttempts: attempts });
    const original = state.api.getMockImplementation()!;
    let refused = true;
    state.api.mockImplementation((path, method, body) =>
      method === "PATCH" && refused
        ? Promise.reject(new ApiError("Access denied", status))
        : original(path, method, body),
    );
    if (single) {
      await click("Details #P00");
      await click("Details assign");
    } else {
      await select("#P00");
      await assign();
    }
    expect(attempts.size).toBe(0);
    expect(host.querySelector(".roster-selection-dock")).toBeNull();
    refused = false;
    await click("Fixture refresh");
    if (single) {
      await click("Details #P00");
      await click("Details assign");
    } else {
      await select("#P00");
      await assign();
    }
    expect(attempts.size).toBe(0);
    expect(
      snapshot.accounts.find((account) => account.tag === "#P00")
        ?.assigned_clan_tag,
    ).toBe("#CLAN");
  },
);

it.each([401, 403])(
  "an uncertain write retains recoverable UI through a denied read %s",
  async (status) => {
    const attempts = new Map();
    await mount({ assignmentAttempts: attempts });
    await select("#P00");
    const original = state.api.getMockImplementation()!;
    let deniedRead = true;
    let patches = 0;
    state.api.mockImplementation(async (path, method, body) => {
      if (method === "PATCH") {
        patches++;
        await original(path, method, body);
        throw new ApiError("Reply lost", 0);
      }
      if (path.includes("/roster") && deniedRead)
        throw new ApiError("Read denied", status);
      return original(path, method, body);
    });
    await assign();
    expect(attempts.size).toBe(1);
    expect(host.querySelector(".roster-selection-dock")).toBeNull();
    expect(host.textContent).not.toContain("Confirm assign");
    deniedRead = false;
    await click("Fixture refresh");
    await select("#P01");
    await assign();
    expect(patches).toBe(1);
    expect(button("Check saved assignment")).toBeTruthy();
    await click("Check saved assignment");
    expect(host.textContent).toContain("Assignment already saved.");
    expect(attempts.size).toBe(0);
    expect(patches).toBe(1);
  },
);

it.each([401, 403])(
  "late reconciliation denial %s does not clear another season",
  async (status) => {
    const attempts = new Map();
    await mount({ assignmentAttempts: attempts });
    await select("#P00");
    const original = state.api.getMockImplementation()!;
    let rejectRead!: (error: Error) => void;
    let firstRead = true;
    state.api.mockImplementation((path, method, body) => {
      if (method === "PATCH")
        return Promise.reject(new ApiError("Reply lost", 0));
      if (path.includes("/seasons/1/roster") && firstRead) {
        firstRead = false;
        return new Promise((_, reject) => {
          rejectRead = reject;
        });
      }
      return original(path, method, body);
    });
    await assign();
    await mount({ seasonId: "2", assignmentAttempts: attempts });
    expect(button("Select #P01")).toBeTruthy();
    await act(async () =>
      rejectRead(new ApiError("Old season denied", status)),
    );
    expect(button("Select #P01")).toBeTruthy();
    expect(host.textContent).not.toContain("Old season denied");
    expect(attempts.has("1")).toBe(true);
    expect(attempts.has("2")).toBe(false);
    await select("#P01");
    expect(selected("#P01")).toBe(true);
  },
);

it.each([400, 404, 422])(
  "395 definitive assignment refusal %s permits retry",
  async (status) => {
    await mount();
    await select("#P00");
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      method === "PATCH"
        ? Promise.reject(
            new ApiError("This destination is unavailable", status),
          )
        : original(path, method, body),
    );
    await assign();
    expect(host.textContent).toContain("This destination is unavailable");
    expect(host.textContent).not.toContain("not confirmed");
    expect(host.textContent).not.toContain("Check saved assignment");
    expect(selected("#P00")).toBe(true);
    state.api.mockImplementation(original);
    await click("Confirm assign");
    expect(writes()).toHaveLength(2);
  },
);
it("395 uncertain assignment punctuates the retained reason", async () => {
  await mount();
  await select("#P00");
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation((path, method, body) =>
    method === "PATCH"
      ? Promise.reject(new ApiError("Storage unavailable", 503))
      : original(path, method, body),
  );
  await assign();
  expect(host.textContent).toContain(
    "The save is not confirmed. Storage unavailable. The roster was checked. Review it before trying again.",
  );
});

it.each([400, 404, 422])(
  "395 Details refusal %s keeps editor and allows a new save",
  async (status) => {
    await mount();
    await click("Details #P00");
    const original = state.api.getMockImplementation()!;
    state.api.mockImplementation((path, method, body) =>
      method === "PATCH"
        ? Promise.reject(new ApiError("Destination refused.", status))
        : original(path, method, body),
    );
    await click("Details assign");
    expect(host.textContent).toContain("Destination refused.");
    expect(host.textContent).not.toContain("not confirmed");
    expect(host.textContent).not.toContain("Check saved assignment");
    expect(button("Details assign")).toBeTruthy();
    state.api.mockImplementation(original);
    await click("Details assign");
    expect(writes()).toHaveLength(2);
  },
);

it.each([
  "Details assign",
  "Details unassign",
  "Details switch",
  "Details remove",
  "Details save",
  "Details lock",
])(
  "403 %s shows saving before response and through the roster reload",
  async (action) => {
    await mount();
    await click("Details #P00");
    const original = state.api.getMockImplementation()!;
    let finishWrite!: () => void;
    let finishReload!: () => void;
    let saving = false;
    state.api.mockImplementation(async (path, method = "GET", body) => {
      if (method !== "GET") {
        saving = true;
        await new Promise<void>((resolve) => {
          finishWrite = resolve;
        });
        return original(path, method, body);
      }
      if (saving && path.includes("/roster"))
        await new Promise<void>((resolve) => {
          finishReload = resolve;
        });
      return original(path, method, body);
    });
    await act(async () => button(action).click());
    expect(
      host.querySelectorAll('.roster-undo-toast.is-saving [role="status"]'),
    ).toHaveLength(1);
    expect(host.textContent).toContain("Saving…");
    await act(async () => finishWrite());
    expect(finishReload).toBeTypeOf("function");
    expect(host.querySelector(".roster-undo-toast.is-saving")).not.toBeNull();
    expect(host.textContent).not.toContain("1 assigned");
    await act(async () => finishReload());
    expect(host.querySelector(".roster-undo-toast.is-saving")).toBeNull();
    expect(
      state.api.mock.calls.filter(([, method]) => method && method !== "GET"),
    ).toHaveLength(1);
  },
);

it.each(
  [
    "Details unassign",
    "Details switch",
    "Details remove",
    "Details save",
    "Details lock",
  ].flatMap((action) =>
    [400, 401, 403, 404, 409, 500, 0].map((status) => ({ action, status })),
  ),
)(
  "403 $action removes saving feedback on error $status without another write",
  async ({ action, status }) => {
    await mount();
    await click("Details #P00");
    const original = state.api.getMockImplementation()!;
    let reject!: (error: unknown) => void;
    state.api.mockImplementation((path, method = "GET", body) =>
      method !== "GET"
        ? new Promise((_yes, no) => {
            reject = no;
          })
        : original(path, method, body),
    );
    await act(async () => button(action).click());
    expect(host.querySelector(".roster-undo-toast.is-saving")).not.toBeNull();
    await act(async () =>
      reject(
        status
          ? new ApiError("Original save error", status)
          : new TypeError("Original save error"),
      ),
    );
    expect(host.querySelector(".roster-undo-toast.is-saving")).toBeNull();
    expect(
      state.api.mock.calls.filter(([, method]) => method && method !== "GET"),
    ).toHaveLength(1);
  },
);

it("403 a season change during the save reload cannot publish the old status or result", async () => {
  await mount();
  await click("Details #P00");
  const original = state.api.getMockImplementation()!;
  let releaseOldReload!: () => void;
  state.api.mockImplementation(async (path, method = "GET", body) => {
    if (method === "GET" && path.startsWith("/seasons/1/roster"))
      await new Promise<void>((resolve) => {
        releaseOldReload = resolve;
      });
    return original(path, method, body);
  });
  await act(async () => button("Details unassign").click());
  expect(host.querySelector(".roster-undo-toast.is-saving")).not.toBeNull();
  await mount({ seasonId: "2" });
  expect(host.querySelector(".roster-undo-toast.is-saving")).toBeNull();
  await act(async () => releaseOldReload());
  expect(host.querySelector(".roster-undo-toast")).toBeNull();
  expect(host.textContent).not.toContain("1 unplaced");
});
