// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikeNotices from "./StrikeNotices";
import type { ReminderEditor } from "./WarReminders";
import { api, ApiError } from "./api";
vi.mock("./api", () => ({
  api: vi.fn(),
  ApiError: class extends Error {
    status: number;
    constructor(message: string, status: number) {
      super(message);
      this.status = status;
    }
  },
}));
let host: HTMLDivElement,
  root: ReturnType<typeof createRoot>,
  editor: ReminderEditor | null;
const onEditor = (value: ReminderEditor | null) => {
    editor = value;
  },
  onDirty = vi.fn();
const data = {
  settings: {
    enabled: false,
    channel_id: "111111111111111111",
  },
  revision: "one",
  history: [],
  tests: [],
  status: null,
  health: { category: "off", label: "Off", detail: "Strike notices are off." },
};
const channels = [
  { id: data.settings.channel_id, name: "strike-notices", type: 0 },
  { id: "222222222222222222", name: "other-channel", type: 0 },
];
const switchInput = () =>
  host.querySelector<HTMLInputElement>('input[role="switch"]')!;
async function render(active = true, embedded = false) {
  await act(async () =>
    root.render(
      <StrikeNotices
        tag="#TEST"
        channels={channels}
        active={active}
        embedded={embedded}
        onDirty={onDirty}
        onEditor={onEditor}
      />,
    ),
  );
}
function button(text: string) {
  return [...host.querySelectorAll("button")].find(
    (button) => button.textContent?.trim() === text,
  )!;
}
async function pickChannel() {
  await act(async () => button("#strike-notices").click());
  await act(async () => {
    [...host.querySelectorAll<HTMLElement>('[role="option"]')]
      .find((option) => option.textContent === "#other-channel")!
      .click();
  });
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.useFakeTimers();
  vi.mocked(api).mockReset().mockResolvedValue(data);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});
it("never previews or reads test history while its disclosure is closed", async () => {
  await render();
  await act(async () => vi.advanceTimersByTimeAsync(45000));
  expect(
    vi.mocked(api).mock.calls.some(([path]) => path.endsWith("/preview")),
  ).toBe(false);
  expect(host.querySelector("details")!.open).toBe(false);
});
it("immediately saves only enabled while preserving a draft channel", async () => {
  await render();
  await pickChannel();
  expect(editor?.changes).toBe(1);
  vi.mocked(api).mockResolvedValueOnce({
    ...data,
    settings: { ...data.settings, enabled: true },
    revision: "two",
  });
  await act(async () => switchInput().click());
  expect(api).toHaveBeenLastCalledWith(
    "/manage/clans/%23TEST/strike-notices",
    "PUT",
    { revision: "one", settings: { ...data.settings, enabled: true } },
  );
  expect(editor?.changes).toBe(1);
  expect(switchInput().checked).toBe(true);
  expect(host.textContent).toContain("#other-channel");
});
it("keeps the draft channel on switch conflict and rolls the switch back", async () => {
  await render();
  await pickChannel();
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Settings changed", 409));
  await act(async () => switchInput().click());
  expect(switchInput().checked).toBe(false);
  expect(editor?.changes).toBe(1);
  expect(host.textContent).toContain("your draft is kept");
});
it("requires a saved channel before enabling", async () => {
  vi.mocked(api).mockResolvedValue({
    ...data,
    settings: { ...data.settings, channel_id: "" },
  });
  await render();
  expect(switchInput().disabled).toBe(true);
  expect(host.textContent).toContain("Select a channel first");
});
it("saves channel drafts explicitly with the current revision and retains failed drafts", async () => {
  await render();
  await pickChannel();
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toHaveLength(0);
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Changed elsewhere", 409));
  await act(async () => {
    expect(await editor!.save()).toBe(false);
  });
  expect(api).toHaveBeenLastCalledWith(
    "/manage/clans/%23TEST/strike-notices",
    "PUT",
    {
      revision: "one",
      settings: { ...data.settings, channel_id: channels[1].id },
    },
  );
  expect(editor?.changes).toBe(1);
  act(() => editor!.discard());
  expect(editor?.changes).toBe(0);
});
it("drops a preview response after closing or leaving the section", async () => {
  await render();
  const details = host.querySelector("details")!;
  await act(async () => {
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  await render(false);
  await act(async () => vi.advanceTimersByTimeAsync(300));
  expect(
    vi.mocked(api).mock.calls.some(([path]) => path.endsWith("/preview")),
  ).toBe(false);
});

it("keeps the inactive new section free of reads until opened", async () => {
  await render(false);
  expect(api).not.toHaveBeenCalled();
  await render(true);
  expect(api).toHaveBeenCalledWith("/manage/clans/%23TEST/strike-notices");
});
it("renders the renderer payload and requires a destination-bound test confirmation", async () => {
  await render();
  await pickChannel();
  const sample = {
    components: [
      {
        type: 17,
        components: [
          {
            type: 10,
            content: "## Sample strike notice\nWar ended <t:1767225600:f>",
          },
          {
            type: 12,
            items: [
              {
                media: { url: "attachment://Gold_Footer.png" },
                description: "Gold footer · end of board",
              },
            ],
          },
        ],
      },
    ],
    footer: true,
  };
  vi.mocked(api).mockImplementation(async (path, method) =>
    path.endsWith("/preview")
      ? { messages: [sample] }
      : method === "POST"
        ? {
            url: "https://discord.com/channels/1/2/3",
            urls: ["https://discord.com/channels/1/2/3"],
          }
        : data,
  );
  const details = host.querySelector("details")!;
  await act(async () => {
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  await act(async () => vi.advanceTimersByTimeAsync(300));
  expect(host.textContent).toContain("Sample strike notice");
  expect(host.textContent).not.toContain("<t:");
  expect(host.textContent).toContain("War ended");
  expect(sample.components[0].components[0].content).toContain(
    "<t:1767225600:f>",
  );
  const footer = host.querySelector('img[alt="Gold footer · end of board"]');
  expect(footer).not.toBeNull();
  expect(footer?.closest(".discord-container")).not.toBeNull();
  expect(
    host.querySelectorAll('img[alt="Gold footer · end of board"]'),
  ).toHaveLength(1);
  expect(host.textContent).not.toContain("Image unavailable");
  await act(async () => button("Send test to selected channel").click());
  expect(
    vi.mocked(api).mock.calls.some(([path]) => path.endsWith("/test")),
  ).toBe(false);
  expect(document.body.textContent).toContain("#other-channel");
  const confirm = [
    ...document.body.querySelectorAll<HTMLButtonElement>("button"),
  ].find((b) => b.textContent === "Post test")!;
  await act(async () => confirm.click());
  const sent = vi
    .mocked(api)
    .mock.calls.find(([path]) => path.endsWith("/test"))!;
  expect(sent[2]).toEqual({
    settings: { ...data.settings, channel_id: channels[1].id, enabled: false },
    revision: "one",
    request_id: expect.any(String),
  });
  expect(host.textContent).toContain("Test notice sent");
});
it("lets the shared switch show its state exactly once", async () => {
  await render();
  expect(host.querySelector(".war-feed-heading")?.textContent).toBe(
    "OffRefresh strike notices",
  );
});

it("keeps scheduled and test history separate and surfaces uncertain delivery", async () => {
  vi.mocked(api).mockResolvedValue({
    ...data,
    history: [
      {
        at: "2026-12-14T12:00:00Z",
        status: "uncertain",
        test: false,
        urls: [],
        detail: "Check the channel.",
      },
    ],
    tests: [
      {
        at: "2026-12-14T12:01:00Z",
        status: "sent",
        test: true,
        urls: [],
        detail: "Sample only.",
      },
    ],
    health: {
      category: "attention",
      label: "Needs review",
      detail: "Check the channel.",
    },
  });
  await render();
  expect(host.textContent).toContain("Needs review");
  const details = host.querySelector("details")!;
  await act(async () => {
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  const scheduled = host.querySelector(
    '[aria-label="Scheduled notice history"]',
  )!;
  const tests = host.querySelector('[aria-label="Test history"]')!;
  expect(scheduled.textContent).toContain("Needs review");
  expect(scheduled.textContent).not.toContain("Sample only");
  expect(tests.textContent).toContain("Sample only");
});

it("keeps the embedded save in the shared editor and retains a failed draft", async () => {
  await render(true, true);
  expect(button("Save strike notices")).toBeUndefined();
  await pickChannel();
  expect(editor?.changes).toBe(1);
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toHaveLength(0);
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Changed elsewhere", 409));
  await act(async () => {
    expect(await editor!.save()).toBe(false);
  });
  expect(editor?.changes).toBe(1);
  expect(host.textContent).toContain("Changed elsewhere");
  vi.mocked(api).mockResolvedValueOnce({
    ...data,
    settings: { ...data.settings, channel_id: channels[1].id },
    revision: "two",
  });
  await act(async () => {
    expect(await editor!.save()).toBe(true);
  });
  expect(editor?.changes).toBe(0);
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toHaveLength(2);
});

it("keeps the standalone section save working", async () => {
  await render();
  await pickChannel();
  const save = button("Save strike notices");
  expect(save.disabled).toBe(false);
  vi.mocked(api).mockResolvedValueOnce({
    ...data,
    settings: { ...data.settings, channel_id: channels[1].id },
    revision: "two",
  });
  await act(async () => save.click());
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toHaveLength(1);
  expect(editor?.changes).toBe(0);
});
