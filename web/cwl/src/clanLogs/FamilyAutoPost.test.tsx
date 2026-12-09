// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import FamilyAutoPost from "./FamilyAutoPost";
import { api, ApiError } from "../api";
vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  api: vi.fn(),
}));
const endpoint = "/manage/operations/fwa_points/settings";
const doc = (value = true, revision: string | number = "r1") => ({
  id: "fwa_points",
  revision,
  fields: [
    { key: "auto_post", type: "boolean", value, label: "Auto-post war plans" },
  ],
});
let root: ReturnType<typeof createRoot>, host: HTMLDivElement;
const saved = vi.fn(async () => {});
const transport = vi.mocked(api);
async function render(value?: boolean, active = true, onSaved = saved) {
  await act(async () =>
    root.render(
      <FamilyAutoPost active={active} value={value} onSaved={onSaved} />,
    ),
  );
}
async function toggle() {
  await act(async () =>
    host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  transport.mockReset();
  saved.mockClear();
  transport.mockResolvedValue(doc());
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});
it("does not request privileged settings when the overview withholds state", async () => {
  await render();
  expect(transport).not.toHaveBeenCalled();
  expect(host.textContent).toContain("Auto-post unavailable");
  expect(host.querySelector('[role="switch"]')).toBeNull();
});
it("requires a writable boolean and a valid revision before offering the switch", async () => {
  for (const result of [
    { ...doc(), fields: [] },
    { ...doc(), readonly: true },
    { ...doc(), fields: [{ ...doc().fields[0], readonly: true }] },
    doc(true, ""),
    { ...doc(), fields: [{ ...doc().fields[0], value: "yes" }] },
  ]) {
    transport.mockResolvedValue(result);
    await render(true, false);
    await render(true);
    expect(host.querySelector('[role="switch"]')).toBeNull();
    expect(host.textContent).toContain("Auto-post on");
  }
});
it("saves only explicit changes with the exact revision and deduplicates same-tick clicks", async () => {
  await render(true);
  let finish!: (value: unknown) => void;
  transport.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await act(async () => {
    const input = host.querySelector<HTMLInputElement>('[role="switch"]')!;
    input.click();
    input.click();
  });
  expect(
    transport.mock.calls.filter((call) => call[1] === "PATCH"),
  ).toHaveLength(1);
  expect(transport).toHaveBeenLastCalledWith(endpoint, "PATCH", {
    revision: "r1",
    values: { auto_post: false },
    request_id: expect.any(String),
  });
  await act(async () => finish(doc(false, "r2")));
  expect(saved).toHaveBeenCalledTimes(1);
  expect(host.querySelector<HTMLInputElement>('[role="switch"]')!.checked).toBe(
    false,
  );
});
it("retains the server conflict message across concurrent overview reload and never retries a save", async () => {
  await render(true);
  const conflict =
    "Settings changed in Discord or another browser. Refresh and review your edit.";
  transport.mockRejectedValueOnce(new ApiError(conflict, 409));
  transport.mockResolvedValue(doc(false, "r2"));
  const reload = vi.fn(async () => {
    await render(false, true, reload);
  });
  await render(true, true, reload);
  await toggle();
  expect(host.textContent).toContain(conflict);
  expect(
    transport.mock.calls.filter((call) => call[1] === "PATCH"),
  ).toHaveLength(1);
  expect(host.querySelector<HTMLInputElement>('[role="switch"]')!.checked).toBe(
    false,
  );
});
it("shows read-only state when the settings document is unavailable", async () => {
  transport.mockRejectedValue(new Error("Connection failed"));
  await render(false);
  expect(host.textContent).toContain("Auto-post off");
  expect(host.textContent).toContain("Connection failed");
  expect(host.querySelector('[role="switch"]')).toBeNull();
});
it("clears protected settings after denied save", async () => {
  await render(true);
  transport.mockRejectedValueOnce(
    new ApiError("Administrator permission is required", 403),
  );
  await toggle();
  expect(host.textContent).toContain("Auto-post unavailable");
  expect(host.querySelector('[role="switch"]')).toBeNull();
});
it("ignores settings responses after the overview becomes inactive or withholds state", async () => {
  let finish!: (value: unknown) => void;
  transport.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await render(true);
  await render();
  await act(async () => finish(doc()));
  expect(host.textContent).toContain("Auto-post unavailable");
  expect(host.querySelector('[role="switch"]')).toBeNull();
});
it("does not refresh an abandoned overview after conflict recovery finishes", async () => {
  await render(true);
  let finish!: (value: unknown) => void;
  transport.mockRejectedValueOnce(new ApiError("Settings changed", 409));
  transport.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await toggle();
  await render(true, false);
  await act(async () => finish(doc(false, "r2")));
  expect(saved).not.toHaveBeenCalled();
});
it("waits for a submitted save across an actual unmount and reads the resulting revision once reopened", async () => {
  await render(true);
  let finish!: (value: unknown) => void;
  transport.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await toggle();
  await act(async () => root.render(null));
  transport.mockResolvedValue(doc(false, "r2"));
  const before = transport.mock.calls.length;
  await render(true);
  expect(transport.mock.calls).toHaveLength(before);
  expect(host.querySelector('[role="switch"]')).toBeNull();
  await act(async () => finish(doc(false, "r2")));
  expect(
    transport.mock.calls.filter((call) => call[1] === "PATCH"),
  ).toHaveLength(1);
  expect(host.querySelector<HTMLInputElement>('[role="switch"]')!.checked).toBe(
    false,
  );
});
it("waits for a submitted save across inactive and active transitions", async () => {
  await render(true);
  let finish!: (value: unknown) => void;
  transport.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await toggle();
  await render(true, false);
  transport.mockResolvedValue(doc(false, "r2"));
  await render(true);
  await act(async () => finish(doc(false, "r2")));
  expect(
    transport.mock.calls.filter((call) => call[1] === "PATCH"),
  ).toHaveLength(1);
  expect(host.querySelector<HTMLInputElement>('[role="switch"]')!.checked).toBe(
    false,
  );
});
