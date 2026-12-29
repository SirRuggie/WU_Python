// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterAssignPanel from "./RosterAssignPanel";
import type { RosterAccount, RosterSnapshot } from "./roster";

it("keeps clan search and places the real failure in the panel footer", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const account = {
    tag: "#A",
    player_name: "Amber",
    pool: "main",
    effective_weight: 150000,
    assigned_clan_tag: null,
  } as RosterAccount;
  const roster = {
    revision: 1,
    undo: null,
    accounts: [account],
    clans: [
      {
        tag: "#CLAN",
        name: "Amber Knights",
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        assigned_count: 0,
        archived: false,
      },
    ],
  } as RosterSnapshot;
  const close = vi.fn();
  const saved = vi.fn(async () => {
    throw new Error("The roster changed; review the current placement.");
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () =>
      root.render(
        <RosterAssignPanel
          roster={roster}
          selectedAccounts={[account]}
          hiddenTags={[]}
          busy={false}
          trigger={null}
          onClose={close}
          onAssign={saved}
        />,
      ),
    );
    const input = document.querySelector<HTMLInputElement>(
      ".roster-assign-search input",
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, "Amber");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () =>
      document.querySelector<HTMLButtonElement>(".roster-assign-clan")!.click(),
    );
    expect(input.value).toBe("Amber");
    const error = document.querySelector<HTMLElement>(".roster-assign-error")!;
    expect(error.textContent).toContain("The roster changed");
    expect(error.closest(".action-panel-footer")).toBeTruthy();
    expect(document.activeElement).toBe(error);
    expect(close).not.toHaveBeenCalled();
    expect(saved).toHaveBeenCalledTimes(1);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
