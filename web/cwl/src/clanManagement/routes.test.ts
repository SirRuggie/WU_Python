import { describe, expect, it } from "vitest";
import {
  clanLogsPath,
  clanLogsOriginLabel,
  clanLogsOriginScroll,
  parseClanLogsState,
  validClanLogsOrigin,
} from "./routes";
describe("Clan logs origin", () => {
  it.each([
    "https://evil.example/clans/logs",
    "//evil.example/clans/logs",
    "/clans/logs-evil",
    "/clans/logs/../other",
    "/clans/logs#external",
    "/clans/logs?q=%ZZ",
    "/clans/%6cogs?type=war-feed",
  ])("rejects malformed or out-of-scope %s", (value) => {
    expect(validClanLogsOrigin(value)).toBeUndefined();
  });
  it("normalizes only known list state and bounded scroll", () => {
    const origin = validClanLogsOrigin(
      "/clans/logs?type=war-feed&status=off&q=Golden&category=FWA&scroll=42&next=https://evil.example",
    );
    expect(origin).toBe(
      "/clans/logs?type=war-feed&status=off&q=Golden&category=FWA&scroll=42",
    );
    expect(clanLogsOriginLabel(origin)).toBe("War feed");
    expect(clanLogsOriginScroll(origin)).toBe(42);
    expect(
      clanLogsPath(
        parseClanLogsState("?reminder-status=enabled&q=Golden", "upgrades"),
      ),
    ).toBe("/clans/logs?type=th-upgrades&status=enabled&q=Golden");
  });
  it("falls back safely for invalid filter values", () => {
    expect(clanLogsPath(parseClanLogsState("?type=evil&status=evil"))).toBe(
      "/clans/logs?type=war-reminders",
    );
    expect(clanLogsOriginScroll("/clans/logs?scroll=-1")).toBe(0);
  });
});

import {
  clanDirectoryPath,
  clanPath,
  parseClanDirectoryState,
  validClanOrigin,
  clanOriginScroll,
} from "./routes";
it("round trips directory filters and safe editor origins", () => {
  const state = parseClanDirectoryState("?q=Golden&category=FWA");
  expect(clanDirectoryPath(state)).toBe("/clans?q=Golden&category=FWA");
  const from = validClanOrigin(
    "/clans?q=Golden&category=FWA&scroll=123&next=evil",
  );
  expect(from).toBe("/clans?q=Golden&category=FWA&scroll=123");
  expect(clanOriginScroll(from)).toBe(123);
  expect(
    clanPath({ tab: "clans", tag: "#ABC", section: "Details", from }),
  ).toBe("/clans/%23ABC?from=" + encodeURIComponent(from!));
});
it.each([
  "https://evil.example/clans",
  "//evil.example/clans",
  "/other",
  "/clans?q=%ZZ",
  "/clans#bad",
  "/clans/a",
  "/clans\\evil",
])("rejects invalid directory origin %s", (value) => {
  expect(validClanOrigin(value)).toBeUndefined();
});

it("round trips the Strike notices log and editor routes", () => {
  expect(
    clanLogsPath(parseClanLogsState("?type=strike-notices&status=attention")),
  ).toBe("/clans/logs?type=strike-notices&status=attention");
  expect(clanLogsOriginLabel("/clans/logs?type=strike-notices")).toBe(
    "Strike notices",
  );
  expect(
    clanPath({ tab: "clans", tag: "#ABC", section: "Strike notices" }),
  ).toBe("/clans/%23ABC/strike-notices");
});

import { clanRoute, clanTab, clanSectionSlug } from "./routes";
it.each([
  ["details", "Details", "Setup"],
  ["artwork", "Artwork", "Setup"],
  ["roles", "Roles", "Discord"],
  ["channels", "Channels", "Discord"],
  ["war-reminders", "War reminders", "Alerts"],
  ["war-feed", "War feed", "Alerts"],
  ["strike-notices", "Strike notices", "Alerts"],
  ["th-upgrades", "TH upgrades", "Alerts"],
  ["logs", "Logs", "Logs"],
] as const)(
  "keeps the old %s URL on its correct grouped tab",
  (slug, section, tab) => {
    const route = clanRoute("/clans/%23ABC/" + slug)!;
    expect(route.section).toBe(section);
    expect(clanTab(route.section!)).toBe(tab);
    expect(clanSectionSlug(route.section!)).toBe(slug);
    expect(clanPath(route)).toBe(
      slug === "details" ? "/clans/%23ABC" : "/clans/%23ABC/" + slug,
    );
  },
);
it.each(["Setup", "Discord", "Alerts", "Logs"] as const)(
  "round trips the new %s tab",
  (section) => {
    const route = { tab: "clans" as const, tag: "#ABC", section };
    const url = clanPath(route);
    expect(clanRoute(url)).toEqual(route);
  },
);
