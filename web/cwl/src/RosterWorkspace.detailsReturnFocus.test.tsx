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
it("returns focus to the real account row after Details closes with other accounts selected", async () => {
  HTMLDialogElement.prototype.show = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push(callback);
    return frames.length;
  });
  await mount();
  const selected = document.querySelector<HTMLInputElement>(
    'input[aria-label="Select Player 1 for bulk actions"]',
  )!;
  await act(async () => selected.click());
  const actions = document.querySelector<HTMLButtonElement>(
    'button[aria-label="Actions for Player 0"]',
  )!;
  await act(async () => actions.click());
  const detailsAction = [
    ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
  ].find((item) => item.textContent?.trim() === "Details")!;
  await act(async () => detailsAction.click());
  const dialog = document.querySelector("dialog.details-frame")!;
  expect(dialog).not.toBeNull();
  await act(async () =>
    (dialog.querySelector("button") as HTMLButtonElement).click(),
  );
  await act(async () => {
    while (frames.length) frames.shift()!(0);
  });
  expect(document.querySelector("dialog.details-frame")).toBeNull();
  expect(selected.checked).toBe(true);
  expect(document.activeElement).toBe(
    document.getElementById("roster-account-#P00"),
  );
  expect(
    state.api.mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(0);
});
