// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanLogs, { ClanLogsContent } from "./ClanLogs";
import { api, ApiError } from "../api";
import { logTypes, type LogRow } from "./logTypes";
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: vi.fn(),
}));
const clan = {
  tag: "#P0Y",
  name: "Fixture clan",
  type: "FWA",
  logo: "",
  revision: "one",
};
const channels = [{ id: "123456789012345678", name: "war-room", type: 0 }];
const row: LogRow = {
  id: "war-reminders",
  name: "War reminders",
  group: "War",
  clan,
  enabled: true,
  cadence: "Each war start",
  channelId: channels[0].id,
  needsChannel: true,
  postedAt: "2026-12-08T12:00:00Z",
  editor: "/clans/%23P0Y/war-reminders",
};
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
it("shows grouped read-only rows, channel names and exact timestamps without IDs", async () => {
  await act(async () =>
    root.render(
      <ClanLogsContent
        rows={[
          row,
          {
            ...row,
            id: "war-feed",
            name: "War feed",
            enabled: false,
            channelId: null,
          },
        ]}
        channels={channels}
        channelsReady
        clanTag={clan.tag}
      />,
    ),
  );
  expect(host.textContent).toContain("1 of 2 on");
  expect(host.textContent).toContain("#war-room");
  expect(host.textContent).toContain("No channel");
  expect(host.textContent).not.toContain(channels[0].id);
  expect(host.querySelector("time")?.getAttribute("title")).toBeTruthy();
  expect(host.querySelectorAll("input[role=switch]")).toHaveLength(0);
  expect(
    host.querySelector(
      'a[aria-label="Review settings for War reminders in Fixture clan"]',
    ),
  ).toBeTruthy();
  expect(vi.mocked(api)).not.toHaveBeenCalled();
});
it("family totals and filtering come from registry rows, including a fixture-only type", async () => {
  const fixture = {
    ...row,
    id: "fixture",
    name: "Fixture log",
    group: "Another group",
    enabled: false,
    channelId: null,
  };
  const extra = {
    id: "fixture",
    name: "Fixture log",
    group: "Another group",
    applies: () => true,
    endpoint: "/fixture",
    load: () => [fixture],
  };
  await act(async () =>
    root.render(
      <ClanLogsContent
        rows={[row, fixture]}
        channels={channels}
        channelsReady
        registry={[...logTypes, extra]}
      />,
    ),
  );
  expect(host.textContent).toContain("1 clan · 1 of 1 on");
  expect(host.textContent).toContain("Fixture log");
  expect(host.querySelectorAll("details.clan-log-family")).toHaveLength(2);
  const filter = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent === "Fixture log",
  )!;
  await act(async () => filter.click());
  expect(host.querySelectorAll("details.clan-log-family")).toHaveLength(1);
  expect(
    host.querySelector("details.clan-log-family summary")?.textContent,
  ).toContain("Fixture log");
});
it("renders every health category as an explicit state or cause", async () => {
  const categories = [
    "attention",
    "pending",
    "tracking",
    "off",
    "not_configured",
    "maintenance",
  ] as const;
  await act(async () =>
    root.render(
      <ClanLogsContent
        rows={categories.map((category, i) => ({
          ...row,
          clan: { ...clan, tag: `#P0${i}` },
          health: { category, label: category, detail: "Review settings." },
        }))}
        channels={channels}
        channelsReady
        clanTag={undefined}
      />,
    ),
  );
  expect(host.textContent).toContain("1 needs attention");
  expect(host.querySelectorAll(".clan-log-row")).toHaveLength(6);
});
it("keeps successful sources when one endpoint fails and never reads hidden FWA settings", async () => {
  vi.mocked(api).mockImplementation(async (path) => {
    if (path.includes("war-reminders"))
      return {
        clans: [
          {
            clan,
            settings: {
              enabled: true,
              channel_id: channels[0].id,
              minutes: [60],
              war_started: true,
            },
            health: { category: "tracking", label: "Tracking", detail: "" },
            last_delivery: null,
          },
        ],
      };
    if (path.includes("war-feed")) throw new Error("Network Error");
    return { clans: [] };
  });
  await act(async () =>
    root.render(
      <ClanLogs active clans={[clan]} channels={channels} channelsReady />,
    ),
  );
  expect(host.textContent).toContain("War feed could not be loaded.");
  expect(host.textContent).toContain("War reminders");
  expect(host.textContent).not.toContain("Network Error");
  expect(
    vi.mocked(api).mock.calls.every(([path]) => !path.includes("fwa_points")),
  ).toBe(true);
  expect(vi.mocked(api).mock.calls.every((call) => !call[1])).toBe(true);
});
it("makes no reads until the Logs view is active", async () => {
  await act(async () =>
    root.render(
      <ClanLogs
        active={false}
        clans={[clan]}
        channels={channels}
        channelsReady
      />,
    ),
  );
  expect(api).not.toHaveBeenCalled();
});

it("clears a protected source after permission denial and keeps other sources", async () => {
  let denied = false;
  vi.mocked(api).mockImplementation(async (path) => {
    if (path.includes("war-reminders")) {
      if (denied) throw new ApiError("Denied", 403);
      return {
        clans: [
          {
            clan,
            settings: {
              enabled: true,
              channel_id: channels[0].id,
              minutes: [60],
              war_started: true,
            },
            health: { category: "tracking", label: "Tracking", detail: "" },
            last_delivery: null,
          },
        ],
      };
    }
    return { clans: [] };
  });
  await act(async () =>
    root.render(
      <ClanLogs active clans={[clan]} channels={channels} channelsReady />,
    ),
  );
  expect(host.querySelectorAll("details.clan-log-family")).toHaveLength(1);
  denied = true;
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        'button[aria-label="Refresh clan logs"]',
      )!
      .click(),
  );
  expect(host.querySelectorAll("details.clan-log-family")).toHaveLength(0);
  expect(host.textContent).toContain("War reminders could not be loaded.");
});

it("shows one missing-channel cause and one fix link without a duplicate chip", async () => {
  await act(async () =>
    root.render(
      <ClanLogsContent
        rows={[{ ...row, channelId: null }]}
        channels={channels}
        channelsReady
        clanTag={clan.tag}
      />,
    ),
  );
  expect(
    host.querySelector(".clan-log-destination .clan-log-channel"),
  ).toBeNull();
  expect(host.textContent?.match(/No channel/g)).toHaveLength(1);
  expect(host.textContent?.match(/Select a channel/g)).toHaveLength(1);
});

it("shows the saved FWA failure while Off and qualifies only FWA post times as estimates", async () => {
  const fwa = logTypes.find((type) => type.id === "fwa-war-plans")!;
  const failed = fwa.load(
    {
      auto_post: false,
      clans: [{ ...clan, state: "failed", channel_id: channels[0].id }],
    },
    { clans: [clan], canViewWarPlans: true },
  )[0];
  await act(async () =>
    root.render(
      <ClanLogsContent
        rows={[failed]}
        channels={channels}
        channelsReady
        clanTag={clan.tag}
      />,
    ),
  );
  expect(host.textContent).toContain("Off");
  expect(host.textContent).toContain("Auto-post off for all FWA clans");
  expect(host.textContent).toContain("War plan failed");
  await act(async () =>
    root.render(
      <ClanLogsContent rows={[failed]} channels={channels} channelsReady />,
    ),
  );
  expect(host.querySelector("summary")?.textContent).toContain(
    "1 needs attention",
  );
  expect(host.querySelector("summary")?.textContent).toContain("0 of 1 on");
  expect(host.textContent).toContain(
    "Check the clan channel and review FWA war plans.",
  );
  const sent = fwa.load(
    {
      auto_post: true,
      clans: [
        {
          ...clan,
          state: "sent",
          channel_id: channels[0].id,
          sent_at: row.postedAt,
        },
      ],
    },
    { clans: [clan], canViewWarPlans: true },
  )[0];
  await act(async () =>
    root.render(
      <ClanLogsContent
        rows={[
          sent,
          row,
          {
            ...row,
            id: "th-upgrades",
            name: "TH upgrade alerts",
            group: "Members",
          },
        ]}
        channels={channels}
        channelsReady
        clanTag={clan.tag}
      />,
    ),
  );
  const times = [...host.querySelectorAll("time")];
  expect(times).toHaveLength(3);
  expect(times[0].textContent).toContain("(estimated)");
  expect(times[0].title).toMatch(/^Estimated post time · /);
  expect(times[0].dateTime).toBe(row.postedAt);
  expect(times[1].textContent).not.toContain("estimated");
  expect(times[1].title).not.toContain("Estimated");
  expect(times[2].textContent).not.toContain("estimated");
  expect(times[2].title).not.toContain("Estimated");
});

it("keeps the saved FWA failure visible with a missing-channel fix link", async () => {
  const fwa = logTypes.find((type) => type.id === "fwa-war-plans")!;
  const failed = fwa.load(
    {
      auto_post: true,
      clans: [{ ...clan, state: "failed", channel_id: null }],
    },
    { clans: [clan], canViewWarPlans: true },
  )[0];
  await act(async () =>
    root.render(
      <ClanLogsContent
        rows={[failed]}
        channels={channels}
        channelsReady
        clanTag={clan.tag}
      />,
    ),
  );
  expect(host.textContent).toContain("War plan failed");
  expect(
    host.querySelector(
      'a[aria-label="Select a channel for FWA war plans in Fixture clan"]',
    ),
  ).toBeTruthy();
});
