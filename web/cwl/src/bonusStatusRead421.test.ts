import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createBonusStatusReader } from "./bonusStatus";

const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
const status = (season = 1, minimum = 3) => ({
  season_id: season,
  cycle: "2027-01",
  archived: false,
  main_minimum: minimum,
  pools: { main: [], lazy: [] },
});
beforeEach(() => {
  api.mockReset().mockResolvedValue(status());
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2027-01-02T12:00:00Z"));
});
afterEach(() => vi.useRealTimers());

it("shares a pending status read and reuses it for 30 seconds", async () => {
  let finish!: (value: unknown) => void;
  api.mockImplementationOnce(
    () => new Promise((resolve) => (finish = resolve)),
  );
  const read = createBonusStatusReader();
  const first = read("1");
  const openingClan = read("1");
  expect(api).toHaveBeenCalledTimes(1);
  finish(status());
  expect(await openingClan).toEqual(await first);
  await vi.advanceTimersByTimeAsync(29_999);
  await read("1");
  expect(api).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  await read("1");
  expect(api).toHaveBeenCalledTimes(2);
});

it("refreshes after an action and keeps the newer forced result over an older read", async () => {
  let finish!: (value: unknown) => void;
  api.mockImplementationOnce(
    () => new Promise((resolve) => (finish = resolve)),
  );
  const read = createBonusStatusReader();
  const old = read("1");
  api.mockResolvedValueOnce(status(1, 5));
  expect(await read("1", true)).toEqual(status(1, 5));
  finish(status(1, 3));
  await old;
  expect(await read("1")).toEqual(status(1, 5));
  expect(api).toHaveBeenCalledTimes(2);
});

it("isolates seasons and mounted permission scopes", async () => {
  const read = createBonusStatusReader();
  await read("1");
  api.mockResolvedValueOnce(status(2));
  await read("2");
  await createBonusStatusReader()("1");
  expect(api.mock.calls.map(([route]) => route)).toEqual([
    "/seasons/1/bonus-status",
    "/seasons/2/bonus-status",
    "/seasons/1/bonus-status",
  ]);
});

it("discards a failed refresh instead of serving cached status", async () => {
  const read = createBonusStatusReader();
  await read("1");
  api.mockRejectedValueOnce(new Error("Status unavailable"));
  await expect(read("1", true)).rejects.toThrow("Status unavailable");
  api.mockResolvedValueOnce(status(1, 5));
  expect(await read("1")).toEqual(status(1, 5));
  expect(api).toHaveBeenCalledTimes(3);
});

it("invalidation drops cached and pending status before another view reads it", async () => {
  const read = createBonusStatusReader();
  await read("1");
  read.invalidate!("1");
  let finish!: (value: unknown) => void;
  api.mockImplementationOnce(
    () => new Promise((resolve) => (finish = resolve)),
  );
  const old = read("1");
  read.invalidate!("1");
  api.mockResolvedValueOnce(status(1, 5));
  expect(await read("1")).toEqual(status(1, 5));
  finish(status(1, 3));
  await old;
  expect(await read("1")).toEqual(status(1, 5));
  expect(api).toHaveBeenCalledTimes(3);
});
