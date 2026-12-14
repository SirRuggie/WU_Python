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
  it("excludes FWA plan reads for other callers and reads the projected per-clan state", () => {
    expect(
      availableLogTypes({ ...context, canViewWarPlans: false }).map(
        (type) => type.id,
      ),
    ).not.toContain("fwa-war-plans");
    const fwa = logTypes.find((type) => type.id === "fwa-war-plans")!;
    expect(fwa.load({ clans: [] }, context)).toEqual([]);
    expect(
      fwa.load(
        { auto_post: true, clans: [{ ...clan, state: "idle" }] },
        context,
      )[0],
    ).not.toHaveProperty("stateLabel");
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
  it("canonicalizes the family Logs destination and preserves the clan route", () => {
    expect(clanPath(clanRoute("/clans/logs")!)).toBe(
      "/clans/logs?type=war-reminders",
    );
    expect(clanPath(clanRoute("/clans/%23P0Y/logs")!)).toBe(
      "/clans/%23P0Y/logs",
    );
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

it.each(["sent", "claimed", "failed", "idle", null])(
  "maps real per-clan FWA %s state without inventing a post",
  (state) => {
    const type = logTypes.find((type) => type.id === "fwa-war-plans")!;
    const sentAt = "2026-12-08T12:00:00Z";
    const result = type.load(
      {
        auto_post: true,
        clans: [{ ...clan, state, channel_id: row.channelId, sent_at: sentAt }],
      },
      context,
    )[0];
    expect(result.postedAt).toBe(state === "sent" ? sentAt : null);
    expect(result.channelId).toBe(row.channelId);
    if (state === "failed")
      expect(logProblem(result, [], true)?.label).toBe("War plan failed");
    if (state === null)
      expect(result.health?.label).toBe("Summary unavailable");
  },
);
it("keeps omitted FWA auto-post state explicit, filters foreign clans, and suppresses unavailable timestamps", () => {
  const type = logTypes.find((type) => type.id === "fwa-war-plans")!;
  const result = type.load(
    {
      unavailable: [clan.tag],
      clans: [
        { ...clan, state: "sent", sent_at: "2026-12-08T12:00:00Z" },
        { ...clan, tag: "#OUTSIDE" },
      ],
    },
    context,
  );
  expect(result).toHaveLength(1);
  expect(result[0].enabledKnown).toBe(false);
  expect(result[0].postedAt).toBeNull();
  expect(result[0]).not.toHaveProperty("stateLabel");
});
it("uses bounded failed reminder counts as a distinct attention cause while preserving missing-channel priority", () => {
  const failure = {
    ...row,
    id: "war-reminders",
    counts: { sent: 8, skipped: 2, failed: 1, uncertain: 0 },
  };
  expect(
    logProblem(failure, [{ id: row.channelId!, name: "war", type: 0 }], true)
      ?.cause,
  ).toBe("delivery-failed");
  expect(logProblem({ ...failure, channelId: null }, [], true)?.cause).toBe(
    "no-channel",
  );
  expect(logProblem({ ...failure, enabled: false }, [], true)).toBeNull();
  expect(
    logProblem(
      { ...failure, counts: { sent: 0, skipped: 0, failed: -1 } },
      [],
      false,
    ),
  ).toBeNull();
});

it("marks FWA sent times as estimates and preserves failed state while auto-post is off", () => {
  const type = logTypes.find((type) => type.id === "fwa-war-plans")!;
  const sent = type.load(
    {
      auto_post: true,
      clans: [
        {
          ...clan,
          state: "sent",
          channel_id: row.channelId,
          sent_at: "2026-12-08T12:00:00Z",
        },
      ],
    },
    context,
  )[0];
  expect(sent.postedAtEstimated).toBe(true);
  const failed = type.load(
    {
      auto_post: false,
      clans: [
        {
          ...clan,
          state: "failed",
          channel_id: row.channelId,
          settings: { enabled: false },
          revision: "one",
        },
      ],
    },
    context,
  )[0];
  expect(failed.enabled).toBe(false);
  expect(failed.health?.label).toBe("War plan failed");
  expect(logProblem(failed, [], true)?.cause).toBe("fwa-plan-failed");
  const reminder = logTypes[0].load(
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
          last_delivery: { at: "2026-12-08T12:00:00Z", status: "sent" },
        },
      ],
    },
    context,
  )[0];
  expect(reminder.postedAtEstimated).toBeUndefined();
});

it("keeps strike notice issues visible while off and preserves actual Last posted", () => {
  const notices = logTypes.find((type) => type.id === "strike-notices")!;
  expect(notices.applies({ ...clan, type: "Main" })).toBe(true);
  const result = notices.load(
    {
      clans: [
        {
          clan,
          settings: { enabled: false, channel_id: row.channelId },
          revision: "one",
          health: {
            category: "attention",
            label: "Needs review",
            detail: "Check the channel.",
          },
          last_posted_at: "2026-12-14T12:00:00Z",
          last_delivery: { status: "uncertain", at: "2026-12-13T12:00:00Z" },
        },
      ],
    },
    context,
  )[0];
  expect(result.editor).toBe("/clans/%23P0Y/strike-notices");
  expect(result.postedAt).toBe("2026-12-14T12:00:00Z");
  expect(logProblem(result, [], false)?.label).toBe("Needs review");
});
