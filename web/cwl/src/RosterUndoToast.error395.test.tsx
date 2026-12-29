// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterUndoToast from "./RosterUndoToast";

it("replaces an old Undo with one readable error and a decorative warning icon", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const undo = vi.fn(),
    dismiss = vi.fn();
  try {
    await act(async () =>
      root.render(
        <RosterUndoToast
          state={{ status: "available", label: "Unassign Amber" }}
          onUndo={undo}
          onDismiss={dismiss}
        />,
      ),
    );
    expect(
      [...host.querySelectorAll("button")].some(
        (button) => button.textContent === "Undo",
      ),
    ).toBe(true);
    const message =
      "Changed by someone else. The roster was checked. Review the current placement before trying again.";
    await act(async () =>
      root.render(
        <RosterUndoToast
          state={{ status: "error", message }}
          onUndo={undo}
          onDismiss={dismiss}
          bottomOffset={84}
        />,
      ),
    );
    const alert = host.querySelector<HTMLElement>('[role="alert"]')!;
    expect(alert.textContent).toContain(message);
    expect(host.querySelectorAll('[role="alert"]')).toHaveLength(1);
    expect(alert.querySelector(".roster-ui-status")).toBeNull();
    expect(
      alert.querySelector('.roster-undo-error svg[aria-hidden="true"]'),
    ).not.toBeNull();
    expect(alert.style.getPropertyValue("--roster-undo-offset")).toBe("84px");
    expect(
      [...host.querySelectorAll("button")].some(
        (button) => button.textContent === "Undo",
      ),
    ).toBe(false);
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>('button[aria-label="Close"]')!
        .click(),
    );
    expect(dismiss).toHaveBeenCalledTimes(1);
    expect(undo).not.toHaveBeenCalled();
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
