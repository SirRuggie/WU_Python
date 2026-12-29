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
  }: {
    onSeasonChange: (season: string) => void;
  }) => (
    <>
      <h1 tabIndex={-1}>Roster heading</h1>
      <button onClick={() => onSeasonChange("2")}>Next fixture season</button>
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
  }: {
    account: RosterAccount;
    selected: boolean;
    onToggle: () => void;
    onAssign: (trigger: HTMLElement) => void;
    onDetails: () => void;
  }) => (
    <div>
      <button aria-pressed={selected} onClick={onToggle}>
        Select {account.tag}
      </button>
      <button onClick={(event) => onAssign(event.currentTarget)}>
        Row {account.tag}
      </button>
      <button onClick={onDetails}>Details {account.tag}</button>
    </div>
  ),
}));
vi.mock("./RosterAssignPanel", () => ({
  default: ({
    onAssign,
    onClose,
  }: {
    onAssign: (destination: string | null) => Promise<boolean>;
    onClose: () => void;
  }) => {
    useEffect(
      () => () => {
        document.querySelector<HTMLHeadingElement>("h1")?.focus();
      },
      [],
    );
    return (
      <div>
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
    undo,
    onClose,
  }: {
    onSave: (body: Record<string, unknown>) => Promise<boolean>;
    undo: ReactNode;
    onClose: () => void;
  }) => (
    <div role="dialog" aria-label="Account details">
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
      <button onClick={onClose}>Close Details</button>
      {undo}
    </div>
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
        ? Promise.reject(new ApiError("Write failed", status))
        : original(path, method, body),
    );
    await assign();
    expect(selected("#P00")).toBe(true);
    expect(selected("#P01")).toBe(true);
    expect(host.textContent).toContain(
      status === 409
        ? "Another person changed the roster. Check your settings and save again."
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
    [...host.querySelectorAll(".notice.error")].some((notice) =>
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

it("shows Undo completion in the result bar and keeps focus inside Details", async () => {
  await mount();
  await click("Details #P00");
  await click("Details assign");
  await act(async () => button("Undo").focus());
  await click("Undo");
  const dialog = host.querySelector('[role="dialog"]')!;
  expect(dialog.textContent).toContain("Last placement change undone.");
  expect(dialog.contains(document.activeElement)).toBe(true);
  expect(host.querySelectorAll(".roster-undo-toast")).toHaveLength(1);
  await click("Close Details");
  const result = host.querySelector(".roster-undo-toast")!;
  expect(result.textContent).toContain("Last placement change undone.");
  expect(result.getAttribute("aria-live")).toBe("off");
  expect(result.hasAttribute("role")).toBe(false);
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
