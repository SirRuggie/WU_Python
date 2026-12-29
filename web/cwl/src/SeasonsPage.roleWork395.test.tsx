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
it("puts real role-work status above the season card", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const season = {
    id: 1,
    label: "2027-01",
    status: "draft",
    signup_open: true,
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
