// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import CardEventSettings from "./CardEventSettings";
import type { CardSettings } from "./types";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("../RoleSelect", () => ({
  default: ({
    value,
    onChange,
    disabled,
  }: {
    value: string;
    onChange: (value: string) => void;
    disabled: boolean;
  }) => (
    <select
      aria-label="Who can open it"
      value={value}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value)}
    >
      <option value="">No role</option>
      <option value="111111111111111111">WU family member</option>
    </select>
  ),
}));
let host: HTMLDivElement,
  root: ReturnType<typeof createRoot>,
  settings: CardSettings;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  settings = { enabled: false, role_id: null, revision: 0 };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api.mockReset();
  api.mockImplementation(async (path: string, method = "GET", body?: any) => {
    if (path.endsWith("/access"))
      return {
        enabled: settings.enabled,
        can_open: settings.enabled,
        is_owner: true,
        season: "2027-01",
        settings: structuredClone(settings),
      };
    if (path.endsWith("/roles"))
      return {
        roles: [{ id: "111111111111111111", name: "WU family member" }],
      };
    if (method === "PATCH") {
      settings = { ...body, revision: body.revision + 1 };
      return structuredClone(settings);
    }
    throw new Error("Unknown fixture route");
  });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
async function mount() {
  await act(async () => root.render(<CardEventSettings />));
}
async function role(value: string) {
  await act(async () => {
    const input = host.querySelector("select")!;
    input.value = value;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
it("keeps the event off until an owner selects a role", async () => {
  await mount();
  expect(
    host.querySelector<HTMLInputElement>('[role="switch"]')?.disabled,
  ).toBe(true);
  expect(host.textContent).toContain("Select a role first.");
  await role("111111111111111111");
  expect(api).toHaveBeenCalledWith("/event-cards/settings", "PATCH", {
    enabled: false,
    role_id: "111111111111111111",
    revision: 0,
  });
  expect(
    host.querySelector<HTMLInputElement>('[role="switch"]')?.disabled,
  ).toBe(false);
});
it("prevents clearing the role while the event is on", async () => {
  settings = { enabled: true, role_id: "111111111111111111", revision: 3 };
  await mount();
  await role("");
  expect(host.textContent).toContain(
    "Turn off Clash of Cards before clearing the role.",
  );
  expect(api.mock.calls.some(([, method]) => method === "PATCH")).toBe(false);
});
it("restores the prior switch value after a save failure", async () => {
  settings = { enabled: false, role_id: "111111111111111111", revision: 2 };
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    method === "PATCH"
      ? Promise.reject(new Error("Save failed"))
      : previous(path, method, body),
  );
  await mount();
  await act(async () =>
    host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
  );
  expect(host.querySelector<HTMLInputElement>('[role="switch"]')?.checked).toBe(
    false,
  );
  expect(host.textContent).toContain("Save failed");
});
it("does not show owner settings to a member", async () => {
  api.mockResolvedValue({
    enabled: false,
    can_open: false,
    is_owner: false,
    season: "2027-01",
  });
  await mount();
  expect(host.textContent).toBe("");
  expect(api.mock.calls.some(([path]) => path.endsWith("/roles"))).toBe(false);
});
