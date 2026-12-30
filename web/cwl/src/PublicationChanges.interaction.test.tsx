// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import PublicationChanges from "./PublicationChanges";
import type { PublicationDraft } from "./publication";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", () => ({ api }));
it("loads comparison only when mounted, rejects stale versions and ignores closed requests", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const ready = vi.fn();
  const draft = {
    published: { version: 2 },
    draft_changed: true,
    preview: { accounts: [], clans: [] },
  } as unknown as PublicationDraft;
  let resolve!: (value: unknown) => void;
  api.mockImplementation(() => new Promise((r) => (resolve = r)));
  expect(api).not.toHaveBeenCalled();
  await act(async () =>
    root.render(
      <PublicationChanges seasonId="1" draft={draft} onReady={ready} />,
    ),
  );
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => root.render(null));
  await act(async () =>
    resolve({ summary: { published_version: 2 }, rows: [] }),
  );
  expect(ready).not.toHaveBeenCalledWith(true);
  await act(async () =>
    root.render(
      <PublicationChanges seasonId="1" draft={draft} onReady={ready} />,
    ),
  );
  await act(async () =>
    resolve({ summary: { published_version: 3 }, rows: [] }),
  );
  expect(host.textContent).toContain("Published version changed");
  expect(ready).not.toHaveBeenCalledWith(true);
  act(() => root.unmount());
  host.remove();
  api.mockReset();
});

it("discloses omitted signup details when Ann moves and Bob changes Crystal preference", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  const root = createRoot(host);
  const ann = {
    tag: "Ann",
    player_name: "Ann",
    assigned_clan_tag: "A",
    pool: "main",
  };
  const bob = {
    tag: "Bob",
    player_name: "Bob",
    assigned_clan_tag: "A",
    pool: "main",
  };
  api.mockResolvedValue({
    rows: [ann, bob],
    summary: { published_version: 1 },
  });
  const draft = {
    published: { version: 1 },
    draft_changed: true,
    preview: {
      accounts: [
        { ...ann, assigned_clan_tag: "B" },
        { ...bob, prefer_crystal_1_or_lower: true },
      ],
      clans: [
        { tag: "A", name: "Clan A" },
        { tag: "B", name: "Clan B" },
      ],
    },
  } as unknown as PublicationDraft;
  await act(async () =>
    root.render(
      <PublicationChanges seasonId="1" draft={draft} onReady={() => {}} />,
    ),
  );
  expect(host.textContent).toContain("Clan A → Clan B");
  expect(host.textContent).toContain(
    "Also included: any weight or signup-detail changes not listed above.",
  );
  expect(host.textContent).not.toContain("Other changes:");
  act(() => root.unmount());
  api.mockReset();
});

it("hides the fallback when unchanged and retains No placement changes", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  const root = createRoot(host);
  api.mockResolvedValue({ rows: [], summary: { published_version: 1 } });
  const draft = {
    published: { version: 1 },
    draft_changed: false,
    preview: { accounts: [], clans: [] },
  } as unknown as PublicationDraft;
  await act(async () =>
    root.render(
      <PublicationChanges seasonId="1" draft={draft} onReady={() => {}} />,
    ),
  );
  expect(host.textContent).not.toContain("Also included:");
  expect(host.textContent).toContain("No placement changes.");
  act(() => root.unmount());
  api.mockReset();
});

it("shows only four changes until explicitly expanded, using the server next version", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  const root = createRoot(host);
  const draft = {
    published: { version: 1 },
    next_version: 7,
    draft_changed: false,
    preview: {
      accounts: Array.from({ length: 6 }, (_, i) => ({
        tag: `#${i}`,
        player_name: `Player ${i}`,
        pool: "main",
      })),
      clans: [],
    },
  } as unknown as PublicationDraft;
  document.body.append(host);
  api.mockResolvedValue({ rows: [], summary: { published_version: 1 } });
  await act(async () =>
    root.render(
      <PublicationChanges seasonId="1" draft={draft} onReady={() => {}} />,
    ),
  );
  expect(host.textContent).toContain("Publishing creates version 7");
  expect(host.querySelectorAll("li")).toHaveLength(4);
  await act(async () => host.querySelector("button")!.click());
  expect(host.querySelectorAll("li")).toHaveLength(6);
  expect(document.activeElement).toBe(host.querySelectorAll("li")[4]);
  expect(host.querySelector("button")!.textContent).toBe("Show fewer");
  await act(async () => host.querySelector("button")!.click());
  expect(host.querySelectorAll("li")).toHaveLength(4);
  expect(document.activeElement).toBe(host.querySelector("button"));
  act(() => root.unmount());
  host.remove();
  api.mockReset();
});

it.each([false, true])(
  "shows complete clan counts without added lines or a snapshot fetch (withdrawn %s)",
  async (withdrawn) => {
    const host = document.createElement("div");
    const root = createRoot(host);
    const draft = {
      published: null,
      last_publication: withdrawn
        ? { version: 3, withdrawn_at: "2026-12-01" }
        : null,
      next_version: withdrawn ? 4 : 1,
      preview: {
        clans: [
          { tag: "#M", name: "Main host", pool: "main" },
          { tag: "#L", name: "Lazy host", pool: "lazy" },
          { tag: "#E", name: "Empty host", pool: "lazy" },
        ],
        accounts: [
          {
            tag: "#A",
            player_name: "Ann",
            assigned_clan_tag: "#M",
            pool: "main",
          },
          {
            tag: "#B",
            player_name: "Bob",
            assigned_clan_tag: "#L",
            pool: "lazy",
          },
          {
            tag: "#C",
            player_name: "Cat",
            assigned_clan_tag: null,
            pool: "main",
          },
          {
            tag: "#D",
            player_name: "Dot",
            assigned_clan_tag: "#REMOVED",
            pool: "lazy",
          },
        ],
      },
    } as unknown as PublicationDraft;
    const before = JSON.stringify(draft);
    const ready = vi.fn();
    api.mockReset();
    await act(async () =>
      root.render(
        <PublicationChanges seasonId="1" draft={draft} onReady={ready} />,
      ),
    );
    expect(host.textContent).toContain("4 accounts in this draft");
    expect(host.textContent).toContain("Main host · 1 account");
    expect(host.textContent).toContain("Lazy host · 1 account");
    expect(host.textContent).toContain("Empty host · 0 accounts");
    expect(host.textContent).toContain("Unplaced · 1 account");
    expect(
      [...host.querySelectorAll("[data-account-count]")].reduce(
        (sum, node) => sum + Number(node.getAttribute("data-account-count")),
        0,
      ),
    ).toBe(4);
    expect(host.querySelectorAll("li")).toHaveLength(4);
    expect(host.textContent).not.toContain("added");
    expect(host.querySelectorAll("details[open]")).toHaveLength(0);
    expect(api).not.toHaveBeenCalled();
    expect(ready).toHaveBeenLastCalledWith(true);
    expect(JSON.stringify(draft)).toBe(before);
    act(() => root.unmount());
  },
);

it("does not take focus back if it moved while Show all was handled", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  api.mockResolvedValue({ rows: [], summary: { published_version: 1 } });
  const draft = {
    published: { version: 1 },
    preview: {
      clans: [],
      accounts: Array.from({ length: 6 }, (_, i) => ({
        tag: `#${i}`,
        player_name: `Player ${i}`,
        pool: "main",
      })),
    },
  } as unknown as PublicationDraft;
  const outside = document.createElement("button");
  document.body.append(outside);
  await act(async () =>
    root.render(
      <div onClick={() => outside.focus()}>
        <PublicationChanges seasonId="1" draft={draft} onReady={() => {}} />
      </div>,
    ),
  );
  await act(async () => host.querySelector("button")!.click());
  expect(host.querySelectorAll("li")).toHaveLength(6);
  expect(document.activeElement).toBe(outside);
  act(() => root.unmount());
  host.remove();
  outside.remove();
  api.mockReset();
});

it.each([16, 30, 50])(
  "renders every player in an expandable %s-account first-publish clan",
  async (count) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const draft = {
      published: null,
      preview: {
        clans: [{ tag: "#M", name: "Host", pool: "main" }],
        accounts: Array.from({ length: count }, (_, i) => ({
          tag: `#${i}`,
          player_name: `Player ${i}`,
          pool: "main",
          assigned_clan_tag: "#M",
        })),
      },
    } as unknown as PublicationDraft;
    api.mockReset();
    await act(async () =>
      root.render(
        <PublicationChanges seasonId="1" draft={draft} onReady={() => {}} />,
      ),
    );
    const disclosure = host.querySelector<HTMLDetailsElement>(
      `details[data-account-count="${count}"]`,
    )!;
    expect(disclosure.open).toBe(false);
    expect(
      disclosure
        .querySelector("summary .publication-first-chevron")
        ?.getAttribute("aria-hidden"),
    ).toBe("true");
    disclosure.open = true;
    expect(disclosure.querySelectorAll("li")).toHaveLength(count);
    expect(disclosure.querySelector("li:last-child")?.textContent).toContain(
      `Player ${count - 1}`,
    );
    expect(api).not.toHaveBeenCalled();
    act(() => root.unmount());
    host.remove();
  },
);
