// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
const api = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./ChannelCombobox", () => ({
  default: ({
    value,
    onChange,
    disabled,
  }: {
    value: string;
    onChange: (v: string) => void;
    disabled: boolean;
  }) => (
    <select
      aria-label="Channel"
      value={value}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value)}
    >
      <option value="">Select</option>
      <option value="123456789012345678">lazy-news</option>
    </select>
  ),
}));
vi.mock("./DiscordPreview", () => ({
  default: ({ label }: { label: string }) => <div>{label}</div>,
}));
import LazyAnnouncementSheet from "./LazyAnnouncementSheet";
import { ApiError } from "./api";
import {
  pendingLazyAnnouncement,
  settleLazyAnnouncement,
  rememberLazyAnnouncement,
} from "./lazyAnnouncement";

const preview = (patch = {}) => ({
  cycle: "2026-10",
  scope: "one",
  clan_tag: "#2YQ",
  ping: true,
  ping_count: 2,
  clans: [
    { tag: "#2YQ", name: "Lazy One", draw_state: "approved", ready: true },
  ],
  blockers: [],
  pages: [[{ type: "text", text: "x" }]],
  history: [
    { label: "July", count: 2 },
    { label: "August", count: 1 },
    { label: "September", count: 3 },
  ],
  winner_count: 2,
  clan_count: 1,
  unlinked_count: 0,
  fingerprint: "f".repeat(64),
  previous_posts: [],
  ...patch,
});

let root: Root;
let host: HTMLDivElement;
const flush = () =>
  act(async () => void (await new Promise((r) => setTimeout(r, 0))));
const button = (text: RegExp) =>
  [...document.querySelectorAll("button")].find((b) =>
    text.test(b.textContent || ""),
  )!;
function change(element: HTMLSelectElement | HTMLInputElement, value?: string) {
  act(() => {
    if (element instanceof HTMLSelectElement) {
      element.value = value!;
      element.dispatchEvent(new Event("change", { bubbles: true }));
    } else element.click();
  });
}

async function render(previewValue = preview()) {
  api.mockImplementation(async (path: string, method = "GET") => {
    if (path === "/announcement-channels")
      return {
        channels: [{ id: "123456789012345678", name: "lazy-news", type: 0 }],
      };
    if (method === "GET") return previewValue;
    return {
      status: "sent",
      failure: null,
      urls: ["https://discord.com/channels/1/2/3"],
      pages: 1,
    };
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() =>
    root.render(
      <LazyAnnouncementSheet
        seasonId="7"
        clans={[{ tag: "#2YQ", name: "Lazy One" }]}
        initialClan="#2YQ"
        archived={false}
        trigger={null}
        onClose={() => {}}
        onSent={() => {}}
      />,
    ),
  );
  await flush();
}

describe("LazyAnnouncementSheet", () => {
  beforeEach(() => {
    api.mockReset();
    vi.restoreAllMocks();
    for (const season of ["7", "8"]) {
      const pending = pendingLazyAnnouncement(season);
      if (pending) settleLazyAnnouncement(season, pending.requestId);
    }
    sessionStorage.clear();
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
  });
  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    document.body.innerHTML = "";
  });

  it("needs a channel and the review check before Send, and sends once", async () => {
    await render();
    expect(api.mock.calls[1][0]).toContain("scope=one");
    expect(api.mock.calls[1][0]).toContain("ping=1");
    const send = () => button(/Send/);
    expect(send().disabled).toBe(true);
    change(
      document.querySelector(
        'select[aria-label="Channel"]',
      ) as HTMLSelectElement,
      "123456789012345678",
    );
    expect(send().textContent).toBe("Send to #lazy-news");
    expect(send().disabled).toBe(true);
    const review = [
      ...document.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'),
    ][1];
    change(review);
    expect(send().disabled).toBe(false);
    act(() => {
      send().click();
      send().click();
    });
    await flush();
    const posts = api.mock.calls.filter((call) => call[1] === "POST");
    expect(posts).toHaveLength(1);
    expect(posts[0][2]).toMatchObject({
      scope: "one",
      clan_tag: "#2YQ",
      ping: true,
      channel_id: "123456789012345678",
    });
    expect(posts[0][2].request_id).toMatch(/^[a-f0-9]{24}$/);
    expect(document.body.textContent).toContain("Announcement sent");
    expect(document.body.textContent).toContain("View message 1 in Discord");
  });

  it("blocks Send and lists the reason when a clan is not approved", async () => {
    await render(
      preview({
        blockers: ["Lazy Two: approve the winners first."],
        pages: [],
      }),
    );
    expect(document.body.textContent).toContain(
      "Lazy Two: approve the winners first.",
    );
    change(
      document.querySelector(
        'select[aria-label="Channel"]',
      ) as HTMLSelectElement,
      "123456789012345678",
    );
    const review = [
      ...document.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'),
    ][1];
    expect(review.disabled).toBe(true);
    expect(button(/Send/).disabled).toBe(true);
  });

  it("switching to All Lazy clans reloads the preview and clears the review", async () => {
    await render();
    change(document.querySelector('input[value="all"]') as HTMLInputElement);
    await flush();
    const reads = api.mock.calls.filter((call) =>
      String(call[0]).includes("lazy-announcement"),
    );
    expect(reads.at(-1)![0]).toContain("scope=all");
    expect(reads.at(-1)![0]).not.toContain("clan_tag");
  });
});

function ready() {
  change(
    document.querySelector('select[aria-label="Channel"]') as HTMLSelectElement,
    "123456789012345678",
  );
  change(
    [
      ...document.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'),
    ][1],
  );
}
const posts = () => api.mock.calls.filter((call) => call[1] === "POST");
const previous = (patch = {}) => ({
  request_id: "a".repeat(24),
  status: "sent",
  at: "2027-01-11T19:02:00Z",
  scope: "all",
  clans: ["#2YQ"],
  channel_id: "123456789012345678",
  urls: ["https://discord.com/channels/1/2/3"],
  message_ids: ["3"],
  failure: null,
  ...patch,
});

describe("earlier Lazy announcements", () => {
  beforeEach(() => {
    api.mockReset();
    vi.restoreAllMocks();
    for (const season of ["7", "8"]) {
      const pending = pendingLazyAnnouncement(season);
      if (pending) settleLazyAnnouncement(season, pending.requestId);
    }
    sessionStorage.clear();
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
  });
  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    document.body.innerHTML = "";
  });

  it("shows prior time, post link and coverage without sending", async () => {
    await render(preview({ previous_posts: [previous()] }));
    expect(document.body.textContent).toContain("Already posted January 11");
    expect(document.body.textContent).toContain("Posted with all clans");
    expect(
      document.querySelector<HTMLAnchorElement>(
        'a[href="https://discord.com/channels/1/2/3"]',
      )?.textContent,
    ).toBe("View post");
    expect(button(/^Post again$/).disabled).toBe(true);
    expect(posts()).toHaveLength(0);
  });

  for (const dismissal of ["Cancel", "Escape", "Back"] as const) {
    it(`dismisses repost with ${dismissal} without a request`, async () => {
      await render(preview({ previous_posts: [previous()] }));
      ready();
      act(() => button(/^Post again$/).click());
      await flush();
      const dialog =
        document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
      expect(dialog.textContent).toContain("Post again for Lazy One?");
      expect(dialog.textContent).toContain("2 people get a ping.");
      if (dismissal === "Cancel") {
        act(() =>
          [...dialog.querySelectorAll("button")]
            .find((b) => b.textContent === "Cancel")!
            .click(),
        );
      } else if (dismissal === "Escape") {
        act(() =>
          dialog.dispatchEvent(
            new Event("cancel", { bubbles: false, cancelable: true }),
          ),
        );
      } else {
        // Back closes the owning sheet; unmount cancels the pending decision.
        act(() => {
          window.dispatchEvent(new PopStateEvent("popstate", { state: {} }));
          root.render(null);
        });
      }
      await flush();
      expect(posts()).toHaveLength(0);
    });
  }

  it("confirms a repost once and includes explicit intent", async () => {
    await render(
      preview({ previous_posts: [previous({ status: "uncertain" })] }),
    );
    ready();
    act(() => {
      button(/^Post again$/).click();
      button(/^Post again$/).click();
    });
    await flush();
    expect(document.querySelectorAll(".confirm-dialog")).toHaveLength(1);
    expect(document.querySelector(".confirm-dialog")?.textContent).toContain(
      "Check Discord first. The post can be there.",
    );
    const confirm = document.querySelector<HTMLButtonElement>(
      ".confirm-dialog .confirm-dialog-actions button:last-child",
    )!;
    act(() => {
      confirm.click();
      confirm.click();
    });
    await flush();
    expect(posts()).toHaveLength(1);
    expect(posts()[0][2]).toMatchObject({
      repost: true,
      channel_id: "123456789012345678",
    });
  });

  it("blocks a still-sending post even after review", async () => {
    await render(
      preview({ previous_posts: [previous({ status: "sending", urls: [] })] }),
    );
    expect(document.body.textContent).toContain(
      "Another post is being sent. Check Discord.",
    );
    expect(button(/Send/).disabled).toBe(true);
    expect(posts()).toHaveLength(0);
  });

  it("lets a failed prior post use the normal send without repost intent", async () => {
    await render(
      preview({ previous_posts: [previous({ status: "failed", urls: [] })] }),
    );
    ready();
    act(() => button(/Send to/).click());
    await flush();
    expect(posts()).toHaveLength(1);
    expect(posts()[0][2]).not.toHaveProperty("repost");
  });

  it("refreshes an overlap conflict without sending again", async () => {
    await render();
    const base = api.getMockImplementation()!;
    let sent = false;
    api.mockImplementation(
      async (path: string, method = "GET", ...rest: unknown[]) => {
        if (method === "POST") {
          sent = true;
          throw new ApiError(
            "This announcement was already posted.",
            409,
            undefined,
            { code: "already_posted" },
          );
        }
        if (sent && path.includes("lazy-announcement"))
          return preview({ previous_posts: [previous()] });
        return base(path, method, ...rest);
      },
    );
    ready();
    act(() => button(/Send to/).click());
    await flush();
    await flush();
    expect(posts()).toHaveLength(1);
    expect(document.body.textContent).toContain("Already posted");
    expect(document.body.textContent).toContain(
      "This announcement was already posted.",
    );
    expect(button(/^Post again$/).disabled).toBe(true);
    expect(document.querySelectorAll(".confirm-dialog")).toHaveLength(0);
  });

  it("does not render external or script links supplied in a receipt", async () => {
    await render(
      preview({
        previous_posts: [
          previous({
            urls: ["javascript:alert(1)", "https://example.com/post"],
          }),
        ],
      }),
    );
    expect([...document.querySelectorAll("a")]).toHaveLength(0);
  });

  it("does not accept a late preview after the scope changes", async () => {
    await render();
    let release!: (value: ReturnType<typeof preview>) => void;
    const base = api.getMockImplementation()!;
    api.mockImplementation(
      (path: string, method = "GET", ...rest: unknown[]) => {
        if (method === "GET" && path.includes("scope=all"))
          return new Promise((resolve) => {
            release = resolve;
          });
        return base(path, method, ...rest);
      },
    );
    change(document.querySelector('input[value="all"]') as HTMLInputElement);
    await flush();
    change(document.querySelector('input[value="one"]') as HTMLInputElement);
    await flush();
    await act(async () => release(preview({ previous_posts: [previous()] })));
    await flush();
    expect(document.body.textContent).not.toContain("Already posted");
    expect(posts()).toHaveLength(0);
  });

  it("reuses the request ID after an unknown first-send result", async () => {
    await render();
    const base = api.getMockImplementation()!;
    let attempts = 0;
    api.mockImplementation(
      async (path: string, method = "GET", ...rest: unknown[]) => {
        if (method === "POST" && attempts++ === 0)
          throw new Error("Send status is unknown. Check Discord.");
        return base(path, method, ...rest);
      },
    );
    ready();
    act(() => button(/Send to/).click());
    await flush();
    expect(posts()).toHaveLength(1);
    expect(document.body.textContent).toContain(
      "Send status is unknown. Check Discord.",
    );
    expect(button(/Send to/).disabled).toBe(true);
    change(
      [
        ...document.querySelectorAll<HTMLInputElement>(
          'input[type="checkbox"]',
        ),
      ][1],
    );
    act(() => button(/Send to/).click());
    await flush();
    expect(posts()).toHaveLength(2);
    expect(posts()[1][2].request_id).toBe(posts()[0][2].request_id);
    expect(posts()[1][2]).not.toHaveProperty("repost");
  });

  it("requires a new explicit decision after a successful post", async () => {
    await render();
    ready();
    act(() => button(/Send to/).click());
    await flush();
    expect(posts()).toHaveLength(1);
    act(() => button(/^Post again$/).click());
    await flush();
    expect(posts()).toHaveLength(1);
    const dialog =
      document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
    expect(dialog.textContent).toContain("Lazy One");
    act(() =>
      [...dialog.querySelectorAll("button")]
        .find((b) => b.textContent === "Post again")!
        .click(),
    );
    await flush();
    expect(posts()).toHaveLength(2);
    expect(posts()[1][2].repost).toBe(true);
    expect(posts()[1][2].request_id).not.toBe(posts()[0][2].request_id);
  });

  it("drops a late send response after the season changes", async () => {
    await render();
    const base = api.getMockImplementation()!;
    let complete!: (result: unknown) => void;
    api.mockImplementation(
      (path: string, method = "GET", ...rest: unknown[]) =>
        method === "POST"
          ? new Promise((resolve) => {
              complete = resolve;
            })
          : base(path, method, ...rest),
    );
    ready();
    act(() => button(/Send to/).click());
    await flush();
    const onSent = vi.fn();
    act(() =>
      root.render(
        <LazyAnnouncementSheet
          seasonId="8"
          clans={[{ tag: "#2YQ", name: "Lazy One" }]}
          initialClan="#2YQ"
          archived={false}
          trigger={null}
          onClose={() => {}}
          onSent={onSent}
        />,
      ),
    );
    await flush();
    await act(async () =>
      complete({ status: "sent", failure: null, urls: [], pages: 1 }),
    );
    await flush();
    expect(document.body.textContent).not.toContain("Announcement sent");
    expect(onSent).not.toHaveBeenCalled();
    expect(posts()).toHaveLength(1);
  });
  it("cancels a pending decision when its channel changes", async () => {
    await render(preview({ previous_posts: [previous()] }));
    ready();
    act(() => button(/^Post again$/).click());
    await flush();
    expect(document.querySelector(".confirm-dialog")).not.toBeNull();
    change(
      document.querySelector(
        'select[aria-label="Channel"]',
      ) as HTMLSelectElement,
      "",
    );
    await flush();
    expect(document.querySelector(".confirm-dialog")).toBeNull();
    expect(posts()).toHaveLength(0);
  });
  for (const scope of ["one", "all"] as const) {
    it(`names only the clans included by the bound ${scope} preview`, async () => {
      const value = preview({
        scope,
        clan_tag: scope === "one" ? "#2YQ" : null,
        clans: [
          {
            tag: "#2YQ",
            name: "Lazy One",
            draw_state: "approved",
            ready: true,
          },
          {
            tag: "#8ABC",
            name: "Lazy Two",
            draw_state: "approved",
            ready: true,
          },
        ],
        previous_posts: [previous({ scope: scope === "one" ? "all" : "one" })],
      });
      await render(value);
      ready();
      act(() => button(/^Post again$/).click());
      await flush();
      const dialog =
        document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
      expect(dialog.textContent).toContain(
        scope === "one"
          ? "Post again for Lazy One?"
          : "Post again for Lazy One, Lazy Two?",
      );
      if (scope === "one") expect(dialog.textContent).not.toContain("Lazy Two");
      expect(dialog.textContent).toContain("2 people get a ping.");
      expect(posts()).toHaveLength(0);
      act(() =>
        [...dialog.querySelectorAll("button")]
          .find((b) => b.textContent === "Post again")!
          .click(),
      );
      await flush();
      expect(posts()).toHaveLength(1);
      expect(posts()[0][2]).toMatchObject({
        scope,
        clan_tag: value.clan_tag,
        fingerprint: value.fingerprint,
        ping: value.ping,
        repost: true,
      });
    });
  }

  it("blocks confirmation when the bound selected clan is absent", async () => {
    await render(preview({ clan_tag: "#8ABC", previous_posts: [previous()] }));
    ready();
    act(() => button(/^Post again$/).click());
    await flush();
    expect(document.querySelector(".confirm-dialog")).toBeNull();
    expect(document.body.textContent).toContain(
      "The selected clan is not in this preview. Refresh preview.",
    );
    expect(posts()).toHaveLength(0);
  });
  it("refreshes unclear reposts, requires review again and warns while retaining the request ID", async () => {
    await render(preview({ ping_count: 1, previous_posts: [previous()] }));
    const base = api.getMockImplementation()!;
    let attempts = 0;
    api.mockImplementation(
      async (path: string, method = "GET", ...rest: unknown[]) => {
        if (method === "POST" && attempts++ === 0)
          throw new ApiError("Connection lost", 0);
        return base(path, method, ...rest);
      },
    );
    ready();
    act(() => button(/^Post again$/).click());
    await flush();
    let dialog = document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
    expect(dialog.textContent).toContain("1 person gets a ping");
    act(() =>
      [...dialog.querySelectorAll("button")]
        .find((b) => b.textContent === "Post again")!
        .click(),
    );
    await flush();
    await flush();
    expect(posts()).toHaveLength(1);
    expect(button(/^Post again$/).disabled).toBe(true);
    expect(
      [
        ...document.querySelectorAll<HTMLInputElement>(
          'input[type="checkbox"]',
        ),
      ][1].checked,
    ).toBe(false);
    change(
      [
        ...document.querySelectorAll<HTMLInputElement>(
          'input[type="checkbox"]',
        ),
      ][1],
    );
    act(() => button(/^Post again$/).click());
    await flush();
    dialog = document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
    expect(dialog.textContent).toContain(
      "Check Discord first. The post can be there.",
    );
    expect(posts()).toHaveLength(1);
    act(() =>
      [...dialog.querySelectorAll("button")]
        .find((b) => b.textContent === "Post again")!
        .click(),
    );
    await flush();
    expect(posts()).toHaveLength(2);
    expect(posts()[1][2].request_id).toBe(posts()[0][2].request_id);
  });
  it("allows a separately confirmed repost once a read proves an uncertain receipt", async () => {
    await render(preview({ previous_posts: [previous()] }));
    const base = api.getMockImplementation()!;
    let lostId = "";
    api.mockImplementation(
      async (path: string, method = "GET", ...rest: unknown[]) => {
        if (method === "POST" && !lostId) {
          lostId = (rest[0] as { request_id: string }).request_id;
          throw new ApiError("Connection lost", 0);
        }
        if (method === "GET" && lostId && path.includes("lazy-announcement"))
          return preview({
            previous_posts: [
              previous({ request_id: lostId, status: "uncertain" }),
            ],
          });
        return base(path, method, ...rest);
      },
    );
    ready();
    act(() => button(/^Post again$/).click());
    await flush();
    let dialog = document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
    act(() =>
      [...dialog.querySelectorAll("button")]
        .find((b) => b.textContent === "Post again")!
        .click(),
    );
    await flush();
    await flush();
    change(
      [
        ...document.querySelectorAll<HTMLInputElement>(
          'input[type="checkbox"]',
        ),
      ][1],
    );
    act(() => button(/^Post again$/).click());
    await flush();
    dialog = document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
    expect(dialog.textContent).toContain(
      "Check Discord first. The post can be there.",
    );
    act(() =>
      [...dialog.querySelectorAll("button")]
        .find((b) => b.textContent === "Post again")!
        .click(),
    );
    await flush();
    expect(posts()).toHaveLength(2);
    expect(posts()[1][2].request_id).not.toBe(lostId);
  });
  for (const transition of [
    "context",
    "reopen",
    "storage-context",
    "storage-reopen",
  ] as const) {
    it(`retains an in-flight attempt through ${transition} before a lost response`, async () => {
      await render(preview({ previous_posts: [previous()] }));
      if (transition.startsWith("storage"))
        vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
          throw new Error("quota");
        });
      const base = api.getMockImplementation()!;
      let reject!: (cause: unknown) => void;
      api.mockImplementation(
        (path: string, method = "GET", ...rest: unknown[]) => {
          if (method === "POST")
            return new Promise((_, fail) => {
              reject = fail;
            });
          return base(path, method, ...rest);
        },
      );
      ready();
      act(() => button(/^Post again$/).click());
      await flush();
      let dialog =
        document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
      act(() =>
        [...dialog.querySelectorAll("button")]
          .find((b) => b.textContent === "Post again")!
          .click(),
      );
      await flush();
      expect(posts()).toHaveLength(1);
      if (transition.endsWith("context")) {
        change(
          document.querySelector('input[value="all"]') as HTMLInputElement,
        );
        await flush();
        change(
          document.querySelector('input[value="one"]') as HTMLInputElement,
        );
        await flush();
      } else {
        act(() => root.render(null));
        await flush();
        act(() =>
          root.render(
            <LazyAnnouncementSheet
              seasonId="7"
              clans={[{ tag: "#2YQ", name: "Lazy One" }]}
              initialClan="#2YQ"
              archived={false}
              trigger={null}
              onClose={() => {}}
              onSent={() => {}}
            />,
          ),
        );
        await flush();
      }
      await act(async () => reject(new ApiError("Connection lost", 0)));
      await flush();
      expect(document.body.textContent).toContain(
        "Check Discord first. The post can be there.",
      );
      expect(posts()).toHaveLength(1);
      if (transition.endsWith("reopen")) ready();
      else
        change(
          [
            ...document.querySelectorAll<HTMLInputElement>(
              'input[type="checkbox"]',
            ),
          ][1],
        );
      act(() => button(/^Post again$/).click());
      await flush();
      dialog = document.querySelector<HTMLDialogElement>(".confirm-dialog")!;
      expect(dialog.textContent).toContain(
        "Check Discord first. The post can be there.",
      );
      act(() =>
        [...dialog.querySelectorAll("button")]
          .find((b) => b.textContent === "Cancel")!
          .click(),
      );
      await flush();
      expect(posts()).toHaveLength(1);
    });
  }
  for (const status of [500, 400] as const) {
    it(`preserves only ambiguous first-request HTTP ${status}`, async () => {
      await render();
      const base = api.getMockImplementation()!;
      api.mockImplementation(
        async (path: string, method = "GET", ...rest: unknown[]) => {
          if (method === "POST")
            throw new ApiError(
              status === 500 ? "Receipt save failed" : "Invalid channel",
              status,
            );
          return base(path, method, ...rest);
        },
      );
      ready();
      act(() => button(/Send to/).click());
      await flush();
      await flush();
      expect(posts()).toHaveLength(1);
      expect(!!pendingLazyAnnouncement("7")).toBe(status === 500);
      if (status === 500) {
        expect(document.body.textContent).toContain(
          "Check Discord first. The post can be there.",
        );
        expect(button(/Send to/).disabled).toBe(true);
      } else expect(document.body.textContent).toContain("Invalid channel");
    });
  }
  it("keeps the original ID when an unresolved retry reports sending", async () => {
    await render();
    const base = api.getMockImplementation()!;
    let attempt = 0;
    api.mockImplementation(
      async (path: string, method = "GET", ...rest: unknown[]) => {
        if (method === "POST")
          throw new ApiError(
            attempt++ === 0
              ? "Receipt save failed"
              : "Another post is being sent. Check Discord.",
            attempt === 1 ? 500 : 409,
          );
        return base(path, method, ...rest);
      },
    );
    ready();
    act(() => button(/Send to/).click());
    await flush();
    await flush();
    const id = pendingLazyAnnouncement("7")!.requestId;
    change(
      [
        ...document.querySelectorAll<HTMLInputElement>(
          'input[type="checkbox"]',
        ),
      ][1],
    );
    act(() => button(/Send to/).click());
    await flush();
    await flush();
    expect(posts()).toHaveLength(2);
    expect(posts()[1][2].request_id).toBe(id);
    expect(pendingLazyAnnouncement("7")?.requestId).toBe(id);
    expect(document.body.textContent).toContain(
      "Check Discord first. The post can be there.",
    );
  });
  it("does not revive a terminal attempt when storage removal fails", () => {
    const attempt = {
      requestId: "b".repeat(24),
      scope: "one" as const,
      clanTag: "#2YQ",
      ping: true,
      channelId: "2",
      fingerprint: "f".repeat(64),
    };
    rememberLazyAnnouncement("7", attempt);
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    settleLazyAnnouncement("7", attempt.requestId);
    expect(pendingLazyAnnouncement("7")).toBeNull();
  });
});
