// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
const state = vi.hoisted(() => ({ can: true, data: null as any }));
vi.mock("./DashboardPermissions", () => ({
  useDashboardPermission: () => state.can,
}));
vi.mock("./SingleClanRosterTest", () => ({ default: () => null }));
vi.mock("./ChannelCombobox", () => ({
  default: ({ label, onChange }: any) => (
    <button onClick={() => onChange("123")}>{label}</button>
  ),
}));
vi.mock("./ActionPanel", () => ({
  default: ({ children, footer, onClose }: any) => (
    <div>
      {children}
      {footer}
      <button onClick={onClose}>Close test</button>
    </div>
  ),
}));
vi.mock("./ConfirmDialog", () => ({
  default: ({
    text,
    onCancel,
    onConfirm,
    children,
    confirmLabel = "Confirm",
    hideCancel = false,
  }: any) => (
    <div role="dialog">
      {text}
      {children}
      {!hideCancel && <button onClick={onCancel}>Cancel</button>}
      <button onClick={onConfirm}>{confirmLabel}</button>
    </div>
  ),
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<any>()),
  api: vi.fn(),
}));
import { api } from "./api";
import ClanRosterImages from "./ClanRosterImages";
let root: ReturnType<typeof createRoot>, host: HTMLDivElement;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  state.can = true;
  state.data = {
    published: { version: 1, published_at: "2026-10-28T12:00:00Z" },
    destinations: { main: { channel_id: "123" } },
    last_publication: null,
    posts: [],
    clans: [
      { tag: "#C2Y", name: "Main Clan", pool: "main", pages: 1, count: 15 },
    ],
  };
  vi.mocked(api).mockImplementation(async (path) =>
    path === "/roster-image-channels"
      ? {
          channels: [
            { pool: "main", channel_id: "123", channel_name: "rosters" },
          ],
        }
      : path === "/announcement-channels"
        ? { channels: [{ id: "123", name: "rosters" }] }
        : structuredClone(state.data),
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.clearAllMocks();
});
const render = () =>
  act(async () => root.render(<ClanRosterImages seasonId="1" version={1} />));
const button = (name: string) =>
  [...host.querySelectorAll("button")].find((b) => b.textContent === name)!;
const writes = () => vi.mocked(api).mock.calls.filter((c) => c[1] === "POST");
const failedPost = () => {
  state.data.posts = [
    {
      clan_tag: "#C2Y",
      pool: "main",
      status: "failed",
      operation: "post",
      channel_id: "123",
      message_id: null,
      posted_version: null,
    },
  ];
};
it("opening and cancelling the retry never sends; Confirm is guarded against double taps", async () => {
  failedPost();
  await render();
  expect(writes()).toHaveLength(0);
  await act(async () => button("Retry failed").click());
  expect(host.textContent).toContain("Post 1 clans to #rosters? No pings.");
  expect(writes()).toHaveLength(0);
  await act(async () => button("Cancel").click());
  expect(writes()).toHaveLength(0);
  await act(async () => button("Retry failed").click());
  await act(async () => {
    button("Confirm").click();
    button("Confirm").click();
  });
  expect(writes()).toHaveLength(1);
});
it("view-only and hidden states expose no send controls", async () => {
  state.can = false;
  await render();
  expect(button("Post Main")).toBeUndefined();
  expect(writes()).toHaveLength(0);
  state.can = true;
  state.data.published = null;
  state.data.last_publication = {
    version: 1,
    published_at: "2026-10-28T12:00:00Z",
    withdrawn_at: "2026-10-28T13:00:00Z",
  };
  await act(async () =>
    root.render(<ClanRosterImages seasonId="2" version={null} />),
  );
  expect(host.textContent).toContain("Hidden from members");
  expect(button("Post Main")).toBeUndefined();
});
it("uncertain edits use explicit same-message confirmation", async () => {
  state.data.posts = [
    {
      clan_tag: "#C2Y",
      pool: "main",
      channel_id: "123",
      message_id: "456",
      status: "uncertain",
      posted_version: 1,
      target_version: 2,
      operation: "update",
    },
  ];
  state.data.published.version = 2;
  await render();
  await act(async () => button("Retry the edit with version 2").click());
  expect(host.textContent).toContain(
    "Retry the edit on the same message with version 2? This will not create a new message.",
  );
  expect(writes()).toHaveLength(0);
  await act(async () => button("Confirm").click());
  expect(writes()[0][0]).toContain("/update");
});

it("Test all asks for a test-only destination and confirmation; it only uses the test endpoint", async () => {
  state.data.clans.push({
    tag: "#L2Y",
    name: "Lazy Clan",
    pool: "lazy",
    pages: 1,
    count: 15,
  });
  await render();
  await act(async () => button("Test all…").click());
  await act(async () => button("Test channel").click());
  await act(async () => button("Review test").click());
  expect(host.textContent).toContain(
    "Post a TEST copy of every Main and Lazy clan to #rosters? No pings. Nothing is recorded as posted.",
  );
  expect(writes()).toHaveLength(0);
  await act(async () => button("Confirm").click());
  expect(writes()).toHaveLength(2);
  expect(
    writes().every(
      (c) => c[0].includes("/roster-images/") && c[0].endsWith("/test"),
    ),
  ).toBe(true);
  expect(vi.mocked(api).mock.calls.some((c) => c[1] === "PUT")).toBe(false);
});
it("permission loss while confirming cancels the send", async () => {
  failedPost();
  await render();
  await act(async () => button("Retry failed").click());
  state.can = false;
  await render();
  expect(button("Confirm")).toBeUndefined();
  expect(writes()).toHaveLength(0);
});

it.each(["post", "update", "drop"])(
  "uncertain %s recovery targets the new publication after republish",
  async (operation) => {
    state.data.posts = [
      {
        clan_tag: "#C2Y",
        pool: "main",
        channel_id: "123",
        message_id: operation === "post" ? null : "456",
        status: "uncertain",
        posted_version: 1,
        target_version: 1,
        operation,
      },
    ];
    await render();
    state.data.published.version = 2;
    await act(async () =>
      root.render(<ClanRosterImages seasonId="1" version={2} />),
    );
    expect(host.textContent).toContain("1 needs checking");
    await act(async () =>
      button(
        operation === "post"
          ? "Post again anyway · version 2"
          : "Retry the edit with version 2",
      ).click(),
    );
    expect(writes()).toHaveLength(0);
    expect(host.textContent).toContain(
      operation === "post"
        ? "This can create a duplicate message"
        : "same message with version 2",
    );
    await act(async () => button("Confirm").click());
    expect(writes()[0][2]).toMatchObject({ version: 2 });
    if (operation === "post")
      expect(writes()[0][2]).toHaveProperty("confirm_duplicate", true);
    else expect(writes()[0][2]).not.toHaveProperty("confirm_duplicate");
    if (operation !== "post") expect(writes()[0][0]).toContain("/update");
    expect(host.querySelector('[role="dialog"]')?.textContent).toContain(
      "Images updated · 1 clan messages",
    );
    expect(button("Close")).toBeDefined();
    expect(button("Confirm")).toBeUndefined();
  },
);

it.each(["post", "update"])(
  "removed uncertain %s has a confirmed recovery",
  async (operation) => {
    state.data.posts = [
      {
        clan_tag: "#C2Y",
        clan_name: "Old Clan",
        pool: "main",
        channel_id: "123",
        message_id: operation === "post" ? null : "456",
        status: "uncertain",
        posted_version: 1,
        target_version: 1,
        operation,
      },
    ];
    state.data.clans = [];
    state.data.published.version = 2;
    await render();
    const label =
      operation === "post"
        ? "Mark as checked"
        : "Mark as no longer hosting · version 2";
    expect(button("Post again anyway · version 2")).toBeUndefined();
    if (operation === "post")
      expect(host.textContent).toContain(
        "Check Discord for Old Clan's post. It's no longer in the roster.",
      );
    await act(async () => button(label).click());
    expect(writes()).toHaveLength(0);
    expect(host.textContent).toContain(
      operation === "post"
        ? "does not change anything in Discord"
        : "Edit the existing message to say Old Clan is no longer hosting? This will not create a new message.",
    );
    await act(async () => button("Cancel").click());
    expect(writes()).toHaveLength(0);
    await act(async () => button(label).click());
    await act(async () => button("Confirm").click());
    expect(writes()).toHaveLength(1);
    expect(writes()[0][0]).toMatch(
      operation === "post" ? /\/dismiss$/ : /\/drop$/,
    );
    expect(writes()[0][2]).toMatchObject({ pool: "main", version: 2 });
    expect(writes()[0][2]).not.toHaveProperty("confirm_duplicate");
  },
);

it("known failed Post retry does not assert duplicate consent", async () => {
  failedPost();
  await render();
  await act(async () => button("Retry failed").click());
  await act(async () => button("Confirm").click());
  expect(writes()[0][2]).not.toHaveProperty("confirm_duplicate");
});

it("new images follow announcements without a separate channel or Post control", async () => {
  await render();
  expect(button("Post Main")).toBeUndefined();
  expect(button("Image channel")).toBeUndefined();
  expect(button("Save channel")).toBeUndefined();
  expect(host.textContent).toContain("Images follow the roster announcement");
  expect(
    vi
      .mocked(api)
      .mock.calls.some((call) => call[0] === "/roster-image-channels"),
  ).toBe(false);
  expect(writes()).toHaveLength(0);
});
it("checks an existing closing note only after the reviewed image updates finish", async () => {
  failedPost();
  state.data.closings = {
    main: { sequence_id: "a".repeat(24), message_id: "987654321098765432" },
  };
  await render();
  await act(async () => button("Retry failed").click());
  expect(document.body.textContent).toContain(
    "The closing note will also be checked",
  );
  expect(document.body.textContent).toContain("reposted without pings");
  await act(async () => button("Confirm").click());
  expect(writes()).toHaveLength(2);
  expect(writes()[0][0]).toContain("/roster-image-posts/");
  expect(writes()[1]).toEqual([
    "/seasons/1/manage-bridge/main/sequence/closing/update",
    "POST",
    state.data.closings.main,
  ]);
});

it("keeps deleted roster-image destinations readable without raw Discord IDs", async () => {
  const id = "123456789012345678";
  state.data.destinations.main.channel_id = id;
  failedPost();
  state.data.posts[0].channel_id = id;
  vi.mocked(api).mockImplementation(async (path) =>
    path === "/announcement-channels"
      ? { channels: [] }
      : path === "/roster-image-channels"
        ? { channels: [] }
        : structuredClone(state.data),
  );
  await render();
  expect(host.textContent).not.toMatch(/\b\d{17,20}\b/);
  await act(async () => button("Retry failed").click());
  expect(host.querySelector('[role="dialog"]')?.textContent).toContain(
    "Unknown channel",
  );
  expect(host.querySelector('[role="dialog"]')?.textContent).not.toMatch(
    /\b\d{17,20}\b/,
  );
  expect(writes()).toHaveLength(0);
});

it("does not offer obsolete manual updates when a newer publication exists", async () => {
  state.data.posts = [
    {
      clan_tag: "#C2Y",
      pool: "main",
      status: "posted",
      operation: "post",
      channel_id: "123",
      message_id: "456",
      posted_version: 0,
    },
  ];
  await render();
  expect(button("Update posted images")).toBeUndefined();
  expect(writes()).toHaveLength(0);
});
it("polls queued/running image status visibly and stops for terminal state without sending", async () => {
  vi.useFakeTimers();
  try {
    state.data.image_updates = {
      main: {
        state: "running",
        target_version: 4,
        step: 3,
        total: 7,
        current_clan: "Main Clan",
        error: null,
      },
    };
    await render();
    const reads = () =>
      vi
        .mocked(api)
        .mock.calls.filter(
          ([path, method]) =>
            path === "/seasons/1/roster-image-posts" && !method,
        ).length;
    expect(host.textContent).toContain(
      "Updating images for version 4 · 3 of 7",
    );
    const first = reads();
    await act(async () => vi.advanceTimersByTimeAsync(5000));
    expect(reads()).toBe(first + 1);
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    await act(async () => vi.advanceTimersByTimeAsync(10000));
    expect(reads()).toBe(first + 1);
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
    state.data.image_updates.main.state = "uncertain";
    await act(async () => vi.advanceTimersByTimeAsync(5000));
    expect(host.textContent).toContain(
      "Check Discord: Main Clan may have posted",
    );
    const final = reads();
    await act(async () => vi.advanceTimersByTimeAsync(10000));
    expect(reads()).toBe(final);
    expect(writes()).toHaveLength(0);
  } finally {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
    vi.useRealTimers();
  }
});

it("moves existing image test controls to the page Tests target without duplicate reads", async () => {
  const target = document.createElement("div");
  document.body.append(target);
  await act(async () =>
    root.render(
      <ClanRosterImages seasonId="1" version={1} testsTarget={target} />,
    ),
  );
  expect(host.textContent).not.toContain("Test all…");
  expect(target.textContent).toContain("Test all…");
  expect(target.textContent).toContain("Single-clan test");
  expect(
    vi
      .mocked(api)
      .mock.calls.filter(([path]) => path.endsWith("/roster-image-posts")),
  ).toHaveLength(1);
  target.remove();
});

it("reports active image test panel attention and clears it on close", async () => {
  const attention = vi.fn();
  await act(async () =>
    root.render(
      <ClanRosterImages
        seasonId="1"
        version={1}
        onTestAttentionChange={attention}
      />,
    ),
  );
  await act(async () => button("Test all…").click());
  expect(attention).toHaveBeenLastCalledWith(true);
  await act(async () => button("Close test").click());
  expect(attention).toHaveBeenLastCalledWith(false);
});

it("opening embedded Clan images first never exposes tests outside Tests", async () => {
  await act(async () =>
    root.render(<ClanRosterImages seasonId="1" version={1} embeddedTests />),
  );
  expect(host.textContent).not.toContain("Test all…");
  expect(host.textContent).not.toContain("Single-clan test");
  const target = document.createElement("div");
  document.body.append(target);
  await act(async () =>
    root.render(
      <ClanRosterImages
        seasonId="1"
        version={1}
        embeddedTests
        testsTarget={target}
      />,
    ),
  );
  expect(host.textContent).not.toContain("Test all…");
  expect(target.textContent).toContain("Test all…");
  target.remove();
});
