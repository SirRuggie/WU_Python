// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import LazyWarReminders, { type LazyReminderData } from "./LazyWarReminders";
import { api, ApiError } from "./api";
import { formatDateTime } from "./format";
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
  expect(button("Save reminders").getAttribute("aria-disabled")).toBe("true");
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
  expect(button("Save reminders").getAttribute("aria-disabled")).toBe("true");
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
  expect(button("Save reminders").getAttribute("aria-disabled")).toBe("true");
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

it("adopts remote settings and their revision during a clean automatic refresh", async () => {
  vi.useFakeTimers();
  await render();
  value = {
    ...value,
    revision: "remote-two",
    settings: { ...value.settings, minutes: [120], war_started: true },
  };
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(
    host.querySelector('button[aria-label="Remove 2h reminder"]'),
  ).not.toBeNull();
  expect(
    host.querySelector('button[aria-label="Remove 4h reminder"]'),
  ).toBeNull();
  expect(button("Save reminders").getAttribute("aria-disabled")).toBe("true");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 2h reminder"]',
      )!
      .click(),
  );
  await click("Save reminders");
  const save = vi.mocked(api).mock.calls.find(([, method]) => method === "PUT");
  expect(save?.[2]).toMatchObject({
    revision: "remote-two",
    settings: { minutes: [], war_started: true },
  });
});

it("keeps dirty settings on remote change and loads the latest only on request", async () => {
  vi.useFakeTimers();
  await render();
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 4h reminder"]',
      )!
      .click(),
  );
  value = {
    ...value,
    revision: "remote-two",
    settings: { ...value.settings, minutes: [120], war_started: true },
  };
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(
    host.querySelector('button[aria-label="Remove 1h reminder"]'),
  ).not.toBeNull();
  expect(
    host.querySelector('button[aria-label="Remove 2h reminder"]'),
  ).toBeNull();
  expect(host.textContent).toContain("Settings changed by other staff");
  expect(vi.mocked(api).mock.calls.some(([, method]) => method === "PUT")).toBe(
    false,
  );
  await click("Load latest");
  expect(
    host.querySelector('button[aria-label="Remove 2h reminder"]'),
  ).not.toBeNull();
  expect(
    host.querySelector('button[aria-label="Remove 1h reminder"]'),
  ).toBeNull();
  expect(host.textContent).not.toContain("Settings changed by other staff");
  expect(button("Save reminders").getAttribute("aria-disabled")).toBe("true");
});

it("never submits an old dirty draft with a newer remote revision", async () => {
  vi.useFakeTimers();
  await render();
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 4h reminder"]',
      )!
      .click(),
  );
  value = {
    ...value,
    revision: "remote-two",
    settings: { ...value.settings, minutes: [120] },
  };
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  const writes: unknown[] = [];
  vi.mocked(api).mockImplementation(async (_path, method = "GET", body) => {
    if (method === "PUT") {
      writes.push(body);
      throw new ApiError("Settings changed by other staff. Load latest.", 409);
    }
    return structuredClone(value) as never;
  });
  await click("Save reminders");
  expect(writes.length).toBeLessThanOrEqual(1);
  for (const request of writes) {
    expect(request).toMatchObject({
      revision: "one",
      settings: { minutes: [60] },
    });
  }
  expect(
    host.querySelector('button[aria-label="Remove 1h reminder"]'),
  ).not.toBeNull();
  expect(host.textContent).toContain("Settings changed by other staff");
});

it.each(["success", "failure"])(
  "keeps Save focus and announces the %s after one pending request",
  async (outcome) => {
    await render();
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          'button[aria-label="Remove 4h reminder"]',
        )!
        .click(),
    );
    let finish!: (data: LazyReminderData) => void;
    let fail!: (cause: Error) => void;
    vi.mocked(api).mockImplementation(
      () =>
        new Promise((resolve, reject) => {
          finish = resolve as never;
          fail = reject;
        }),
    );
    const save = button("Save reminders");
    save.focus();
    await act(async () => {
      save.click();
      save.click();
    });
    expect(
      vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
    ).toHaveLength(1);
    expect(save.disabled).toBe(false);
    expect(save.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(save);
    await act(async () => {
      if (outcome === "failure")
        fail(new ApiError("Save failed. Try again.", 503));
      else {
        const saved = fixture();
        saved.settings.minutes = [60];
        saved.revision = "two";
        finish(saved);
      }
    });
    expect(document.activeElement).toBe(save);
    const statuses = [...host.querySelectorAll('[role="status"]')]
      .map((row) => row.textContent)
      .join(" ");
    expect(statuses).toMatch(outcome === "success" ? /saved/i : /Save failed/);
  },
);

it.each([0, 1, 2])(
  "shows the actionable attention count for %i problem clans",
  async (count) => {
    value.clans = value.clans.filter((clan) => !clan.own_reminders);
    value.clans.forEach((clan, index) => {
      clan.health = index < count ? "attention" : "ok";
    });
    await render();
    const label =
      count === 1 ? "1 clan needs attention" : `${count} clans need attention`;
    const action = [
      ...host.querySelectorAll<HTMLAnchorElement | HTMLButtonElement>(
        "a, button",
      ),
    ].find((element) => element.textContent?.trim() === label);
    if (count === 0) {
      expect(host.textContent).not.toMatch(/\d+ clans? need(?:s)? attention/);
      return;
    }
    expect(action).toBeDefined();
    const first = host.querySelector<HTMLElement>("[data-lazy-clan]")!;
    expect(first.dataset.lazyClan).toBe(value.clans[0].tag);
    const scrolls: HTMLElement[] = [];
    const original = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = function () {
      scrolls.push(this);
    };
    try {
      await act(async () => action!.click());
      const hashTarget =
        action instanceof HTMLAnchorElement
          ? document.getElementById(action.hash.slice(1))
          : null;
      expect(
        first === document.activeElement ||
          first.contains(document.activeElement) ||
          first === hashTarget ||
          first.contains(hashTarget) ||
          scrolls.some(
            (element) => element === first || first.contains(element),
          ),
      ).toBe(true);
    } finally {
      HTMLElement.prototype.scrollIntoView = original;
    }
  },
);

it("shows a missed reminder with its time and reason in the row and history", async () => {
  const at = "2027-01-02T00:00:00Z";
  const scheduledAt = "2027-01-01T23:55:00Z";
  const receipt = {
    status: "missed",
    at,
    scheduled_at: scheduledAt,
    event: "60",
    test: false,
    detail: "Account links",
    clan_name: "Problem clan",
  };
  value.clans = [
    { ...value.clans[2], detail: "Account links", latest: receipt },
  ];
  value.history = [receipt];
  await render();
  const row = host.querySelector('[data-lazy-clan="#CCC"]')!;
  expect(row.textContent).toContain("Missed");
  expect(row.textContent).toContain("Account links");
  const rowTimes = [...row.querySelectorAll("time")].map(
    (time) => time.dateTime,
  );
  expect(rowTimes).toContain(scheduledAt);
  const disclosure = [...host.querySelectorAll("details")].find((details) =>
    details.querySelector("summary")?.textContent?.startsWith("Test & history"),
  )!;
  expect(disclosure.querySelector("summary")?.textContent).toContain(
    "1 needs review",
  );
  const history = disclosure.querySelector(".war-history")!;
  expect(history.textContent).toContain("Missed");
  expect(history.textContent).toContain("Account links");
  expect(history.textContent).toContain(formatDateTime(new Date(scheduledAt)));
  expect(history.textContent).toContain("1h reminder");
});

it("keeps the channel permission help beside the channel field", async () => {
  await render();
  const schedule = host.querySelector('[aria-label="Lazy reminder schedule"]')!;
  const help = [...schedule.querySelectorAll("button, a, summary")].find(
    (element) => element.textContent?.trim() === "Check channel permissions",
  );
  expect(help).toBeDefined();
  const timeline = [...schedule.querySelectorAll("h4")].find(
    (heading) => heading.textContent === "Reminder timeline",
  )!;
  expect(
    help!.compareDocumentPosition(timeline) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

it("does not automatically refresh a hidden page", async () => {
  vi.useFakeTimers();
  await render();
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  vi.mocked(api).mockClear();
  await act(async () => vi.advanceTimersByTimeAsync(60000));
  expect(vi.mocked(api)).not.toHaveBeenCalled();
  hidden.mockReturnValue(false);
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(vi.mocked(api).mock.calls).toHaveLength(1);
  expect(vi.mocked(api).mock.calls[0][1] ?? "GET").toBe("GET");
});

it("keeps an edit made while the automatic settings read is in flight", async () => {
  vi.useFakeTimers();
  await render();
  let finishRead!: (data: LazyReminderData) => void;
  vi.mocked(api).mockImplementation(
    () =>
      new Promise((resolve) => {
        finishRead = resolve as never;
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
  const remote = fixture();
  remote.settings.minutes = [120];
  remote.revision = "remote-two";
  await act(async () => finishRead(remote));
  expect(
    host.querySelector('button[aria-label="Remove 1h reminder"]'),
  ).not.toBeNull();
  expect(
    host.querySelector('button[aria-label="Remove 2h reminder"]'),
  ).toBeNull();
  expect(host.textContent).toContain("Settings changed by other staff");
});

it("does not write when Save has no changes", async () => {
  await render();
  await click("Save reminders");
  expect(vi.mocked(api).mock.calls.some(([, method]) => method === "PUT")).toBe(
    false,
  );
});

it("disables the switch with the conflict notice until latest settings are loaded", async () => {
  vi.useFakeTimers();
  await render();
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Remove 4h reminder"]',
      )!
      .click(),
  );
  value = {
    ...value,
    revision: "remote-two",
    settings: { ...value.settings, minutes: [120] },
  };
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  const toggle = host.querySelector<HTMLInputElement>('[role="switch"]')!;
  expect(toggle.disabled).toBe(true);
  const noticeId = toggle.getAttribute("aria-describedby");
  expect(noticeId).toBeTruthy();
  const notice = document.getElementById(noticeId!);
  expect(notice?.textContent).toContain("Settings changed by other staff");
  expect(notice?.querySelector("button")?.textContent).toBe("Load latest");
  await act(async () => toggle.click());
  expect(vi.mocked(api).mock.calls.some(([, method]) => method === "PUT")).toBe(
    false,
  );
  await click("Load latest");
  expect(toggle.disabled).toBe(false);
  expect(toggle.getAttribute("aria-describedby")).toBeNull();
  await act(async () => toggle.click());
  expect(
    vi.mocked(api).mock.calls.find(([, method]) => method === "PUT")?.[2],
  ).toMatchObject({
    revision: "remote-two",
    settings: { enabled: true, minutes: [120] },
  });
});

it("keeps an active miss visible after the clan enables its own reminders", async () => {
  const scheduledAt = "2027-01-01T23:55:00Z";
  value.clans[2] = {
    ...value.clans[2],
    own_reminders: true,
    detail: "Account links",
    latest: {
      status: "missed",
      at: "2027-01-02T00:01:00Z",
      scheduled_at: scheduledAt,
      event: "60",
      detail: "Account links",
    },
  };
  await render();
  const row = host.querySelector<HTMLElement>('[data-lazy-clan="#CCC"]')!;
  expect(row.classList.contains("is-problem")).toBe(true);
  expect(row.classList.contains("is-off")).toBe(false);
  expect(row.querySelector(".overview-row-error")?.textContent).toContain(
    "Missed",
  );
  expect(row.querySelector(".overview-row-error")?.textContent).toContain(
    "Account links",
  );
  expect(row.textContent).toContain("Uses its own war reminders");
  expect(row.querySelector("time")?.dateTime).toBe(scheduledAt);
  expect(
    row.querySelector('a[aria-label="Open War reminders for Problem clan"]'),
  ).not.toBeNull();
  expect(host.querySelector("[data-lazy-clan]")).toBe(row);
  const scroll = vi.fn();
  row.scrollIntoView = scroll;
  await click("1 clan needs attention");
  expect(scroll).toHaveBeenCalledOnce();
  expect(document.activeElement).toBe(row);
  const otherOwn = host.querySelector('[data-lazy-clan="#AAA"]')!;
  expect(otherOwn.classList.contains("is-off")).toBe(true);
  expect(otherOwn.querySelector(".overview-row-error")).toBeNull();
});
