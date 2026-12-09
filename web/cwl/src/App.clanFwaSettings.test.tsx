// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";

const state = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: state.api,
}));
vi.mock("./ClanManagement", () => ({
  default: ({
    onOpenFwaPointsSettings,
  }: {
    onOpenFwaPointsSettings: () => void;
  }) => (
    <button onClick={onOpenFwaPointsSettings}>Open FWA points settings</button>
  ),
}));
vi.mock("./ServerManagement", () => ({
  default: ({ area }: { area: string }) => <p>Settings area {area}</p>,
}));
afterEach(() => {
  state.api.mockReset();
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});
it("routes the Clan logs notice callback to FWA points settings and restores the list on Back", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const list = "/clans/logs?type=fwa-war-plans&status=off&q=Alpha";
  history.replaceState({ wuDashboardIndex: 0 }, "", list);
  state.api.mockImplementation(async (path: string) => {
    if (path === "/auth/me")
      return {
        authenticated: true,
        user: { id: "1", username: "Staff" },
        is_owner: true,
        can_edit: true,
        csrf_token: "fixture",
      };
    if (path === "/seasons")
      return {
        seasons: [
          { id: 1, label: "December", status: "draft", signup_open: true },
        ],
        member_season: { season_id: 1, revision: 0 },
      };
    if (path === "/config") return { dev_fixture: true };
    return {};
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const settle = async () => {
    for (let i = 0; i < 4; i++)
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 10));
      });
  };
  try {
    await act(async () => root.render(<App />));
    await settle();
    const before = { ...history.state };
    const beforePath = location.pathname + location.search;
    const trigger = [
      ...host.querySelectorAll<HTMLButtonElement>("button"),
    ].find((button) => button.textContent === "Open FWA points settings")!;
    expect(trigger).not.toBeUndefined();
    const documentElement = document.documentElement;
    await act(async () => trigger.click());
    await settle();
    expect(location.pathname + location.search).toBe(
      "/server/fwa?points=settings",
    );
    expect(host.textContent).toContain("Settings area fwa-settings");
    expect(document.documentElement).toBe(documentElement);
    expect(history.state.wuDashboardIndex).toBe(before.wuDashboardIndex + 1);
    history.replaceState(before, "", beforePath);
    await act(async () =>
      window.dispatchEvent(new PopStateEvent("popstate", { state: before })),
    );
    await settle();
    expect(location.pathname + location.search).toBe(beforePath);
    expect(host.textContent).toContain("Open FWA points settings");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
