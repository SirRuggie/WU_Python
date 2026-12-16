// @vitest-environment happy-dom
import { useEffect, useState, act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import ClanManagement from "./ClanManagement";
import { api } from "./api";
import { clanRoute } from "./clanManagement/routes";
const state = vi.hoisted(() => ({ feedSave: vi.fn(), strikeSave: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  api: vi.fn(),
  apiUpload: vi.fn(),
}));
vi.mock("./WarReminders", () => ({ default: () => null }));
vi.mock("./clanLogs/ClanLogs", () => ({
  default: () => <p>Fixture clan logs</p>,
}));
vi.mock("./clanManagement/ThUpgradeHistory", () => ({
  ThUpgradeHistoryEditor: () => null,
}));
vi.mock("./clanManagement/UsageLinks", () => ({
  default: () => <p>Used by fixture</p>,
}));
function editor(save: typeof state.feedSave, label: string) {
  return function Editor({
    onDirty,
    onEditor,
    embedded,
  }: {
    onDirty: (dirty: boolean) => void;
    onEditor: (editor: unknown) => void;
    embedded?: boolean;
  }) {
    const [dirty, setDirty] = useState(false);
    useEffect(() => {
      onDirty(dirty);
      onEditor({
        changes: dirty ? 1 : 0,
        summary: "Fixture",
        discard: () => setDirty(false),
        save: async () => {
          const result = await save();
          if (result) setDirty(false);
          return result;
        },
      });
    }, [dirty, onDirty, onEditor]);
    return (
      <>
        <button onClick={() => setDirty(true)}>Edit {label}</button>
        {!embedded && <button>Save {label}</button>}
      </>
    );
  };
}
vi.mock("./WarFeed", () => ({ default: editor(state.feedSave, "war feed") }));
vi.mock("./StrikeNotices", () => ({
  default: editor(state.strikeSave, "strike notices"),
}));
let root: ReturnType<typeof createRoot>, host: HTMLDivElement;
const clan = {
  tag: "#AAA",
  name: "Fixture clan",
  type: "CWL",
  revision: "revision-1",
  profile: "",
  th_requirements: "",
  logo: "",
  banner: "",
};
const onDirty = vi.fn();
function button(name: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (el) => el.textContent?.trim() === name,
  )!;
}
async function click(name: string) {
  await act(async () => button(name).click());
}
async function open(section = "setup") {
  await act(async () =>
    root.render(
      <ClanManagement
        onDirty={onDirty}
        initialRoute={clanRoute("/clans/%23AAA/" + section)}
      />,
    ),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/clans/%23AAA");
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 1;
  });
  state.feedSave.mockReset().mockResolvedValue(true);
  state.strikeSave.mockReset().mockResolvedValue(true);
  onDirty.mockReset();
  vi.mocked(api)
    .mockReset()
    .mockImplementation(async (url, method, body) => {
      if (url === "/manage/clans")
        return {
          clans: [clan],
          types: ["CWL", "FWA", "Awaiting"],
          town_halls: ["16"],
        } as never;
      if (url === "/manage/clan-choices")
        return {
          roles: [],
          channels: [
            { id: "123456789012345678", name: "fixture-channel", type: 0 },
          ],
        } as never;
      if (method === "PATCH")
        return {
          ...clan,
          ...(body as { values: object }).values,
          revision: "revision-2",
        } as never;
      if (url.startsWith("/manage/clan-members?"))
        return { members: [] } as never;
      return { links: [] } as never;
    });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
it("offers four labelled panels and keeps Remove clan and Used by on Setup", async () => {
  await open();
  expect(
    [...host.querySelectorAll("#clan-settings [role=tab]")].map(
      (el) => el.textContent,
    ),
  ).toEqual(["Setup", "Discord", "Alerts", "Logs"]);
  const setup = host.querySelector("#clan-panel-0")!;
  expect(setup.getAttribute("aria-labelledby")).toBe("clan-section-0");
  expect(host.querySelector("#clan-section-0")!.textContent).toBe("Setup");
  expect(setup.textContent).toContain("Used by fixture");
  expect(button("Remove clan")).toBeTruthy();
  expect(button("Save")).toBeUndefined();
  expect(host.querySelector('input[maxlength="120"]')).toBeNull();
  await click("Alerts");
  expect(button("Remove clan")).toBeUndefined();
  expect(
    host.querySelector("#clan-panel-2")!.getAttribute("aria-labelledby"),
  ).toBe("clan-section-2");
});
it("uses one shared save for both embedded editors and correct dirty counts", async () => {
  await open("alerts");
  expect(button("Save war feed")).toBeUndefined();
  expect(button("Save strike notices")).toBeUndefined();
  expect(host.querySelector(".clan-actions")).toBeNull();
  await click("Edit war feed");
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "1 change",
  );
  await click("Edit strike notices");
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "2 changes",
  );
  expect(onDirty).toHaveBeenLastCalledWith(true);
  await click("Save");
  expect(state.feedSave).toHaveBeenCalledTimes(1);
  expect(state.strikeSave).toHaveBeenCalledTimes(1);
  expect(host.querySelector(".clan-actions")).toBeNull();
});
it("names a failed feed and retains it while successful other edits save", async () => {
  state.feedSave.mockResolvedValue(false);
  await open("alerts");
  await click("Edit war feed");
  await click("Edit strike notices");
  await click("Save");
  expect(host.textContent).toContain("War feed changed or could not be saved.");
  expect(state.strikeSave).toHaveBeenCalledTimes(1);
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "1 change",
  );
});
it("confirms discard and returns from Logs to the tab holding edits", async () => {
  await open("alerts");
  await click("Edit war feed");
  await click("Discard");
  expect(document.querySelector("dialog")!.textContent).toContain(
    "Discard unsaved clan changes?",
  );
  await act(async () =>
    document.querySelector<HTMLButtonElement>("dialog button")!.click(),
  );
  expect(host.querySelector(".clan-actions")).not.toBeNull();
  await click("Logs");
  await click("Return to unsaved changes");
  expect(
    host.querySelector('#clan-settings [aria-selected="true"]')!.textContent,
  ).toBe("Alerts");
});
it("omits the read-only clan name from a revision checked PATCH", async () => {
  await open();
  const input = host.querySelector<HTMLInputElement>('input[type="url"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "https://example.test/clan");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("Save");
  expect(api).toHaveBeenCalledWith("/manage/clans/%23AAA", "PATCH", {
    revision: "revision-1",
    values: { profile: "https://example.test/clan" },
  });
});
it.each([
  "details",
  "artwork",
  "roles",
  "channels",
  "war-reminders",
  "war-feed",
  "strike-notices",
  "th-upgrades",
])("scrolls the old %s link to its heading", async (slug) => {
  const scroll = vi.fn();
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    configurable: true,
    value: scroll,
  });
  await open(slug);
  expect(scroll).toHaveBeenCalled();
  const heading = host.querySelector("#clan-heading-" + slug)!;
  const targetPanel = heading.closest('[role="tabpanel"]')!;
  expect(targetPanel.hasAttribute("hidden")).toBe(false);
  delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView;
});

it("returns to Discord when its channel is the unsaved section", async () => {
  await open("discord");
  const trigger = host.querySelector<HTMLButtonElement>(
    "#clan-heading-channels + fieldset .channel-combobox button",
  )!;
  expect(trigger).toBeTruthy();
  await act(async () => trigger.click());
  const option = [
    ...document.querySelectorAll<HTMLElement>('[role="option"]'),
  ].find((el) => el.textContent?.includes("fixture-channel"))!;
  expect(option).toBeTruthy();
  await act(async () => option.click());
  await click("Logs");
  await click("Return to unsaved changes");
  expect(
    host.querySelector('#clan-settings [aria-selected="true"]')!.textContent,
  ).toBe("Discord");
});

it("loads clan leader choices only while the Discord tab is open", async () => {
  await open("setup");
  await act(async () => new Promise((resolve) => setTimeout(resolve, 280)));
  expect(
    vi
      .mocked(api)
      .mock.calls.some(([path]) => path.startsWith("/manage/clan-members?")),
  ).toBe(false);
  await click("Discord");
  await act(async () => new Promise((resolve) => setTimeout(resolve, 280)));
  expect(
    vi
      .mocked(api)
      .mock.calls.some(([path]) => path.startsWith("/manage/clan-members?")),
  ).toBe(true);
});

it("keeps the Logs panel named by its tab without another outer heading", async () => {
  await open("logs");
  const panel = host.querySelector("#clan-panel-3")!;
  expect(panel.getAttribute("aria-labelledby")).toBe("clan-section-3");
  expect(host.querySelector("#clan-section-3")!.textContent).toBe("Logs");
  const anchor = panel.querySelector("#clan-heading-logs")!;
  expect(anchor.tagName).toBe("SECTION");
  expect(anchor.getAttribute("aria-labelledby")).toBeNull();
  expect(anchor.querySelector(":scope > h3")).toBeNull();
  expect(anchor.textContent).toContain("Fixture clan logs");
});
