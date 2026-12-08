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
