// @vitest-environment happy-dom
import { useEffect } from "react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanManagement from "./ClanManagement";
import { api } from "./api";
import { clanPath, type ClanRoute } from "./clanManagement/routes";
const fixtures = vi.hoisted(() => ({
  clans: [
    {
      tag: "#AAA",
      name: "First clan",
      type: "CWL",
      revision: "r1",
      logo: "",
      banner: "",
    },
    {
      tag: "#BBB",
      name: "Second clan",
      type: "CWL",
      revision: "r2",
      logo: "",
      banner: "",
    },
    {
      tag: "#CCC",
      name: "Filtered out",
      type: "CWL",
      revision: "r3",
      logo: "",
      banner: "",
    },
  ],
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  api: vi.fn(),
  apiUpload: vi.fn(),
}));
vi.mock("./ClanHistory", () => ({ default: () => null }));
vi.mock("./WarReminders", () => ({ default: () => null }));
vi.mock("./WarFeed", () => ({ default: () => null }));
vi.mock("./clanLogs/ClanLogs", () => ({ default: () => null }));
vi.mock("./clanLogs/ClanLogsOverview", () => ({
  default: (props: {
    listState: { type: string; status: string; query: string };
    onOpenLog: (clan: unknown, section: string, tags: string[]) => void;
    onVisibleClans: (clans: unknown[]) => void;
    onLoaded: () => void;
    onOpenFwaPointsSettings?: () => void;
  }) => {
    useEffect(() => {
      props.onVisibleClans(fixtures.clans.slice(0, 2));
      props.onLoaded();
    }, [props.onVisibleClans, props.onLoaded]);
    return (
      <div data-list-state={JSON.stringify(props.listState)}>
        <button onClick={props.onOpenFwaPointsSettings}>
          Open FWA points settings
        </button>
        <button
          onClick={() =>
            props.onOpenLog(fixtures.clans[0], "Details", ["#AAA", "#BBB"])
          }
        >
          Edit first log
        </button>
      </div>
    );
  },
}));
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
let navigate = vi.fn<(route: ClanRoute, replace?: boolean) => void>();
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState(
    {},
    "",
    "/clans/logs?type=war-reminders&status=enabled&q=clan",
  );
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 1;
  });
  vi.mocked(api).mockImplementation(async (path, method, body) => {
    if (path === "/manage/clans")
      return { clans: fixtures.clans, types: ["CWL"], town_halls: [] } as never;
    if (path === "/manage/clan-choices")
      return { channels: [], roles: [] } as never;
    if (path.endsWith("/usage")) return { links: [] } as never;
    if (method === "PATCH")
      return {
        ...fixtures.clans[0],
        ...(body as { values: object }).values,
        revision: "r4",
      } as never;
    return {} as never;
  });
  navigate = vi.fn((route: ClanRoute, replace = false) => {
    history[replace ? "replaceState" : "pushState"](
      { ...history.state },
      "",
      clanPath(route),
    );
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.mocked(api).mockReset();
});
function button(label: string) {
  return [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.trim() === label,
  )!;
}
async function press(label: string) {
  await act(async () => button(label).click());
}
async function render(route: ClanRoute) {
  await act(async () =>
    root.render(
      <ClanManagement
        initialRoute={route}
        onDirty={() => {}}
        onNavigate={navigate}
      />,
    ),
  );
}
async function dirty() {
  const input = host.querySelector<HTMLInputElement>('input[maxlength="120"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "Unsaved");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
it("opens a log with URL origin, returns to its state and scroll after fresh load", async () => {
  Object.defineProperty(window, "scrollY", { configurable: true, value: 456 });
  await render({
    tab: "logs",
    list: {
      type: "war-reminders",
      status: "enabled",
      query: "clan",
      category: "",
    },
  });
  await press("Edit first log");
  const from = new URLSearchParams(location.search).get("from")!;
  expect(from).toBe(
    "/clans/logs?type=war-reminders&status=enabled&q=clan&scroll=456",
  );
  expect(button("‹ War reminders")).toBeTruthy();
  expect(button("‹ Previous").disabled).toBe(true);
  expect(button("Next ›").disabled).toBe(false);
  await press("Next ›");
  expect(navigate).toHaveBeenLastCalledWith(
    expect.objectContaining({ tag: "#BBB", from }),
  );
  expect(button("Next ›").disabled).toBe(true);
  await press("‹ War reminders");
  expect(location.pathname + location.search).toBe(
    "/clans/logs?type=war-reminders&status=enabled&q=clan",
  );
  expect(window.scrollTo).toHaveBeenCalledWith({
    top: 456,
    behavior: "instant",
  });
  expect(api).toHaveBeenCalledWith("/manage/clans");
  expect(vi.mocked(api).mock.calls.filter((call) => call[1])).toHaveLength(0);
});
it.each(["‹ War reminders", "Next ›", "‹ Previous"])(
  "confirms dirty editor before %s and cancel keeps the editor",
  async (label) => {
    await render({
      tab: "clans",
      tag: label === "‹ Previous" ? "#BBB" : "#AAA",
      section: "Details",
      from: "/clans/logs?type=war-reminders&status=enabled",
    });
    await dirty();
    await press(label);
    expect(document.querySelector("dialog")?.textContent).toContain(
      "Discard unsaved clan changes?",
    );
    expect(navigate).not.toHaveBeenCalled();
    await press("Cancel");
    expect(host.textContent).toContain("1 unsaved changes");
    await press(label);
    await press("Confirm");
    expect(navigate).toHaveBeenCalledTimes(1);
  },
);
it("reloads an editor origin and derives filtered Previous and Next again", async () => {
  await render({
    tab: "clans",
    tag: "#BBB",
    section: "Details",
    from: "/clans/logs?type=war-feed&status=enabled&q=clan&scroll=88",
  });
  expect(button("‹ War feed")).toBeTruthy();
  expect(button("‹ Previous").disabled).toBe(false);
  expect(button("Next ›").disabled).toBe(true);
  await press("‹ Previous");
  expect(navigate).toHaveBeenLastCalledWith(
    expect.objectContaining({
      tag: "#AAA",
      from: expect.stringContaining("type=war-feed"),
    }),
  );
  expect(navigate.mock.calls.some(([route]) => route.tag === "#CCC")).toBe(
    false,
  );
});
it("invalid origin falls back to the existing All clans control", async () => {
  await render({
    tab: "clans",
    tag: "#AAA",
    section: "Details",
    from: "https://evil.example/clans/logs",
  });
  expect(button("‹ All clans")).toBeTruthy();
  expect(button("‹ Previous")).toBeUndefined();
  expect(button("Next ›")).toBeUndefined();
});

it("clears log origin after explicitly entering the Clans directory", async () => {
  await render({
    tab: "clans",
    tag: "#AAA",
    section: "Details",
    from: "/clans/logs?type=war-feed",
  });
  await press("History");
  await press("Clans");
  const directory = host.querySelectorAll<HTMLElement>(
    ".clan-directory-card",
  )[1]!;
  await act(async () => directory.click());
  expect(button("‹ All clans")).toBeTruthy();
  expect(button("‹ Previous")).toBeTruthy();
  expect(navigate.mock.lastCall?.[0]).toMatchObject({
    tag: "#BBB",
    tab: "clans",
  });
  expect(navigate.mock.lastCall?.[0].from).toMatch(/^\/clans(?:\?|$)/);
});
it("returns after save with a fresh list read and the same origin state", async () => {
  await render({
    tab: "clans",
    tag: "#AAA",
    section: "Details",
    from: "/clans/logs?type=war-reminders&status=enabled&q=clan&scroll=234",
  });
  await dirty();
  await press("Save");
  const reads = vi
    .mocked(api)
    .mock.calls.filter(
      ([path, method]) => path === "/manage/clans" && !method,
    ).length;
  await press("‹ War reminders");
  expect(document.querySelector("dialog")).toBeNull();
  expect(location.search).toBe("?type=war-reminders&status=enabled&q=clan");
  expect(window.scrollTo).toHaveBeenCalledWith({
    top: 234,
    behavior: "instant",
  });
  expect(
    vi
      .mocked(api)
      .mock.calls.filter(
        ([path, method]) => path === "/manage/clans" && !method,
      ).length,
  ).toBeGreaterThan(reads);
});

it("directory search and category survive editor reload and Back with scroll", async () => {
  history.replaceState({}, "", "/clans?q=First&category=CWL");
  Object.defineProperty(window, "scrollY", { configurable: true, value: 300 });
  await render({
    tab: "clans",
    directory: { query: "First", category: "CWL" },
  });
  expect(host.querySelectorAll(".clan-directory-card")).toHaveLength(1);
  expect(host.textContent).not.toContain("No clan selected");
  await act(async () =>
    host.querySelector<HTMLAnchorElement>(".clan-directory-card")!.click(),
  );
  const from = new URLSearchParams(location.search).get("from")!;
  expect(from).toBe("/clans?q=First&category=CWL&scroll=300");
  expect(button("Next ›").disabled).toBe(true);
  expect(button("‹ Previous").disabled).toBe(true);
  await press("‹ All clans");
  await act(async () => new Promise((resolve) => setTimeout(resolve, 5)));
  expect(location.pathname + location.search).toBe(
    "/clans?q=First&category=CWL",
  );
  expect(
    host.querySelector<HTMLInputElement>('input[type="search"]')!.value,
  ).toBe("First");
  expect(window.scrollTo).toHaveBeenCalledWith({
    top: 300,
    behavior: "instant",
  });
});
it.each(["‹ All clans", "Next ›", "‹ Previous"])(
  "directory editor guards %s on reload",
  async (label) => {
    await render({
      tab: "clans",
      tag: label === "‹ Previous" ? "#BBB" : "#AAA",
      section: "Details",
      from: "/clans?q=clan&category=CWL&scroll=25",
    });
    await dirty();
    await press(label);
    expect(document.querySelector("dialog")?.textContent).toContain(
      "Discard unsaved clan changes?",
    );
    await press("Cancel");
    expect(navigate).not.toHaveBeenCalled();
    expect(host.textContent).toContain("1 unsaved changes");
    await press(label);
    await press("Confirm");
    expect(navigate).toHaveBeenCalledTimes(1);
  },
);

it("shows and recovers an initial editor directory failure without losing its origin", async () => {
  vi.mocked(api).mockRejectedValueOnce(new Error("Directory offline"));
  const from = "/clans?q=clan&category=CWL&scroll=90";
  await render({ tab: "clans", tag: "#BBB", section: "Details", from });
  expect(host.textContent).toContain("Directory offline");
  expect(button("Try again")).toBeTruthy();
  expect(button("‹ All clans")).toBeTruthy();
  await press("Try again");
  expect(host.textContent).not.toContain("Directory offline");
  expect(host.querySelector("h2")?.textContent).toBe("Second clan");
  expect(button("‹ Previous").disabled).toBe(false);
  await press("‹ All clans");
  await act(async () => new Promise((resolve) => setTimeout(resolve, 5)));
  expect(location.pathname + location.search).toBe(
    "/clans?q=clan&category=CWL",
  );
  expect(window.scrollTo).toHaveBeenCalledWith({
    top: 90,
    behavior: "instant",
  });
});

it("forwards the FWA points settings navigation from the normal Clan logs entry", async () => {
  const openFwaSettings = vi.fn();
  await act(async () =>
    root.render(
      <ClanManagement
        initialRoute={{
          tab: "logs",
          list: {
            type: "fwa-war-plans",
            status: "all",
            query: "",
            category: "",
          },
        }}
        onDirty={() => {}}
        onNavigate={navigate}
        onOpenFwaPointsSettings={openFwaSettings}
      />,
    ),
  );
  await press("Open FWA points settings");
  expect(openFwaSettings).toHaveBeenCalledTimes(1);
  expect(navigate).not.toHaveBeenCalled();
});
