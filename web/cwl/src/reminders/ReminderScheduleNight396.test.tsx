// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ReminderSchedulePanel from "./ReminderSchedulePanel";
import ReminderScheduleTab from "./ReminderScheduleTab";
import type { Campaign, Occurrence } from "../reminderCampaign";
import initial from "../../tests/fixtures/signup-reminders-data.json";

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-12-29T12:00:00Z"));
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
const schedule: Occurrence[] = [
  {
    id: "planned",
    message_id: "reminder:1",
    variant: "main",
    run_at: "2027-01-02T09:00:00Z",
    status: "pending",
  },
  {
    id: "sent",
    message_id: "signup",
    variant: "main",
    run_at: "2027-01-02T09:00:00Z",
    status: "sent",
  },
  {
    id: "legacy-sent",
    message_id: "reminder:2",
    variant: "lazy",
    run_at: "2027-01-02T09:00:00Z",
  },
  ...["failed", "uncertain", "elapsed"].map((status) => ({
    id: status,
    message_id: "reminder:4",
    variant: "main",
    run_at: "2027-01-02T09:00:00Z",
    status,
  })),
  {
    id: "past-4am",
    message_id: "reminder:4",
    variant: "main",
    run_at: "2026-12-28T09:00:00Z",
    status: "scheduled",
  },
  {
    id: "daytime",
    message_id: "reminder:3",
    variant: "main",
    run_at: "2027-01-02T12:00:00Z",
    status: "pending",
  },
];
const campaign = () => structuredClone(initial) as Campaign;

it("adds a descriptive night icon only to pending sends in the schedule and preview", async () => {
  const draft = campaign();
  const before = JSON.stringify(draft);
  await act(async () =>
    root.render(
      <ReminderSchedulePanel
        draft={draft}
        preview={null}
        schedule={schedule}
        sentOccurrences={["legacy-sent"]}
        skipped={[]}
        timeZone="Pacific/Auckland"
      />,
    ),
  );
  expect(host.querySelectorAll(".reminder-night-notice")).toHaveLength(1);
  expect(host.querySelector(".reminder-night-notice")?.textContent).toBe(
    "4:00 AM ET · night in the US",
  );
  expect(
    host
      .querySelector(".reminder-night-notice svg")
      ?.getAttribute("aria-hidden"),
  ).toBe("true");
  expect(JSON.stringify(draft)).toBe(before);
  expect(
    host.querySelector(".reminder-schedule-panel")?.hasAttribute("open"),
  ).toBe(false);
  await act(async () =>
    root.render(
      <ReminderSchedulePanel
        draft={draft}
        preview={{} as never}
        schedule={schedule}
        sentOccurrences={["legacy-sent"]}
        skipped={[]}
      />,
    ),
  );
  expect(host.querySelectorAll(".reminder-night-notice")).toHaveLength(1);
  expect(
    host.querySelector(".reminder-schedule-panel")?.hasAttribute("open"),
  ).toBe(true);
});

it("shows ET annotations in Schedule without editing any planned or saved time", async () => {
  const draft = campaign();
  const edit = vi.fn();
  const original = JSON.stringify(schedule);
  await act(async () =>
    root.render(
      <ReminderScheduleTab
        draft={draft}
        cycle="2027-01"
        signupOpen
        disabled={false}
        edit={edit}
        schedule={schedule}
        sentOccurrences={["legacy-sent"]}
        onInvalidChange={() => {}}
      />,
    ),
  );
  expect(host.querySelectorAll(".reminder-night-notice")).toHaveLength(1);
  expect(host.querySelector(".reminder-night-summary")?.textContent).toContain(
    "Main",
  );
  expect(edit).not.toHaveBeenCalled();
  expect(JSON.stringify(schedule)).toBe(original);
});

it("omits night markers from elapsed and refused results in both schedule surfaces", async () => {
  const draft = campaign();
  const pastOrFailed = schedule.filter((item) =>
    ["failed", "uncertain", "elapsed", "past-4am"].includes(item.id),
  );
  await act(async () =>
    root.render(
      <ReminderSchedulePanel
        draft={draft}
        preview={null}
        schedule={pastOrFailed}
        sentOccurrences={[]}
        skipped={[]}
      />,
    ),
  );
  expect(host.querySelectorAll(".reminder-night-notice")).toHaveLength(0);
  await act(async () =>
    root.render(
      <ReminderScheduleTab
        draft={draft}
        cycle="2027-01"
        signupOpen
        disabled={false}
        edit={vi.fn()}
        schedule={pastOrFailed}
        onInvalidChange={() => {}}
      />,
    ),
  );
  expect(host.querySelectorAll(".reminder-night-notice")).toHaveLength(0);
});

it.each([
  {
    name: "the same send instant",
    secondTime: "2027-01-02T04:00:00-05:00",
    secondMessage: "reminder:1",
    sent: [],
    skipped: [],
    count: 1,
    joined: true,
  },
  {
    name: "different send times",
    secondTime: "2027-01-02T10:00:00Z",
    secondMessage: "reminder:1",
    sent: [],
    skipped: [],
    count: 2,
    joined: false,
  },
  {
    name: "different messages",
    secondTime: "2027-01-02T09:00:00Z",
    secondMessage: "reminder:2",
    sent: [],
    skipped: [],
    count: 2,
    joined: false,
  },
  {
    name: "an already sent Lazy occurrence",
    secondTime: "2027-01-02T09:00:00Z",
    secondMessage: "reminder:1",
    sent: ["lazy-pair"],
    skipped: [],
    count: 1,
    joined: false,
  },
  {
    name: "a skipped Lazy occurrence",
    secondTime: "2027-01-02T09:00:00Z",
    secondMessage: "reminder:1",
    sent: [],
    skipped: ["lazy-pair"],
    count: 1,
    joined: false,
  },
])(
  "groups only eligible Main and Lazy night notices: $name",
  async ({ secondTime, secondMessage, sent, skipped, count, joined }) => {
    const pair: Occurrence[] = [
      schedule[0],
      {
        ...schedule[0],
        id: "lazy-pair",
        variant: "lazy",
        message_id: secondMessage,
        run_at: secondTime,
      },
    ];
    const original = JSON.stringify(pair);
    const edit = vi.fn();
    await act(async () =>
      root.render(
        <ReminderScheduleTab
          draft={campaign()}
          cycle="2027-01"
          signupOpen
          disabled={false}
          edit={edit}
          schedule={pair}
          sentOccurrences={sent}
          skipped={skipped}
          onInvalidChange={() => {}}
        />,
      ),
    );
    const summary = host.querySelector(".reminder-night-summary")!;
    expect(summary.children).toHaveLength(count);
    expect(summary.querySelectorAll(".reminder-night-notice")).toHaveLength(
      count,
    );
    expect(summary.textContent?.includes("Main and Lazy")).toBe(joined);
    expect(edit).not.toHaveBeenCalled();
    expect(JSON.stringify(pair)).toBe(original);
    if (joined) {
      await act(async () =>
        root.render(
          <ReminderSchedulePanel
            draft={campaign()}
            preview={{} as never}
            schedule={pair}
            sentOccurrences={[]}
            skipped={[]}
          />,
        ),
      );
      expect(host.querySelectorAll(".reminder-night-notice")).toHaveLength(2);
      expect(host.textContent).toContain("Main");
      expect(host.textContent).toContain("Lazy");
    }
  },
);
