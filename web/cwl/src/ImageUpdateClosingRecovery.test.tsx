// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "./api";
import ImageUpdateClosingRecovery from "./ImageUpdateClosingRecovery";
import type { ImageUpdate } from "./rosterImagePosting";
vi.mock("./api", () => ({ api: vi.fn() }));
vi.mock("./ConfirmDialog", () => ({
  default: ({ text, onCancel, onConfirm }: any) => (
    <div role="dialog">
      {text}
      <button onClick={onCancel}>Cancel</button>
      <button onClick={onConfirm}>Post again anyway</button>
    </div>
  ),
}));
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const run: ImageUpdate = {
  state: "uncertain",
  target_version: 4,
  step: 7,
  total: 7,
  current_clan: "Closing note",
  error: null,
  closing_recovery_required: true,
  recovery_revision: "review-digest-4",
};
const updated = vi.fn(async () => {});
async function render(allowed = true, value = run, seasonId = "1") {
  await act(async () =>
    root.render(
      <ImageUpdateClosingRecovery
        seasonId={seasonId}
        pool="lazy"
        run={value}
        channelName="#sample-lazy-cwl"
        allowed={allowed}
        onUpdated={updated}
      />,
    ),
  );
}
const button = (text: string) =>
  [...host.querySelectorAll("button")].find(
    (node) => node.textContent === text,
  )!;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.mocked(api).mockReset().mockResolvedValue({});
  updated.mockClear();
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});
it("requires a check-first duplicate warning and one explicit confirmation", async () => {
  await render();
  expect(api).not.toHaveBeenCalled();
  expect(host.textContent).not.toContain(run.recovery_revision);
  await act(async () => button("Check Discord").click());
  expect(host.textContent).toContain("Posting again may create a duplicate");
  expect(host.textContent).toContain("#sample-lazy-cwl");
  await act(async () => button("Cancel").click());
  expect(api).not.toHaveBeenCalled();
  await act(async () => button("Check Discord").click());
  await act(async () => {
    button("Post again anyway").click();
    button("Post again anyway").click();
  });
  expect(api).toHaveBeenCalledExactlyOnceWith(
    "/seasons/1/roster-image-update/lazy/recover-closing",
    "POST",
    {
      version: 4,
      recovery_revision: "review-digest-4",
      confirm_duplicate: true,
    },
  );
  expect(updated).toHaveBeenCalledTimes(1);
});
it("keeps send permission, descriptor availability and reviewed revision mandatory", async () => {
  await render(false);
  expect(button("Check Discord")).toBeUndefined();
  await render(true, { ...run, recovery_revision: null });
  expect(button("Check Discord").disabled).toBe(true);
  await render();
  await act(async () => button("Check Discord").click());
  await render(true, { ...run, recovery_revision: "new-review-digest" });
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(api).not.toHaveBeenCalled();
});
it("never automatically replays an unknown recovery outcome", async () => {
  await render();
  vi.mocked(api).mockRejectedValueOnce(new Error("Could not confirm recovery"));
  await act(async () => button("Check Discord").click());
  await act(async () => button("Post again anyway").click());
  expect(host.textContent).toContain("Could not confirm recovery");
  expect(api).toHaveBeenCalledTimes(1);
});
it("ignores an old recovery error after the visible season changes", async () => {
  await render();
  let fail!: (error: Error) => void;
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((_done, reject) => {
        fail = reject;
      }),
  );
  await act(async () => button("Check Discord").click());
  await act(async () => button("Post again anyway").click());
  await render(true, run, "2");
  await act(async () => fail(new Error("Old recovery error")));
  expect(host.textContent).not.toContain("Old recovery error");
  expect(updated).not.toHaveBeenCalled();
});
