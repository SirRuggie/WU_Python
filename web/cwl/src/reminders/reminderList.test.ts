import { expect, it } from "vitest";
import initial from "../../tests/fixtures/signup-reminders-data.json";
import type { Campaign, Occurrence } from "../reminderCampaign";
import {
  messageTimings,
  timingLabels,
  initialEditorPool,
  reminderRows,
  visibleReminderRows,
} from "./reminderList";
import {
  targetCwlMonth,
  shortReminderTime,
  reminderStatusLabel,
} from "./reminderFormat";
const lookups = {
  channels: {
    items: [{ id: "channel-main" }, { id: "channel-lazy" }],
    loading: false,
    error: "",
  },
  roles: {
    items: [{ id: "role-main" }, { id: "role-lazy" }],
    loading: false,
    error: "",
  },
};
it("keeps one row per message, excludes roster and selects the sole error pool", () => {
  const draft = structuredClone(initial) as Campaign;
  expect(reminderRows(draft, "all", lookups, [], true)).toHaveLength(6);
  expect(initialEditorPool(draft, "signup", "all", lookups)).toBe("main");
  draft.messages.signup.variants.lazy.title = "";
  expect(initialEditorPool(draft, "signup", "all", lookups)).toBe("lazy");
  draft.messages.signup.variants.main.title = "";
  expect(initialEditorPool(draft, "signup", "all", lookups)).toBe("main");
  expect(initialEditorPool(draft, "signup", "lazy", lookups)).toBe("lazy");
});
it("sorts next visible enabled time first, no time last, then natural names", () => {
  const draft = structuredClone(initial) as Campaign;
  draft.messages.signup.label = "Reminder 10";
  draft.messages["reminder:2"].label = "Reminder 9";
  const schedule = [
    {
      id: "future",
      message_id: "reminder:2",
      variant: "lazy",
      run_at: "2090-01-01T00:00:00Z",
    },
  ] as Occurrence[];
  const rows = reminderRows(draft, "all", lookups, schedule, true);
  expect(
    visibleReminderRows(rows, { hasError: false, off: false }, "send_time")[0]
      .id,
  ).toBe("reminder:2");
  const names = visibleReminderRows(
    rows,
    { hasError: false, off: false },
    "name",
  ).map((row) => row.message.label);
  expect(names.indexOf("Reminder 9")).toBeLessThan(
    names.indexOf("Reminder 10"),
  );
  expect(
    reminderRows(draft, "main", lookups, schedule, true).every(
      (row) => !row.next,
    ),
  ).toBe(true);
  expect(
    reminderRows(draft, "all", lookups, schedule, false).every(
      (row) => !row.next,
    ),
  ).toBe(true);
  draft.messages["reminder:2"].variants.lazy.enabled = false;
  expect(
    reminderRows(draft, "all", lookups, schedule, true).every(
      (row) => !row.next,
    ),
  ).toBe(true);
});
it("intersects error and Off filters without mutating or dropping draft messages", () => {
  const draft = structuredClone(initial) as Campaign;
  draft.messages.signup.variants.lazy.enabled = false;
  draft.messages.signup.variants.main.title = "";
  const before = JSON.stringify(draft);
  const rows = reminderRows(draft, "all", lookups, [], true);
  expect(
    visibleReminderRows(rows, { hasError: true, off: true }, "name").map(
      (row) => row.id,
    ),
  ).toEqual(["signup"]);
  expect(JSON.stringify(draft)).toBe(before);
});
it("formats one target month and never exposes raw schedule statuses", () => {
  expect(targetCwlMonth("2026-11")).toBe("December 2026");
  expect(targetCwlMonth("2026-12")).toBe("January 2027");
  expect(targetCwlMonth("2026-13")).toContain("unavailable");
  expect(shortReminderTime("invalid")).toBe("Time unavailable");
  expect(shortReminderTime()).toBe("Not scheduled");
  expect(
    [
      "scheduled",
      "pending",
      "sent",
      "skipped",
      "paused",
      "inactive",
      "uncertain",
      "private-api-status",
    ].map(reminderStatusLabel),
  ).toEqual([
    "Upcoming",
    "Upcoming",
    "Sent",
    "Skipped",
    "Paused",
    "Not scheduled",
    "Check Discord",
    "Check History",
  ]);
});

it("396 uses only real sent receipts, groups equal minutes, and keeps missing receipt Sent", () => {
  const schedule = ["main", "lazy"].map((variant) => ({
    id: `cycle|signup|${variant}`,
    message_id: "signup",
    variant,
    status: "sent",
    run_at: "2026-12-22T06:00:00Z",
  }));
  const history = schedule.map((row, i) => ({
    occurrence_id: row.id,
    status: "sent",
    at: `2026-12-22T14:13:${i ? "20" : "00"}Z`,
  }));
  const timings = messageTimings("signup", "all", schedule, history);
  expect(timings.map((item) => item.at)).toEqual(
    history.map((item) => item.at),
  );
  expect(timingLabels(timings, false)).toHaveLength(1);
  expect(
    timingLabels(messageTimings("signup", "all", schedule, []), false),
  ).toEqual(["Sent"]);
  expect(
    timingLabels(messageTimings("signup", "main", schedule, history), false),
  ).toHaveLength(1);
  const mixed = messageTimings(
    "signup",
    "all",
    [schedule[0], { ...schedule[1], status: "skipped" }],
    history,
  );
  expect(timingLabels(mixed, false)[0]).toMatch(/^Main: Sent/);
  expect(timingLabels(mixed, false)[1]).toBe("Lazy: Skipped");
});
it.each([
  "held",
  "failed",
  "skipped",
  "uncertain",
  "waiting_state",
  "waiting_member",
  "paused",
])("396 keeps %s as an occurrence rather than unused or sent", (status) => {
  const draft = structuredClone(initial) as Campaign;
  const schedule = [
    {
      id: "one",
      message_id: "signup",
      variant: "main",
      status,
      run_at: "2090-01-01T00:00:00Z",
    },
  ];
  const row = reminderRows(draft, "main", lookups, schedule, true)[0];
  expect(row.unused).toBe(false);
  expect(row.sent).toBe(false);
  expect(row.next).toBeUndefined();
  expect(row.timings[0].text).not.toBe("Sent");
});
it("396 sorts sent oldest before upcoming and unused, preserving Name and dirty rows", () => {
  const draft = structuredClone(initial) as Campaign;
  const schedule = [
    {
      id: "signup",
      message_id: "signup",
      variant: "main",
      status: "sent",
      run_at: "2026-12-22T06:00:00Z",
    },
    {
      id: "later",
      message_id: "reminder:2",
      variant: "main",
      status: "pending",
      run_at: "2090-01-02T00:00:00Z",
    },
  ];
  const rows = reminderRows(
    draft,
    "main",
    lookups,
    schedule,
    true,
    [],
    structuredClone(draft),
  );
  const ordered = visibleReminderRows(
    rows,
    { hasError: false, off: false },
    "send_time",
  );
  expect(ordered.slice(0, 2).map((row) => row.id)).toEqual([
    "signup",
    "reminder:2",
  ]);
  expect(ordered[0].timings[0].text).toBe("Sent");
  expect(ordered.slice(2).every((row) => row.unused)).toBe(true);
  const saved = structuredClone(draft);
  draft.messages["reminder:1"].label = "Edited";
  expect(
    reminderRows(draft, "all", lookups, [], false, [], saved).find(
      (row) => row.id === "reminder:1",
    )?.unsaved,
  ).toBe(true);
});

it("396 marks only the eligible next minute when Main and Lazy have different times", () => {
  const timings = messageTimings(
    "signup",
    "all",
    [
      {
        id: "main",
        message_id: "signup",
        variant: "main",
        status: "scheduled",
        run_at: "2090-01-01T14:00:00Z",
      },
      {
        id: "lazy",
        message_id: "signup",
        variant: "lazy",
        status: "scheduled",
        run_at: "2090-01-01T15:00:00Z",
      },
    ],
    [],
  );
  const labels = timingLabels(timings, "2090-01-01T14:00:00Z");
  expect(labels[0]).toMatch(/^Main: Next:/);
  expect(labels[1]).toMatch(/^Lazy:/);
  expect(labels[1]).not.toContain("Next:");
  const equal = [
    { ...timings[0] },
    { ...timings[1], at: "2090-01-01T14:00:30Z", text: timings[0].text },
  ];
  expect(timingLabels(equal, "2090-01-01T14:00:00Z")).toHaveLength(1);
  expect(timingLabels(equal, "2090-01-01T14:00:00Z")[0]).toMatch(/^Next:/);
});
it("396 sorts mixed sent/upcoming by the upcoming occurrence rather than its past send", () => {
  const draft = structuredClone(initial) as Campaign;
  const schedule: Occurrence[] = [
    {
      id: "sent",
      message_id: "signup",
      variant: "main",
      status: "sent",
      run_at: "2026-12-22T06:00:00Z",
    },
    {
      id: "tomorrow",
      message_id: "signup",
      variant: "lazy",
      status: "scheduled",
      run_at: "2090-01-02T15:00:00Z",
    },
    {
      id: "today",
      message_id: "reminder:2",
      variant: "main",
      status: "scheduled",
      run_at: "2090-01-01T15:00:00Z",
    },
  ];
  const rows = reminderRows(draft, "all", lookups, schedule, true, [
    { occurrence_id: "sent", status: "sent", at: "2026-12-22T14:13:00Z" },
  ]);
  expect(
    visibleReminderRows(rows, { hasError: false, off: false }, "send_time")
      .slice(0, 2)
      .map((row) => row.id),
  ).toEqual(["reminder:2", "signup"]);
  expect(rows.find((row) => row.id === "signup")?.orderTime).toBe(
    Date.parse("2090-01-02T15:00:00Z"),
  );
});
