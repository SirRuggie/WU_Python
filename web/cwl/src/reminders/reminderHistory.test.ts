import { expect, it } from "vitest";
import {
  reminderHistoryDetail,
  reminderHistoryStatus,
  reminderHistoryTitle,
} from "./reminderHistory";

it("shows plain history labels without raw delivery codes or lower-case audiences", () => {
  expect(reminderHistoryStatus({ status: "sent", variant: "lazy" })).toBe(
    "Lazy · Sent",
  );
  expect(
    reminderHistoryStatus({ status: "deleted_confirmed", variant: "main" }),
  ).toBe("Main · Post deleted");
  expect(
    reminderHistoryStatus({ status: "sent", late: true, variant: "main" }),
  ).toBe("Main · Sent late");
  expect(
    reminderHistoryStatus({
      status: "skipped",
      reason: "Skipped: too late",
      variant: "lazy",
    }),
  ).toBe("Lazy · Skipped: too late");
  expect(
    reminderHistoryStatus({
      status: "skipped",
      reason: "Skipped: too close to another send",
    }),
  ).toBe("Skipped: too close to another send");
  expect(reminderHistoryStatus({ status: "uncertain" })).toBe("Check Discord");
});

it("uses reminder names, never raw Discord message IDs or unknown status enums", () => {
  expect(
    reminderHistoryTitle({
      message_id: "123456789012345678",
      occurrence_id: "2026-11|signup|main",
    }),
  ).toBe("Signup message");
  expect(reminderHistoryTitle({ message_key: "reminder:10" })).toBe(
    "Reminder 10",
  );
  expect(reminderHistoryTitle({ message_key: "roster" })).toBe("Roster post");
  expect(reminderHistoryTitle({ message_id: "123456789012345678" })).toBe(
    "Reminder activity",
  );
  expect(
    reminderHistoryStatus({
      status: "unknown_internal_value",
      variant: "unknown",
    }),
  ).toBe("Audience unavailable · Status unavailable");
  expect(reminderHistoryStatus({ action: "paused" })).toBe("Paused");
  for (const value of ["__proto__", "constructor", "toString"])
    expect(reminderHistoryStatus({ status: value, action: value })).toBe(
      "Status unavailable",
    );
});

it("retains useful detail without inventing a scheduled timestamp", () => {
  expect(
    reminderHistoryDetail({
      status: "sent",
      late: true,
      original_due_at: "2026-11-20T12:00:00Z",
    }),
  ).toEqual({ scheduled: "2026-11-20T12:00:00Z" });
  expect(
    reminderHistoryDetail({
      status: "sent",
      late: true,
      original_due_at: "bad date",
    }),
  ).toBeNull();
  expect(
    reminderHistoryDetail({ status: "skipped", reason: "Skipped: too late" }),
  ).toBeNull();
  expect(
    reminderHistoryDetail({
      status: "uncertain",
      reason: "Not sure it sent. Check Discord.",
    }),
  ).toEqual({ reason: "Not sure it sent. Check Discord." });
});

it("does not prepend a second skipped label to legacy spacing history", () => {
  const reason = "Skipped an overdue reminder to preserve the minimum spacing.";
  expect(
    reminderHistoryStatus({ status: "skipped", variant: "lazy", reason }),
  ).toBe(`Lazy · ${reason}`);
});

it("groups only equal delivery results in the same minute and cycle, newest first", async () => {
  const { reminderHistoryRows } = await import("./reminderHistory");
  const entries = [
    {
      occurrence_id: "2027-01|reminder:4|main",
      variant: "main",
      status: "sent",
      at: "2026-12-30T14:00:01Z",
    },
    {
      occurrence_id: "2027-01|reminder:4|lazy",
      variant: "lazy",
      status: "sent",
      at: "2026-12-30T14:00:59Z",
    },
    {
      occurrence_id: "2027-01|signup|main",
      variant: "main",
      status: "held",
      reason: "held: signups closed",
      at: "2026-12-22T14:00:00Z",
    },
    {
      occurrence_id: "2027-01|signup|lazy",
      variant: "lazy",
      status: "skipped",
      at: "2026-12-22T14:00:00Z",
    },
    {
      occurrence_id: "2026-12|reminder:4|lazy",
      variant: "lazy",
      status: "sent",
      at: "2026-12-30T14:00:01Z",
    },
  ];
  const rows = reminderHistoryRows(entries, "2027-01");
  expect(rows).toHaveLength(4);
  expect(rows[0]).toMatchObject({
    title: "Reminder 4",
    status: "Main and Lazy · Sent",
    primary: true,
  });
  expect(rows.find((row) => row.entry.status === "held")?.detail).toBeNull();
  expect(rows.find((row) => row.entry.status === "skipped")?.primary).toBe(
    true,
  );
  expect(
    rows.find((row) => row.entry.occurrence_id === "2026-12|reminder:4|lazy")
      ?.primary,
  ).toBe(false);
  expect(entries[0].variant).toBe("main");
});

it("keeps errors visible and retains unknown activity under Show all", async () => {
  const { reminderHistoryRows } = await import("./reminderHistory");
  const rows = reminderHistoryRows(
    [
      {
        occurrence_id: "2027-01|signup|main",
        status: "failed",
        error: "Delivery refused",
      },
      {
        occurrence_id: "2027-01|reminder:1|lazy",
        status: "uncertain",
        reason: "Check the actual post.",
      },
      { message_key: "roster", status: "sent" },
      { action: "applied" },
      {
        action: "new_action",
        text: "A future action's explanation",
        status: "future_status",
      },
    ],
    "2027-01",
  );
  expect(rows.filter((row) => row.primary)).toHaveLength(2);
  expect(rows[0].detail).toEqual({ reason: "Delivery refused" });
  expect(rows[4].detail).toEqual({
    reason: "A future action's explanation · new_action · future_status",
  });
});

it("keeps different reasons, minutes, messages and duplicate audience deliveries separate", async () => {
  const { reminderHistoryRows } = await import("./reminderHistory");
  const main = {
    message_key: "signup",
    variant: "main",
    status: "failed",
    at: "2027-01-01T00:00:00Z",
    reason: "One error",
  };
  const rows = reminderHistoryRows(
    [
      main,
      { ...main },
      { ...main, variant: "lazy", reason: "Another error" },
      { ...main, variant: "lazy", at: "2027-01-01T00:01:00Z" },
      { ...main, variant: "lazy", message_key: "reminder:1" },
    ],
    "2027-01",
  );
  expect(rows).toHaveLength(5);
  expect(rows.every((row) => row.primary)).toBe(true);
});

it("does not repeat the settings event label", async () => {
  const { reminderHistoryRows } = await import("./reminderHistory");
  expect(reminderHistoryRows([{ action: "applied" }])[0]).toMatchObject({
    title: "Settings saved",
    status: "",
    primary: false,
  });
});
