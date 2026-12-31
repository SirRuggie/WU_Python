/* Synthetic contract regression tests. Browser rectangles are checked separately. */
import { it as test } from "vitest";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { assertSavingRowGeometry } = require("./roster-saving403-geometry.cjs");
function fixture() {
  const records = [];
  const catalog = [];
  for (const width of [360, 1440]) {
    for (const pool of ["main", "lazy"]) {
      catalog.push({ width, pool, keys: ["clan", "unassign"] });
      for (const kind of ["clan", "unassign"]) {
        records.push({
          width,
          pool,
          kind,
          rowKey: kind,
          before: { width: 300, height: 80, x: 0, y: 0 },
          during: { width: 300, height: 80, x: 0, y: 0 },
          statusRect: { left: 200, right: 280, top: 0, bottom: 18 },
          textRects: [
            {
              text: "Current total 100k",
              left: 0,
              right: 150,
              top: 25,
              bottom: 40,
            },
          ],
          pillRects: [
            {
              text: "Outside weight range",
              left: 0,
              right: 150,
              top: 45,
              bottom: 60,
            },
          ],
          clanName: "Warriors Unite!",
          nameRect: { left: 0, right: 130, top: 0, bottom: 18 },
          nameFullyVisible: true,
        });
      }
    }
  }
  return { records, catalog };
}
test("complete catalogs pass without scope errors", () => {
  const { records, catalog } = fixture();
  assertSavingRowGeometry(records, catalog);
});
test("missing pools and enabled rows fail", () => {
  assert.throws(() => assertSavingRowGeometry([]), /Missing pool/);
  const { records, catalog } = fixture();
  records.pop();
  assert.throws(
    () => assertSavingRowGeometry(records, catalog),
    /Missing enabled row/,
  );
});
test("visible text overlap fails", () => {
  const { records, catalog } = fixture();
  records[0].textRects[0] = {
    text: "Current total",
    left: 210,
    right: 280,
    top: 0,
    bottom: 18,
  };
  assert.throws(
    () => assertSavingRowGeometry(records, catalog),
    /saving covers/,
  );
});
