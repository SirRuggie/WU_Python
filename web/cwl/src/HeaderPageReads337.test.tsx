// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import EventsWorkspace from "./activity/EventsWorkspace";
import AccessSettings from "./AccessSettings";
import BaseBank from "./BaseBank";
import ClanHistory from "./ClanHistory";
import ClanManagement from "./ClanManagement";
import DashboardSearch from "./DashboardSearch";
import ExportWorkspace from "./ExportWorkspace";
import ServerManagement from "./ServerManagement";
import TextCommands from "./TextCommands";
import WorldClocksWorkspace from "./worldClocks/WorldClocksWorkspace";
import { api, type Session } from "./api";
import { DashboardPermissions } from "./DashboardPermissions";

vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: vi.fn(),
}));
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
afterEach(() => {
  vi.mocked(api).mockReset();
});

const noop = () => {};
const session: Session = {
  authenticated: true,
  user: { id: "123456789", username: "Fixture" },
  is_owner: true,
  can_edit: true,
  csrf_token: "fixture",
};
const season = {
  id: 1,
  label: "December 2026",
  status: "draft",
  signup_open: true,
};
type Case = {
  name: string;
  page: ReactNode;
  path: string;
  value: unknown;
  delay?: boolean;
};
const cases: Case[] = [
  {
    name: "Events",
    page: <EventsWorkspace canEdit onWars={noop} />,
    path: "/clan-activity?kind=raid&scope=mine",
    value: {
      scope: "mine",
      clans: [],
      warnings: [],
      checked_at: "2026-12-14T12:00:00Z",
    },
  },
  {
    name: "Base bank",
    page: <BaseBank townHalls={[18]} />,
    path: "/bases",
    value: { bases: [] },
  },
  {
    name: "Staff access",
    page: <AccessSettings />,
    path: "/access",
    value: { revision: 1, grants: [], owners: [], groups: [], history: [] },
  },
  {
    name: "Clan history",
    page: <ClanHistory onRestored={noop} />,
    path: "/manage/clan-history",
    value: { events: [], more: false },
    delay: true,
  },
  {
    name: "Family clan history",
    page: <ClanManagement onDirty={noop} initialRoute={{ tab: "history" }} />,
    path: "/manage/clan-history",
    value: { events: [], more: false },
    delay: true,
  },
  {
    name: "Family clans",
    page: <ClanManagement onDirty={noop} />,
    path: "/manage/clans",
    value: { clans: [], types: [], town_halls: [] },
  },
  {
    name: "Family clan log summaries",
    page: <ClanManagement onDirty={noop} initialRoute={{ tab: "logs" }} />,
    path: "/manage/war-reminders/overview",
    value: { clans: [], generated_at: "2026-12-14T12:00:00Z" },
  },
  {
    name: "Search",
    page: (
      <DashboardSearch
        session={session}
        includeFamily
        query=""
        onQuery={noop}
        kind="all"
        onKind={noop}
        page={1}
        onPage={noop}
        onTasks={noop}
      />
    ),
    path: "/approved-clans",
    value: { clans: [] },
  },
  {
    name: "Exports",
    page: (
      <ExportWorkspace seasonId="1" seasons={[season]} onSeasonChange={noop} />
    ),
    path: "/seasons/1/export-preview",
    value: {
      kind: "accounts",
      basis: "published",
      summary: {
        published_available: true,
        season_label: "December 2026",
        season_status: "draft",
      },
      columns: [],
      rows: [],
      counts: { rows: 0 },
    },
  },
  {
    name: "Server settings",
    page: <ServerManagement />,
    path: "/manage",
    value: { sections: [] },
  },
  {
    name: "Command triggers",
    page: <TextCommands onDirty={noop} />,
    path: "/manage/text-commands",
    value: { commands: [] },
  },
  {
    name: "World clocks",
    page: <WorldClocksWorkspace />,
    path: "/manage/world-clocks",
    value: {
      settings: {
        category_id: "",
        time_format: "12h",
        interval_minutes: 6,
        revision: "one",
      },
      clocks: [],
      categories: [],
      voice_channels: [],
      chips: [],
      runs: [],
      max_clocks: 25,
      channels_available: true,
    },
  },
];
const matches = (request: string, expected: string) =>
  request === expected || request.startsWith(expected + "?");
const settle = async (delay = 0) => {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, delay));
  });
};

it.each(cases)(
  "$name header rereads once, stays disabled during its read and never writes",
  async (item) => {
    let pending = false;
    let complete: (() => void) | undefined;
    vi.mocked(api).mockImplementation(async (request) => {
      if (matches(request, item.path)) {
        if (pending)
          await new Promise<void>((resolve) => {
            complete = resolve;
          });
        return item.value as never;
      }
      if (request === "/manage/clans")
        return { clans: [], types: [], town_halls: [] } as never;
      if (request.startsWith("/linked-accounts"))
        return { accounts: [], total: 0, updating: false } as never;
      return {
        roles: [],
        channels: [],
        members: [],
        settings: {},
        clans: [],
        documents: [],
      } as never;
    });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const reads = () =>
      vi
        .mocked(api)
        .mock.calls.filter(([request]) => matches(request, item.path)).length;
    try {
      await act(async () =>
        root.render(
          <DashboardPermissions.Provider
            value={{ owner: true, permissions: [] }}
          >
            {item.page}
          </DashboardPermissions.Provider>,
        ),
      );
      await settle(item.delay ? 350 : 0);
      const refresh = host.querySelector<HTMLButtonElement>(
        '.cwl-page-header [aria-label="Refresh"]',
      )!;
      expect(refresh, item.name).toBeTruthy();
      if (item.name === "Family clan history") {
        expect(
          refresh.closest(".cwl-page-header")?.querySelector("h1")?.textContent,
        ).toBe("Family clans");
        expect(
          host.querySelector(".clan-history .refresh-icon-button"),
        ).toBeNull();
      }
      if (["Family clan history", "Events"].includes(item.name))
        expect(
          host.querySelectorAll('.cwl-page-header [aria-label="Refresh"]'),
        ).toHaveLength(1);
      expect(
        host.querySelector(".overview-tools .refresh-icon-button"),
      ).toBeNull();
      expect(refresh.disabled, item.name).toBe(false);
      const before = reads();
      expect(before).toBeGreaterThan(0);
      pending = true;
      await act(async () => {
        refresh.click();
        refresh.click();
      });
      await settle(item.delay ? 350 : 0);
      expect(reads()).toBe(before + 1);
      expect(refresh.disabled).toBe(true);
      expect(
        vi
          .mocked(api)
          .mock.calls.filter(([, method]) => method && method !== "GET"),
      ).toEqual([]);
      await act(async () => complete?.());
      expect(refresh.disabled).toBe(false);
      expect(refresh.closest(".refresh-control")?.textContent).toContain(
        "Updated",
      );
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
