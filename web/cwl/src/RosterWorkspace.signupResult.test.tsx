// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import RosterWorkspace from "./RosterWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
import type { RosterSnapshot } from "./roster";
const state = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (load) => ({
  ...(await load<object>()),
  api: state.api,
}));
vi.mock("./RosterHeader", () => ({ default: () => <h1>Roster</h1> }));
vi.mock("./SignupActivity", () => ({ default: () => null }));
vi.mock("./RosterAccountCard", () => ({
  default: ({ account, onToggle }: any) => (
    <button onClick={onToggle}>Select {account.tag}</button>
  ),
}));
let root: ReturnType<typeof createRoot>;
let host: HTMLDivElement;
afterEach(async () => {
  await act(async () => root?.unmount());
  host?.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
it.each([false, true])(
  "real Signup panel announces its result for roster permission %s and Close focuses the heading",
  async (canRoster) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    sessionStorage.clear();
    localStorage.clear();
    history.replaceState({}, "", "/cwl/roster");
    vi.spyOn(history, "back").mockImplementation(() => {});
    window.matchMedia = vi.fn().mockReturnValue({
      matches: false,
      addEventListener() {},
      removeEventListener() {},
    });
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) => {
      fn(0);
      return 0;
    });
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
    HTMLElement.prototype.scrollIntoView = vi.fn();
    let roster = {
      revision: 1,
      accounts: [
        {
          tag: "#A",
          player_name: "Amber",
          pool: "main",
          user_id: "1",
          town_hall: 16,
          effective_weight: 150000,
          prefer_crystal_1_or_lower: false,
          source_weight: 150000,
          source_name: null,
          source_checked_at: null,
          source_modified_at: null,
          manual_weight: null,
          source_status: "current",
          assigned_clan_tag: null,
          kept: false,
        },
      ],
      clans: [],
      undo: null,
    } as RosterSnapshot;
    state.api.mockReset();
    state.api.mockImplementation(
      async (path: string, _method?: string, body?: any) => {
        if (path.endsWith("staff-signup-changes")) {
          expect(body).toEqual({ revision: 1, tags: ["#A"], action: "lazy" });
          roster = {
            ...roster,
            revision: 2,
            accounts: roster.accounts.map((a) => ({ ...a, pool: "lazy" })),
          };
          return { count: 1 };
        }
        if (path.endsWith("/publication")) return { published: null };
        return structuredClone(roster);
      },
    );
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider
          value={{
            owner: false,
            permissions: canRoster
              ? ["cwl_signups", "cwl_roster"]
              : ["cwl_signups"],
          }}
        >
          <RosterWorkspace
            seasonId="1"
            seasons={[]}
            onSeasonChange={() => {}}
          />
        </DashboardPermissions.Provider>,
      ),
    );
    const click = async (text: string) => {
      const button = [
        ...document.querySelectorAll<HTMLButtonElement>("button"),
      ].find((b) => b.textContent?.trim() === text)!;
      expect(button, text).toBeDefined();
      await act(async () => button.click());
    };
    await click("Main CWL");
    await click("Select #A");
    await click("Signup");
    expect(
      document.querySelector("dialog.action-panel")?.hasAttribute("open"),
    ).toBe(true);
    await click("Switch to Lazy CWL · 1");
    await click("Confirm switch to Lazy CWL");
    const result = document.querySelector(".roster-undo-toast")!;
    expect(result).not.toBeNull();
    expect(result.textContent).toContain("1 switched to Lazy");
    expect(result.textContent).not.toContain("Draft only");
    expect(result.textContent).not.toContain("Publish again");
    expect(result.textContent).not.toContain("Undo");
    expect(result.getAttribute("role")).toBe("status");
    expect(result.getAttribute("aria-live")).toBe("polite");
    expect(document.querySelector(".roster-selection-dock")).toBeNull();
    expect(host.textContent).not.toContain("Select #A");
    expect(document.querySelector(".roster-list-heading")).not.toBeNull();
    const close = result.querySelector<HTMLButtonElement>(
      'button[aria-label="Close"]',
    )!;
    expect(close).not.toBeNull();
    await act(async () => {
      close.focus();
      close.click();
    });
    expect(document.querySelector(".roster-undo-toast")).toBeNull();
    expect(document.activeElement).toBe(
      document.querySelector(".roster-list-heading"),
    );
  },
);
