// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import StaffOverview from "./StaffOverview";
import { DashboardPermissions } from "./DashboardPermissions";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./clanLogs/StaffLogHealth", () => ({ default: () => null }));
vi.mock("./VisitorSummary", () => ({ default: () => null }));
const season = {
  id: 1,
  label: "2027-01",
  status: "draft",
  signup_open: true,
  signup_deadline: "2020-01-01T12:00:00Z",
};
const snapshot = {
  checked_at: 1,
  seasons: [],
  tickets: null,
  failures_count: 0,
  failures: [],
  warnings: [],
  areas: [],
};
let cleanup: () => Promise<void>;
afterEach(async () => {
  await cleanup?.();
  api.mockReset();
});
async function mount(allowed: boolean) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: allowed ? ["cwl_settings"] : [] }}
      >
        <StaffOverview seasons={[season]} onNavigate={() => {}} />
      </DashboardPermissions.Provider>,
    ),
  );
  cleanup = async () => {
    await act(async () => root.unmount());
    host.remove();
  };
  return host;
}
it("only offers deadline recovery to season settings staff for the shown season", async () => {
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons: [season], member_season: { season_id: 1, revision: 1 } }
      : snapshot,
  );
  const host = await mount(false);
  expect(host.textContent).not.toContain("Signup deadline passed");
  expect(api.mock.calls.some(([path]) => path === "/seasons")).toBe(false);
});
it("closes the shown season through the shared confirmation and refreshes the warning away", async () => {
  let open = true;
  api.mockImplementation(async (path: string, method?: string) => {
    if (path === "/seasons/1" && method === "PATCH") {
      open = false;
      return { ok: true };
    }
    if (path === "/seasons")
      return {
        seasons: [{ ...season, signup_open: open }],
        member_season: { season_id: 1, revision: 1 },
      };
    return snapshot;
  });
  const host = await mount(true);
  expect(host.textContent).toContain("Signup deadline passed");
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((b) => b.textContent === "Close signups")!
      .click(),
  );
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Signup visibility",
  );
  expect(api.mock.calls.some(([, method]) => method === "PATCH")).toBe(false);
  await act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("dialog button")]
      .find((b) => b.textContent === "Close signups")!
      .click(),
  );
  expect(
    api.mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(1);
  expect(host.textContent).not.toContain("Signup deadline passed");
  expect(
    [...host.querySelectorAll('[role="status"]')].filter(
      (node) => node.textContent === "Signups closed.",
    ),
  ).toHaveLength(1);
  await act(async () => new Promise((resolve) => setTimeout(resolve, 30)));
  expect(document.activeElement).toBe(host.querySelector("h1"));
  open = true;
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('button[aria-label="Refresh"]')!
      .click(),
  );
  expect(host.textContent).not.toContain("Signups closed.");
  expect(host.textContent).toContain("Signup deadline passed");
  expect(
    api.mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(1);
});
it("does not warn about an unshown season even if its deadline passed", async () => {
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons: [season], member_season: { season_id: null, revision: 1 } }
      : snapshot,
  );
  const host = await mount(true);
  expect(host.textContent).not.toContain("Signup deadline passed");
});

it("rechecks the shown member season before opening a deadline close confirmation", async () => {
  let current = 1;
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? {
          seasons: [season, { ...season, id: 2 }],
          member_season: { season_id: current, revision: current },
        }
      : snapshot,
  );
  const host = await mount(true);
  expect(host.textContent).toContain("Signup deadline passed");
  current = 2;
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((b) => b.textContent === "Close signups")!
      .click(),
  );
  expect(document.querySelector("dialog")).toBeNull();
  expect(api.mock.calls.some(([, method]) => method === "PATCH")).toBe(false);
});

it("does not close an older season if the shown month changes while its confirmation is open", async () => {
  let current = 1;
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? {
          seasons: [season, { ...season, id: 2 }],
          member_season: { season_id: current, revision: current },
        }
      : snapshot,
  );
  const host = await mount(true);
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((b) => b.textContent === "Close signups")!
      .click(),
  );
  expect(document.querySelector("dialog")).not.toBeNull();
  current = 2;
  await act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("dialog button")]
      .find((b) => b.textContent === "Close signups")!
      .click(),
  );
  expect(api.mock.calls.some(([, method]) => method === "PATCH")).toBe(false);
});

it("keeps role-work and member deadline attention together with one page heading", async () => {
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons: [season], member_season: { season_id: 1, revision: 1 } }
      : { ...snapshot, role_work: "paused" },
  );
  const host = await mount(true);
  const attention = [...host.querySelectorAll(".attention-summary")];
  expect(attention).toHaveLength(2);
  expect(attention[0].textContent).toContain("CWL role updates are stopped");
  expect(attention[1].textContent).toContain("Signup deadline passed");
  expect(host.querySelectorAll("h1")).toHaveLength(1);
  expect(host.textContent).toContain("Open Seasons");
  expect(
    [...host.querySelectorAll("button")].filter(
      (button) => button.textContent === "Close signups",
    ),
  ).toHaveLength(1);
});
