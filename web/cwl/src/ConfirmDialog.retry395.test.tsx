// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import ConfirmDialog from "./ConfirmDialog";

it("allows an opted-in failed confirmation to be selected again and fences a double select", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let finish!: (value: boolean) => void;
  const confirm = vi.fn(
    () =>
      new Promise<boolean>((resolve) => {
        finish = resolve;
      }),
  );
  await act(async () =>
    root.render(
      <ConfirmDialog
        text="Review this change."
        onCancel={() => {}}
        onConfirm={confirm}
        retryOnFailure
      />,
    ),
  );
  const button = () =>
    document.querySelector<HTMLButtonElement>("dialog button.primary")!;
  await act(async () => {
    button().click();
    button().click();
  });
  expect(confirm).toHaveBeenCalledTimes(1);
  await act(async () => finish(false));
  await act(async () => button().click());
  expect(confirm).toHaveBeenCalledTimes(2);
  await act(async () => finish(true));
  await act(async () => root.unmount());
  host.remove();
});

it("keeps the existing one-submit behavior for callers without the opt-in", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const confirm = vi.fn(async () => false);
  await act(async () =>
    root.render(
      <ConfirmDialog
        text="Review this change."
        onCancel={() => {}}
        onConfirm={confirm}
      />,
    ),
  );
  const button = document.querySelector<HTMLButtonElement>(
    "dialog button.primary",
  )!;
  await act(async () => button.click());
  await act(async () => button.click());
  expect(confirm).toHaveBeenCalledTimes(1);
  await act(async () => root.unmount());
  host.remove();
});
