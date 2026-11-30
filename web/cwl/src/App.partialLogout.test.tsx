// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("./DashboardHome", () => ({ default: () => null }));
vi.mock("./TodoWorkspace", () => ({ default: () => null }));
vi.mock("./AccountMenu", () => ({
  default: ({ onSignOut }: { onSignOut: () => void }) => (
    <button onClick={onSignOut}>Sign out fixture</button>
  ),
}));
const stopPush = vi.hoisted(() => vi.fn(async () => "fixture-sub"));
vi.mock("./webPush", async (original) => ({
  ...(await original<object>()),
  stopPushOnSignout: stopPush,
}));
import App from "./App";
import { api, setCsrfToken } from "./api";
import { writeSnapshot } from "./snapshotCache";
import { savePreference } from "./memberTour/model";
import { setTourReadOnly } from "./memberTour/session";

const warning = "Sign-out worked, but notifications could not be turned off.";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  stopPush.mockClear();
  setCsrfToken("");
  setTourReadOnly(false);
  localStorage.clear();
  sessionStorage.clear();
});

async function renderSession(outcome: Record<string, unknown>, status = 503) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/");
  localStorage.clear();
  sessionStorage.clear();
  setTourReadOnly(false);
  savePreference({ skips: 0, dismissed: true });
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  vi.spyOn(HTMLElement.prototype, "scrollIntoView").mockImplementation(
    () => {},
  );
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    if (path === "/api/cwl/auth/logout")
      return new Response(JSON.stringify(outcome), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    if (path === "/api/cwl/auth/me")
      return new Response(
        JSON.stringify({
          authenticated: true,
          user: { id: "100", username: "Fixture" },
          can_edit: false,
          is_owner: false,
          dashboard_permissions: [],
          csrf_token: "fixture-csrf",
        }),
      );
    if (path === "/api/cwl/config")
      return new Response(JSON.stringify({ dev_fixture: true }));
    if (path === "/api/cwl/seasons")
      return new Response(
        JSON.stringify({
          seasons: [],
          member_season: { season_id: null, revision: 0 },
        }),
      );
    if (path.startsWith("/api/cwl/linked-accounts"))
      return new Response(JSON.stringify({ accounts: [], updating: false }));
    if (init?.method && init.method !== "GET")
      throw new Error(`Unexpected fixture write ${path}`);
    return new Response(JSON.stringify({}));
  });
  vi.stubGlobal("fetch", fetch);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(<App />);
  });
  for (let index = 0; index < 4; index += 1)
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
  const button = [...host.querySelectorAll("button")].find(
    (element) => element.textContent === "Sign out fixture",
  );
  expect(button).toBeTruthy();
  writeSnapshot("private-fixture", { private: true });
  expect(localStorage.getItem("wu-snapshot-v1:private-fixture")).not.toBeNull();
  await act(async () => button!.click());
  for (let index = 0; index < 4; index += 1)
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
  return {
    host,
    fetch,
    cleanup() {
      act(() => root.unmount());
      host.remove();
    },
  };
}

it("parses the partial logout JSON and clears signed-in data while showing the server warning", async () => {
  const view = await renderSession({ error: warning, signed_out: true });
  try {
    expect(view.host.querySelector(".welcome-screen")).toBeTruthy();
    expect(view.host.querySelector('[role="alert"]')?.textContent).toBe(
      warning,
    );
    expect(view.host.textContent).not.toContain("Sign out fixture");
    expect(localStorage.getItem("wu-snapshot-v1:private-fixture")).toBeNull();
    const calls = view.fetch.mock.calls.filter(
      ([path]) => path === "/api/cwl/auth/logout",
    );
    expect(calls).toHaveLength(1);
    expect(JSON.parse(calls[0][1]!.body as string)).toEqual({
      push_id: "fixture-sub",
    });
    expect(stopPush).toHaveBeenCalledTimes(1);
    await api("/csrf-probe", "POST", {}).catch(() => {});
    const probe = view.fetch.mock.calls.find(
      ([path]) => path === "/api/cwl/csrf-probe",
    );
    expect((probe![1]!.headers as Record<string, string>)["X-CSRF-Token"]).toBe(
      "",
    );
  } finally {
    view.cleanup();
  }
});

it("keeps the signed-in screen when an ordinary logout failure has no confirmed revocation marker", async () => {
  const view = await renderSession({ error: "Fixture cleanup failed" });
  try {
    expect(view.host.querySelector(".welcome-screen")).toBeNull();
    expect(view.host.textContent).toContain("Sign out fixture");
    expect(
      localStorage.getItem("wu-snapshot-v1:private-fixture"),
    ).not.toBeNull();
  } finally {
    view.cleanup();
  }
});

it("uses the same signed-out cleanup for a successful logout", async () => {
  const view = await renderSession({ ok: true }, 200);
  try {
    expect(view.host.querySelector(".welcome-screen")).toBeTruthy();
    expect(view.host.querySelector('[role="alert"]')).toBeNull();
    expect(localStorage.getItem("wu-snapshot-v1:private-fixture")).toBeNull();
  } finally {
    view.cleanup();
  }
});
