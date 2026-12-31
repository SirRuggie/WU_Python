/* Browser fixture contract: feed actual Playwright bounding boxes before/during
 * held saves. The runner must collect both rows at both required viewports. */
const assert = require("node:assert/strict");
function assertSavingRowGeometry(records) {
  const expected = new Set([
    "360:clan",
    "360:unassign",
    "1440:clan",
    "1440:unassign",
  ]);
  for (const { width, kind, before, during } of records) {
    const key = `${width}:${kind}`;
    assert(
      expected.delete(key),
      `Unexpected or duplicate geometry case: ${key}`,
    );
    assert(before && during, `Missing real browser bounding box: ${key}`);
    assert(before.height > 0 && before.width > 0, `Empty row: ${key}`);
    assert.equal(
      during.height,
      before.height,
      `${key}: saving changed row height`,
    );
    assert.equal(
      during.width,
      before.width,
      `${key}: saving changed row width`,
    );
  }
  assert.equal(
    expected.size,
    0,
    `Missing geometry cases: ${[...expected].join(", ")}`,
  );
}
module.exports = { assertSavingRowGeometry };
