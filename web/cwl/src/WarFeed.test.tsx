// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import WarFeed from "./WarFeed";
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
    cwl_channel_id: "",
  },
  revision: "one",
  history: [],
};
const channels = [
  { id: data.settings.channel_id, name: "war-feed", type: 0 },
  { id: "222222222222222222", name: "cwl-feed", type: 0 },
];
const switchInput = () =>
  host.querySelector<HTMLInputElement>('input[role="switch"]')!;
async function render(active = true, embedded = false) {
  await act(async () =>
    root.render(
      <WarFeed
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
async function pickCwl() {
  await act(async () => button("None · CWL not posted").click());
  await act(async () => {
    [...host.querySelectorAll<HTMLElement>('[role="option"]')]
      .find((option) => option.textContent === "#cwl-feed")!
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
it("uses a named empty CWL choice and never previews a closed disclosure", async () => {
  await render();
  expect(host.textContent).toContain("None · CWL not posted");
  await act(async () => vi.advanceTimersByTimeAsync(45000));
  expect(
    vi.mocked(api).mock.calls.some(([path]) => path.endsWith("/preview")),
  ).toBe(false);
  expect(host.querySelector("details")!.open).toBe(false);
});
it("immediately saves only enabled while preserving a draft CWL channel", async () => {
  await render();
  await pickCwl();
  expect(editor?.changes).toBe(1);
  vi.mocked(api).mockResolvedValueOnce({
    ...data,
    settings: { ...data.settings, enabled: true },
    revision: "two",
  });
  await act(async () => switchInput().click());
  expect(api).toHaveBeenLastCalledWith(
    "/manage/clans/%23TEST/war-feed",
    "PUT",
    { revision: "one", settings: { ...data.settings, enabled: true } },
  );
  expect(editor?.changes).toBe(1);
  expect(switchInput().checked).toBe(true);
  expect(host.textContent).toContain("#cwl-feed");
});
it("keeps channels on switch conflict and rolls the switch back", async () => {
  await render();
  await pickCwl();
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Settings changed", 409));
  await act(async () => switchInput().click());
  expect(switchInput().checked).toBe(false);
  expect(editor?.changes).toBe(1);
  expect(host.textContent).toContain("your draft is kept");
});
it("requires a saved main channel before enabling", async () => {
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
  await pickCwl();
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toHaveLength(0);
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Changed elsewhere", 409));
  await act(async () => {
    expect(await editor!.save()).toBe(false);
  });
  expect(api).toHaveBeenLastCalledWith(
    "/manage/clans/%23TEST/war-feed",
    "PUT",
    {
      revision: "one",
      settings: { ...data.settings, cwl_channel_id: channels[1].id },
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
  expect(api).toHaveBeenCalledWith("/manage/clans/%23TEST/war-feed");
});
it("renders the renderer payload and requires a destination-bound test confirmation", async () => {
  await render();
  const sample = {
    components: [
      {
        type: 17,
        components: [
          { type: 10, content: "## Sample battle board" },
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
  expect(host.textContent).toContain("Sample battle board");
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
  expect(document.body.textContent).toContain("#war-feed");
  const confirm = [
    ...document.body.querySelectorAll<HTMLButtonElement>("button"),
  ].find((b) => b.textContent === "Post test")!;
  await act(async () => confirm.click());
  const sent = vi
    .mocked(api)
    .mock.calls.find(([path]) => path.endsWith("/test"))!;
  expect(sent[2]).toEqual({
    settings: { ...data.settings, enabled: false },
    event: "battle",
    revision: "one",
    request_id: expect.any(String),
  });
  expect(host.textContent).toContain("Test board sent");
});
it("does not offer a CWL test without its own saved destination", async () => {
  await render();
  vi.mocked(api).mockResolvedValue({
    messages: [[{ type: 10, content: "CWL sample" }]],
  });
  const details = host.querySelector("details")!;
  await act(async () => {
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  const select = host.querySelector<HTMLSelectElement>("select")!;
  await act(async () => {
    select.value = "cwl";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => vi.advanceTimersByTimeAsync(300));
  expect(button("Send test to selected channel").disabled).toBe(true);
  expect(api).toHaveBeenLastCalledWith(
    "/manage/clans/%23TEST/war-feed/preview",
    "POST",
    { settings: { ...data.settings, enabled: false }, event: "cwl" },
  );
});

it("lets the shared switch show its state exactly once", async () => {
  await render();
  expect(host.querySelector(".war-feed-heading")?.textContent).toBe(
    "OffRefresh war feed",
  );
});

it("keeps the embedded save in the shared editor and retains a failed draft", async () => {
  await render(true, true);
  expect(button("Save war feed")).toBeUndefined();
  await pickCwl();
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
    settings: { ...data.settings, cwl_channel_id: channels[1].id },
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
  await pickCwl();
  const save = button("Save war feed");
  expect(save.disabled).toBe(false);
  vi.mocked(api).mockResolvedValueOnce({
    ...data,
    settings: { ...data.settings, cwl_channel_id: channels[1].id },
    revision: "two",
  });
  await act(async () => save.click());
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toHaveLength(1);
  expect(editor?.changes).toBe(0);
});
