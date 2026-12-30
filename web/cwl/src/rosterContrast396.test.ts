import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
const source = (name: string) => readFileSync(`src/${name}`, "utf8");
const token = (css: string, name: string) =>
  css.match(new RegExp(`${name}:\\s*(#[0-9a-f]{6})`, "i"))![1];
const luminance = (hex: string) =>
  hex
    .slice(1)
    .match(/../g)!
    .map((x) => parseInt(x, 16) / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
    .reduce((sum, x, i) => sum + x * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a: string, b: string) =>
  (Math.max(luminance(a), luminance(b)) + 0.05) /
  (Math.min(luminance(a), luminance(b)) + 0.05);
it("396F elsewhere pin and text meet contrast on the actual green card token", () => {
  const global = source("tokens.css"),
    roster = source("rosterUi/tokens.css");
  const bg = token(global, "--wu-success-surface");
  const icon = token(roster, "--roster-card-text-danger"),
    text = token(global, "--wu-text");
  expect(source("PlayerCard.css")).toMatch(
    /\.player-location-pin\s*\{\s*color: var\(--roster-card-text-danger\)/,
  );
  expect(contrast(icon, bg)).toBeGreaterThanOrEqual(3);
  expect(contrast(text, bg)).toBeGreaterThanOrEqual(4.5);
});
