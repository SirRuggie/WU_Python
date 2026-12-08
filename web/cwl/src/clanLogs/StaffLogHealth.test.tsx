// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StaffLogHealth, {
  comingEvents,
  groupLogIssues,
  StaffHealthContent,
} from "./StaffLogHealth";
import { api, ApiError } from "../api";
import {
  cloneSettings,
  type Destination,
  type SettingsDraft,
} from "../moderationSettingsModel";
import { moderationProblem } from "./moderationProblem";
import type { LogRow } from "./logTypes";
vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  api: vi.fn(),
}));
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.mocked(api).mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
const access = {
  clans: false,
  moderation: false,
  familyWars: true,
  warPlans: false,
};
const now = Date.UTC(2026, 11, 8, 12);
it("does not read or render protected sources without existing permissions", async () => {
  await act(async () =>
    root.render(
      <StaffLogHealth access={{ ...access, familyWars: false }} refresh={0} />,
    ),
  );
  expect(api).not.toHaveBeenCalled();
  expect(host.textContent).toBe("");
});
it("sorts only future regular-war ends with calendar events, omitting CWL group ends", () => {
  const events = comingEvents(
    [
      {
        tag: "a",
        name: "Alpha",
        regular: { state: "inWar", ends_at: (now + 60000) / 1000 },
        cwl: { state: "inWar", ends_at: (now + 1) / 1000 },
      },
      {
        tag: "b",
        name: "Past",
        regular: { state: "warEnded", ends_at: (now - 100) / 1000 },
      },
    ],
    now,
  );
  expect(events[0].title).toBe("Alpha war ends");
  expect(
    events.some((event) => /CWL|Past|Clan War Leagues/.test(event.title)),
  ).toBe(false);
  expect(events.map((event) => event.at)).toEqual(
    events.map((event) => event.at).sort((a, b) => a - b),
  );
  expect(events.some((event) => event.title === "Trophy season ends")).toBe(
    true,
  );
});
it("shows five upcoming items and an explicit Show all disclosure without scroll areas", async () => {
  const events = Array.from({ length: 7 }, (_, i) => ({
    id: String(i),
    title: `War ${i} ends`,
    at: now + (i + 1) * 60000,
  }));
  await act(async () =>
    root.render(<StaffHealthContent issues={[]} events={events} now={now} />),
  );
  expect(host.querySelector(".staff-needs-attention")).toBeNull();
  expect(host.querySelectorAll("li")).toHaveLength(5);
  await act(async () => host.querySelector("button")!.click());
  expect(host.querySelectorAll("li")).toHaveLength(7);
  expect(host.querySelector("[style*='overflow']")).toBeNull();
});
it("groups enabled problems by type and cause, with a filtered destination", () => {
  const row: LogRow = {
    id: "war-reminders",
    name: "War reminders",
    group: "War",
    clan: { tag: "a", name: "A", type: "FWA", logo: "", revision: "1" },
    enabled: true,
    cadence: "Each war start",
    channelId: null,
    needsChannel: true,
    postedAt: null,
    editor: "/clans/a/war-reminders",
  };
  const issues = groupLogIssues(
    [
      row,
      { ...row, clan: { ...row.clan, tag: "b" } },
      { ...row, enabled: false },
    ],
    [],
    true,
  );
  expect(issues).toHaveLength(1);
  expect(issues[0].count).toBe(2);
  expect(issues[0].href).toBe("/clans/logs?type=war-reminders");
});
it("clears old data on permission denial and ignores a superseded response", async () => {
  let resolve: (value: unknown) => void = () => {};
  vi.mocked(api).mockResolvedValueOnce({
    clans: [
      {
        tag: "a",
        name: "A",
        regular: { state: "inWar", ends_at: (now + 60000) / 1000 },
      },
    ],
  });
  vi.spyOn(Date, "now").mockReturnValue(now);
  await act(async () =>
    root.render(<StaffLogHealth access={access} refresh={0} />),
  );
  expect(host.textContent).toContain("A war ends");
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((r) => {
        resolve = r;
      }),
  );
  await act(async () =>
    root.render(<StaffLogHealth access={access} refresh={1} />),
  );
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Denied", 403));
  await act(async () =>
    root.render(<StaffLogHealth access={access} refresh={2} />),
  );
  expect(host.textContent).not.toContain("A war ends");
  await act(async () =>
    resolve({
      clans: [
        {
          tag: "b",
          name: "Leaked",
          regular: { state: "inWar", ends_at: (now + 60000) / 1000 },
        },
      ],
    }),
  );
  expect(host.textContent).not.toContain("Leaked");
  expect(host.textContent).toContain("Your access changed");
});
it("derives cause and fix from available fields without inventing deleted/archived state", () => {
  const draft = cloneSettings({} as SettingsDraft);
  draft.categories.members.mode = "main";
  draft.main.channel_id = "a";
  draft.events.join.enabled = true;
  const channel: Destination = {
    id: "a",
    name: "logs",
    type: "text",
    can_post: true,
    requires_tag: false,
    can_manage_threads: false,
    available_tags: [],
  };
  expect(moderationProblem(draft, "join", [channel], true)).toBeNull();
  expect(
    moderationProblem(draft, "join", [{ ...channel, can_post: false }], true)
      ?.label,
  ).toBe("Missing permission");
  expect(
    moderationProblem(draft, "join", [{ ...channel, locked: true }], true)
      ?.label,
  ).toBe("Post locked");
  expect(moderationProblem(draft, "join", [], true)?.label).toBe(
    "Channel unavailable",
  );
  expect(moderationProblem(draft, "join", [], false)?.label).toBe(
    "Channel inventory unavailable",
  );
  draft.main.channel_id = null;
  expect(moderationProblem(draft, "join", [], true)?.label).toBe("No channel");
  draft.events.join.enabled = false;
  expect(moderationProblem(draft, "join", [], true)).toBeNull();
});

it("keeps other registry problems visible when one source is unavailable", async () => {
  const clan = { tag: "a", name: "A", type: "FWA", logo: "", revision: "1" };
  vi.mocked(api).mockImplementation(async (path) => {
    if (path === "/manage/clans") return { clans: [clan] };
    if (path === "/manage/clan-choices") return { channels: [] };
    if (path === "/manage/war-feed/overview") throw new Error("Unavailable");
    if (path === "/manage/war-reminders/overview")
      return {
        clans: [
          {
            clan,
            settings: {
              enabled: true,
              channel_id: null,
              minutes: [60],
              war_started: true,
            },
            health: {
              category: "attention",
              label: "No channel",
              detail: "Select a channel.",
            },
            last_delivery: null,
          },
        ],
      };
    return { clans: [] };
  });
  await act(async () =>
    root.render(
      <StaffLogHealth
        access={{ ...access, clans: true, familyWars: false }}
        refresh={0}
      />,
    ),
  );
  expect(host.textContent).toContain("1 War reminder has no channel");
  expect(host.querySelector("[role=alert]")?.textContent).toContain(
    "Could not refresh: War feed.",
  );
});

it("keeps each failed log type's last good rows while refreshing siblings, then clears cached health on nested authorization denial", async () => {
  const clan = { tag: "a", name: "A", type: "FWA", logo: "", revision: "1" };
  let feed: "on" | "off" | "failed" | "denied" = "on";
  let reminders = true;
  vi.mocked(api).mockImplementation(async (path) => {
    if (path === "/manage/clans") return { clans: [clan] };
    if (path === "/manage/clan-choices") return { channels: [] };
    if (path === "/manage/war-feed/overview" && feed === "failed")
      throw new Error("Unavailable");
    if (path === "/manage/war-feed/overview" && feed === "denied")
      throw new ApiError("Access revoked", 403);
    if (
      ["/manage/war-feed/overview", "/manage/war-reminders/overview"].includes(
        path,
      )
    )
      return {
        clans: [
          {
            clan,
            settings: {
              enabled: path.includes("war-feed") ? feed === "on" : reminders,
              channel_id: null,
              minutes: [60],
              war_started: true,
            },
            health: {
              category: "attention",
              label: "No channel",
              detail: "Select a channel.",
            },
            last_delivery: null,
          },
        ],
      };
    return { clans: [] };
  });
  const renderRefresh = async (refresh: number) =>
    act(async () =>
      root.render(
        <StaffLogHealth
          access={{ ...access, clans: true, familyWars: false }}
          refresh={refresh}
        />,
      ),
    );
  await renderRefresh(0);
  expect(
    [...host.querySelectorAll(".staff-needs-attention a")].map((a) =>
      a.textContent?.trim(),
    ),
  ).toEqual(["1 War reminder has no channel", "1 War feed has no channel"]);
  reminders = false;
  feed = "failed";
  await renderRefresh(1);
  expect(host.textContent).toContain("1 War feed has no channel");
  expect(host.textContent).not.toContain("War reminder has no channel");
  expect(host.querySelector("[role=alert]")?.textContent).toContain(
    "Could not refresh: War feed.",
  );
  expect(host.textContent).toContain("Showing the last successful update.");
  feed = "off";
  await renderRefresh(2);
  expect(host.querySelector(".staff-needs-attention")).toBeNull();
  expect(host.querySelector("[role=alert]")).toBeNull();
  feed = "on";
  await renderRefresh(3);
  expect(host.textContent).toContain("1 War feed has no channel");
  feed = "denied";
  await renderRefresh(4);
  expect(host.querySelector(".staff-needs-attention")).toBeNull();
  expect(host.textContent).toContain("Your access changed");
  feed = "failed";
  await renderRefresh(5);
  expect(host.querySelector(".staff-needs-attention")).toBeNull();
  expect(host.querySelector("[role=alert]")?.textContent).toContain("War feed");
});
