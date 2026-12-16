// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanManagement from "./ClanManagement";
import { api } from "./api";
vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  api: vi.fn(),
  apiUpload: vi.fn(),
}));
vi.mock("./WarReminders", () => ({ default: () => null }));
vi.mock("./clanLogs/ClanLogs", () => ({ default: () => null }));
vi.mock("./clanManagement/ThUpgradeHistory", () => ({
  ThUpgradeHistoryEditor: () => null,
}));
vi.mock("./clanManagement/UsageLinks", () => ({ default: () => null }));
let root: ReturnType<typeof createRoot>, host: HTMLDivElement;
let failFeed = false;
const clan = {
  tag: "#AAA",
  name: "Fixture clan",
  type: "CWL",
  revision: "clan-one",
  profile: "",
  logo: "",
  banner: "",
};
const feed = {
  settings: {
    enabled: false,
    channel_id: "111111111111111111",
    cwl_channel_id: "",
  },
  revision: "feed-one",
  history: [],
};
const notices = {
  settings: { enabled: false, channel_id: "111111111111111111" },
  revision: "notice-one",
  history: [],
  tests: [],
  status: null,
  health: { category: "off", label: "Off", detail: "Strike notices are off." },
};
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  failFeed = false;
  history.replaceState({}, "", "/clans/%23AAA/alerts");
  vi.mocked(api)
    .mockReset()
    .mockImplementation(async (url, method, body) => {
      if (url === "/manage/clans")
        return { clans: [clan], types: ["CWL"], town_halls: [] } as never;
      if (url === "/manage/clan-choices")
        return {
          roles: [],
          channels: [
            { id: "111111111111111111", name: "main", type: 0 },
            { id: "222222222222222222", name: "second", type: 0 },
          ],
        } as never;
      if (url.endsWith("/war-feed")) {
        if (method === "PUT" && failFeed)
          throw new Error("Feed revision changed");
        return (
          method === "PUT"
            ? {
                ...feed,
                settings: (body as { settings: unknown }).settings,
                revision: "feed-two",
              }
            : feed
        ) as never;
      }
      if (url.endsWith("/strike-notices"))
        return (
          method === "PUT"
            ? {
                ...notices,
                settings: (body as { settings: unknown }).settings,
                revision: "notice-two",
              }
            : notices
        ) as never;
      throw new Error("Unexpected fixture request " + url);
    });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
async function editBoth() {
  await act(async () =>
    root.render(
      <ClanManagement
        onDirty={() => {}}
        initialRoute={{ tab: "clans", tag: "#AAA", section: "Alerts" }}
      />,
    ),
  );
  async function pick(section: string, current: string) {
    const area = host.querySelector<HTMLElement>(section)!;
    const trigger = [
      ...area.querySelectorAll<HTMLButtonElement>("button"),
    ].find((el) => el.textContent?.trim() === current)!;
    await act(async () => trigger.click());
    const option = [
      ...document.querySelectorAll<HTMLElement>('[role="option"]'),
    ].find((el) => el.textContent === "#second")!;
    await act(async () => option.click());
  }
  await pick('[aria-label="War feed settings"]', "None · CWL not posted");
  await pick('[aria-label="Strike notices settings"]', "#main");
}
async function save() {
  const button = [
    ...host.querySelectorAll<HTMLButtonElement>(".clan-actions button"),
  ].find((el) => el.textContent === "Save")!;
  await act(async () => {
    button.click();
    button.click();
  });
}
it("saves each real alert editor once through the shared Save", async () => {
  await editBoth();
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "2 changes",
  );
  expect(
    [...host.querySelectorAll("button")].some(
      (el) =>
        el.textContent === "Save war feed" ||
        el.textContent === "Save strike notices",
    ),
  ).toBe(false);
  await save();
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toEqual([
    [
      "/manage/clans/%23AAA/war-feed",
      "PUT",
      {
        revision: "feed-one",
        settings: { ...feed.settings, cwl_channel_id: "222222222222222222" },
      },
    ],
    [
      "/manage/clans/%23AAA/strike-notices",
      "PUT",
      {
        revision: "notice-one",
        settings: { ...notices.settings, channel_id: "222222222222222222" },
      },
    ],
  ]);
  expect(host.querySelector(".clan-actions")).toBeNull();
});
it("keeps a failed real feed draft while saving strike notices", async () => {
  failFeed = true;
  await editBoth();
  await save();
  expect(host.textContent).toContain("War feed changed or could not be saved.");
  expect(host.textContent).toContain("Feed revision changed");
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PUT"),
  ).toHaveLength(2);
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "1 change",
  );
});
