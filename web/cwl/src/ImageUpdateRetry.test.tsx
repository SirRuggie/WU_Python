// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ImageUpdateRetry from "./ImageUpdateRetry";
import { api } from "./api";
import type { ImageUpdate } from "./rosterImagePosting";
vi.mock("./api", () => ({ api: vi.fn() }));
vi.mock("./ConfirmDialog", () => ({
  default: ({ text, onCancel, onConfirm }: any) => (
    <div role="dialog">
      {text}
      <button onClick={onCancel}>Cancel</button>
      <button onClick={onConfirm}>Retry images</button>
    </div>
  ),
}));
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const run: ImageUpdate = {
  state: "stopped",
  target_version: 4,
  step: 3,
  total: 7,
  current_clan: "Sample Clan",
  error: "Access changed",
};
const updated = vi.fn(async () => {});
async function render(allowed = true, value = run, seasonId = "1") {
  await act(async () =>
    root.render(
      <ImageUpdateRetry
        seasonId={seasonId}
        pool="main"
        run={value}
        allowed={allowed}
        onUpdated={updated}
      />,
    ),
  );
}
function button(label: string) {
  return [...host.querySelectorAll("button")].find(
    (b) => b.textContent === label,
  )!;
}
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
it("requires an explicit review and prevents duplicate retry submissions", async () => {
  await render();
  await act(async () => button("Retry").click());
  expect(host.textContent).toContain("No pings");
  expect(api).not.toHaveBeenCalled();
  await act(async () => button("Cancel").click());
  expect(api).not.toHaveBeenCalled();
  await act(async () => button("Retry").click());
  await act(async () => {
    button("Retry images").click();
    button("Retry images").click();
  });
  expect(api).toHaveBeenCalledExactlyOnceWith(
    "/seasons/1/roster-image-update/main/retry",
    "POST",
    { version: 4 },
  );
  expect(updated).toHaveBeenCalledTimes(1);
});
it("never offers generic retry for uncertainty or an editor without send permission", async () => {
  await render(false);
  expect(button("Retry")).toBeUndefined();
  await render(true, { ...run, state: "uncertain" });
  expect(button("Retry")).toBeUndefined();
  expect(api).not.toHaveBeenCalled();
});
it("invalidates a reviewed version or season instead of submitting stale intent", async () => {
  await render();
  await act(async () => button("Retry").click());
  await render(true, { ...run, target_version: 5 });
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  await act(async () => button("Retry").click());
  await render(true, { ...run, target_version: 5 }, "2");
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(api).not.toHaveBeenCalled();
});
it("shows a retry failure without automatically replaying the write", async () => {
  await render();
  vi.mocked(api).mockRejectedValueOnce(new Error("Permission changed"));
  await act(async () => button("Retry").click());
  await act(async () => button("Retry images").click());
  expect(host.textContent).toContain("Permission changed");
  expect(api).toHaveBeenCalledTimes(1);
});

it("ignores a retry error from a season left while its request was pending", async () => {
  await render();
  let fail!: (error: Error) => void;
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((_resolve, reject) => {
        fail = reject;
      }),
  );
  await act(async () => button("Retry").click());
  await act(async () => button("Retry images").click());
  await render(true, run, "2");
  await act(async () => fail(new Error("Old season error")));
  expect(host.textContent).not.toContain("Old season error");
  expect(updated).not.toHaveBeenCalled();
});

it("never bypasses required closing recovery with generic stopped Retry", async () => {
  await render(true, {
    ...run,
    closing_recovery_required: true,
    recovery_revision: "closing-review",
  });
  expect(button("Retry")).toBeUndefined();
  expect(api).not.toHaveBeenCalled();
});
