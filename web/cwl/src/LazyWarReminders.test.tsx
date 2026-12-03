// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import LazyWarReminders, { type LazyReminderData } from "./LazyWarReminders";
import { api, ApiError } from "./api";
vi.mock("./api", () => ({
  api: vi.fn(),
  ApiError: class extends Error {
    constructor(
      message: string,
      public status: number,
    ) {
      super(message);
    }
  },
}));
const fixture = (): LazyReminderData => ({
  settings: {
    enabled: false,
    channel_id: "123",
    minutes: [240, 60],
    war_started: false,
  },
  revision: "one",
  updated_at: null,
  updated_by_name: null,
  season: { id: 5, label: "December 2026", cycle: "2026-12" },
  season_error: null,
  clans: [
    {
      tag: "#AAA",
      name: "Own clan",
      own_reminders: true,
      health: "off",
      detail: "Uses its own war reminders.",
      checked_at: null,
      war_end: null,
      latest: null,
    },
    {
      tag: "#BBB",
      name: "Healthy clan",
      own_reminders: false,
      health: "ok",
      detail: "Tracking battle day",
      checked_at: null,
      war_end: null,
      latest: null,
    },
    {
      tag: "#CCC",
      name: "Problem clan",
      own_reminders: false,
      health: "attention",
      detail: "Check channel permissions.",
      checked_at: null,
      war_end: null,
      latest: null,
    },
  ],
  history: [],
});
let host: HTMLDivElement,
  root: ReturnType<typeof createRoot>,
  value: LazyReminderData;
function button(text: string) {
  return [...document.querySelectorAll("button")].find(
    (b) => b.textContent?.trim() === text,
  )!;
}
async function click(text: string) {
  await act(async () => button(text).click());
}
async function render(disabled = false) {
  await act(async () => root.render(<LazyWarReminders disabled={disabled} />));
}
async function change(label: string, next: string) {
  const select = [...host.querySelectorAll("label")]
    .find((row) => row.textContent?.startsWith(label))!
    .querySelector("select")!;
  await act(async () => {
    select.value = next;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  value = fixture();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.spyOn(HTMLDialogElement.prototype, "showModal").mockImplementation(
    function (this: HTMLDialogElement) {
      this.open = true;
    },
  );
  vi.spyOn(HTMLDialogElement.prototype, "close").mockImplementation(function (
    this: HTMLDialogElement,
  ) {
    this.open = false;
  });
  vi.mocked(api)
    .mockReset()
    .mockImplementation(async (path, method = "GET", body) => {
      if (path === "/announcement-channels")
        return {
          channels: [{ id: "123", name: "lazy-war-room", type: 0 }],
        } as never;
      if (path.endsWith("/preview")) return { messages: [] } as never;
      if (method === "PUT") {
        value = {
          ...value,
          settings: (body as { settings: LazyReminderData["settings"] })
            .settings,
          revision: "two",
        };
      }
      return structuredClone(value) as never;
    });
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.useRealTimers();
});
it("reuses the schedule without audience and sorts attention first", async () => {
  await render();
  expect(host.textContent).not.toContain("Who to remind");
  expect(button("Save reminders").disabled).toBe(true);
  expect(host.querySelector(".overview-row-name")?.textContent).toBe(
    "Problem clan",
  );
  const own = host.querySelector(
    'a[aria-label="Open War reminders for Own clan"]',
  );
  expect(own?.getAttribute("href")).toBe("/clans/%23AAA/war-reminders");
  expect(host.textContent).toContain("Uses its own war reminders");
  expect(
    vi.mocked(api).mock.calls.some(([path]) => path.endsWith("/preview")),
  ).toBe(false);
});
it("asks before refreshing a draft and discards only after confirmation", async () => {
  await render();
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 4h reminder"]',
      )!
      .click(),
  );
  expect(button("Save reminders").disabled).toBe(false);
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('button[aria-label="Refresh"]')!
      .click(),
  );
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Discard unsaved war reminder changes?",
  );
  await click("Discard");
  expect(button("Save reminders").disabled).toBe(true);
});
it("keeps settings drafts and row focus across automatic reads", async () => {
  vi.useFakeTimers();
  await render();
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 4h reminder"]',
      )!
      .click(),
  );
  const link = host.querySelector<HTMLAnchorElement>(
    'a[aria-label="Open War reminders for Own clan"]',
  )!;
  link.focus();
  value.clans[1].detail = "Updated battle day";
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(host.textContent).toContain("Updated battle day");
  expect(document.activeElement).toBe(link);
  expect(button("Save reminders").disabled).toBe(false);
});
it("keeps the last rows on season error and clears them after denied access", async () => {
  vi.useFakeTimers();
  await render();
  value = {
    ...value,
    clans: [],
    season: null,
    season_error: "Season snapshot unavailable.",
  };
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(host.textContent).toContain("Showing the last loaded list.");
  expect(host.textContent).toContain("Healthy clan");
  expect(
    host.querySelector('[aria-label="Lazy reminder schedule"]'),
  ).not.toBeNull();
  vi.mocked(api).mockRejectedValue(new ApiError("Access denied", 403));
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(host.textContent).not.toContain("Healthy clan");
});
it("renders empty and initial loading states", async () => {
  value.clans = [];
  await render();
  expect(host.textContent).toContain("No Lazy clans this season");
});
it("blocks writes with a reason for read-only access", async () => {
  await render(true);
  expect(host.textContent).toContain("Read only.");
  expect(
    host.querySelector<HTMLButtonElement>('[role="switch"]')?.disabled,
  ).toBe(true);
  expect(button("Save reminders").disabled).toBe(true);
});
it("rolls the immediate switch back on failure and retains a draft on conflict", async () => {
  await render();
  vi.mocked(api).mockRejectedValue(
    new ApiError("Lazy CWL reminders changed. Refresh to see the latest.", 409),
  );
  await act(async () =>
    host.querySelector<HTMLButtonElement>('[role="switch"]')!.click(),
  );
  expect(host.querySelector<HTMLInputElement>('[role="switch"]')?.checked).toBe(
    false,
  );
  expect(host.textContent).toContain("Lazy CWL reminders changed.");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 4h reminder"]',
      )!
      .click(),
  );
  await click("Save reminders");
  expect(button("Save reminders").disabled).toBe(false);
});
it("uses the selected sample clan and never loads previews while closed", async () => {
  vi.useFakeTimers();
  await render();
  await act(async () => {
    const details = [...host.querySelectorAll("details")].find((d) =>
      d.querySelector("summary")?.textContent?.startsWith("Test & history"),
    )!;
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  await act(async () => vi.advanceTimersByTimeAsync(300));
  let preview = vi
    .mocked(api)
    .mock.calls.filter(([path]) => path.endsWith("/preview"))
    .at(-1)!;
  expect(preview[2]).toMatchObject({ clan_tag: "#BBB", mine: false });
  await change("Sample clan", "#CCC");
  await act(async () => vi.advanceTimersByTimeAsync(300));
  preview = vi
    .mocked(api)
    .mock.calls.filter(([path]) => path.endsWith("/preview"))
    .at(-1)!;
  expect(preview[2]).toMatchObject({ clan_tag: "#CCC" });
});
it("announces loading until the first read completes", async () => {
  let finish!: (data: LazyReminderData) => void;
  vi.mocked(api).mockImplementation((path) =>
    path === "/announcement-channels"
      ? Promise.resolve({ channels: [] } as never)
      : new Promise((resolve) => {
          finish = resolve as never;
        }),
  );
  await render();
  expect(host.textContent).toContain("Loading Lazy clans…");
  await act(async () => finish(fixture()));
  expect(host.textContent).not.toContain("Loading Lazy clans…");
});
it("discards a background response that resolves after a save begins", async () => {
  vi.useFakeTimers();
  await render();
  let finishRead!: (data: LazyReminderData) => void;
  let finishSave!: (data: LazyReminderData) => void;
  vi.mocked(api).mockImplementation(
    (_path, method = "GET") =>
      new Promise((resolve) => {
        if (method === "PUT") finishSave = resolve as never;
        else finishRead = resolve as never;
      }),
  );
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 4h reminder"]',
      )!
      .click(),
  );
  await act(async () => button("Save reminders").click());
  const saved = fixture();
  saved.settings.minutes = [60];
  saved.clans[1].detail = "Saved current status";
  await act(async () => finishSave(saved));
  const old = fixture();
  old.clans[1].detail = "Stale background status";
  await act(async () => finishRead(old));
  expect(host.textContent).toContain("Saved current status");
  expect(host.textContent).not.toContain("Stale background status");
  expect(button("Save reminders").disabled).toBe(true);
});
it("keeps focus on the same clan control when attention sorting moves its row", async () => {
  vi.useFakeTimers();
  await render();
  const link = host.querySelector<HTMLAnchorElement>(
    'a[aria-label="Open War reminders for Own clan"]',
  )!;
  link.focus();
  value.clans[1].health = "attention";
  value.clans[1].detail = "New issue";
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(document.activeElement).toBe(link);
  expect(
    [...host.querySelectorAll(".overview-row-name")].map(
      (row) => row.textContent,
    ),
  ).toEqual(["Healthy clan", "Problem clan", "Own clan"]);
  const refresh = host.querySelector<HTMLButtonElement>(
    'button[aria-label="Refresh"]',
  )!;
  refresh.focus();
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(document.activeElement).toBe(refresh);
});
