// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const mock = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: mock.api,
}));
import { ApiError } from "./api";
import DeclarationPingPanel from "./DeclarationPingPanel";
import { allPickers, pickOption, pickerValue } from "./searchPickerTestUtils";
let root: ReturnType<typeof createRoot>, host: HTMLDivElement;
const state = {
  revision: 1,
  channel: { id: "234567890123456789", name: "pings" },
  can_send: true,
  channels: [
    { id: "234567890123456789", name: "pings", type: 0, can_send: true },
  ],
  active: null,
  test_running: false,
  history: [],
  cooldown_until: 0,
  test_channel: { id: "345678901234567890", name: "test", revision: 1 },
};
const review = {
  token: "a".repeat(32),
  mode: "live",
  channel: state.channel,
  count: 26,
  unknown: 3,
  unlinked: 1,
  chunks: 1,
  groups: [
    {
      tag: "#PYY",
      name: "Fixture clan",
      accounts: Array(26).fill({ tag: "#PYY", name: "Player" }),
      users: ["123456789012345678"],
      unlinked: [{ tag: "#PYY", name: "Unlinked player" }],
    },
  ],
  previews: [
    [
      {
        type: "container",
        children: [{ type: "text", text: "Total missing: 26" }],
      },
    ],
  ],
};
const flush = () =>
  act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
function button(text: string) {
  return [...document.querySelectorAll("button")].find(
    (b) => b.textContent === text,
  )!;
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Element.prototype.scrollIntoView = vi.fn();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  mock.api.mockReset().mockImplementation(async (path: string) =>
    path.endsWith("/preview")
      ? review
      : path.endsWith("/send")
        ? {
            receipt: {
              token: review.token,
              actor_id: "owner",
              state: "done",
              created_at: 1,
              count: 26,
              chunks: 1,
              posted: [{ chunk: 0, message_id: "456789012345678901" }],
              attempting: null,
              channel: state.channel,
            },
          }
        : state,
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
async function mount() {
  await act(async () =>
    root.render(<DeclarationPingPanel seasonId="1" pool="lazy" missing={26} />),
  );
  await flush();
}
it("fresh review is separate from explicit send and cancel sends nothing", async () => {
  await mount();
  expect(mock.api.mock.calls.every((c) => c[1] === "GET")).toBe(true);
  await act(async () => button("Ping 26 missing").click());
  await flush();
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Ping 26 players in #pings?",
  );
  expect(document.body.textContent).toContain("Unlinked player");
  expect(document.body.textContent).toContain(
    "Finishes even if the lineup changes.",
  );
  expect(mock.api.mock.calls.some((c) => c[0].endsWith("/send"))).toBe(false);
  await act(async () => button("Cancel").click());
  expect(document.querySelector("dialog")).toBeNull();
  expect(mock.api.mock.calls.some((c) => c[0].endsWith("/send"))).toBe(false);
  await act(async () => button("Ping 26 missing").click());
  await flush();
  await act(async () => {
    button("Send pings").click();
    button("Send pings")?.click();
  });
  await flush();
  const calls = mock.api.mock.calls.filter((c) => c[0].endsWith("/send"));
  expect(calls).toHaveLength(1);
  expect(calls[0][2]).toEqual({
    token: review.token,
    confirm: true,
    send_again: false,
  });
});
it("read-only staff see state without send or channel controls", async () => {
  mock.api.mockResolvedValue({ ...state, can_send: false, channels: [] });
  await mount();
  expect(document.body.textContent).toContain("Read-only access");
  expect(host.querySelector("button")).toBeNull();
});
it("permission loss clears the review and protected state", async () => {
  await mount();
  await act(async () => button("Ping 26 missing").click());
  await flush();
  mock.api.mockRejectedValue(new ApiError("Permission removed", 403));
  await act(async () => button("Send pings").click());
  await flush();
  expect(document.querySelector("dialog")).toBeNull();
  expect(host.textContent).toContain("Permission removed");
  expect(button("Ping 26 missing")).toBeUndefined();
});
it("no-ping test uses its own review mode and confirmation", async () => {
  mock.api.mockImplementation(async (path: string) =>
    path.endsWith("/preview")
      ? {
          ...review,
          mode: "test",
          channel: { id: state.test_channel.id, name: "test" },
        }
      : state,
  );
  await mount();
  await act(async () => button("Send test").click());
  await flush();
  expect(
    mock.api.mock.calls.find((c) => c[0].endsWith("/preview"))?.[2],
  ).toEqual({ revision: 1, mode: "test" });
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Nobody will be pinged",
  );
  expect(mock.api.mock.calls.some((c) => c[0].endsWith("/send"))).toBe(false);
});
it("ignores an abandoned pool response", async () => {
  let resolve!: (value: unknown) => void;
  mock.api.mockImplementationOnce(() => new Promise((r) => (resolve = r)));
  await mount();
  await act(async () =>
    root.render(
      <DeclarationPingPanel key="main" seasonId="1" pool="main" missing={65} />,
    ),
  );
  await flush();
  await act(async () =>
    resolve({ ...state, channel: { id: "old", name: "old abandoned pool" } }),
  );
  await flush();
  expect(host.textContent).not.toContain("old abandoned pool");
  expect(button("Ping 65 missing")).toBeDefined();
});

it("a late settings reload cannot replace a newer response", async () => {
  await mount();
  mock.api.mockRejectedValueOnce(new Error("fixture read outage"));
  await act(async () => button("Ping 26 missing").click());
  await flush();
  const pending: ((value: unknown) => void)[] = [];
  mock.api.mockImplementation(
    () => new Promise((resolve) => pending.push(resolve)),
  );
  await act(async () => {
    button("Refresh latest settings").click();
    button("Refresh latest settings").click();
  });
  expect(pending).toHaveLength(2);
  await act(async () =>
    pending[1]({
      ...state,
      channel: { id: "345678901234567890", name: "newer" },
      channels: [
        { id: "345678901234567890", name: "newer", type: 0, can_send: true },
      ],
    }),
  );
  await flush();
  await act(async () =>
    pending[0]({
      ...state,
      channel: { id: "234567890123456789", name: "older" },
      channels: [
        { id: "234567890123456789", name: "older", type: 0, can_send: true },
      ],
    }),
  );
  await flush();
  expect(pickerValue(allPickers(host)[0])).toBe("#newer");
});

it("shows exact changed pool accounts before allowing a ping", async () => {
  mock.api.mockResolvedValue({
    ...state,
    lineup_changes: [
      {
        tag: "#PYY",
        name: "Changed player",
        published_clan: "#PQQ",
        draft_clan: null,
      },
    ],
  });
  await mount();
  expect(host.textContent).toContain("Changed player (#PYY)");
  expect(host.textContent).toContain("#PQQ → Unplaced");
  expect(button("Ping 26 missing").disabled).toBe(true);
  expect(host.textContent).not.toContain("the reviewed list finishes");
});

it("shows the saved sender name instead of the audit ID", async () => {
  mock.api.mockResolvedValue({
    ...state,
    history: [
      {
        token: "receipt",
        actor_id: "123456789012345678",
        actor_name: "Fixture staff",
        state: "done",
        created_at: 1,
        count: 26,
        chunks: 1,
        posted: [],
        attempting: null,
        channel: state.channel,
      },
    ],
  });
  await mount();
  expect(host.textContent).toContain("Fixture staff");
  expect(host.textContent).not.toContain("123456789012345678");
});

it("shows channel actions only after editing and blocks Ping until saved or discarded", async () => {
  mock.api.mockResolvedValue({
    ...state,
    channels: [
      ...state.channels,
      { id: "987654321098765432", name: "other", type: 0, can_send: true },
    ],
  });
  await mount();
  expect(button("Save channel")).toBeUndefined();
  expect(button("Discard")).toBeUndefined();
  expect(host.textContent).not.toContain(
    "Send permission is checked before every message.",
  );
  await pickOption(allPickers(host)[0], "#other");
  expect(button("Save channel")).toBeTruthy();
  expect(button("Discard")).toBeTruthy();
  expect(button("Ping 26 missing").disabled).toBe(true);
  await act(async () => button("Ping 26 missing").click());
  expect(
    mock.api.mock.calls.some((c) => String(c[0]).endsWith("/preview")),
  ).toBe(false);
  await act(async () => button("Discard").click());
  expect(button("Save channel")).toBeUndefined();
  expect(button("Ping 26 missing").disabled).toBe(false);
});

it("blocks live preview and replaces the zero label while locations are pending or unavailable", async () => {
  await act(async () =>
    root.render(
      <DeclarationPingPanel
        seasonId="1"
        pool="lazy"
        missing={26}
        locationStatus="checking"
      />,
    ),
  );
  await flush();
  expect(button("Checking locations…").disabled).toBe(true);
  expect(button("Checking locations…").getAttribute("aria-busy")).toBe("true");
  expect(host.textContent).not.toContain("Ping 0 missing");
  await act(async () => button("Checking locations…").click());
  expect(mock.api.mock.calls.some((c) => c[1] === "POST")).toBe(false);
  await act(async () =>
    root.render(
      <DeclarationPingPanel
        seasonId="1"
        pool="lazy"
        missing={0}
        locationStatus="unavailable"
      />,
    ),
  );
  expect(button("Locations unavailable").disabled).toBe(true);
  expect(button("Locations unavailable").hasAttribute("aria-busy")).toBe(false);
  await act(async () =>
    root.render(<DeclarationPingPanel seasonId="1" pool="lazy" missing={26} />),
  );
  expect(button("Ping 26 missing").disabled).toBe(false);
  await act(async () =>
    root.render(<DeclarationPingPanel seasonId="1" pool="lazy" missing={0} />),
  );
  expect(button("Ping 0 missing").disabled).toBe(true);
});

it("starts closed, exposes the last confirmed ping in its summary and never previews on open", async () => {
  mock.api.mockResolvedValue({
    ...state,
    history: [
      {
        token: "b".repeat(32),
        actor_id: "owner",
        state: "done",
        created_at: 1780000000,
        count: 26,
        chunks: 1,
        posted: [{ chunk: 0, message_id: "456789012345678901" }],
        attempting: null,
        channel: state.channel,
      },
    ],
  });
  await mount();
  const disclosure = host.querySelector<HTMLDetailsElement>(
    ".declaration-ping-panel",
  )!;
  expect(disclosure.open).toBe(false);
  expect(disclosure.querySelector("summary")?.textContent).toContain(
    "Last pinged",
  );
  await act(async () => {
    disclosure.open = true;
    disclosure.dispatchEvent(new Event("toggle"));
  });
  expect(disclosure.open).toBe(true);
  expect(mock.api.mock.calls.some((call) => call[1] === "POST")).toBe(false);
});

it("keeps a load error discoverable instead of hiding it in a closed section", async () => {
  mock.api.mockRejectedValue(new Error("Settings unavailable"));
  await mount();
  const disclosure = host.querySelector<HTMLDetailsElement>(
    ".declaration-ping-panel",
  )!;
  expect(disclosure.open).toBe(true);
  expect(host.querySelector("[role=alert]")?.textContent).toContain(
    "Settings unavailable",
  );
});

it("does not claim a test receipt pinged real members", async () => {
  mock.api.mockResolvedValue({
    ...state,
    history: [
      {
        test: true,
        token: "c".repeat(32),
        actor_id: "owner",
        state: "done",
        created_at: 1780000000,
        count: 26,
        chunks: 0,
        posted: [],
        attempting: null,
        channel: state.channel,
      },
    ],
  });
  await mount();
  expect(host.querySelector("summary")?.textContent).toContain(
    "Last no-ping test",
  );
  expect(host.querySelector("summary")?.textContent).not.toContain(
    "Last pinged",
  );
});

it("forces an active uncertain receipt open and exposes its attention target", async () => {
  mock.api.mockResolvedValue({
    ...state,
    active: {
      token: "d".repeat(32),
      actor_id: "owner",
      state: "uncertain",
      error: "May have been accepted",
      created_at: 1780000000,
      count: 26,
      chunks: 1,
      posted: [],
      attempting: 0,
      channel: state.channel,
    },
  });
  const attention = vi.fn();
  await act(async () =>
    root.render(
      <DeclarationPingPanel
        seasonId="1"
        pool="lazy"
        missing={26}
        onAttentionChange={attention}
      />,
    ),
  );
  await flush();
  expect(
    host.querySelector<HTMLDetailsElement>(".declaration-ping-panel")?.open,
  ).toBe(true);
  const detail = attention.mock.calls.at(-1)![0];
  expect(detail.message).toContain("May have been accepted");
  await act(async () => detail.reveal());
  expect(document.activeElement).toBe(
    host.querySelector('[tabindex="-1"][role="status"]'),
  );
  expect(mock.api.mock.calls.some((call) => call[1] === "POST")).toBe(false);
});

it("stops the checking caption after settings fail and reveals the focused error", async () => {
  mock.api.mockRejectedValue(new Error("Settings unavailable"));
  const attention = vi.fn();
  await act(async () =>
    root.render(
      <DeclarationPingPanel
        seasonId="1"
        pool="lazy"
        missing={26}
        onAttentionChange={attention}
      />,
    ),
  );
  await flush();
  expect(host.querySelector("summary")?.textContent).not.toContain(
    "Checking last ping",
  );
  expect(host.querySelector("summary")?.textContent).toContain(
    "Ping settings unavailable",
  );
  const detail = attention.mock.calls.at(-1)![0];
  expect(detail.message).toBe("Settings unavailable");
  await act(async () => detail.reveal());
  expect(document.activeElement).toBe(host.querySelector('[role="alert"]'));
});
it("suspends active-send status offscreen and coalesces return signals into one catch-up", async () => {
  vi.useFakeTimers();
  let hidden = false;
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
  const active = {
    token: review.token,
    actor_id: "owner",
    state: "sending",
    created_at: 1,
    count: 26,
    chunks: 1,
    posted: [],
    attempting: null,
    channel: state.channel,
  };
  mock.api.mockResolvedValue({ ...state, active });
  try {
    await act(async () =>
      root.render(
        <DeclarationPingPanel seasonId="1" pool="lazy" missing={26} />,
      ),
    );
    expect(mock.api).toHaveBeenCalledTimes(1);
    hidden = true;
    await act(async () =>
      document.dispatchEvent(new Event("visibilitychange")),
    );
    await act(async () => vi.advanceTimersByTimeAsync(12000));
    expect(mock.api).toHaveBeenCalledTimes(1);
    hidden = false;
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      window.dispatchEvent(new Event("focus"));
      await vi.advanceTimersByTimeAsync(32);
    });
    expect(mock.api).toHaveBeenCalledTimes(2);
    mock.api.mockResolvedValue({
      ...state,
      history: [{ ...active, state: "done" }],
    });
    await act(async () => vi.advanceTimersByTimeAsync(3032));
    expect(mock.api).toHaveBeenCalledTimes(3);
    await act(async () => vi.advanceTimersByTimeAsync(9000));
    expect(mock.api).toHaveBeenCalledTimes(3);
    expect(mock.api.mock.calls.every((call) => call[1] === "GET")).toBe(true);
  } finally {
    vi.useRealTimers();
  }
});
it("recomputes cooldown from wall time after a hidden minute without extending its deadline", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-11-03T12:00:00Z"));
  let hidden = false;
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
  mock.api.mockResolvedValue({
    ...state,
    cooldown_until: Date.now() / 1000 + 90,
  });
  try {
    await act(async () =>
      root.render(
        <DeclarationPingPanel seasonId="1" pool="lazy" missing={26} />,
      ),
    );
    expect(host.textContent).toContain("Next ping available in 2 min.");
    hidden = true;
    await act(async () =>
      document.dispatchEvent(new Event("visibilitychange")),
    );
    await act(async () => vi.advanceTimersByTimeAsync(60000));
    expect(mock.api).toHaveBeenCalledTimes(1);
    hidden = false;
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(32);
    });
    expect(host.textContent).toContain("Next ping available in 1 min.");
    await act(async () => vi.advanceTimersByTimeAsync(30032));
    expect(host.textContent).not.toContain("Next ping available in");
    expect(mock.api.mock.calls.every((call) => call[1] === "GET")).toBe(true);
  } finally {
    vi.useRealTimers();
  }
});

it("does not mark an unavailable label while an older preview is still pending", async () => {
  await mount();
  let finish!: (value: unknown) => void;
  mock.api.mockImplementation((path: string) =>
    path.endsWith("/preview")
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : Promise.resolve(state),
  );
  await act(async () => button("Ping 26 missing").click());
  expect(button("Checking…").getAttribute("aria-busy")).toBe("true");
  await act(async () =>
    root.render(
      <DeclarationPingPanel
        seasonId="1"
        pool="lazy"
        missing={26}
        locationStatus="unavailable"
      />,
    ),
  );
  expect(button("Locations unavailable").disabled).toBe(true);
  expect(button("Locations unavailable").hasAttribute("aria-busy")).toBe(false);
  await act(async () => finish(review));
});

it("keeps ping history accessible after every hosting clan starts", async () => {
  mock.api.mockResolvedValue({
    ...state,
    history: [
      {
        token: review.token,
        actor_id: "owner",
        state: "done",
        created_at: 1,
        count: 26,
        chunks: 1,
        posted: [{ chunk: 0, message_id: "456789012345678901" }],
        attempting: null,
        channel: state.channel,
      },
    ],
  });
  await act(async () =>
    root.render(
      <DeclarationPingPanel seasonId="1" pool="lazy" missing={0} allStarted />,
    ),
  );
  await flush();
  expect(host.textContent).toContain("CWL started");
  expect(host.textContent).toContain("456789012345678901");
  expect(
    [...host.querySelectorAll("button")].some((b) =>
      /Ping \d+ missing|Send again/.test(b.textContent || ""),
    ),
  ).toBe(false);
  expect(mock.api.mock.calls.every((call) => call[1] === "GET")).toBe(true);
});
