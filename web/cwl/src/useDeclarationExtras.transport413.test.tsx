// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import useDeclarationExtras from "./useDeclarationExtras";
import { api, ApiError } from "./api";

let root: ReturnType<typeof createRoot>;
let host: HTMLDivElement;
let value: ReturnType<typeof useDeclarationExtras>;
function Probe() {
  value = useDeclarationExtras("1", "published", 1, true);
  return <p>{value.loading ? "checking" : value.error}</p>;
}
function failure(status: number) {
  return new Response(JSON.stringify({ error: "Synthetic read failure" }), {
    status,
  });
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.stubGlobal("fetch", vi.fn());
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("a real 409 then 500 makes exactly two member GETs with no transport repeat", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch)
    .mockResolvedValueOnce(failure(409))
    .mockResolvedValue(failure(500));
  await act(async () => root.render(<Probe />));
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(
    vi
      .mocked(fetch)
      .mock.calls.every(
        ([path, init]) =>
          path ===
            "/api/cwl/seasons/1/declaration-extras?source=published&basis=1" &&
          init?.method === "GET",
      ),
  ).toBe(true);
  expect(value.loading).toBe(false);
  expect(value.error).toBe("Could not check clan members");
  await act(async () => vi.advanceTimersByTimeAsync(120000));
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("a real first 500 makes exactly one member GET", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValue(failure(500));
  await act(async () => root.render(<Probe />));
  await act(async () => vi.advanceTimersByTimeAsync(120000));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(value.error).toBe("Could not check clan members");
});

it("the opt-out preserves authorization failures", async () => {
  const changed = vi.fn();
  window.addEventListener("dashboard-access-changed", changed);
  try {
    vi.mocked(fetch).mockResolvedValue(failure(403));
    await act(async () => root.render(<Probe />));
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(changed).toHaveBeenCalledTimes(1);
    expect(value.error).toBe("Could not check clan members");
  } finally {
    window.removeEventListener("dashboard-access-changed", changed);
  }
});

it("other API callers retain the existing safe-read retry policy", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch)
    .mockResolvedValueOnce(failure(500))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ready: true })));
  const response = api<{ ready: boolean }>("/fixture-read");
  await vi.advanceTimersByTimeAsync(400);
  await expect(response).resolves.toEqual({ ready: true });
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(
    vi
      .mocked(fetch)
      .mock.calls.every(([url]) => url === "/api/cwl/fixture-read"),
  ).toBe(true);
});

it("the opt-out preserves the standard API error type and status", async () => {
  vi.mocked(fetch).mockResolvedValue(failure(409));
  const result = await api("/fixture-read", "GET", undefined, {
    retry: false,
  }).catch((cause) => cause);
  expect(result).toBeInstanceOf(ApiError);
  if (!(result instanceof ApiError)) throw new Error("Expected the API error");
  expect(result.status).toBe(409);
  expect(result.message).toBe("Synthetic read failure");
});
