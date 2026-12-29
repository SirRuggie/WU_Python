// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
const status = vi.hoisted(() => ({
  hiddenOpen: false,
  error: "",
  notice: "",
  visibilityCheck: null as ReactNode,
  busy: false,
  dialog: null,
  begin: vi.fn(),
}));
vi.mock("./useSignupAction", () => ({ default: () => status }));
vi.mock("./DashboardPermissions", () => ({
  useDashboardPermission: () => true,
}));
import StaffSignupControls from "./StaffSignupControls";
it("reports hidden signups, errors and busy work so a closed summary cannot hide them", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div"),
    root = createRoot(host),
    attention = vi.fn();
  document.body.append(host);
  const render = () =>
    act(async () =>
      root.render(
        <StaffSignupControls
          compactHeader
          season={{
            id: 1,
            label: "November",
            status: "draft",
            signup_open: true,
          }}
          onChanged={async () => {}}
          onDirty={() => {}}
          onBusy={() => {}}
          onAttentionChange={attention}
        />,
      ),
    );
  try {
    await render();
    expect(attention).toHaveBeenLastCalledWith(false);
    status.visibilityCheck = <p>Couldn't check signup visibility</p>;
    await render();
    expect(attention).toHaveBeenLastCalledWith(true);
    status.visibilityCheck = null;
    await render();
    expect(attention).toHaveBeenLastCalledWith(false);
    status.hiddenOpen = true;
    await render();
    expect(attention).toHaveBeenLastCalledWith(true);
    const pill = host.querySelector(".staff-signup-bar > .roster-ui-status")!;
    expect(pill.children).toHaveLength(1);
    expect(pill.querySelector(".roster-status-short")?.textContent).toBe(
      " · hidden",
    );
    expect(pill.querySelector(".roster-status-full")?.textContent).toBe(
      " · not visible to members",
    );
    status.hiddenOpen = false;
    status.error = "Could not refresh";
    await render();
    expect(attention).toHaveBeenLastCalledWith(true);
    status.error = "";
    status.busy = true;
    await render();
    expect(attention).toHaveBeenLastCalledWith(true);
    status.busy = false;
    await render();
    expect(attention).toHaveBeenLastCalledWith(false);
  } finally {
    await act(async () => root.unmount());
    host.remove();
    Object.assign(status, {
      hiddenOpen: false,
      error: "",
      visibilityCheck: null,
      busy: false,
    });
  }
});
