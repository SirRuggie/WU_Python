// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
const mock = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  api: mock.api,
}));
import { ApiError } from "./api";
import type { DeclarationExtraResponse } from "./declarationExtras";
import useDeclarationExtras from "./useDeclarationExtras";
let root: ReturnType<typeof createRoot>, host: HTMLDivElement;
let current: ReturnType<typeof useDeclarationExtras>;
function Probe({
  basis = 1,
  source = "published",
  season = "1",
  waitForSaves,
}: {
  basis?: number;
  source?: "published" | "draft";
  season?: string;
  waitForSaves?: (signal: AbortSignal) => Promise<void>;
}) {
  current = useDeclarationExtras(season, source, basis, true, waitForSaves);
  return (
    <div>
      {current.loading ? "checking" : current.error || current.data?.basis}
    </div>
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  mock.api.mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
});
it("loads once and only explicitly refreshes, without periodic polling", async () => {
  vi.useFakeTimers();
  mock.api.mockResolvedValue({ source: "published", basis: 1, clans: [] });
  await act(async () => root.render(<Probe />));
  expect(mock.api).toHaveBeenCalledTimes(1);
  await act(async () => vi.advanceTimersByTime(900000));
  expect(mock.api).toHaveBeenCalledTimes(1);
  await act(async () => current.refresh());
  expect(mock.api).toHaveBeenCalledTimes(2);
  expect(mock.api.mock.calls[1][0]).toContain("&refresh=1");
});
it("ignores old source replies and clears prior data after an unavailable read", async () => {
  let old!: (value: unknown) => void;
  mock.api.mockImplementationOnce(
    () => new Promise((resolve) => (old = resolve)),
  );
  await act(async () => root.render(<Probe />));
  expect(host.textContent).toBe("checking");
  mock.api.mockResolvedValue({ source: "draft", basis: 2, clans: [] });
  await act(async () => root.render(<Probe source="draft" basis={2} />));
  await act(async () => old({ source: "published", basis: 1, clans: [] }));
  expect(host.textContent).toBe("2");
  mock.api.mockRejectedValue(new Error("fixture failure"));
  await act(async () => current.refresh());
  expect(host.textContent).toBe("Could not check clan members");
  expect(current.data).toBeUndefined();
});

it("two quick receipt updates keep both members and mark revisions without fetching", async () => {
  mock.api.mockResolvedValue({
    source: "published",
    basis: 1,
    revision: 1,
    clans: [
      {
        tag: "A",
        name: "Amber",
        status: "current",
        checked_at: "now",
        extras: [
          {
            tag: "X",
            name: "X",
            town_hall: 16,
            context: "Not signed up",
            assigned_clan_tag: null,
          },
          {
            tag: "Y",
            name: "Y",
            town_hall: 16,
            context: "Not signed up",
            assigned_clan_tag: null,
          },
        ],
        count: 2,
      },
    ],
  });
  await act(async () => root.render(<Probe />));
  await act(async () => {
    current.applyMark({
      tag: "X",
      revision: 2,
      roster_filler: true,
      mark_revision: 3,
    });
    current.applyMark({
      tag: "Y",
      revision: 3,
      roster_filler: true,
      mark_revision: 4,
    });
  });
  expect(
    current.data?.clans[0].fillers?.map((m) => [
      m.tag,
      m.roster_filler_revision,
    ]),
  ).toEqual([
    ["X", 3],
    ["Y", 4],
  ]);
  expect(current.data?.revision).toBe(3);
  expect(mock.api).toHaveBeenCalledTimes(1);
});

it("148 failed explicit extras read is not repaired by a later automatic basis read", async () => {
  mock.api.mockResolvedValue({ source: "published", basis: 1, clans: [] });
  await act(async () => root.render(<Probe />));
  mock.api.mockRejectedValueOnce(new Error("offline"));
  let failedId = 0;
  await act(async () => {
    failedId = current.refresh();
  });
  expect(current.refreshResult).toEqual({ id: failedId, status: "failed" });
  mock.api.mockResolvedValue({ source: "published", basis: 2, clans: [] });
  await act(async () => root.render(<Probe basis={2} />));
  expect(current.data?.basis).toBe(2);
  expect(current.refreshResult).toEqual({ id: failedId, status: "failed" });
  let successId = 0;
  await act(async () => {
    successId = current.refresh();
  });
  expect(current.refreshResult).toEqual({ id: successId, status: "success" });
});

it.each([undefined, null, {}, [null], ["clan"]])(
  "rejects malformed clans envelope before acceptance (%j)",
  async (clans) => {
    mock.api.mockResolvedValue({ source: "published", basis: 1, clans });
    await act(async () => root.render(<Probe />));
    expect(host.textContent).toBe("Could not check clan members");
    expect(current.data).toBeUndefined();
    expect(mock.api).toHaveBeenCalledTimes(1);
  },
);
it("rejects malformed current member arrays without accepting a zero", async () => {
  mock.api.mockResolvedValue({
    source: "published",
    basis: 1,
    clans: [
      {
        tag: "#A",
        name: "Amber",
        status: "current",
        checked_at: null,
        count: 0,
        extras: [],
        unpublished: [null],
        unpublished_count: 1,
      },
    ],
  });
  await act(async () => root.render(<Probe />));
  expect(host.textContent).toBe("Could not check clan members");
  expect(current.data).toBeUndefined();
});

it("keeps the last successful member result while refreshing the same roster", async () => {
  const prior = { source: "published", basis: 1, clans: [] };
  mock.api.mockResolvedValueOnce(prior);
  await act(async () => root.render(<Probe />));
  let finish!: (value: unknown) => void;
  mock.api.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await act(async () => current.refresh());
  expect(current.loading).toBe(true);
  expect(current.data).toEqual(prior);
  await act(async () => finish({ source: "published", basis: 1, clans: [] }));
  expect(current.loading).toBe(false);
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (cause: unknown) => void;
  const promise = new Promise<T>((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}
const members: DeclarationExtraResponse = {
  source: "published",
  basis: 1,
  clans: [],
};

it("repeats a 409 once without a forced member refresh and keeps checking", async () => {
  const retry = deferred<typeof members>();
  mock.api
    .mockResolvedValueOnce(members)
    .mockRejectedValueOnce(new ApiError("Roster changed", 409))
    .mockReturnValueOnce(retry.promise);
  await act(async () => root.render(<Probe />));
  let refreshId = 0;
  await act(async () => {
    refreshId = current.refresh();
  });
  expect(mock.api).toHaveBeenCalledTimes(3);
  expect(mock.api.mock.calls[1][0]).toContain("&refresh=1");
  expect(mock.api.mock.calls[2][0]).not.toContain("refresh=1");
  expect(mock.api.mock.calls.every((call) => call[1] === "GET")).toBe(true);
  expect(current.refreshResult).toEqual({ id: refreshId, status: "pending" });
  expect(current.loading).toBe(true);
  expect(current.error).toBe("");
  expect(current.data).toEqual(members);
  await act(async () => retry.resolve(members));
  expect(current.loading).toBe(false);
  expect(current.refreshResult).toEqual({ id: refreshId, status: "success" });
});

it.each([409, 500])(
  "ends a Refresh with the second read's %s failure",
  async (status) => {
    mock.api
      .mockResolvedValueOnce(members)
      .mockRejectedValueOnce(new ApiError("Roster changed", 409))
      .mockRejectedValueOnce(new ApiError("Fixture error", status));
    await act(async () => root.render(<Probe />));
    let id = 0;
    await act(async () => {
      id = current.refresh();
    });
    expect(mock.api).toHaveBeenCalledTimes(3);
    expect(current.refreshResult).toEqual({ id, status: "failed" });
    expect(current.loading).toBe(false);
    expect(current.error).toBe("Could not check clan members");
    expect(current.data).toBeUndefined();
  },
);

it.each([0, 401, 403, 500])(
  "does not add a conflict repeat after an initial %s",
  async (status) => {
    const wait = vi.fn();
    mock.api.mockRejectedValue(new ApiError("Fixture error", status));
    await act(async () => root.render(<Probe waitForSaves={wait} />));
    expect(mock.api).toHaveBeenCalledTimes(1);
    expect(wait).not.toHaveBeenCalled();
    expect(current.loading).toBe(false);
    expect(current.error).toBe("Could not check clan members");
  },
);

it("waits for local saves before the second GET without finishing Refresh early", async () => {
  const saves = deferred<void>();
  const wait = vi.fn(() => saves.promise);
  mock.api.mockResolvedValueOnce(members);
  await act(async () => root.render(<Probe waitForSaves={wait} />));
  mock.api.mockRejectedValueOnce(new ApiError("Roster changed", 409));
  let id = 0;
  await act(async () => {
    id = current.refresh();
  });
  expect(wait).toHaveBeenCalledTimes(1);
  expect(mock.api).toHaveBeenCalledTimes(2);
  expect(current.loading).toBe(true);
  expect(current.error).toBe("");
  expect(current.refreshResult).toEqual({ id, status: "pending" });
  const saved = { ...members, revision: 9 };
  mock.api.mockResolvedValueOnce(saved);
  await act(async () => saves.resolve());
  expect(mock.api).toHaveBeenCalledTimes(3);
  expect(current.data).toEqual(saved);
  expect(current.refreshResult).toEqual({ id, status: "success" });
});

it.each(["season", "refresh", "close"])(
  "cancels a waiting conflict repeat on %s",
  async (change) => {
    const saves = deferred<void>();
    let waitingSignal!: AbortSignal;
    const wait = vi.fn((signal: AbortSignal) => {
      waitingSignal = signal;
      return saves.promise;
    });
    mock.api.mockRejectedValueOnce(new ApiError("Roster changed", 409));
    await act(async () => root.render(<Probe waitForSaves={wait} />));
    expect(mock.api).toHaveBeenCalledTimes(1);
    mock.api.mockResolvedValue({ ...members, revision: 20 });
    await act(async () => {
      if (change === "season")
        root.render(<Probe season="2" waitForSaves={wait} />);
      else if (change === "refresh") current.refresh();
      else root.render(null);
    });
    expect(waitingSignal.aborted).toBe(true);
    const before = mock.api.mock.calls.length;
    await act(async () => saves.resolve());
    expect(mock.api).toHaveBeenCalledTimes(before);
    if (change !== "close") expect(current.data?.revision).toBe(20);
  },
);

it("gives each member read its own 45-second timeout and no timer while saves drain", async () => {
  vi.useFakeTimers();
  const initial = deferred<typeof members>();
  const saves = deferred<void>();
  const retry = deferred<typeof members>();
  mock.api
    .mockReturnValueOnce(initial.promise)
    .mockReturnValueOnce(retry.promise);
  await act(async () =>
    root.render(<Probe waitForSaves={() => saves.promise} />),
  );
  const signal = mock.api.mock.calls[0][3].signal as AbortSignal;
  await act(async () => vi.advanceTimersByTimeAsync(44000));
  await act(async () => initial.reject(new ApiError("Roster changed", 409)));
  await act(async () => vi.advanceTimersByTimeAsync(90000));
  expect(current.loading).toBe(true);
  expect(signal.aborted).toBe(false);
  expect(mock.api).toHaveBeenCalledTimes(1);
  await act(async () => saves.resolve());
  await act(async () => vi.advanceTimersByTimeAsync(44999));
  expect(current.loading).toBe(true);
  expect(signal.aborted).toBe(false);
  await act(async () => vi.advanceTimersByTimeAsync(1));
  expect(signal.aborted).toBe(true);
  expect(current.loading).toBe(false);
  expect(current.error).toBe("Could not check clan members");
  expect(mock.api).toHaveBeenCalledTimes(2);
});

it.each(["season", "refresh", "close"])(
  "drops an in-flight second read after %s cancels it",
  async (change) => {
    const retry = deferred<typeof members>();
    mock.api
      .mockRejectedValueOnce(new ApiError("Roster changed", 409))
      .mockReturnValueOnce(retry.promise);
    await act(async () => root.render(<Probe />));
    expect(mock.api).toHaveBeenCalledTimes(2);
    const signal = mock.api.mock.calls[1][3].signal as AbortSignal;
    mock.api.mockResolvedValue({ ...members, revision: 42 });
    await act(async () => {
      if (change === "season") root.render(<Probe season="2" />);
      else if (change === "refresh") current.refresh();
      else root.render(null);
    });
    expect(signal.aborted).toBe(true);
    await act(async () => retry.resolve({ ...members, revision: 2 }));
    if (change !== "close") expect(current.data?.revision).toBe(42);
    expect(mock.api).toHaveBeenCalledTimes(change === "close" ? 2 : 3);
  },
);
