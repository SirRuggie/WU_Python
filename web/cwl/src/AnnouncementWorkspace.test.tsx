// @vitest-environment happy-dom
import * as manageBridge from "./manageBridge";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import ManageBridgeWorkspace from "./ManageBridgeWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
import type { ManageBridge } from "./manageBridge";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./DiscordMessagePreview", () => ({
  default: () => <div>Discord preview</div>,
}));
vi.mock("./ChannelCombobox", () => ({
  default: ({
    label,
    value,
    onChange,
    disabled,
  }: {
    label: string;
    value: string;
    onChange: (v: string) => void;
    disabled: boolean;
  }) => (
    <input
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));
let host: HTMLDivElement,
  root: ReturnType<typeof createRoot>,
  bridge: ManageBridge;
const dirty = vi.fn();
const channels = [
  { id: "111111111111111111", name: "main-cwl" },
  { id: "222222222222222222", name: "lazy-cwl" },
];
const button = (text: string, scope: ParentNode = document) =>
  [...scope.querySelectorAll("button")].find(
    (b) =>
      b.textContent === text ||
      b.getAttribute("aria-label") ===
        (text === "Refresh status" ? "Refresh" : text),
  )!;
async function click(text: string, scope: ParentNode = document) {
  await act(async () => button(text, scope).click());
}
async function mount(owner = true, refreshTarget?: HTMLElement) {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner, permissions: [] }}>
        <ManageBridgeWorkspace
          refreshTarget={refreshTarget}
          seasonId="1"
          seasonLabel="November 2026"
          publicationVersion={2}
          onDirty={dirty}
        />
      </DashboardPermissions.Provider>,
    ),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api.mockReset();
  dirty.mockReset();
  const pool = {
    title: "CWL roster",
    body: "Your roster is ready",
    media_url: null,
    buttons: [],
    role_ids: ["333333333333333333"],
    enabled: true,
    delivery: null,
    roster_url: "https://example.test/assignments?season=1",
  };
  bridge = {
    cycle: "2026-11",
    generation: "g1",
    worker_ready: true,
    published_version: 2,
    pools: {
      main: { ...pool, channel_id: channels[0].id },
      lazy: { ...pool, channel_id: channels[1].id },
    },
  };
  api.mockImplementation(
    async (path: string, method?: string, body?: Record<string, unknown>) => {
      if (method === "POST" && path.endsWith("/bind")) {
        bridge = { ...bridge, cycle: body!.cycle as string };
        return {};
      }
      if (method === "PATCH") {
        const pool = path.includes("/main") ? "main" : "lazy";
        bridge = {
          ...bridge,
          generation: "g2",
          pools: {
            ...bridge.pools,
            [pool]: { ...bridge.pools[pool], ...body },
          },
        };
        return {};
      }
      if (method === "POST" && path.endsWith("/send"))
        return { delivery: { status: "pending" } };
      if (path.includes("manage-bridge")) return structuredClone(bridge);
      if (path.endsWith("roles"))
        return { roles: [{ id: "333333333333333333", name: "CWL players" }] };
      return { channels };
    },
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
it("loads the derived month only on tap, then confirms a linked change once", async () => {
  bridge.cycle = null;
  await mount();
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
  await click("Load November 2026");
  expect(api.mock.calls.filter((c) => c[1] === "POST")).toEqual([
    ["/seasons/1/manage-bridge/bind", "POST", { cycle: "2026-11" }],
  ]);
  bridge.cycle = "2026-12";
  await click("Refresh status");
  await click("Change");
  const input = host.querySelector<HTMLInputElement>('input[type="month"]')!;
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!;
    setter.call(input, "2027-01");
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click("Change month");
  expect(document.querySelectorAll(".confirm-dialog")).toHaveLength(1);
  expect(document.querySelector(".confirm-dialog")?.textContent).toContain(
    "from December 2026 to January 2027",
  );
  await click("Cancel");
  expect(api.mock.calls.filter((c) => c[1] === "POST")).toHaveLength(1);
});
it("shows both cards without tabs, opens Preview and an unsaved prefilled Edit", async () => {
  vi.spyOn(manageBridge, "isSecureOrigin").mockReturnValue(true);
  bridge.pools.main.roster_url = "";
  await mount();
  expect(host.querySelectorAll(".announcement-pool-card")).toHaveLength(2);
  expect(host.querySelector('[role="tablist"]')).toBeNull();
  await click("Preview");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Discord preview",
  );
  await click("Close ×");
  await click("Edit");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "/assignments?season=1",
  );
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Unsaved changes",
  );
  expect(dirty).toHaveBeenLastCalledWith(true);
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
});
it("keeps custom links and saving uses the current generation without sending", async () => {
  bridge.pools.main.roster_url = "https://custom.test/roster";
  await mount();
  await click("Edit");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "https://custom.test/roster",
  );
  expect(button("Save message").disabled).toBe(true);
  const textarea = document.querySelector("textarea")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      "value",
    )!.set!.call(textarea, "Changed message");
    textarea.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("Save message");
  expect(api.mock.calls.find((c) => c[1] === "PATCH")?.[2]).toMatchObject({
    generation: "g1",
    body: "Changed message",
    roster_url: "https://custom.test/roster",
  });
  expect(api.mock.calls.some((c) => c[0].endsWith("/send"))).toBe(false);
});
it("reviews only ready pools and reports partial results; duplicate confirm cannot queue twice", async () => {
  await mount();
  expect(button("Send")).toBeUndefined();
  await click("Review and send");
  expect(
    document.querySelectorAll(".announcement-send-review section"),
  ).toHaveLength(2);
  const original = api.getMockImplementation()!;
  api.mockImplementation(async (...args: unknown[]) => {
    if (String(args[0]).endsWith("/lazy/send"))
      throw new Error("Changed by another staff member");
    return original(...args);
  });
  const confirm = button("Send Main and Lazy");
  await act(async () => {
    confirm.click();
    confirm.click();
  });
  expect(
    api.mock.calls.filter((c) => String(c[0]).endsWith("/send")),
  ).toHaveLength(2);
  expect(host.textContent).toContain("Main CWL send requested.");
  expect(host.textContent).toContain("Changed by another staff member");
});
it("offers Retry only for the ready failed pool and never for sent or uncertain", async () => {
  bridge.pools.main.delivery = { status: "sent" };
  bridge.pools.lazy.delivery = { status: "failed" };
  await mount();
  const cards = host.querySelectorAll(".announcement-pool-card");
  expect(cards[0].textContent).toContain("Check posted message");
  expect(
    [...cards[0].querySelectorAll("button")].some(
      (button) => button.textContent === "Review and retry",
    ),
  ).toBe(false);
  expect(
    [...cards[1].querySelectorAll("button")].filter(
      (button) => button.textContent === "Review and retry",
    ),
  ).toHaveLength(1);
  await click("Review and send");
  expect(
    document.querySelectorAll(".announcement-send-review section"),
  ).toHaveLength(1);
  await click("Cancel");
  expect(button("Review and retry")).toBeDefined();
});
it("without cwl_send no editing, binding, or send is enabled", async () => {
  await mount(false);
  expect(button("Edit")).toBeUndefined();
  expect(button("Review and send").disabled).toBe(true);
  expect(button("Change")).toBeUndefined();
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
});
it("refresh with edits is one Cancel-first confirmation and Cancel preserves edits", async () => {
  vi.spyOn(manageBridge, "isSecureOrigin").mockReturnValue(true);
  bridge.pools.main.roster_url = "";
  await mount();
  await click("Edit");
  const close =
    document.querySelector<HTMLButtonElement>(".action-panel-close") ||
    [...document.querySelectorAll<HTMLButtonElement>("dialog button")].find(
      (b) =>
        b.getAttribute("aria-label")?.includes("Close") ||
        b.textContent === "Close",
    )!;
  await act(async () => close.click());
  await click("Refresh status");
  expect(document.querySelector(".confirm-dialog")?.textContent).toContain(
    "Discard unsaved announcement edits and reload?",
  );
  await click("Cancel");
  expect(dirty).toHaveBeenLastCalledWith(true);
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
  expect(
    [...host.querySelectorAll("button")].filter(
      (b) => b.getAttribute("aria-label") === "Refresh",
    ),
  ).toHaveLength(1);
});
it("test send requires the no-pings confirmation and cannot queue a real announcement", async () => {
  await mount();
  await act(async () => {
    const tests = host.querySelector<HTMLDetailsElement>(
      ".announcement-tests",
    )!;
    tests.open = true;
    tests.dispatchEvent(new Event("toggle"));
  });
  const field = host.querySelector<HTMLInputElement>(
    'input[aria-label="Main CWL test channel"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(field, channels[0].id);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("Send Main test");
  expect(document.querySelector(".confirm-dialog")?.textContent).toContain(
    "Send a Main test to #main-cwl? No roles are pinged and the real announcement stays unsent.",
  );
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
  await click("Cancel");
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
  await click("Send Main test");
  await click("Confirm");
  expect(api.mock.calls.filter((c) => c[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.find((c) => c[1] === "POST")?.[0]).toBe(
    "/seasons/1/manage-bridge/main/test",
  );
});
it("bot unavailable prevents all sends, and loading explains the wait without hiding the header", async () => {
  bridge.worker_ready = false;
  await mount();
  expect(host.textContent).toContain(
    "Discord actions are restarting or offline. Refresh status in a minute.",
  );
  expect(button("Review and send").disabled).toBe(true);
  expect(host.textContent).not.toContain("Sender ready");
});
it("HTTP origins leave an empty roster link untouched", async () => {
  expect(manageBridge.isSecureOrigin()).toBe(false);
  bridge.pools.main.roster_url = "";
  await mount();
  await click("Edit");
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(button("Save message").disabled).toBe(true);
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
});
it("a test-send guard closes the confirmation and explains why nothing was sent", async () => {
  await mount();
  await act(async () => {
    const tests = host.querySelector<HTMLDetailsElement>(
      ".announcement-tests",
    )!;
    tests.open = true;
    tests.dispatchEvent(new Event("toggle"));
  });
  const field = host.querySelector<HTMLInputElement>(
    'input[aria-label="Main CWL test channel"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(field, channels[0].id);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("Send Main test");
  await mount(false);
  await click("Confirm");
  expect(document.querySelector(".confirm-dialog")).toBeNull();
  expect(host.textContent).toContain("Test not sent:");
  expect(api.mock.calls.some((c) => c[1])).toBe(false);
});

it("normal review lists the current publication in order, not a stale frozen plan", async () => {
  bridge.pools.main.sequence = {
    sequence_id: "old",
    status: "stopped",
    announcement_confirmed: false,
    error: null,
    version: 1,
    channel_id: channels[0].id,
    closing: null,
    clans: [{ tag: "#OLD", name: "Old clan", pages: 1, status: "pending" }],
    published_clans: [
      { tag: "#NEW1", name: "Current first", pages: 1 },
      { tag: "#NEW2", name: "Current second", pages: 2 },
    ],
  };
  await mount();
  await click("Review and send");
  const text = document.querySelector(
    ".announcement-send-review",
  )!.textContent!;
  expect(text).toContain("Current first");
  expect(text).toContain("Current second");
  expect(text.indexOf("Current first")).toBeLessThan(
    text.indexOf("Current second"),
  );
  expect(text).not.toContain("Old clan");
  await click("Cancel");
  expect(
    api.mock.calls.some((c) => c[1] === "POST" && c[0].endsWith("/send")),
  ).toBe(false);
});

it.each([null, { status: "failed" } as const])(
  "per-pool Send/Retry opens review without writing (%s)",
  async (delivery) => {
    bridge.pools.main.delivery = { status: "sent" };
    bridge.pools.lazy.delivery = delivery;
    await mount();
    await click(delivery ? "Review and retry" : "Review and send");
    expect(
      document.querySelectorAll(".announcement-send-review section"),
    ).toHaveLength(1);
    expect(api.mock.calls.filter((c) => c[1] === "POST")).toHaveLength(0);
    await click("Cancel");
    expect(api.mock.calls.filter((c) => c[1] === "POST")).toHaveLength(0);
  },
);

it("hides saved channel IDs when the channel-name lookup fails", async () => {
  const original = api.getMockImplementation()!;
  api.mockImplementation(async (...args) => {
    const path = String(args[0]);
    if (path.endsWith("announcement-channels"))
      throw new Error("Fixture names unavailable");
    return original(...args);
  });
  await mount();
  expect(host.textContent).toContain("Unknown channel");
  expect(host.textContent).not.toMatch(/\b\d{17,20}\b/);
  expect(
    api.mock.calls.every(([, method]) => !method || method === "GET"),
  ).toBe(true);
});

const automaticRun = {
  state: "running" as const,
  target_version: 4,
  step: 3,
  total: 7,
  current_clan: "W. U. Lazy.131",
  error: null,
};
it("shows the automatic run as one pool status instead of old announcement/sequence status", async () => {
  bridge.pools.main.delivery = {
    status: "sent",
    sent_at: "2026-12-01T15:05:00Z",
    publication_version: 1,
  };
  bridge.pools.main.image_update = automaticRun;
  bridge.pools.main.sequence = {
    sequence_id: "old",
    status: "complete",
    announcement_confirmed: true,
    version: 1,
    error: null,
    channel_id: channels[0].id,
    clans: [],
  };
  await mount();
  const card =
    host.querySelector('[aria-label="Main CWL"]') ||
    host.querySelector(".announcement-pool-card");
  expect(card?.textContent).toContain("Posting 3 of 7");
  expect(card?.textContent).not.toContain(
    "Clan images and closing note posted",
  );
  expect(
    [...card!.querySelectorAll('[role="status"]')].filter(
      (node) => !node.closest("details:not([open])"),
    ),
  ).toHaveLength(1);
  expect(host.textContent).not.toContain("Members now see version");
  expect(host.textContent).toContain(
    "Publishing updates clan images for sent announcements. It never pings.",
  );
});
it("shows stopped Retry only with send permission and leaves uncertain work check-first", async () => {
  bridge.pools.main.delivery = { status: "sent" };
  bridge.pools.main.image_update = {
    ...automaticRun,
    state: "stopped",
    error: "Access changed",
  };
  await mount();
  expect(button("Resume")).toBeDefined();
  expect(host.textContent).toContain("Stopped at W. U. Lazy.131");
  await mount(false);
  expect(button("Resume")).toBeUndefined();
  expect(host.textContent).toContain("Stopped at W. U. Lazy.131");
  bridge.pools.main.image_update = { ...automaticRun, state: "uncertain" };
  await mount();
  await click("Refresh status");
  expect(button("Resume")).toBeUndefined();
  expect(host.textContent).toContain("W. U. Lazy.131 may already have posted.");
});
it("polls automatic image work every five seconds only while visible and stops at completion", async () => {
  vi.useFakeTimers();
  try {
    bridge.pools.main.delivery = { status: "sent" };
    bridge.pools.main.image_update = { ...automaticRun, state: "queued" };
    await mount();
    const reads = () =>
      api.mock.calls.filter(
        ([path, method]) => path === "/seasons/1/manage-bridge" && !method,
      ).length;
    const first = reads();
    await act(async () => vi.advanceTimersByTimeAsync(5000));
    expect(reads()).toBe(first + 1);
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    await act(async () =>
      document.dispatchEvent(new Event("visibilitychange")),
    );
    await act(async () => vi.advanceTimersByTimeAsync(15000));
    expect(reads()).toBe(first + 1);
    bridge.pools.main.image_update = { ...automaticRun, state: "complete" };
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
    await act(async () =>
      document.dispatchEvent(new Event("visibilitychange")),
    );
    expect(reads()).toBe(first + 2);
    expect(host.textContent).toContain("Sent");
    await act(async () => vi.advanceTimersByTimeAsync(15000));
    expect(reads()).toBe(first + 2);
  } finally {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
    vi.useRealTimers();
  }
});

it("uses closing check-first recovery when the automatic run requires it", async () => {
  bridge.pools.main.delivery = { status: "sent" };
  bridge.pools.main.image_update = {
    ...automaticRun,
    state: "uncertain",
    current_clan: "Closing note",
    closing_recovery_required: true,
    recovery_revision: "closing-review",
  };
  await mount();
  await click("Check Discord");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "The closing note may already have posted",
  );
  expect(document.querySelector("dialog")?.textContent).toContain("#main-cwl");
  expect(host.textContent).not.toContain("closing-review");
  expect(button("Resume")).toBeUndefined();
  expect(
    document
      .querySelector("dialog a.announcement-result-link")
      ?.getAttribute("href"),
  ).toBe("https://discord.com/channels/644963518025826315/111111111111111111");
  expect(api.mock.calls.some(([, method]) => method === "POST")).toBe(false);
});

it("places the existing refresh in the page header target and preserves its read-only action", async () => {
  const target = document.createElement("div");
  host.before(target);
  try {
    await mount(true, target);
    expect(host.querySelector('[aria-label="Refresh"]')).toBeNull();
    expect(target.querySelectorAll('[aria-label="Refresh"]')).toHaveLength(1);
    api.mockClear();
    await click("Refresh status", target);
    expect(
      api.mock.calls.some(([path]) => String(path).includes("manage-bridge")),
    ).toBe(true);
    expect(
      api.mock.calls.some(([, method]) => method && method !== "GET"),
    ).toBe(false);
  } finally {
    target.remove();
  }
});

it("keeps both pool cards and their actions while a later read is pending, then retains status on failure", async () => {
  await mount();
  const cards = [...host.querySelectorAll(".announcement-pool-card")];
  const lazyActions = cards[1].querySelector(".announcement-card-actions");
  const original = api.getMockImplementation()!;
  let reject!: (error: Error) => void;
  api.mockImplementation(async (...args) =>
    args[0] === "/seasons/1/manage-bridge" && !args[1]
      ? new Promise((_, fail) => {
          reject = fail;
        })
      : original(...args),
  );
  await click("Refresh status");
  expect(host.textContent).not.toContain("Checking announcement settings…");
  expect(host.querySelectorAll(".announcement-pool-card")[1]).toBe(cards[1]);
  expect(cards[1].querySelector(".announcement-card-actions")).toBe(
    lazyActions,
  );
  expect(button("Review and send").disabled).toBe(true);
  await act(async () => reject(new Error("Fixture read failed")));
  expect(host.textContent).toContain("Last status shown");
  expect(cards[0].textContent).toContain("Not sent");
  expect(api.mock.calls.some(([, method]) => method === "POST")).toBe(false);
});

it("shows a completed month only after both closing notes and gives the declaration action", async () => {
  for (const pool of ["main", "lazy"] as const) {
    bridge.pools[pool].delivery = { status: "sent" };
    bridge.pools[pool].sequence = {
      sequence_id: pool,
      status: "complete",
      announcement_confirmed: true,
      version: 2,
      channel_id: bridge.pools[pool].channel_id,
      error: null,
      clans: [],
      closing: { request_id: pool + "close", status: "posted", error: null },
    };
  }
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ManageBridgeWorkspace
          seasonId="1"
          seasonLabel="November 2026"
          publicationVersion={2}
          onDeclaration={() => {}}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  expect(host.textContent).toContain("✓ Main and Lazy sent");
  expect(button("Review and send")).toBeUndefined();
  expect(host.textContent).not.toContain("No pools are ready");
  expect(
    host.querySelector(".announcement-next-complete")?.textContent,
  ).toContain("Next: Declaration check");
  bridge.pools.lazy.sequence!.closing!.status = "uncertain";
  await click("Refresh status");
  expect(host.textContent).not.toContain("✓ Main and Lazy sent");
  expect(host.textContent).toContain("Lazy not finished yet");
});

it("shows just one Edit per card and a closed page Tests section", async () => {
  bridge.pools.main.delivery = { status: "sent" };
  await mount();
  const cards = host.querySelectorAll(".announcement-pool-card");
  for (const card of cards)
    expect(
      [...card.querySelectorAll("button")].filter(
        (b) => b.textContent === "Edit",
      ),
    ).toHaveLength(1);
  expect(
    host.querySelector<HTMLDetailsElement>(".announcement-tests")?.open,
  ).toBe(false);
  await click("Edit", cards[0]);
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Edit Main roster post",
  );
  expect(document.querySelector("dialog")?.textContent).not.toContain(
    "message is locked",
  );
});

it("sends only the checked pool and puts its result into one shared result dialog", async () => {
  await mount();
  await click("Review and send");
  const main = document.querySelector<HTMLInputElement>(
    '.announcement-send-review section[aria-label="Main CWL send review"] input[type="checkbox"]',
  )!;
  await act(async () => main.click());
  await click("Send Lazy");
  expect(
    api.mock.calls
      .filter(([path, method]) => method === "POST" && path.endsWith("/send"))
      .map(([path]) => path),
  ).toEqual(["/seasons/1/manage-bridge/lazy/send"]);
  expect(document.querySelectorAll(".confirm-dialog")).toHaveLength(1);
  expect(document.querySelector(".confirm-dialog")?.textContent).toContain(
    "Lazy CWL",
  );
  expect(document.querySelector(".confirm-dialog")?.textContent).not.toContain(
    "Main CWL result",
  );
});

it("keeps tests unloaded until their disclosure opens and disables editing an in-flight post", async () => {
  bridge.pools.main.delivery = { status: "pending" };
  await mount();
  expect(
    api.mock.calls.some(([path]) =>
      path.endsWith("/announcement-test-channel"),
    ),
  ).toBe(false);
  const card = host.querySelector(".announcement-pool-card")!;
  expect(button("Edit", card).disabled).toBe(true);
  expect(host.textContent).not.toContain("message is locked");
});

it.each(["stopped", "awaiting_announcement"])(
  "prioritizes unresolved announcement delivery over %s images",
  async (state) => {
    for (const delivery of ["uncertain", "failed", "stale"] as const) {
      bridge.pools.main.delivery = {
        status: delivery,
        error: "Announcement problem",
      };
      bridge.pools.main.sequence = {
        sequence_id: "seq",
        error: null,
        status: state as "stopped",
        announcement_confirmed: false,
        version: 2,
        channel_id: channels[0].id,
        clans: [
          {
            tag: "#A",
            name: "Alpha",
            pages: 1,
            status: "not_started",
            request_id: "a",
          },
        ],
      };
      await mount();
      await click("Refresh status");
      const card = host.querySelector(".announcement-pool-card")!;
      expect(card.querySelector("[role=status]")?.textContent).toBe(
        delivery === "uncertain" ? "Check Discord" : "Failed",
      );
      expect(card.textContent).not.toContain("Stopped at");
      const actions = card.querySelectorAll(
        ".announcement-status-line button, .announcement-status-line a",
      );
      expect(actions).toHaveLength(1);
      expect(actions[0].textContent).toContain(
        delivery === "uncertain" ? "Open Discord" : "Review and retry",
      );
    }
  },
);
it("does not link to Discord for a neutral unsent announcement", async () => {
  await mount();
  for (const card of host.querySelectorAll(".announcement-pool-card"))
    expect(card.querySelectorAll(".announcement-status-line a")).toHaveLength(
      0,
    );
});

it("keeps Tests open while a portalled image test needs attention", async () => {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ManageBridgeWorkspace
          seasonId="1"
          publicationVersion={2}
          imageTestAttention
        />
      </DashboardPermissions.Provider>,
    ),
  );
  const tests = host.querySelector<HTMLDetailsElement>(".announcement-tests")!;
  expect(tests.open).toBe(true);
  await act(async () => {
    tests.open = false;
    tests.dispatchEvent(new Event("toggle"));
  });
  expect(tests.open).toBe(true);
});

it("shows an initial read failure with Retry and no false prior status", async () => {
  const original = api.getMockImplementation()!;
  let fail = true;
  api.mockImplementation(async (...args) => {
    if (fail && args[0] === "/seasons/1/manage-bridge")
      throw new Error("Initial read unavailable");
    return original(...args);
  });
  await mount();
  expect(host.querySelector(".load-error")?.textContent).toContain(
    "Initial read unavailable",
  );
  expect(host.textContent).not.toContain("Last status shown");
  expect(host.querySelector(".announcement-update-failure")).toBeNull();
  fail = false;
  const retry = [...host.querySelectorAll(".load-error button")].find(
    (b) => b.textContent === "Try again",
  )!;
  await act(async () => (retry as HTMLButtonElement).click());
  expect(host.querySelectorAll(".announcement-pool-card")).toHaveLength(2);
});
it("replaces Updated with inline failed-read details and restores it after recovery", async () => {
  await mount();
  const original = api.getMockImplementation()!;
  let fail = true;
  api.mockImplementation(async (...args) => {
    if (fail && args[0] === "/seasons/1/manage-bridge")
      throw new Error("Fixture error details");
    return original(...args);
  });
  await click("Refresh status");
  const status = host.querySelector(".refresh-control-status")!;
  expect(status.querySelector("summary")?.textContent).toBe("Update failed");
  expect(status.textContent).not.toContain("Updated ");
  expect(status.querySelector("details")?.open).toBe(false);
  expect(status.textContent).toContain("Fixture error details");
  fail = false;
  await click("Refresh status");
  expect(host.querySelector(".announcement-update-failure")).toBeNull();
});
