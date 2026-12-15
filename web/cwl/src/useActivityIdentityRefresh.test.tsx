// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, it, expect, vi } from "vitest";
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: vi.fn(),
}));
import { api, ApiError } from "./api";
import useRefresh, {
  mergeIdentityAccounts,
  type IdentitySnapshot,
} from "./useActivityIdentityRefresh";
import type { ActivityAccount } from "./strikeActivityView";
let root: Root, host: HTMLDivElement;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.useFakeTimers();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.mocked(api).mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
});
function Fixture({
  result,
  denied,
  generation = 1,
  busy = () => false,
  readVersion = () => 0,
}: {
  result: (value: IdentitySnapshot) => void;
  denied: () => void;
  generation?: number;
  busy?: () => boolean;
  readVersion?: () => string | number;
}) {
  useRefresh({
    enabled: true,
    generation,
    busy,
    onResult: result,
    onDenied: denied,
    readVersion,
  });
  return null;
}
it("refreshes names automatically and stops when the background job completes", async () => {
  vi.mocked(api).mockResolvedValue({ accounts: [], identity_updating: false });
  const result = vi.fn(),
    denied = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={denied} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(result).toHaveBeenCalledOnce();
  await act(async () => vi.advanceTimersByTimeAsync(20000));
  expect(api).toHaveBeenCalledTimes(1);
});
it.each(["identity_updating", "activity_updating"] as const)(
  "backs off pending %s reads at 2, 4, 8, 10 and 10 seconds",
  async (flag) => {
    vi.mocked(api).mockResolvedValue({ accounts: [], [flag]: true });
    const result = vi.fn();
    await act(async () =>
      root.render(<Fixture result={result} denied={vi.fn()} />),
    );
    for (const [index, delay] of [2000, 4000, 8000, 10000, 10000].entries()) {
      await act(async () => vi.advanceTimersByTimeAsync(delay - 1));
      expect(api).toHaveBeenCalledTimes(index);
      await act(async () => vi.advanceTimersByTimeAsync(1));
      expect(api).toHaveBeenCalledTimes(index + 1);
    }
    expect(result).toHaveBeenCalledTimes(5);
  },
);

it("clears access on 403 and stops polling", async () => {
  vi.mocked(api).mockRejectedValue(new ApiError("Denied", 403));
  const denied = vi.fn();
  await act(async () =>
    root.render(<Fixture result={vi.fn()} denied={denied} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(denied).toHaveBeenCalledOnce();
  await act(async () => vi.advanceTimersByTimeAsync(120000));
  expect(api).toHaveBeenCalledTimes(1);
});

it("resets the pending backoff to two seconds on a new generation", async () => {
  vi.mocked(api).mockResolvedValue({ accounts: [], activity_updating: true });
  const result = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} generation={1} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(14000));
  expect(api).toHaveBeenCalledTimes(3);
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} generation={2} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(1999));
  expect(api).toHaveBeenCalledTimes(3);
  await act(async () => vi.advanceTimersByTimeAsync(1));
  expect(api).toHaveBeenCalledTimes(4);
  await act(async () => vi.advanceTimersByTimeAsync(3999));
  expect(api).toHaveBeenCalledTimes(4);
  await act(async () => vi.advanceTimersByTimeAsync(1));
  expect(api).toHaveBeenCalledTimes(5);
});

it("does not poll while the tab is hidden", async () => {
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  vi.mocked(api).mockResolvedValue({ accounts: [], activity_updating: true });
  await act(async () =>
    root.render(<Fixture result={vi.fn()} denied={vi.fn()} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(20000));
  expect(api).not.toHaveBeenCalled();
  hidden.mockReturnValue(false);
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => vi.advanceTimersByTimeAsync(3999));
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => vi.advanceTimersByTimeAsync(1));
  expect(api).toHaveBeenCalledTimes(2);
});

it("stops when both pending sources finish", async () => {
  vi.mocked(api)
    .mockResolvedValueOnce({
      accounts: [],
      identity_updating: true,
      activity_updating: true,
    })
    .mockResolvedValueOnce({
      accounts: [],
      identity_updating: false,
      activity_updating: true,
    })
    .mockResolvedValueOnce({
      accounts: [],
      identity_updating: false,
      activity_updating: false,
    });
  await act(async () =>
    root.render(<Fixture result={vi.fn()} denied={vi.fn()} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(14000));
  expect(api).toHaveBeenCalledTimes(3);
  await act(async () => vi.advanceTimersByTimeAsync(120000));
  expect(api).toHaveBeenCalledTimes(3);
});

it("does not apply a late name result after unmount", async () => {
  let resolve!: (value: unknown) => void;
  vi.mocked(api).mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const result = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  const signal = vi.mocked(api).mock.calls[0][3]?.signal;
  expect(signal?.aborted).toBe(false);
  await act(async () => root.unmount());
  expect(signal?.aborted).toBe(true);
  root = createRoot(host);
  await act(async () => resolve({ accounts: [], identity_updating: false }));
  expect(result).not.toHaveBeenCalled();
});
it("merges only identity fields without replacing records, notes or selections", () => {
  const row = {
    player_tag: "#PYY",
    active_strikes: 3,
    revision: 7,
    replacement_note: "Draft",
    discord_name: null,
  } as ActivityAccount;
  const merged = mergeIdentityAccounts(
    [row],
    [
      {
        ...row,
        active_strikes: 99,
        revision: 99,
        replacement_note: "Wrong",
        discord_name: "New name",
      },
      { player_tag: "#PQQ" } as ActivityAccount,
    ],
  );
  expect(merged).toEqual([
    { ...row, discord_id: undefined, discord_name: "New name" },
  ]);
  expect(row.discord_name).toBeNull();
});

it("abandons an in-flight identity result when the generation changes", async () => {
  let resolveOld!: (value: unknown) => void;
  vi.mocked(api)
    .mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolveOld = done;
        }),
    )
    .mockResolvedValueOnce({
      accounts: [],
      identity_updating: false,
      identity_warning: "new generation",
    });
  const result = vi.fn(),
    denied = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={denied} generation={1} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  await act(async () =>
    root.render(<Fixture result={result} denied={denied} generation={2} />),
  );
  await act(async () =>
    resolveOld({
      accounts: [],
      identity_updating: false,
      identity_warning: "old generation",
    }),
  );
  expect(result).not.toHaveBeenCalled();
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(result).toHaveBeenCalledTimes(1);
  expect(result.mock.calls[0][0].identity_warning).toBe("new generation");
  expect(api).toHaveBeenCalledTimes(2);
});
it("defers identity reads while an edit is busy without consuming the poll budget", async () => {
  let busy = true;
  const result = vi.fn();
  vi.mocked(api).mockResolvedValue({ accounts: [], identity_updating: false });
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} busy={() => busy} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(20000));
  expect(api).not.toHaveBeenCalled();
  busy = false;
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(api).toHaveBeenCalledTimes(1);
  expect(result).toHaveBeenCalledOnce();
});

it("recovers automatically after the server failure cooldown without reload", async () => {
  vi.mocked(api)
    .mockResolvedValueOnce({
      accounts: [],
      identity_updating: false,
      identity_warning: "Temporarily unavailable",
    })
    .mockResolvedValueOnce({
      accounts: [{ player_tag: "#PYY", discord_name: "Recovered" }],
    });
  const result = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => vi.advanceTimersByTimeAsync(119000));
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => vi.advanceTimersByTimeAsync(1000));
  expect(api).toHaveBeenCalledTimes(2);
  expect(result.mock.calls.at(-1)![0].accounts[0].discord_name).toBe(
    "Recovered",
  );
  await act(async () => vi.advanceTimersByTimeAsync(120000));
  expect(api).toHaveBeenCalledTimes(2);
});
it("keeps the server error retry cooldown while pending reads back off", async () => {
  vi.mocked(api)
    .mockRejectedValueOnce(new Error("Unavailable"))
    .mockResolvedValueOnce({ accounts: [], activity_updating: true })
    .mockResolvedValueOnce({ accounts: [], activity_updating: false });
  const result = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(api).toHaveBeenCalledTimes(1);
  expect(result).not.toHaveBeenCalled();
  await act(async () => vi.advanceTimersByTimeAsync(119999));
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => vi.advanceTimersByTimeAsync(1));
  expect(api).toHaveBeenCalledTimes(2);
  await act(async () => vi.advanceTimersByTimeAsync(3999));
  expect(api).toHaveBeenCalledTimes(2);
  await act(async () => vi.advanceTimersByTimeAsync(1));
  expect(api).toHaveBeenCalledTimes(3);
});

it("continues the slow retry for a partial response that already contains names", async () => {
  vi.mocked(api)
    .mockResolvedValueOnce({
      accounts: [{ player_tag: "#PYY", discord_name: "Cached" }],
      identity_warning: "One provider unavailable",
      identity_updating: false,
    })
    .mockResolvedValueOnce({
      accounts: [{ player_tag: "#PYY", discord_name: "Recovered" }],
      identity_updating: false,
    });
  const result = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(result.mock.calls[0][0].accounts[0].discord_name).toBe("Cached");
  await act(async () => vi.advanceTimersByTimeAsync(120000));
  expect(api).toHaveBeenCalledTimes(2);
  expect(result.mock.calls[1][0].accounts[0].discord_name).toBe("Recovered");
});

it("refreshes pending activity even when all Discord identities are complete", async () => {
  vi.mocked(api)
    .mockResolvedValueOnce({ accounts: [], activity_updating: true })
    .mockResolvedValueOnce({
      accounts: [],
      activity_updating: false,
      activity_checked_at: "fresh",
    });
  const result = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(6000));
  expect(api).toHaveBeenCalledTimes(2);
  expect(result.mock.calls.at(-1)![0].activity_checked_at).toBe("fresh");
  await act(async () => vi.advanceTimersByTimeAsync(120000));
  expect(api).toHaveBeenCalledTimes(2);
});

it("discards a response that crossed a completed mutation without a rerender", async () => {
  let resolve!: (value: unknown) => void;
  let version = 1;
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const result = vi.fn();
  await act(async () =>
    root.render(
      <Fixture result={result} denied={vi.fn()} readVersion={() => version} />,
    ),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  version++;
  await act(async () =>
    resolve({
      accounts: [{ player_tag: "#PYY", active_strikes: 99 }],
      activity_updating: false,
    }),
  );
  expect(result).not.toHaveBeenCalled();
});

it("discards an in-flight response while an edit is busy", async () => {
  let resolve!: (value: unknown) => void;
  let busy = false;
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const result = vi.fn();
  await act(async () =>
    root.render(<Fixture result={result} denied={vi.fn()} busy={() => busy} />),
  );
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  busy = true;
  await act(async () => resolve({ accounts: [], activity_updating: false }));
  expect(result).not.toHaveBeenCalled();
});
