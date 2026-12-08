import { describe, expect, it } from "vitest";
import {
  availableLogTypes,
  logGroups,
  logProblem,
  logTypes,
  type LogRow,
} from "./logTypes";
import { clanPath, clanRoute } from "../clanManagement/routes";
const clan = {
  tag: "#P0Y",
  name: "Fixture clan",
  type: "FWA",
  logo: "",
  revision: "one",
};
const context = { clans: [clan], canViewWarPlans: true };
const row: LogRow = {
  id: "fixture",
  name: "Fixture",
  group: "War",
  clan,
  enabled: true,
  cadence: "Each fixture",
  channelId: "123456789012345678",
  needsChannel: true,
  postedAt: null,
  editor: "/clans",
};
describe("registry-driven clan logs", () => {
  it("maps existing reminder and feed data and preserves optional summary fields", () => {
    const reminder = logTypes[0].load(
      {
        clans: [
          {
            clan,
            settings: {
              enabled: true,
              channel_id: row.channelId,
              minutes: [480, 60],
              war_started: true,
            },
            health: { category: "tracking", label: "Tracking", detail: "" },
            last_delivery: { at: "2026-12-08T12:00:00Z", status: "sent" },
            counts: { sent: 3 },
            next_run_at: "2026-12-09T12:00:00Z",
          },
        ],
      },
      context,
    )[0];
    expect(reminder.cadence).toContain("8h");
    expect(reminder.postedAt).toBe("2026-12-08T12:00:00Z");
    expect(reminder.counts).toEqual({ sent: 3 });
    expect(reminder.next_run_at).toBe("2026-12-09T12:00:00Z");
    expect(reminder.editor).toBe("/clans/%23P0Y/war-reminders");
  });
  it("excludes FWA settings reads for other callers and hides omitted admin fields", () => {
    expect(
      availableLogTypes({ ...context, canViewWarPlans: false }).map(
        (type) => type.id,
      ),
    ).not.toContain("fwa-war-plans");
    const fwa = logTypes.find((type) => type.id === "fwa-war-plans")!;
    expect(fwa.load({ fields: [] }, context)).toEqual([]);
    expect(
      fwa.load({ fields: [{ key: "auto_post", value: true }] }, context)[0]
        .stateLabel,
    ).toBe("Auto-post on for all FWA clans");
  });
  it("keeps a delivery failure before destination problems and derives channel causes", () => {
    expect(logProblem(row, [], false)).toBeNull();
    expect(logProblem({ ...row, channelId: null }, [], true)?.cause).toBe(
      "no-channel",
    );
    expect(logProblem(row, [], true)?.cause).toBe("channel-unavailable");
    expect(
      logProblem(
        {
          ...row,
          health: {
            category: "attention",
            label: "Unconfirmed",
            detail: "Check the channel.",
          },
        },
        [],
        true,
      )?.label,
    ).toBe("Unconfirmed");
  });
  it("accepts a fixture-only type and group without adding any page-specific branch", () => {
    const extra = {
      id: "fixture",
      name: "Fixture",
      group: "Fixture group",
      endpoint: "/fixture",
      applies: () => true,
      load: () => [{ ...row, group: "Fixture group" }],
    };
    const types = availableLogTypes(context, [...logTypes, extra]);
    expect(types.at(-1)?.load({}, context)).toEqual([
      { ...row, group: "Fixture group" },
    ]);
    expect(logGroups(extra.load())).toEqual([
      { name: "Fixture group", rows: [{ ...row, group: "Fixture group" }] },
    ]);
  });
  it("round-trips both Logs destinations", () => {
    for (const path of ["/clans/logs", "/clans/%23P0Y/logs"])
      expect(clanPath(clanRoute(path)!)).toBe(path);
  });
});

it.each([
  ["preparation", []],
  ["inWar", [{ state: "failed" }]],
  ["ended", [{ state: "sent", message_id: "123456789012345678" }]],
  ["final", [{ state: "sent", message_id: "123456789012345678" }]],
])(
  "does not label war feed board creation as a post for %s state",
  (status, parts) => {
    const feed = logTypes.find((type) => type.id === "war-feed")!;
    const result = feed.load(
      {
        clans: [
          {
            clan,
            settings: { enabled: true, channel_id: row.channelId },
            health: { category: "tracking", label: "Tracking", detail: "" },
            last_delivery: { at: "2026-12-08T12:00:00Z", status, parts },
          },
        ],
      },
      context,
    )[0];
    expect(result.postedAt).toBeNull();
  },
);

it.each(["sent", "failed", "skipped", "sending", "uncertain"])(
  "accepts only a sent reminder as Last posted, with %s delivery",
  (status) => {
    const reminder = logTypes.find((type) => type.id === "war-reminders")!;
    const at = "2026-12-08T12:00:00Z";
    const result = reminder.load(
      {
        clans: [
          {
            clan,
            settings: {
              enabled: true,
              channel_id: row.channelId,
              minutes: [60],
              war_started: true,
            },
            health: { category: "tracking", label: "Tracking", detail: "" },
            last_delivery: { at, status },
          },
        ],
      },
      context,
    )[0];
    expect(result.postedAt).toBe(status === "sent" ? at : null);
  },
);

it("keeps the explicit successful TH alert delivery timestamp", () => {
  const upgrades = logTypes.find((type) => type.id === "th-upgrades")!;
  const sentAt = "2026-12-08T12:00:00Z";
  expect(
    upgrades.load(
      {
        clans: [
          {
            tag: clan.tag,
            name: clan.name,
            type: clan.type,
            chat_channel_id: row.channelId,
            last_alert: { state: "sent", sent_at: sentAt },
          },
        ],
      },
      context,
    )[0].postedAt,
  ).toBe(sentAt);
});
