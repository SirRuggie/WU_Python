// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterWorkspace from "./RosterWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
import { ApiError } from "./api";
import type { RosterSnapshot } from "./roster";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./RosterHeader", () => ({
  default: () => <h1>Build roster fixture</h1>,
}));
vi.mock("./StaffSignupControls", () => ({ default: () => null }));
vi.mock("./SignupActivity", () => ({ default: () => null }));
it("keeps the typed 409 through the actual Workspace and Hosting settings editor", async () => {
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
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  HTMLElement.prototype.scrollIntoView = vi.fn();
  sessionStorage.clear();
  localStorage.clear();
  history.replaceState(null, "", "/cwl/roster");
  let snapshot: RosterSnapshot = {
    revision: 7,
    accounts: [],
    undo: null,
    clans: [
      {
        tag: "#P2Y",
        name: "Amber Knights",
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        assigned_count: 0,
        min_weight: 150000,
        max_weight: 170000,
        archived: false,
      },
    ],
  };
  let conflict = true;
  api.mockImplementation(
    async (path: string, method = "GET", body?: Record<string, unknown>) => {
      if (method === "PATCH" && path.endsWith("/rules")) {
        if (conflict) {
          conflict = false;
          snapshot = { ...snapshot, revision: 8 };
          throw new ApiError(
            "The roster changed. Refresh before you edit.",
            409,
          );
        }
        snapshot = {
          ...snapshot,
          revision: 9,
          clans: snapshot.clans.map((clan) => ({
            ...clan,
            min_weight: body!.min_weight as number,
          })),
        };
        return {};
      }
      if (path.split("?")[0].endsWith("/roster"))
        return structuredClone(snapshot);
      return { items: [], clans: [], unavailable: [] };
    },
  );
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const button = (text: string) =>
    [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
      item.textContent?.includes(text),
    )!;
  try {
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          <RosterWorkspace
            seasonId="1"
            seasons={[]}
            onSeasonChange={() => {}}
          />
        </DashboardPermissions.Provider>,
      ),
    );
    await act(async () => button("Hosting clans").click());
    await act(async () => button("Amber Knights").click());
    const dialog = document.querySelector("dialog.clan-settings-panel")!;
    expect(dialog).not.toBeNull();
    const input = [...dialog.querySelectorAll<HTMLInputElement>("input")].find(
      (input) =>
        document.querySelector(`label[for="${input.id}"]`)?.textContent ===
        "Minimum weight",
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, "155000");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => button("Save settings").click());
    expect(dialog.querySelector('[role="alert"]')?.textContent).toBe(
      "Another person changed the roster. Check your settings and save again.",
    );
    expect(dialog.textContent).not.toContain("Refresh before you edit");
    const alert = dialog.querySelector('[role="alert"]')!;
    expect(document.querySelectorAll('[role="alert"]')).toHaveLength(1);
    expect(document.activeElement).toBe(alert);
    expect(host.textContent).not.toContain(
      "The roster changed. Refresh before you edit. The roster was refreshed; review it and try again.",
    );
    expect(input.value).toBe("155000");
    expect(snapshot.clans[0].min_weight).toBe(150000);
    const writes = () =>
      api.mock.calls.filter(([, method]) => method === "PATCH");
    expect(writes()).toHaveLength(1);
    expect(
      api.mock.calls.filter(([path]) => path.split("?")[0].endsWith("/roster"))
        .length,
    ).toBeGreaterThanOrEqual(2);
    await act(async () => button("Save settings").click());
    expect(writes()).toHaveLength(2);
    expect(writes()[1][2]).toMatchObject({ revision: 8, min_weight: 155000 });
    expect(snapshot.clans[0].min_weight).toBe(155000);
  } finally {
    await act(async () => root.unmount());
    host.remove();
    api.mockReset();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  }
});
