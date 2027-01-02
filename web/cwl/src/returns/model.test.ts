import { describe, expect, it } from "vitest";
import {
  canApply,
  clanKey,
  scheduleValues,
  sendReviewMatches,
  lastReturnRun,
  type ReturnSendReview,
  type ReturnClan,
} from "./model";
const row = (section: "MAIN" | "FWA", state: string) =>
  ({
    id: section + "#P0",
    label: "Example",
    return_status: { state },
  }) as ReturnClan;
describe("return controls", () => {
  it("keeps Main manual and rejects missing or expired lists", () => {
    for (const action of ["schedule", "start", "resume", "pause"] as const)
      expect(canApply(row("MAIN", "manual"), action)).toBe(false);
    expect(canApply(row("MAIN", "manual"), "send")).toBe(true);
    expect(canApply(row("FWA", "not_saved"), "save")).toBe(true);
    expect(canApply(row("FWA", "not_saved"), "start")).toBe(true);
    expect(canApply(row("MAIN", "not_saved"), "start")).toBe(false);
    expect(canApply(row("FWA", "expired"), "schedule")).toBe(false);
    expect(clanKey(row("FWA", "idle"))).toBe("FWA:#P0");
  });
  it("rejects incomplete, reversed, and expired lists while allowing longer windows", () => {
    expect(() => scheduleValues("", "")).toThrow();
    expect(() =>
      scheduleValues("2099-01-03T12:00", "2099-01-01T12:00"),
    ).toThrow();
    expect(scheduleValues("2099-01-02T00:00", "2099-01-16T00:00")).toEqual({
      schedule_start: new Date("2099-01-02T00:00").toISOString(),
      schedule_end: new Date("2099-01-16T00:00").toISOString(),
    });
    expect(() =>
      scheduleValues("2099-01-14T00:00", "2099-01-17T00:00", [
        "2099-01-16T00:00",
      ]),
    ).toThrow("expiry");
    const dates = scheduleValues("2099-01-01T12:00", "2099-01-03T12:00");
    expect(
      new Date(dates.schedule_end).getTime() -
        new Date(dates.schedule_start).getTime(),
    ).toBe(2 * 86400000);
  });
});

it("keeps Send now available after a scheduled stop until list expiry", () => {
  const ended = row("FWA", "expired");
  ended.return_status!.list_expires_at = "2099-01-16T00:00:00Z";
  expect(canApply(ended, "send")).toBe(true);
  expect(canApply(ended, "schedule")).toBe(true);
  ended.return_status!.list_expires_at = "2000-01-16T00:00:00Z";
  expect(canApply(ended, "send")).toBe(false);
});

it("rejects duplicate or malformed recipient previews", () => {
  const clan = {
    key: "FWA:#A",
    clan_name: "A",
    destination: "123",
    away_count: 2,
    recipient_revision: "r",
    review_token: "t",
  };
  const valid = { revision: "one", clans: [clan] };
  expect(sendReviewMatches(valid, "one", [clan.key])).toBe(true);
  expect(
    sendReviewMatches({ ...valid, clans: [clan, clan] }, "one", [
      clan.key,
      "FWA:#B",
    ]),
  ).toBe(false);
  for (const change of [
    { away_count: -1 },
    { away_count: 1.5 },
    { clan_name: "" },
    { destination: "" },
    { review_token: 3 },
  ])
    expect(
      sendReviewMatches(
        { ...valid, clans: [{ ...clan, ...change }] } as ReturnSendReview,
        "one",
        [clan.key],
      ),
    ).toBe(false);
});

it("distinguishes a configured schedule from its first observed run", () => {
  const status = {
    ...row("FWA", "scheduled").return_status!,
    automatic_enabled: true,
  };
  expect(lastReturnRun(status)).toBe("Awaiting first run");
  expect(
    lastReturnRun({
      ...status,
      last_result: "sent",
      last_run_at: "2099-01-02T00:00:00Z",
    }),
  ).toContain("Last send succeeded");
  expect(
    lastReturnRun({
      ...status,
      last_result: "failed",
      last_run_at: "2099-01-02T00:00:00Z",
      last_error: "Channel",
    }),
  ).toContain("Last send failed · Channel");
});
