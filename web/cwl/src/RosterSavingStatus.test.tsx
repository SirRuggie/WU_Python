// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import RosterSavingStatus from "./RosterSavingStatus";
import RosterUndoToast from "./RosterUndoToast";
import RosterAssignPanel from "./RosterAssignPanel";
import { ApiError } from "./api";
import type { RosterAccount, RosterSnapshot } from "./roster";
import { readFileSync } from "node:fs";

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
afterEach(() => {
  vi.useRealTimers();
  document.body.replaceChildren();
});

it("uses the existing toast as one live saving message, becomes still saving, and never retries", async () => {
  vi.useFakeTimers();
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const undo = vi.fn();
  await act(async () =>
    root.render(
      <RosterUndoToast
        state={{
          status: "saving",
          label: "Crystal Keep123",
          startedAt: Date.now(),
        }}
        onUndo={undo}
        onDismiss={vi.fn()}
      />,
    ),
  );
  expect(host.querySelectorAll('[role="status"]')).toHaveLength(1);
  expect(host.textContent).toBe("Saving… Crystal Keep123");
  expect(host.querySelector("button")).toBeNull();
  await act(async () => vi.advanceTimersByTime(9_999));
  expect(host.textContent).not.toContain("Still");
  await act(async () => vi.advanceTimersByTime(1));
  expect(host.textContent).toBe("Still saving… Crystal Keep123");
  expect(undo).not.toHaveBeenCalled();
  await act(async () => root.unmount());
});

it("turns off only icon animation under reduced motion and retains the text", async () => {
  const css = readFileSync(
    `${process.cwd()}/src/RosterSavingStatus.css`,
    "utf8",
  );
  expect(css).toMatch(/prefers-reduced-motion: reduce[\s\S]*animation: none/);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(<RosterSavingStatus />));
  expect(host.textContent).toBe("Saving…");
  expect(host.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  await act(async () => root.unmount());
});

it.each([400, 401, 403, 404, 409, 500, 0])(
  "selected Assign row shows saving immediately and stops after error %s",
  async (status) => {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
    HTMLElement.prototype.scrollIntoView = vi.fn();
    const account = {
      tag: "#P1",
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
          name: "Crystal Keep123",
          pool: "main",
          capacity: 15,
          effective_capacity: 15,
          assigned_count: 0,
          archived: false,
        },
      ],
    } as RosterSnapshot;
    let reject!: (error: unknown) => void;
    const save = vi.fn(
      () =>
        new Promise<boolean>((_resolve, no) => {
          reject = no;
        }),
    );
    const close = vi.fn();
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    await act(async () =>
      root.render(
        <RosterAssignPanel
          savingFeedback
          roster={roster}
          selectedAccounts={[account]}
          hiddenTags={[]}
          busy={false}
          trigger={null}
          onClose={close}
          onAssign={save}
        />,
      ),
    );
    const row = document.querySelector<HTMLButtonElement>(
      ".roster-assign-clan",
    )!;
    await act(async () => {
      row.click();
      row.click();
    });
    expect(save).toHaveBeenCalledTimes(1);
    await act(async () => {
      document.querySelector<HTMLButtonElement>(".action-panel-close")!.click();
      document
        .querySelector<HTMLDialogElement>("dialog")!
        .dispatchEvent(new Event("cancel", { cancelable: true }));
    });
    expect(close).not.toHaveBeenCalled();
    const live = document.querySelector("[data-roster-save-announcement]")!;
    expect(live.closest('[aria-busy="true"]')).toBeNull();
    expect(live.closest("dialog")).toBe(document.querySelector("dialog"));
    expect(row.textContent).toContain("Saving…");
    expect(
      document.querySelector(".roster-assign-panel")?.getAttribute("aria-busy"),
    ).toBe("true");
    expect(
      document.querySelectorAll(
        '[data-roster-save-announcement][role="status"]',
      ),
    ).toHaveLength(1);
    expect(
      [
        ...document.querySelectorAll<HTMLButtonElement>(".roster-assign-clan"),
      ].every((button) => button.disabled),
    ).toBe(true);
    await act(async () =>
      reject(
        status
          ? new ApiError("Original failure", status)
          : new TypeError("Original failure"),
      ),
    );
    expect(document.querySelector(".roster-saving-status")).toBeNull();
    expect(document.body.textContent).toContain("Original failure");
    expect(close).not.toHaveBeenCalled();
    await act(async () => root.unmount());
  },
);

it.each(["saving", "pending"] as const)(
  "keeps the Details toast %s live region inside its modal and outside busy work",
  async (status) => {
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    await act(async () =>
      root.render(
        <dialog open>
          <section aria-busy="true">
            <RosterUndoToast
              state={
                status === "saving"
                  ? { status, label: "Crystal Keep123", startedAt: Date.now() }
                  : { status, label: "Prior placement" }
              }
              onUndo={vi.fn()}
            />
          </section>
        </dialog>,
      ),
    );
    const modal = host.querySelector("dialog")!;
    const live = modal.querySelector(
      '[data-roster-save-announcement][role="status"]',
    )!;
    expect(
      modal.querySelectorAll("[data-roster-save-announcement]"),
    ).toHaveLength(1);
    expect(modal.querySelectorAll(".roster-saving-status")).toHaveLength(1);
    expect(live.closest('[aria-busy="true"]')).toBeNull();
    expect(live.closest("dialog")).toBe(modal);
    expect(
      modal.querySelector(".roster-undo-toast")?.getAttribute("role"),
    ).toBeNull();
    await act(async () => root.unmount());
  },
);
