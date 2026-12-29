// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterWorkspace from "./RosterWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./RosterHeader", () => ({ default: () => null }));
vi.mock("./SignupActivity", () => ({ default: () => null }));
vi.mock("./WeightQueue", () => ({
  default: () => <div>Weights target content</div>,
}));
vi.mock("./CompareClans", () => ({
  default: ({ pool }: { pool: string }) => (
    <div data-compare-pool={pool}>Compare target content</div>
  ),
}));
it.each([
  ["missing_weight", "Missing weights", "Weights target content"],
  ["over_capacity", "Compare clans", "Compare target content"],
  ["under_capacity", "Compare clans", "Compare target content"],
] as const)(
  "opens the real workspace mode for %s",
  async (filter, label, content) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    sessionStorage.clear();
    history.replaceState(null, "", "/cwl/roster");
    localStorage.clear();
    api.mockResolvedValue({
      revision: 1,
      accounts: [],
      clans: [],
      metadata_updating: false,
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
            <RosterWorkspace
              initialReadiness={filter}
              initialReadinessPool={
                filter === "under_capacity" ? "lazy" : undefined
              }
              seasonId="1"
              seasons={
                [{ id: 1, label: "November 2026", status: "draft" }] as never
              }
              onSeasonChange={() => {}}
            />
          </DashboardPermissions.Provider>,
        ),
      );
      const active = host.querySelector(
        '.roster-workflow-nav button[aria-selected="true"]',
      );
      expect(active?.textContent).toContain(label);
      expect(host.textContent).toContain(content);
      if (filter === "under_capacity")
        expect(
          host
            .querySelector("[data-compare-pool]")
            ?.getAttribute("data-compare-pool"),
        ).toBe("lazy");
    } finally {
      act(() => root.unmount());
      host.remove();
      sessionStorage.clear();
      history.replaceState(null, "", "/cwl/roster");
      localStorage.clear();
      api.mockReset();
    }
  },
);

it("Build Next cue calls Finalize and is hidden without publish permission", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  sessionStorage.clear();
  history.replaceState(null, "", "/cwl/roster");
  localStorage.clear();
  api.mockResolvedValue({
    revision: 1,
    accounts: [],
    clans: [],
    metadata_updating: false,
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const next = vi.fn();
  const render = (permissions: string[]) =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: false, permissions }}>
        <RosterWorkspace
          seasonId="1"
          seasons={[]}
          onSeasonChange={() => {}}
          onReviewPublication={next}
        />
      </DashboardPermissions.Provider>,
    );
  try {
    await act(async () => render(["cwl_roster", "cwl_publish"]));
    const button = [...host.querySelectorAll("a")].find(
      (b) => b.textContent?.trim() === "Next: Finalize roster ›",
    )!;
    expect(button).toBeDefined();
    await act(async () => button.click());
    expect(next).toHaveBeenCalledOnce();
    await act(async () => render(["cwl_roster"]));
    expect(host.textContent).not.toContain("Next: Finalize roster ›");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

it.each(["assign", "compare", "rules"])(
  "Build Next stays in Accounts & signups and shows the unplaced count: %s",
  async (mode) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    sessionStorage.clear();
    history.replaceState(null, "", "/cwl/roster");
    localStorage.clear();
    sessionStorage.setItem("wu-roster-1-mode", JSON.stringify(mode));
    api.mockResolvedValue({
      revision: 1,
      accounts: [
        {
          tag: "#P",
          player_name: "Player",
          user_id: "1",
          pool: "main",
          assigned_clan_tag: null,
          effective_weight: 170000,
        },
      ],
      clans: [],
      metadata_updating: false,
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
            <RosterWorkspace
              seasonId="1"
              seasons={[]}
              onSeasonChange={() => {}}
              onReviewPublication={() => {}}
            />
          </DashboardPermissions.Provider>,
        ),
      );
      if (mode === "assign") {
        expect(host.textContent).toContain("Next: Finalize roster");
        expect(
          host.querySelector(".roster-finalize-cue")?.textContent,
        ).toContain("1 unplaced");
      } else {
        expect(host.textContent).not.toContain("Next: Finalize roster");
        expect(host.querySelector(".roster-finalize-cue")).toBeNull();
      }
    } finally {
      await act(async () => root.unmount());
      host.remove();
      sessionStorage.clear();
      history.replaceState(null, "", "/cwl/roster");
      localStorage.clear();
      api.mockReset();
    }
  },
);
