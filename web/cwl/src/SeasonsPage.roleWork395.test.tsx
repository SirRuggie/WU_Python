// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import SeasonsPage from "./SeasonsPage";
import { DashboardPermissions } from "./DashboardPermissions";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (load) => ({ ...(await load<object>()), api }));
vi.mock("./seasonLifecycle", async (load) => ({
  ...(await load<object>()),
  loadLifecycleReadiness: async () => ({
    published: false,
    blockers: [],
    warnings: [],
  }),
}));
it("keeps role-work status above the season card alongside the deadline warning", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const season = {
    id: 1,
    label: "2027-01",
    status: "draft",
    signup_open: true,
    signup_deadline: "2020-01-01T12:00:00Z",
  };
  api.mockImplementation(async (path: string) =>
    path.startsWith("/pool-roles")
      ? {
          work_state: "paused",
          waiting: 4,
          pools: ["main", "lazy"].map((pool) => ({
            pool,
            role_id: null,
            revision: 0,
            member_basis: pool,
            member_count: 0,
            progress: {},
            failure: null,
          })),
        }
      : path === "/seasons"
        ? { seasons: [season], member_season: { season_id: 1, revision: 0 } }
        : {},
  );
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          <SeasonsPage
            seasonId="1"
            seasons={[season]}
            memberSeason={{ season_id: 1, revision: 0 }}
            onRefresh={async () => {}}
            onSeasonChange={() => {}}
            onBusy={() => {}}
          />
        </DashboardPermissions.Provider>,
      ),
    );
    expect(host.querySelector(".cwl-pool-roles")).toBeTruthy();
    expect(host.querySelector(".attention-summary")?.textContent).toContain(
      "CWL role updates are stopped",
    );
    expect(host.textContent).toContain("4 updates wait");
    expect(host.textContent).toContain("Signup deadline passed");
    expect(host.querySelectorAll("h1")).toHaveLength(1);
    expect(host.querySelector(".card")?.textContent).toContain(
      "Signup deadline passed",
    );
    expect(
      [...host.querySelectorAll("button")].filter(
        (button) => button.textContent === "Close signups",
      ),
    ).toHaveLength(1);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

it.each([false, true])(
  "successful asynchronous restart restores heading unless focus moved (%s)",
  async (moveFocus) => {
    api.mockClear();
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    const season = {
      id: 1,
      label: "2027-01",
      status: "draft",
      signup_open: true,
    };
    const roleState = {
      work_state: "paused",
      waiting: 4,
      pools: ["main", "lazy"].map((pool) => ({
        pool,
        role_id: null,
        revision: 0,
        member_basis: pool,
        member_count: 0,
        progress: {},
        failure: null,
      })),
    };
    let finish!: (value: unknown) => void;
    api.mockImplementation(async (path: string, method?: string) => {
      if (path === "/pool-roles/restart" && method === "POST")
        return await new Promise((resolve) => {
          finish = resolve;
        });
      if (path.startsWith("/pool-roles")) return roleState;
      if (path === "/seasons")
        return {
          seasons: [season],
          member_season: { season_id: 1, revision: 0 },
        };
      return {};
    });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () =>
        root.render(
          <DashboardPermissions.Provider
            value={{ owner: true, permissions: [] }}
          >
            <SeasonsPage
              seasonId="1"
              seasons={[season]}
              memberSeason={{ season_id: 1, revision: 0 }}
              onRefresh={async () => {}}
              onSeasonChange={() => {}}
              onBusy={() => {}}
            />
          </DashboardPermissions.Provider>,
        ),
      );
      const trigger = [
        ...host.querySelectorAll<HTMLButtonElement>("button"),
      ].find((button) => button.textContent === "Restart role work")!;
      await act(async () => {
        trigger.focus();
        trigger.click();
      });
      const confirm = [
        ...document.querySelectorAll<HTMLButtonElement>("dialog button"),
      ].find((button) => button.textContent === "Restart role work")!;
      await act(async () => {
        confirm.click();
        confirm.click();
      });
      expect(
        api.mock.calls.filter((call) => call[0] === "/pool-roles/restart"),
      ).toHaveLength(1);
      const elsewhere = document.createElement("button");
      host.append(elsewhere);
      if (moveFocus) elsewhere.focus();
      else (document.activeElement as HTMLElement)?.blur();
      await act(async () =>
        finish({
          ...roleState,
          work_state: "ok",
          waiting: 0,
          unverified: { main: 0, lazy: 0 },
          unverified_count: 0,
        }),
      );
      expect(document.activeElement).toBe(
        moveFocus ? elsewhere : host.querySelector("h1"),
      );
      expect(host.querySelector(".attention-summary")).toBeNull();
      expect(host.textContent).toContain("Role work restarted.");
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);

it.each(
  [409, 503, 0].flatMap((status) =>
    ["manual", "state", "gone"].map((clear) => ({ status, clear })),
  ),
)(
  "shows restart failure $status, retaining it until $clear recovery",
  async ({ status, clear }) => {
    if (clear === "state") vi.useFakeTimers();
    api.mockClear();
    const { ApiError } = await import("./api");
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    const season = {
      id: 1,
      label: "2027-01",
      status: "draft",
      signup_open: true,
    };
    const state = {
      work_state: "paused",
      waiting: 1,
      pools: ["main", "lazy"].map((pool) => ({
        pool,
        role_id: null,
        revision: 0,
        member_basis: pool,
        member_count: 0,
        progress: {},
        failure: null,
      })),
    };
    api.mockImplementation(async (path: string, method?: string) => {
      if (method === "POST") throw new ApiError("Fixture failure", status);
      if (path.startsWith("/pool-roles"))
        return path.includes("status=1") && clear === "gone"
          ? { ...state, work_state: "ok" }
          : state;
      if (path === "/seasons")
        return {
          seasons: [season],
          member_season: { season_id: 1, revision: 0 },
        };
      return {};
    });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () =>
        root.render(
          <DashboardPermissions.Provider
            value={{ owner: true, permissions: [] }}
          >
            <SeasonsPage
              seasonId="1"
              seasons={[season]}
              memberSeason={{ season_id: 1, revision: 0 }}
              onRefresh={async () => {}}
              onSeasonChange={() => {}}
              onBusy={() => {}}
            />
          </DashboardPermissions.Provider>,
        ),
      );
      const restart = host.querySelector<HTMLButtonElement>(
        ".attention-summary button",
      )!;
      await act(async () => {
        restart.focus();
        restart.click();
      });
      const confirm = [
        ...document.querySelectorAll<HTMLButtonElement>("dialog button"),
      ].find((button) => button.textContent === "Restart role work")!;
      await act(async () => {
        confirm.focus();
        confirm.click();
      });
      const alert = host.querySelector<HTMLElement>("[data-restart-error]")!;
      expect(Boolean(alert.closest(".attention-summary"))).toBe(
        clear !== "gone",
      );
      expect(alert.textContent).toContain("Fixture failure");
      expect(host.querySelectorAll("[data-restart-error]")).toHaveLength(1);
      expect(host.querySelector(".cwl-pool-roles")?.textContent).not.toContain(
        "Fixture failure",
      );
      expect(alert.textContent).toContain(
        status === 409 ? "Fixture failure" : "Restart is not confirmed.",
      );
      expect(document.activeElement).toBe(clear === "gone" ? alert : restart);
      if (clear !== "gone")
        expect(host.textContent).toContain("1 update waits.");
      if (clear === "state") {
        await act(async () => {
          await vi.advanceTimersByTimeAsync(5000);
        });
        expect(host.querySelector("[data-restart-error]")).toBeTruthy();
        state.work_state = "unavailable";
        await act(async () => {
          await vi.advanceTimersByTimeAsync(5000);
        });
        expect(host.querySelector("[data-restart-error]")).toBeNull();
      }
      const refresh = [
        ...host.querySelectorAll<HTMLButtonElement>("button"),
      ].find((button) => button.textContent === "Refresh roles")!;
      await act(async () => refresh.click());
      expect(host.querySelector("[data-restart-error]")).toBeNull();
    } finally {
      await act(async () => root.unmount());
      host.remove();
      vi.useRealTimers();
    }
  },
);
