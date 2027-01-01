// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import useDeclarationExtras from "./useDeclarationExtras";
import { api, ApiError } from "./api";

let root: ReturnType<typeof createRoot>;
let host: HTMLDivElement;
let value: ReturnType<typeof useDeclarationExtras>;
function Probe({ season = "1" }: { season?: string }) {
  value = useDeclarationExtras(season, "published", 1, true);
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

const members = { source: "published", basis: 1, revision: 3, clans: [] };

it("a first 503 recovers through the normal transport retry", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch)
    .mockResolvedValueOnce(failure(503))
    .mockResolvedValueOnce(new Response(JSON.stringify(members)));
  await act(async () => root.render(<Probe />));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(value.loading).toBe(true);
  await act(async () => vi.advanceTimersByTimeAsync(400));
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(value.loading).toBe(false);
  expect(value.error).toBe("");
  expect(value.data).toEqual(members);
});

it("a first 503 then 409 retries the conflict without forcing the member cache", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify(members)));
  await act(async () => root.render(<Probe />));
  vi.mocked(fetch)
    .mockClear()
    .mockResolvedValueOnce(failure(503))
    .mockResolvedValueOnce(failure(409))
    .mockResolvedValueOnce(new Response(JSON.stringify(members)));
  let id = 0;
  await act(async () => {
    id = value.refresh();
  });
  expect(value.refreshResult).toEqual({ id, status: "pending" });
  expect(value.loading).toBe(true);
  await act(async () => vi.advanceTimersByTimeAsync(400));
  expect(fetch).toHaveBeenCalledTimes(3);
  const paths = vi.mocked(fetch).mock.calls.map(([url]) => url);
  expect(paths).toEqual([
    "/api/cwl/seasons/1/declaration-extras?source=published&basis=1&refresh=1",
    "/api/cwl/seasons/1/declaration-extras?source=published&basis=1&refresh=1",
    "/api/cwl/seasons/1/declaration-extras?source=published&basis=1",
  ]);
  expect(value.data).toEqual(members);
  expect(value.refreshResult).toEqual({ id, status: "success" });
});

it.each(["season", "refresh", "close"])(
  "cancels normal transport backoff on %s without accepting an old result",
  async (change) => {
    vi.useFakeTimers();
    vi.mocked(fetch).mockResolvedValueOnce(failure(503));
    await act(async () => root.render(<Probe />));
    const originalSignal = vi.mocked(fetch).mock.calls[0][1]?.signal;
    vi.mocked(fetch).mockResolvedValue(
      new Response(JSON.stringify({ ...members, revision: 10 })),
    );
    await act(async () => {
      if (change === "season") root.render(<Probe season="2" />);
      else if (change === "refresh") value.refresh();
      else root.render(null);
    });
    expect(originalSignal?.aborted).toBe(true);
    await act(async () => vi.advanceTimersByTimeAsync(120000));
    expect(fetch).toHaveBeenCalledTimes(change === "close" ? 1 : 2);
    if (change !== "close") {
      expect(value.data?.revision).toBe(10);
      expect(value.error).toBe("");
    }
  },
);

it("an initial 500 retains the existing bounded transport retry policy", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockImplementation(async () => failure(500));
  await act(async () => root.render(<Probe />));
  await act(async () => vi.advanceTimersByTimeAsync(1400));
  expect(fetch).toHaveBeenCalledTimes(3);
  expect(value.loading).toBe(false);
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
