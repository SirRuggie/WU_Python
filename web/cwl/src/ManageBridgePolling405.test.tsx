// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi, type Mock } from "vitest";
import ManageBridgeWorkspace from "./ManageBridgeWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
import { ApiError } from "./api";
import type { ManageBridge } from "./manageBridge";

const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./DiscordMessagePreview", () => ({ default: () => null }));
vi.mock("./ChannelCombobox", () => ({ default: () => null }));
let root: ReturnType<typeof createRoot>;
let host: HTMLDivElement;
let reads: Mock<(path: string) => Promise<ManageBridge>>;
const bridge = (count = 0, status = "ready"): ManageBridge => {
  const pool = {
    channel_id: "111111111111111111",
    title: "Roster",
    body: "Saved message",
    media_url: null,
    buttons: [],
    role_ids: [],
    enabled: true,
    delivery: status === "complete" ? { status: "sent" as const } : null,
    roster_url: "https://example.test/roster",
  };
  return {
    cycle: "2026-12",
    generation: "r1",
    worker_ready: true,
    published_version: 2,
    pools: {
      main: {
        ...pool,
        sequence: {
          sequence_id: "main-sequence",
          status: status as "ready",
          announcement_confirmed: true,
          version: 2,
          channel_id: pool.channel_id,
          error: status === "stopped" ? "Fixture stop" : null,
          closing:
            status === "complete"
              ? { request_id: "closing-request", status: "posted", error: null }
              : undefined,
          clans: ["Alpha", "Bravo"].map((name, index) => ({
            tag: `#${name}`,
            name,
            request_id: `${name}-request`,
            pages: 1,
            status: index < count ? "posted" : "not_started",
          })),
        },
      },
      lazy: { ...pool, channel_id: "222222222222222222" },
    },
  };
};
async function mount(seasonId = "1") {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ManageBridgeWorkspace seasonId={seasonId} publicationVersion={2} />
      </DashboardPermissions.Provider>,
    ),
  );
}
const mainStatus = () =>
  host.querySelector(".announcement-pool-card [role=status]")?.textContent;
async function tick(ms: number) {
  await act(async () => vi.advanceTimersByTimeAsync(ms));
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.useFakeTimers();
  vi.clearAllMocks();
  Object.defineProperty(document, "hidden", {
    configurable: true,
    value: false,
  });
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  reads = vi.fn().mockResolvedValue(bridge());
  api.mockImplementation((path: string, method?: string) => {
    if (path.endsWith("/manage-bridge") && (!method || method === "GET"))
      return reads(path);
    if (path.includes("roles")) return Promise.resolve({ roles: [] });
    if (path.includes("channels")) return Promise.resolve({ channels: [] });
    return Promise.resolve({});
  });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
});
it("continues to Done after one 503 without a user action", async () => {
  reads
    .mockResolvedValueOnce(bridge())
    .mockRejectedValueOnce(new ApiError("Temporarily unavailable", 503))
    .mockResolvedValueOnce(bridge(1))
    .mockResolvedValueOnce(bridge(2, "complete"));
  await mount();
  await tick(5000);
  expect(host.textContent).toContain("Temporarily unavailable");
  await tick(5000);
  expect(host.textContent).toContain("Posting 2 of 4");
  await tick(5000);
  expect(mainStatus()).toBe("Sent");
  expect(reads).toHaveBeenCalledTimes(4);
  expect(api.mock.calls.every((call) => !call[1])).toBe(true);
});

it("backs off 5, 10, 30, 30 seconds and resets after a successful read", async () => {
  reads
    .mockResolvedValueOnce(bridge())
    .mockRejectedValueOnce(new Error("offline"))
    .mockRejectedValueOnce(new ApiError("busy", 500))
    .mockRejectedValueOnce(new ApiError("busy", 502))
    .mockRejectedValueOnce(new ApiError("busy", 503))
    .mockResolvedValue(bridge(1));
  await mount();
  await tick(5000);
  for (const [delay, calls] of [
    [5000, 3],
    [10000, 4],
    [30000, 5],
    [30000, 6],
  ]) {
    await tick(delay - 1);
    expect(reads).toHaveBeenCalledTimes(calls - 1);
    await tick(1);
    expect(reads).toHaveBeenCalledTimes(calls);
  }
  await tick(4999);
  expect(reads).toHaveBeenCalledTimes(6);
  await tick(1);
  expect(reads).toHaveBeenCalledTimes(7);
});

it.each([400, 401, 403, 404, 409, 429])(
  "stops automatic reads after HTTP %s",
  async (status) => {
    reads
      .mockResolvedValueOnce(bridge())
      .mockRejectedValue(new ApiError("Denied", status));
    await mount();
    await tick(5000);
    await tick(120000);
    document.dispatchEvent(new Event("visibilitychange"));
    await tick(1);
    expect(reads).toHaveBeenCalledTimes(2);
    expect(host.textContent).toContain("Denied");
  },
);

it("pauses hidden reads and reads immediately when visible", async () => {
  await mount();
  await act(async () => {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await tick(60000);
  expect(reads).toHaveBeenCalledTimes(1);
  await act(async () => {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  expect(reads).toHaveBeenCalledTimes(2);
  await tick(5000);
  expect(reads).toHaveBeenCalledTimes(3);
});

it("serializes slow reads and repeated visibility events", async () => {
  let finish!: (value: ManageBridge) => void;
  reads.mockResolvedValueOnce(bridge(1)).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await mount();
  await tick(5000);
  await act(async () => {
    document.dispatchEvent(new Event("visibilitychange"));
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await tick(15000);
  expect(reads).toHaveBeenCalledTimes(2);
  expect(host.textContent).toContain("Posting 2 of 4");
  await act(async () => finish(bridge(2, "complete")));
  expect(mainStatus()).toBe("Sent");
  await tick(60000);
  expect(reads).toHaveBeenCalledTimes(2);
});

it("discards a late old-season result and serializes the new-season read", async () => {
  let finish!: (value: ManageBridge) => void;
  reads
    .mockResolvedValueOnce(bridge())
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValueOnce(bridge(1));
  await mount();
  await tick(5000);
  await mount("2");
  expect(reads).toHaveBeenCalledTimes(3);
  await act(async () => finish(bridge(2, "complete")));
  expect(reads).toHaveBeenCalledTimes(3);
  expect(reads.mock.calls[2][0]).toBe("/seasons/2/manage-bridge");
  expect(host.textContent).toContain("Posting 2 of 4");
  expect(mainStatus()).toBe("Posting 2 of 4");
});

it("discards a late result after unmount and leaves no poll timer", async () => {
  let finish!: (value: ManageBridge) => void;
  reads.mockResolvedValueOnce(bridge()).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await mount();
  await tick(5000);
  await act(async () => root.render(null));
  await act(async () => finish(bridge(2, "complete")));
  await tick(60000);
  expect(reads).toHaveBeenCalledTimes(2);
  expect(document.querySelector("dialog")).toBeNull();
});

it("keeps the open result dialog through a transient failure and completes it", async () => {
  reads
    .mockResolvedValueOnce(bridge(0, "stopped"))
    .mockResolvedValueOnce(bridge())
    .mockRejectedValueOnce(new ApiError("busy", 503))
    .mockResolvedValueOnce(bridge(2, "complete"));
  await mount();
  const click = async (name: string) =>
    act(async () => {
      [...document.querySelectorAll("button")]
        .reverse()
        .find((button) => button.textContent === name)!
        .click();
    });
  await click("Resume");
  await click("Resume");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Posting 0 of 2",
  );
  await tick(5000);
  const stale = document.querySelector("dialog [role=status]");
  expect(stale?.textContent).toContain(
    "Status is not up to date. Trying again…",
  );
  expect(stale?.getAttribute("aria-live")).toBe("polite");
  await tick(5000);
  expect(document.querySelector("dialog h2")?.textContent).toBe("Done");
  expect(document.querySelector("dialog")?.textContent).not.toContain(
    "Trying again",
  );
  await act(async () => {
    const close = [
      ...document.querySelectorAll<HTMLButtonElement>("dialog button"),
    ].find((button) => button.textContent === "Close")!;
    close.click();
    close.click();
  });
  expect(document.querySelector("dialog")).toBeNull();
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});

it("updates an open dialog to Posting stopped", async () => {
  reads
    .mockResolvedValueOnce(bridge(0, "stopped"))
    .mockResolvedValueOnce(bridge(1))
    .mockResolvedValueOnce(bridge(1, "stopped"));
  await mount();
  for (let index = 0; index < 2; index++)
    await act(async () => {
      [...document.querySelectorAll("button")]
        .reverse()
        .find((button) => button.textContent === "Resume")!
        .click();
    });
  await tick(5000);
  expect(document.querySelector("dialog h2")?.textContent).toBe(
    "Posting stopped",
  );
  await tick(60000);
  expect(reads).toHaveBeenCalledTimes(3);
});

it("retains an unsaved message and blocks writes through a failed read and recovery", async () => {
  api.mockImplementation((path: string, method?: string) => {
    if (path.endsWith("/manage-bridge") && (!method || method === "GET"))
      return reads(path);
    if (path.includes("roles")) return Promise.resolve({ roles: [] });
    if (path.includes("channels"))
      return Promise.resolve({
        channels: [
          { id: "111111111111111111", name: "main-cwl" },
          { id: "222222222222222222", name: "lazy-cwl" },
        ],
      });
    return Promise.resolve({});
  });
  reads
    .mockResolvedValueOnce(bridge())
    .mockRejectedValueOnce(new ApiError("busy", 503))
    .mockResolvedValueOnce(bridge(1));
  await mount();
  await act(async () => {
    [...host.querySelectorAll("button")]
      .filter((button) => button.textContent === "Edit")[1]
      .click();
  });
  const message = document.querySelector<HTMLTextAreaElement>("textarea")!;
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      "value",
    )!.set!;
    setter.call(message, "My unsaved wording");
    message.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const save = () =>
    [...document.querySelectorAll<HTMLButtonElement>("button")].find(
      (button) => button.textContent === "Save message",
    )!;
  expect(save().disabled).toBe(false);
  await tick(5000);
  expect(message.value).toBe("My unsaved wording");
  expect(save().disabled).toBe(true);
  expect(
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .filter((button) =>
        /Review.*send|Test full post/.test(button.textContent || ""),
      )
      .every((button) => button.disabled),
  ).toBe(true);
  await act(async () => save().click());
  expect(api.mock.calls.every((call) => !call[1])).toBe(true);
  await tick(5000);
  expect(message.value).toBe("My unsaved wording");
  expect(save().disabled).toBe(false);
});

it("keeps polling when Main finishes and Lazy starts", async () => {
  const mainDone = bridge(2, "complete");
  mainDone.pools.lazy.sequence = {
    ...bridge().pools.main.sequence!,
    sequence_id: "lazy-sequence",
  };
  const bothDone = structuredClone(mainDone);
  bothDone.pools.lazy.sequence = {
    ...bridge(2, "complete").pools.main.sequence!,
    sequence_id: "lazy-sequence",
  };
  reads
    .mockResolvedValueOnce(bridge())
    .mockResolvedValueOnce(mainDone)
    .mockResolvedValueOnce(bothDone);
  await mount();
  await tick(5000);
  expect(host.textContent).toContain("Posting 1 of 4");
  await tick(5000);
  expect(host.textContent).not.toContain("Posting 1 of 4");
  await tick(60000);
  expect(reads).toHaveBeenCalledTimes(3);
});

it("does not decrease an active sequence count on a later stale response", async () => {
  reads.mockResolvedValueOnce(bridge(1)).mockResolvedValueOnce(bridge(0));
  await mount();
  await tick(5000);
  expect(host.textContent).toContain("Posting 2 of 4");
});

it.each(["sequence", "publication", "channel", "cycle", "season"])(
  "accepts fresh progress after a changed %s",
  async (scope) => {
    const next = bridge(0);
    if (scope === "sequence")
      next.pools.main.sequence!.sequence_id = "replacement";
    if (scope === "publication") next.published_version = 3;
    if (scope === "channel")
      next.pools.main.sequence!.channel_id = "new-channel";
    if (scope === "cycle") next.cycle = "2027-01";
    reads.mockResolvedValueOnce(bridge(1)).mockResolvedValueOnce(next);
    await mount();
    if (scope === "season") await mount("2");
    else await tick(5000);
    expect(host.textContent).toContain("Posting 1 of 4");
  },
);

it.each(["stopped", "complete"])(
  "accepts incoming %s while retaining confirmed receipts",
  async (status) => {
    reads
      .mockResolvedValueOnce(bridge(1))
      .mockResolvedValueOnce(bridge(0, status));
    await mount();
    await tick(5000);
    expect(mainStatus()).toBe(
      status === "stopped" ? "Stopped at Bravo" : "Sent",
    );
    await tick(30000);
    expect(reads).toHaveBeenCalledTimes(2);
  },
);

function recovering(kind: string) {
  const value = bridge(0, "stopped");
  value.pools.lazy.sequence = {
    ...bridge().pools.main.sequence!,
    sequence_id: "lazy",
  };
  if (kind === "Check first") {
    value.pools.main.sequence!.clans[0].status = "uncertain";
    value.pools.main.sequence!.clans[0].request_id = "uncertain-request";
  }
  if (kind === "Post clan images now") {
    value.pools.main.sequence!.announcement_confirmed = false;
    value.pools.main.delivery = { status: "sent" };
  }
  return value;
}
const namedButton = (name: string, scope: ParentNode = document) =>
  [...scope.querySelectorAll<HTMLButtonElement>("button")]
    .reverse()
    .find(
      (button) =>
        button.textContent === (name === "Check first" ? "Open Discord" : name),
    )!;

it.each(["Resume", "Check first", "Post clan images now"])(
  "%s stays usable during a healthy read",
  async (kind) => {
    let finish!: (value: ManageBridge) => void;
    reads.mockResolvedValueOnce(recovering(kind)).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    await mount();
    await tick(5000);
    expect(namedButton(kind).disabled).toBe(false);
    await act(async () => namedButton(kind).click());
    const confirm = kind === "Check first" ? "Post again anyway" : kind;
    expect(
      namedButton(confirm, document.querySelector("dialog")!).disabled,
    ).toBe(false);
    await act(async () =>
      namedButton(confirm, document.querySelector("dialog")!).click(),
    );
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
    await act(async () => finish(recovering(kind)));
  },
);

it.each(["Resume", "Check first", "Post clan images now"])(
  "%s and its open confirmation disable after a read failure",
  async (kind) => {
    reads
      .mockResolvedValueOnce(recovering(kind))
      .mockRejectedValueOnce(new ApiError("down", 503));
    await mount();
    await act(async () => namedButton(kind).click());
    await tick(5000);
    expect(namedButton(kind, host).disabled).toBe(true);
    const confirm = kind === "Check first" ? "Post again anyway" : kind;
    const button = namedButton(confirm, document.querySelector("dialog")!);
    expect(button.disabled).toBe(true);
    await act(async () => button.click());
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(0);
  },
);

it.each(["uncertain", "failed", "deleted_confirmed"])(
  "retains a server %s exception instead of a posted receipt",
  async (status) => {
    const before = bridge(1);
    before.pools.main.sequence!.clans[0].request_id = "same";
    const after = bridge(0, "stopped");
    after.pools.main.sequence!.clans[0].request_id = "same";
    after.pools.main.sequence!.clans[0].status = status;
    reads.mockResolvedValueOnce(before).mockResolvedValueOnce(after);
    await mount();
    await tick(5000);
    expect(host.textContent).toContain(
      status === "uncertain" ? "Check Discord" : "Stopped at Alpha",
    );
    if (status === "uncertain")
      expect(namedButton("Check first")).toBeDefined();
  },
);

it("does not carry a receipt into a different request", async () => {
  const before = bridge(1);
  before.pools.main.sequence!.clans[0].request_id = "old";
  const after = bridge(0);
  after.pools.main.sequence!.clans[0].request_id = "new";
  reads.mockResolvedValueOnce(before).mockResolvedValueOnce(after);
  await mount();
  await tick(5000);
  expect(host.textContent).toContain("Posting 1 of 4");
});

it("aborts a hung read at thirty seconds and permits manual refresh", async () => {
  let signal: AbortSignal | undefined;
  reads
    .mockResolvedValueOnce(bridge())
    .mockImplementationOnce(() => new Promise(() => {}))
    .mockResolvedValueOnce(bridge(1));
  const implementation = api.getMockImplementation()!;
  api.mockImplementation((...args: Parameters<typeof api>) => {
    if (args[0].endsWith("/manage-bridge")) signal = args[3]?.signal;
    return implementation(...args);
  });
  await mount();
  await tick(5000);
  await tick(29999);
  expect(signal?.aborted).toBe(false);
  await tick(1);
  expect(signal?.aborted).toBe(true);
  expect(host.textContent).toContain("Status read timed out");
  const retry = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) =>
      /Retry|Refresh|Try again/.test(
        button.getAttribute("aria-label") || button.textContent || "",
      ),
  )!;
  await act(async () => retry.click());
  expect(reads).toHaveBeenCalledTimes(3);
  expect(host.textContent).toContain("Posting 2 of 4");
});
