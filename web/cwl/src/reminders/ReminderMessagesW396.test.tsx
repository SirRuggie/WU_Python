// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import initial from "../../tests/fixtures/signup-reminders-data.json";
import type { Campaign, Occurrence } from "../reminderCampaign";
import ReminderMessagesTab from "./ReminderMessagesTab";
import ReminderSchedulePanel from "./ReminderSchedulePanel";
import { messageTimings, reminderRows } from "./reminderList";
import { reminderStatusLabel, shortReminderTime } from "./reminderFormat";
const layout = vi.hoisted(() => ({ compact: true }));
vi.mock("../useCompactPreview", () => ({ default: () => layout.compact }));
vi.mock("./ReminderMessageEditor", () => ({
  default: ({ messageId }: { messageId: string }) => (
    <p data-editor={messageId}>Editor fixture</p>
  ),
}));
const channels = {
  items: [
    { id: "channel-main", name: "Main", type: 0 },
    { id: "channel-lazy", name: "Lazy", type: 0 },
  ],
  loading: false,
  error: "",
  retry: () => {},
};
const roles = {
  items: [
    { id: "role-main", name: "Main" },
    { id: "role-lazy", name: "Lazy" },
  ],
  loading: false,
  error: "",
  retry: () => {},
};
const lookups = { channels, roles };
it.each([
  ["scheduled", "Upcoming"],
  ["sent", "Sent"],
  ["uncertain", "Check Discord"],
  ["skipped", "Skipped"],
  ["held", "Held: signups closed"],
  ["waiting_state", "Waiting: season status unavailable"],
  ["waiting_member", "Waiting: member month"],
  ["failed", "Failed"],
  ["paused", "Paused"],
  ["inactive", "Not scheduled"],
  ["manual", "Not scheduled"],
  ["elapsed", "No send recorded"],
  ["unknown", "Check History"],
])(
  "W1 status %s has the same label in list and schedule panel",
  (status, expected) => {
    const draft = structuredClone(initial) as Campaign;
    const schedule: Occurrence[] = [
      {
        id: "event",
        message_id: "signup",
        variant: "main",
        run_at: status === "manual" ? null : "2090-01-01T12:00:00Z",
        status,
      },
    ];
    const label = reminderStatusLabel(status);
    expect(label).toBe(expected);
    const timing = messageTimings("signup", "main", schedule, [])[0];
    expect(timing.text).toBe(
      status === "scheduled" ? shortReminderTime(schedule[0].run_at) : label,
    );
    const panel = renderToStaticMarkup(
      <ReminderSchedulePanel
        draft={draft}
        preview={null}
        schedule={schedule}
        sentOccurrences={[]}
        skipped={[]}
        timeZone="UTC"
      />,
    );
    expect(panel).toContain(label);
    const row = reminderRows(
      draft,
      "main",
      lookups,
      schedule,
      true,
      [],
      draft,
    ).find((row) => row.id === "signup")!;
    expect(row.unused).toBe(status === "manual");
  },
);
async function mount(
  draft: Campaign,
  saved: Campaign,
  schedule: Occurrence[],
  activated = true,
) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () =>
    root.render(
      <ReminderMessagesTab
        draft={draft}
        saved={saved}
        schedule={schedule}
        activated={activated}
        seasonId="42"
        active
        busy={false}
        disabled={false}
        channelLookup={channels}
        roleLookup={roles}
        edit={() => {}}
      />,
    ),
  );
  return {
    host,
    cleanup: async () => {
      await act(async () => root.unmount());
      host.remove();
    },
  };
}
it.each([1, 2])(
  "W4 labels %s unused message rows with correct grammar",
  async (count) => {
    const draft = structuredClone(initial) as Campaign;
    const ids = Object.keys(draft.messages)
      .filter((id) => id !== "roster")
      .slice(0, count);
    draft.messages = Object.fromEntries(
      ids.map((id) => [id, draft.messages[id]]),
    );
    const { host, cleanup } = await mount(draft, draft, []);
    try {
      expect(host.querySelector("summary")?.textContent).toBe(
        `${count} ${count === 1 ? "message" : "messages"} not used`,
      );
    } finally {
      await cleanup();
    }
  },
);
it.each(["plan", "text", "settings", "time"])(
  "W5 %s edits affect only their own message grouping",
  (change) => {
    const saved = structuredClone(initial) as Campaign,
      draft = structuredClone(saved);
    if (change === "plan")
      draft.reminder_sequence.count = (draft.reminder_sequence.count || 0) + 1;
    if (change === "text")
      draft.messages.signup.variants.main.body += " edited";
    if (change === "settings")
      draft.messages.signup.variants.lazy.enabled = false;
    if (change === "time") draft.messages.signup.schedule.hour = 3;
    const rows = reminderRows(draft, "all", lookups, [], true, [], saved);
    expect(rows.filter((row) => row.unsaved).map((row) => row.id)).toEqual(
      change === "plan" ? [] : ["signup"],
    );
  },
);
it.each(["button", "browser"])(
  "W2 %s return opens selected unused group and focuses its row",
  async (way) => {
    history.replaceState({}, "", "/cwl/reminders/signup?season=42");
    const draft = structuredClone(initial) as Campaign;
    const ids = ["signup", "reminder:1"];
    draft.messages = Object.fromEntries(
      ids.map((id) => [id, draft.messages[id]]),
    );
    const schedule: Occurrence[] = [
      {
        id: "next",
        message_id: "signup",
        variant: "main",
        status: "scheduled",
        run_at: "2090-01-01T12:00:00Z",
      },
    ];
    const { host, cleanup } = await mount(draft, draft, schedule);
    try {
      await act(async () =>
        host
          .querySelector<HTMLButtonElement>('[data-reminder-message="signup"]')!
          .click(),
      );
      await act(async () =>
        [...host.querySelectorAll("button")]
          .find((b) => b.textContent === "Next")!
          .click(),
      );
      if (way === "button")
        await act(async () =>
          [...host.querySelectorAll("button")]
            .find((b) => b.textContent === "Back to messages")!
            .click(),
        );
      else
        await act(async () => {
          history.back();
          await new Promise((r) => setTimeout(r, 50));
        });
      await act(async () => new Promise((r) => setTimeout(r, 30)));
      expect(host.querySelector("details")?.open).toBe(true);
      expect(document.activeElement).toBe(
        host.querySelector('[data-reminder-message="reminder:1"]'),
      );
    } finally {
      await cleanup();
    }
  },
);
it.each(["off", "error", "both"])(
  "W3 %s filters never promote a later row to Next",
  async (filter) => {
    const draft = structuredClone(initial) as Campaign;
    draft.messages["reminder:1"].variants.lazy.enabled = false;
    draft.messages["reminder:1"].variants.main.title = "";
    const schedule: Occurrence[] = [
      {
        id: "first",
        message_id: "signup",
        variant: "main",
        status: "scheduled",
        run_at: "2090-01-01T12:00:00Z",
      },
      {
        id: "later",
        message_id: "reminder:1",
        variant: "main",
        status: "scheduled",
        run_at: "2090-01-02T12:00:00Z",
      },
    ];
    const { host, cleanup } = await mount(draft, draft, schedule);
    try {
      await act(async () =>
        host
          .querySelector<HTMLButtonElement>('button[aria-label^="Filters"]')!
          .click(),
      );
      for (const label of filter === "both"
        ? ["Off", "Has error"]
        : [filter === "off" ? "Off" : "Has error"]) {
        await act(async () =>
          [...document.querySelectorAll("label")]
            .find((node) => node.textContent?.trim() === label)!
            .querySelector<HTMLInputElement>("input")!
            .click(),
        );
      }
      expect(
        host.querySelector(".reminder-message-list")?.textContent,
      ).not.toContain("Next:");
    } finally {
      await cleanup();
    }
  },
);

it.each([false, true])(
  "W3 desktop filtering keeps a visible default and preserves an explicit selection=%s",
  async (explicit) => {
    layout.compact = false;
    const draft = structuredClone(initial) as Campaign;
    draft.messages["reminder:1"].variants.lazy.enabled = false;
    const schedule: Occurrence[] = [
      {
        id: "first",
        message_id: "signup",
        variant: "main",
        status: "scheduled",
        run_at: "2090-01-01T12:00:00Z",
      },
      {
        id: "later",
        message_id: "reminder:1",
        variant: "main",
        status: "scheduled",
        run_at: "2090-01-02T12:00:00Z",
      },
    ];
    const { host, cleanup } = await mount(draft, draft, schedule);
    try {
      expect(
        host.querySelector("[data-editor]")?.getAttribute("data-editor"),
      ).toBe("signup");
      if (explicit)
        await act(async () =>
          host
            .querySelector<HTMLButtonElement>(
              '[data-reminder-message="signup"]',
            )!
            .click(),
        );
      await act(async () =>
        host
          .querySelector<HTMLButtonElement>('button[aria-label^="Filters"]')!
          .click(),
      );
      await act(async () =>
        [...document.querySelectorAll("label")]
          .find((node) => node.textContent?.trim() === "Off")!
          .querySelector<HTMLInputElement>("input")!
          .click(),
      );
      expect(host.querySelector('[data-reminder-message="signup"]')).toBeNull();
      expect(
        host.querySelector('[data-reminder-message="reminder:1"]'),
      ).not.toBeNull();
      expect(
        host.querySelector("[data-editor]")?.getAttribute("data-editor"),
      ).toBe(explicit ? "signup" : "reminder:1");
      expect(
        host.querySelector(".reminder-message-list")?.textContent,
      ).not.toContain("Next:");
    } finally {
      await cleanup();
      layout.compact = true;
    }
  },
);

it("X1 inactive campaign keeps timed rows visible, groups manual and untimed, and selects the first visible desktop row", async () => {
  layout.compact = false;
  const draft = structuredClone(initial) as Campaign;
  const ids = ["signup", "reminder:1", "reminder:2", "reminder:3"];
  draft.messages = Object.fromEntries(
    ids.map((id) => [id, draft.messages[id]]),
  );
  const schedule: Occurrence[] = [
    {
      id: "later",
      message_id: "signup",
      variant: "main",
      status: "scheduled",
      run_at: "2090-01-02T12:00:00Z",
    },
    {
      id: "first",
      message_id: "reminder:1",
      variant: "main",
      status: "scheduled",
      run_at: "2090-01-01T12:00:00Z",
    },
    {
      id: "manual",
      message_id: "reminder:2",
      variant: "main",
      status: "manual",
      run_at: null,
    },
  ];
  const { host, cleanup } = await mount(draft, draft, schedule, false);
  try {
    const rows = [
      ...host.querySelectorAll<HTMLButtonElement>("[data-reminder-message]"),
    ];
    expect(
      rows
        .filter((row) => !row.closest("details"))
        .map((row) => row.dataset.reminderMessage),
    ).toEqual(["reminder:1", "signup"]);
    for (const row of rows.filter((row) => !row.closest("details")))
      expect(row.textContent).toContain("Not scheduled");
    const group = host.querySelector("details")!;
    expect(group.open).toBe(false);
    expect(group.querySelector("summary")?.textContent).toBe(
      "2 messages not used",
    );
    expect(
      [...group.querySelectorAll<HTMLElement>("[data-reminder-message]")]
        .map((row) => row.dataset.reminderMessage)
        .sort(),
    ).toEqual(["reminder:2", "reminder:3"]);
    expect(
      host.querySelector("[data-editor]")?.getAttribute("data-editor"),
    ).toBe("reminder:1");
  } finally {
    await cleanup();
    layout.compact = true;
  }
});
