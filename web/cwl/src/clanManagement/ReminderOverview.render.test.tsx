// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanFeatureOverview, { type OverviewProps } from "./ClanFeatureOverview";
import { logOverviewFeature, logTypes } from "../clanLogs/logTypes";
import { api } from "../api";
const feature = logOverviewFeature(
  logTypes.find((type) => type.id === "war-reminders")!,
  { clans: [], canViewWarPlans: false },
);
function ReminderOverview(props: OverviewProps) {
  return <ClanFeatureOverview {...props} feature={feature} />;
}
vi.mock("../api", () => ({
  api: vi.fn(),
  ApiError: class extends Error {
    status: number;
    constructor(message: string, status: number) {
      super(message);
      this.status = status;
    }
  },
}));
const { ApiError } = await import("../api");
const settings = {
  enabled: true,
  channel_id: "323456789012345678",
  minutes: [60],
  war_started: true,
  audience: "remaining" as const,
};
const row = (
  tag: string,
  name: string,
  over: Record<string, unknown> = {},
) => ({
  clan: { tag, name, type: "CWL" },
  settings,
  revision: `rev-${tag}`,
  health: { category: "tracking", label: "Monitoring", detail: "" },
  checked_at: null,
  last_delivery: null,
  ...over,
});
const off = { ...settings, enabled: false };
const unset = { ...settings, enabled: false, channel_id: "" };
const rows = () => [
  row("#AAA", "Alpha"),
  row("#BBB", "Quiet clan", {
    settings: off,
    health: { category: "off", label: "Off", detail: "" },
  }),
  row("#CCC", "Fresh clan", {
    settings: unset,
    clan: { tag: "#CCC", name: "Fresh clan", type: "FWA" },
    health: { category: "not_configured", label: "Not configured", detail: "" },
  }),
  row("#DDD", "Review clan", {
    health: {
      category: "attention",
      label: "Uncertain delivery",
      detail: "Check the channel before acting",
    },
  }),
];
let host: HTMLDivElement, root: Root;
const onOpen = vi.fn();
const channels = [{ id: settings.channel_id, name: "war-room", type: 0 }];
async function render(list = rows(), channelList = channels, active = true) {
  vi.mocked(api).mockImplementation(async (path: string, method?: string) => {
    if (path.endsWith("/overview"))
      return { clans: list, generated_at: "2026-11-15T12:00:00Z" };
    throw new Error(`Unmocked ${method} ${path}`);
  });
  await act(async () =>
    root.render(
      <ReminderOverview
        active={active}
        channels={channelList}
        channelsReady
        choicesError=""
        onRetryChoices={vi.fn()}
        onOpen={onOpen}
        returnTag={null}
        onAdd={vi.fn()}
      />,
    ),
  );
}
const li = (name: string) =>
  [...host.querySelectorAll("li.overview-row")].find((item) =>
    item.textContent?.includes(name),
  )!;
const sw = (name: string) =>
  li(name).querySelector<HTMLInputElement>('input[role="switch"]')!;
const button = (scope: ParentNode, text: string) =>
  [
    ...scope.querySelectorAll<HTMLButtonElement | HTMLAnchorElement>(
      "button, a",
    ),
  ].find(
    (b) =>
      (text.startsWith("Filters")
        ? b.getAttribute("aria-label")
        : b.textContent?.replace(/\s+/g, " ").trim()) === text,
  ) as HTMLButtonElement;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) =>
    setTimeout(() => fn(0), 0),
  );
  window.history.replaceState(null, "", "/clans/reminders");
  vi.mocked(api).mockReset();
  onOpen.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

it("lists every clan with a channel with a switch and the rest with Set up", async () => {
  await render();
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(4);
  expect(sw("Alpha").checked).toBe(true);
  expect(sw("Alpha").getAttribute("aria-label")).toBe(
    "War reminders for Alpha",
  );
  expect(sw("Quiet clan").checked).toBe(false);
  expect(li("Quiet clan").textContent).toContain("#war-room");
  expect(li("Quiet clan").textContent).toContain("· saved");
  expect(li("Quiet clan").classList.contains("is-off")).toBe(true);
  expect(li("Fresh clan").querySelector('input[role="switch"]')).toBeNull();
  expect(
    li("Fresh clan").querySelector<HTMLAnchorElement>("a.overview-setup-link")!,
  ).toBeTruthy();
  expect(button(li("Alpha"), "Edit")).toBeTruthy();
  expect(host.textContent).toContain("Check the channel before acting");
  act(() =>
    li("Fresh clan")
      .querySelector<HTMLAnchorElement>("a.overview-setup-link")!
      .click(),
  );
  expect(onOpen).toHaveBeenCalledWith(
    {
      tag: "#CCC",
      name: "Fresh clan",
      type: "FWA",
    },
    false,
  );
  expect(host.textContent).not.toContain("Refresh overview");
  expect(host.textContent).not.toContain("the bot");
});

it("never shows a raw channel ID and asks for a new channel when it is missing", async () => {
  await render(rows(), []);
  expect(host.textContent).toContain("Channel missing · select a new one");
  expect(host.textContent).not.toContain(settings.channel_id);
  expect(button(li("Alpha"), "Edit")).toBeTruthy();
  expect(button(li("Quiet clan"), "Edit")).toBeTruthy();
});

it("shows a red problem switch for a clan that needs attention", async () => {
  await render();
  expect(li("Review clan").querySelector(".wu-switch")!.classList).toContain(
    "is-problem",
  );
  expect(li("Alpha").querySelector(".wu-switch")!.classList).not.toContain(
    "is-problem",
  );
});

it("turns reminders on at once with the saved revision and keeps the response", async () => {
  await render();
  let release: (value: unknown) => void = () => {};
  vi.mocked(api).mockImplementationOnce(
    () => new Promise((resolve) => (release = resolve)),
  );
  act(() => sw("Quiet clan").click());
  expect(sw("Quiet clan").checked).toBe(true);
  expect(sw("Quiet clan").disabled).toBe(true);
  expect(sw("Alpha").disabled).toBe(false);
  expect(api).toHaveBeenLastCalledWith(
    "/manage/clans/%23BBB/war-reminders",
    "PUT",
    { settings: { ...settings, enabled: true }, revision: "rev-#BBB" },
  );
  await act(async () =>
    release({
      settings: { ...settings, enabled: true },
      revision: "rev-new",
      history: [],
    }),
  );
  expect(sw("Quiet clan").checked).toBe(true);
  expect(sw("Quiet clan").disabled).toBe(false);
  expect(li("Quiet clan").classList.contains("is-off")).toBe(false);
  vi.mocked(api).mockResolvedValueOnce({
    settings: off,
    revision: "rev-newer",
    history: [],
  });
  await act(async () => sw("Quiet clan").click());
  expect(api).toHaveBeenLastCalledWith(
    "/manage/clans/%23BBB/war-reminders",
    "PUT",
    { settings: off, revision: "rev-new" },
  );
});

it("rolls the switch back and shows the error under that row when saving fails", async () => {
  await render();
  vi.mocked(api).mockRejectedValueOnce(new Error("Select a channel first."));
  await act(async () => sw("Quiet clan").click());
  expect(sw("Quiet clan").checked).toBe(false);
  const alert = li("Quiet clan").querySelector('[role="alert"]')!;
  expect(alert.textContent).toBe("Select a channel first.");
  expect(li("Alpha").querySelector('[role="alert"]')).toBeNull();
});

it("reloads the overview and shows the server message on a conflict", async () => {
  await render();
  const fresh = rows();
  fresh[1] = row("#BBB", "Quiet clan", {
    settings: { ...off, minutes: [30] },
    revision: "rev-server",
    health: { category: "off", label: "Off", detail: "" },
  });
  vi.mocked(api)
    .mockRejectedValueOnce(
      new ApiError("Reminders changed. Reload before saving.", 409),
    )
    .mockResolvedValueOnce({
      clans: fresh,
      generated_at: "2026-11-15T12:01:00Z",
    });
  await act(async () => sw("Quiet clan").click());
  expect(sw("Quiet clan").checked).toBe(false);
  expect(li("Quiet clan").textContent).toContain(
    "Reminders changed. Reload before saving.",
  );
  expect(li("Quiet clan").textContent).toContain("30m before end");
  expect(vi.mocked(api).mock.calls.at(-1)![0]).toBe(
    "/manage/war-reminders/overview",
  );
});

it("does not let a manual refresh overwrite a row with a save in flight", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  try {
    await render();
    let release: (value: unknown) => void = () => {};
    vi.mocked(api).mockImplementationOnce(
      () => new Promise((resolve) => (release = resolve)),
    );
    act(() => sw("Quiet clan").click());
    vi.mocked(api).mockResolvedValueOnce({
      clans: rows(),
      generated_at: "2026-11-15T12:01:00Z",
    });
    await act(async () => {
      host
        .querySelector<HTMLButtonElement>(
          '[aria-label="Refresh reminder summaries"]',
        )!
        .click();
    });
    expect(vi.mocked(api).mock.calls.at(-1)![0]).toBe(
      "/manage/war-reminders/overview",
    );
    expect(sw("Quiet clan").checked).toBe(true);
    await act(async () =>
      release({
        settings: { ...settings, enabled: true },
        revision: "rev-new",
        history: [],
      }),
    );
    expect(sw("Quiet clan").checked).toBe(true);
  } finally {
    vi.useRealTimers();
  }
});

it("drops a refresh that started before a toggle and ended after it", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  try {
    await render();
    let finishLoad: (value: unknown) => void = () => {};
    vi.mocked(api).mockImplementationOnce(
      () => new Promise((resolve) => (finishLoad = resolve)),
    );
    await act(async () => {
      host
        .querySelector<HTMLButtonElement>(
          '[aria-label="Refresh reminder summaries"]',
        )!
        .click();
    });
    vi.mocked(api).mockResolvedValueOnce({
      settings: { ...settings, enabled: true },
      revision: "rev-new",
      history: [],
    });
    await act(async () => sw("Quiet clan").click());
    expect(sw("Quiet clan").checked).toBe(true);
    await act(async () =>
      finishLoad({ clans: rows(), generated_at: "2026-11-15T12:01:00Z" }),
    );
    expect(sw("Quiet clan").checked).toBe(true);
  } finally {
    vi.useRealTimers();
  }
});

it("keeps ordered status counts visible and folds unset clans until selected", async () => {
  await render();
  const group = host.querySelector('[aria-label="Reminder status"]')!;
  expect(
    [...group.querySelectorAll("button")].map((b) =>
      b.textContent?.replace(/\s+/g, " ").trim(),
    ),
  ).toEqual(["All 4", "On 2", "Off 1", "Not set up 1", "Needs attention 1"]);
  const fold = host.querySelector<HTMLDetailsElement>(
    ".overview-not-set-up details",
  )!;
  expect(fold.open).toBe(false);
  expect(fold.querySelector("summary")?.textContent).toContain(
    "1 clan not set up · Show",
  );
  expect(fold.querySelectorAll(".overview-row")).toHaveLength(1);
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => button(group, "Not set up 1").click());
  expect(location.search).toBe("?reminder-status=not_set_up");
  expect(host.querySelector(".overview-not-set-up")).toBeNull();
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(1);
  expect(li("Fresh clan")).toBeTruthy();
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => button(host, "Filters").click());
  const panel = document.querySelector("dialog")!;
  expect(panel.querySelector('[aria-label="Reminder status"]')).toBeNull();
  expect(panel.querySelector('[aria-label="Clan type"]')).toBeTruthy();
  await act(async () =>
    button(panel.querySelector('[aria-label="Clan type"]')!, "FWA 1").click(),
  );
  await act(async () => button(panel, "Apply").click());
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(1);
  expect(button(host, "Filters, 1 active")).toBeTruthy();
  expect(
    [...host.querySelectorAll("button")].some(
      (b) => b.textContent === "Clear all",
    ),
  ).toBe(false);
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Remove filter FWA"]')!
      .click(),
  );
  expect(location.search).toBe("?reminder-status=not_set_up");
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(1);
  await act(async () => button(group, "All 4").click());
  expect(location.search).toBe("");
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(4);
});

it("restores a valid URL status and follows browser navigation without losing unrelated fields", async () => {
  window.history.replaceState(
    { existing: true },
    "",
    "/clans/reminders?other=keep&reminder-status=off#section",
  );
  await render();
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(1);
  expect(li("Quiet clan")).toBeTruthy();
  await act(async () =>
    button(
      host.querySelector('[aria-label="Reminder status"]')!,
      "On 2",
    ).click(),
  );
  expect(location.search).toBe("?other=keep&reminder-status=enabled");
  expect(location.hash).toBe("#section");
  expect(history.state).toEqual({ existing: true });
  await act(async () => {
    history.replaceState(null, "", "/clans/reminders?reminder-status=unknown");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(4);
});

it("summarizes only the latest successful delivery and shows relative row times with exact tooltips", async () => {
  const now = Date.now();
  const sent = new Date(now - 2 * 3600000).toISOString();
  const skipped = new Date(now - 60000).toISOString();
  await render([
    row("#ONE", "Sent clan", {
      last_delivery: { status: "sent", at: sent, event: "reminder" },
    }),
    row("#TWO", "Skipped clan", {
      last_delivery: { status: "skipped", at: skipped, event: "reminder" },
    }),
    row("#THREE", "Failed clan", {
      last_delivery: {
        status: "failed",
        at: new Date(now).toISOString(),
        event: "reminder",
      },
    }),
  ]);
  expect(host.querySelector(".overview-last-sent")?.textContent).toContain(
    "Last sent: Sent clan 2 hours ago",
  );
  const time = li("Sent clan").querySelector("time")!;
  expect(time.textContent).toBe("2 hours ago");
  expect(time.getAttribute("datetime")).toBe(sent);
  expect(time.title).not.toBe("");
  expect(li("Skipped clan").textContent).not.toContain("Sent");
  expect(li("Skipped clan").querySelector("time")).toBeNull();
  expect(li("Failed clan").querySelector("time")).toBeNull();
  expect(host.textContent).not.toContain("Next run");
});

it("finds a clan by name and keeps the placeholder with an ellipsis", async () => {
  await render();
  const input = host.querySelector<HTMLInputElement>('input[type="search"]')!;
  expect(input.placeholder).toBe("Clan name, tag or channel…");
  expect(input.getAttribute("aria-label")).toBe("Find a clan");
  expect(input.closest("label")).toBeNull();
  expect(
    host.querySelector(".overview-tools")?.firstElementChild?.contains(input),
  ).toBe(true);
});

it("renders maintenance as a gold status in the shared desktop/mobile record without an error switch", async () => {
  await render([
    row("#MNT", "Maintenance clan", {
      health: {
        category: "maintenance",
        label: "Clash maintenance",
        detail: "Reminders continue when it ends.",
      },
    }),
  ]);
  const notice = li("Maintenance clan").querySelector(
    ".notice.reminder-maintenance",
  );
  expect(notice?.getAttribute("role")).toBe("status");
  expect(notice?.textContent).toContain("Clash maintenance");
  expect(notice?.textContent).toContain("Reminders continue when it ends.");
  expect(li("Maintenance clan").classList.contains("is-problem")).toBe(false);
  expect(onOpen).not.toHaveBeenCalled();
});

it("restores status from the address when returning to the mounted reminders tab", async () => {
  await render();
  await render(rows(), channels, false);
  window.history.replaceState(null, "", "/clans/reminders?reminder-status=off");
  await render();
  expect(host.querySelectorAll("li.overview-row")).toHaveLength(1);
  expect(li("Quiet clan")).toBeTruthy();
  expect(
    button(
      host.querySelector('[aria-label="Reminder status"]')!,
      "Off 1",
    ).getAttribute("aria-pressed"),
  ).toBe("true");
});

it("shows backend totals and earliest enabled reminder without polling summary reads", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-08T12:00:00Z"));
  const list = [
    row("#AAA", "Alpha", { next_run_at: "2026-12-08T13:00:00Z" }),
    row("#BBB", "Off clan", {
      settings: off,
      next_run_at: "2026-12-08T12:01:00Z",
    }),
    row("#CCC", "Broken time", { next_run_at: "invalid" }),
  ];
  vi.mocked(api).mockResolvedValue({
    clans: list,
    counts: { sent: 8, skipped: 2, failed: 1, uncertain: 1 },
    days: 3,
    unavailable: [],
    generated_at: "2026-12-08T12:00:00Z",
  });
  try {
    await act(async () =>
      root.render(
        <ReminderOverview
          active
          channels={channels}
          channelsReady
          choicesError=""
          onRetryChoices={vi.fn()}
          onOpen={onOpen}
          returnTag={null}
          onAdd={vi.fn()}
        />,
      ),
    );
    expect(host.textContent).toContain(
      "Last 3 days: 8 sent · 2 skipped · 1 failed · 1 unconfirmed",
    );
    expect(host.textContent).toContain("Next: Alpha in 1 hour");
    const reads = vi.mocked(api).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(90000);
    });
    expect(vi.mocked(api).mock.calls).toHaveLength(reads);
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '[aria-label="Refresh reminder summaries"]',
        )!
        .click(),
    );
    expect(vi.mocked(api).mock.calls).toHaveLength(reads + 1);
    expect(
      vi.mocked(api).mock.calls.every((call) => call[1] === undefined),
    ).toBe(true);
  } finally {
    vi.useRealTimers();
  }
});
it("keeps old summaries compatible and explains a partial response without showing malformed counts", async () => {
  vi.mocked(api).mockResolvedValue({
    clans: rows(),
    counts: { sent: "8", skipped: 0, failed: -1 },
    unavailable: ["#AAA"],
    generated_at: "2026-12-08T12:00:00Z",
  });
  await act(async () =>
    root.render(
      <ReminderOverview
        active
        channels={channels}
        channelsReady
        choicesError=""
        onRetryChoices={vi.fn()}
        onOpen={onOpen}
        returnTag={null}
        onAdd={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("Some reminder summaries are unavailable");
  expect(host.textContent).not.toContain("Last 3 days");
  expect(host.textContent).not.toContain("Next:");
});

it("advances the next known reminder after its time passes without reading the overview again", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-08T12:00:00Z"));
  vi.mocked(api).mockResolvedValue({
    clans: [
      row("#OLD", "Expired", { next_run_at: "2026-12-08T11:59:00Z" }),
      row("#AAA", "Alpha", { next_run_at: "2026-12-08T12:00:30Z" }),
      row("#BBB", "Bravo", { next_run_at: "2026-12-08T13:00:00Z" }),
    ],
    generated_at: "2026-12-08T12:00:00Z",
  });
  try {
    await act(async () =>
      root.render(
        <ReminderOverview
          active
          channels={channels}
          channelsReady
          choicesError=""
          onRetryChoices={vi.fn()}
          onOpen={onOpen}
          returnTag={null}
          onAdd={vi.fn()}
        />,
      ),
    );
    expect(host.textContent).toContain("Next: Alpha");
    const reads = vi.mocked(api).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(host.textContent).toContain("Next: Bravo");
    expect(host.textContent).not.toContain("Next: Alpha");
    expect(vi.mocked(api).mock.calls).toHaveLength(reads);
  } finally {
    vi.useRealTimers();
  }
});

it("preserves server-reported due work as a snapshot marker while future Next advances without inventing a due claim", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-08T12:00:10Z"));
  vi.mocked(api).mockResolvedValue({
    clans: [
      row("#DUE", "Recovered clan", { next_run_at: "2026-12-08T12:00:00Z" }),
      row("#SOON", "Soon clan", { next_run_at: "2026-12-08T12:00:30Z" }),
      row("#NEXT", "Later clan", { next_run_at: "2026-12-08T13:00:00Z" }),
    ],
    generated_at: "2026-12-08T12:00:00Z",
  });
  try {
    await act(async () =>
      root.render(
        <ReminderOverview
          active
          channels={channels}
          channelsReady
          choicesError=""
          onRetryChoices={vi.fn()}
          onOpen={onOpen}
          returnTag={null}
          onAdd={vi.fn()}
        />,
      ),
    );
    expect(host.textContent).toContain(
      "Due at last successful update: Recovered clan",
    );
    expect(host.textContent).toContain("Next: Soon clan");
    const reads = vi.mocked(api).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(host.textContent).toContain(
      "Due at last successful update: Recovered clan",
    );
    expect(host.textContent).not.toContain(
      "Due at last successful update: Soon clan",
    );
    expect(host.textContent).toContain("Next: Later clan");
    expect(vi.mocked(api).mock.calls).toHaveLength(reads);
  } finally {
    vi.useRealTimers();
  }
});
