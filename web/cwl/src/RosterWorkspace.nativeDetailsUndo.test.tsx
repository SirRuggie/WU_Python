// @vitest-environment happy-dom
import { act, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import RosterWorkspace from "./RosterWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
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
it.each([false, true])(
  "keeps native Details focused after Undo and Escape closes it (desktop: %s)",
  async (desktop) => {
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: query.includes("min-width") ? desktop : !desktop,
      addEventListener() {},
      removeEventListener() {},
    }));
    HTMLDialogElement.prototype.show = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      frames.push(callback);
      return frames.length;
    });
    await mount();
    await click("Details #P00");
    const dialog = document.querySelector(
      "dialog.details-frame",
    ) as HTMLDialogElement;
    expect(dialog.open).toBe(true);
    expect(dialog.hasAttribute("role")).toBe(false);
    await click("Change clan");
    await click("Confirm assign");
    const undo = button("Undo");
    undo.focus();
    await act(async () => undo.click());
    await act(async () => {
      while (frames.length) frames.shift()!(0);
    });
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(dialog.textContent).toContain("Last placement change undone.");
    expect(dialog.querySelector(".roster-undo-dismiss")).not.toBeNull();
    await act(async () =>
      document.activeElement!.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Escape",
          bubbles: true,
          cancelable: true,
        }),
      ),
    );
    expect(document.querySelector("dialog.details-frame")).toBeNull();
    const result = host.querySelector(".roster-undo-toast")!;
    expect(result.getAttribute("aria-live")).toBe("off");
  },
);
