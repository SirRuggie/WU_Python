import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const style = readFileSync(new URL("./style.css", import.meta.url), "utf8");

it("uses gold selection with ink glyphs and gold field carets", () => {
  const selection = style.match(/::selection\s*\{([^}]+)\}/)?.[1];
  expect(selection).toBeDefined();
  expect(selection).toMatch(/background-color:\s*var\(--wu-accent\);/);
  expect(selection).toMatch(/(?:^|;)\s*color:\s*var\(--wu-accent-ink\);/);
  expect(selection).toMatch(
    /-webkit-text-fill-color:\s*var\(--wu-accent-ink\);/,
  );
  expect(style).toMatch(
    /input,\s*textarea\s*\{\s*caret-color:\s*var\(--wu-accent\);\s*\}/,
  );
});
