// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import useSignupDeadline, { passedSignupDeadline } from "./useSignupDeadline";
import type { Season } from "./api";
const viewer = vi.hoisted(() => ({ zone: "UTC" }));
vi.mock("./format", async (original) => {
  const format = await original<typeof import("./format")>();
  return {
    ...format,
    formatDateTime: (value: number) =>
      format.formatDateTime(value, { timeZone: viewer.zone }),
  };
});
const season: Season = {
  id: 1,
  label: "2027-01",
  status: "draft",
  signup_open: true,
  signup_deadline: "2027-01-01T12:00:00Z",
};
afterEach(() => vi.useRealTimers());
it("ignores no deadline, invalid, closed and locked states and starts strictly after the deadline", () => {
  const time = Date.parse(season.signup_deadline!);
  expect(passedSignupDeadline(season, time - 1)).toBeNull();
  expect(passedSignupDeadline(season, time)).toBeNull();
  expect(passedSignupDeadline(season, time + 1)).toBe(time);
  for (const patch of [
    { signup_deadline: null },
    { signup_deadline: "invalid" },
    { signup_open: false },
    { status: "archived" },
  ])
    expect(passedSignupDeadline({ ...season, ...patch }, time + 1)).toBeNull();
});
it("wakes after the deadline without reload and follows viewer zone formatting", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2027-01-01T11:59:59Z"));
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  function Fixture() {
    return <p>{useSignupDeadline(season) || "waiting"}</p>;
  }
  try {
    await act(async () => root.render(<Fixture />));
    expect(host.textContent).toBe("waiting");
    await act(async () => vi.advanceTimersByTime(1000));
    expect(host.textContent).toBe("waiting");
    await act(async () => vi.advanceTimersByTime(1));
    expect(host.textContent).not.toBe("waiting");
    viewer.zone = "Pacific/Honolulu";
    await act(async () => vi.advanceTimersByTime(60000));
    expect(host.textContent).toContain("2:00");
    viewer.zone = "UTC";
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
