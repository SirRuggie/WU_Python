/* Real browser rectangles, including every enabled destination in each pool. */
const assert = require("node:assert/strict");

function intersects(a, b) {
  return (
    Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
    Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5
  );
}

function assertSavingRowGeometry(records, enabledRows = []) {
  const catalogs = new Map();
  const seen = new Map();
  const longNames = new Set();
  const outsideExamples = new Set();
  for (const record of records) {
    const {
      width,
      pool,
      kind,
      rowKey,
      enabledRowKeys: suppliedCatalog,
      before,
      during,
      statusRect,
      textRects,
      pillRects,
      clanName,
      nameRect,
    } = record;
    assert([360, 1440].includes(width), `Unexpected width ${width}`);
    assert(["main", "lazy"].includes(pool), `Missing pool at ${width}`);
    assert(["clan", "unassign"].includes(kind), "Missing destination kind");
    const enabledRowKeys =
      suppliedCatalog ||
      enabledRows.find((entry) => entry.width === width && entry.pool === pool)
        ?.keys;
    const group = `${width}:${pool}`;
    const key = `${group}:${rowKey}`;
    assert(
      Array.isArray(enabledRowKeys) && enabledRowKeys.length,
      `Missing enabled-row catalog ${group}`,
    );
    const catalog = [...enabledRowKeys].sort();
    assert.equal(
      new Set(catalog).size,
      catalog.length,
      `Duplicate catalog entry ${group}`,
    );
    if (catalogs.has(group)) assert.deepEqual(catalogs.get(group), catalog);
    else catalogs.set(group, catalog);
    if (!seen.has(group)) seen.set(group, new Set());
    assert(!seen.get(group).has(rowKey), `Duplicate row ${key}`);
    assert(catalog.includes(rowKey), `Unexpected row ${key}`);
    seen.get(group).add(rowKey);
    assert(
      before && during && before.height > 0 && before.width > 0,
      `Missing row rectangles ${key}`,
    );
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
    assert(
      statusRect &&
        statusRect.right > statusRect.left &&
        statusRect.bottom > statusRect.top,
      `Empty status ${key}`,
    );
    const rowLeft = during.left ?? during.x;
    const rowTop = during.top ?? during.y;
    assert(
      Number.isFinite(rowLeft) && Number.isFinite(rowTop),
      `Missing row position ${key}`,
    );
    assert(
      statusRect.left >= rowLeft && statusRect.right <= rowLeft + during.width,
      `${key}: status leaves row`,
    );
    assert(
      statusRect.top >= rowTop && statusRect.bottom <= rowTop + during.height,
      `${key}: status leaves row`,
    );
    assert(
      Array.isArray(textRects) && Array.isArray(pillRects),
      `Missing visible-text/pill rectangles ${key}`,
    );
    for (const rect of [...textRects, ...pillRects]) {
      assert(
        !intersects(statusRect, rect),
        `${key}: saving covers ${rect.text || "pill"}`,
      );
    }
    if (kind === "clan") {
      assert(
        nameRect.left >= rowLeft && nameRect.right <= rowLeft + during.width,
        `${key}: clan name leaves row`,
      );
      assert(clanName && nameRect, `Missing clan name measurement ${key}`);
      assert(
        !intersects(statusRect, nameRect),
        `${key}: saving covers clan name`,
      );
      assert(
        (record.nameFullyVisible ??
          record.nameScrollWidth <= record.nameClientWidth) === true,
        `${key}: clan name is clipped`,
      );
      if (clanName.length === 15) longNames.add(width);
    }
    if (
      textRects.some((r) => r.text.includes("Current total")) &&
      [...textRects, ...pillRects].some((r) =>
        r.text?.includes("Outside weight range"),
      )
    ) {
      outsideExamples.add(width);
    }
  }
  for (const width of [360, 1440]) {
    for (const pool of ["main", "lazy"]) {
      const group = `${width}:${pool}`;
      assert(catalogs.has(group), `Missing pool ${group}`);
      assert.deepEqual(
        [...seen.get(group)].sort(),
        catalogs.get(group),
        `Missing enabled row ${group}`,
      );
    }
    assert(
      longNames.has(width),
      `Missing visible 15-character clan name at ${width}`,
    );
  }
  assert(
    outsideExamples.has(360),
    "Missing mobile Current total / Outside weight range example",
  );
}
module.exports = { assertSavingRowGeometry };
