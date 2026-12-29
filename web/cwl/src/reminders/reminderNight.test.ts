import { expect, it } from "vitest";
import { reminderNightLabel } from "./reminderNight";

const now = Date.parse("2026-12-29T12:00:00Z");

it.each([
  ["2027-01-02T04:59:00Z", null],
  ["2027-01-02T05:00:00Z", "12:00 AM ET · night in the US"],
  ["2027-01-02T11:59:00Z", "6:59 AM ET · night in the US"],
  ["2027-01-02T12:00:00Z", null],
  ["2027-07-02T03:59:00Z", null],
  ["2027-07-02T04:00:00Z", "12:00 AM ET · night in the US"],
  ["2027-07-02T10:59:00Z", "6:59 AM ET · night in the US"],
  ["2027-07-02T11:00:00Z", null],
  ["2027-03-14T06:59:00Z", "1:59 AM ET · night in the US"],
  ["2027-03-14T07:00:00Z", "3:00 AM ET · night in the US"],
  ["bad date", null],
  [null, null],
])("marks only planned night sends for %s", (run_at, expected) => {
  expect(reminderNightLabel({ run_at, status: "pending" }, false, now)).toBe(
    expected,
  );
});

it("does not mark completed sends or skipped and inactive occurrences", () => {
  const run_at = "2027-01-02T09:00:00Z";
  for (const status of ["sent", "skipped", "cancelled", "inactive", "expired"])
    expect(reminderNightLabel({ run_at, status }, false, now)).toBeNull();
  expect(
    reminderNightLabel({ run_at, status: "pending" }, true, now),
  ).toBeNull();
});

it.each([
  "failed",
  "uncertain",
  "elapsed",
  "sending",
  "ledger_pending",
  "unknown",
])("does not treat a %s occurrence as a planned night send", (status) => {
  expect(
    reminderNightLabel({ run_at: "2027-01-02T09:00:00Z", status }, false, now),
  ).toBeNull();
});

it("does not mark an elapsed 4 AM send even if its status remains scheduled", () => {
  const run_at = "2027-01-02T09:00:00Z";
  expect(
    reminderNightLabel(
      { run_at, status: "scheduled" },
      false,
      Date.parse(run_at),
    ),
  ).toBeNull();
  expect(
    reminderNightLabel({ run_at }, false, Date.parse("2027-01-02T09:00:01Z")),
  ).toBeNull();
});

it.each([
  undefined,
  "scheduled",
  "pending",
  "paused",
  "held",
  "waiting",
  "waiting_state",
  "waiting_member",
])(
  "marks a future %s occurrence while its planned send awaits delivery",
  (status) => {
    expect(
      reminderNightLabel(
        { run_at: "2027-01-02T09:00:00Z", status },
        false,
        now,
      ),
    ).toBe("4:00 AM ET · night in the US");
  },
);
