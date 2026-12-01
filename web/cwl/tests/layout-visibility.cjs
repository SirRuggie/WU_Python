const fs = require("node:fs");
const path = require("node:path");

async function checkRowsReachable(
  page,
  {
    selector,
    width,
    label,
    output,
    identityAttribute = "",
    ignoreTextSelector = '.sr-only, [aria-hidden="true"]',
  },
) {
  const rows = page.locator(selector);
  const identities = () =>
    identityAttribute
      ? rows.evaluateAll(
          (elements, attribute) =>
            elements.map((element) => element.getAttribute(attribute)),
          identityAttribute,
        )
      : rows.allTextContents();
  const identity = await identities();
  if (
    identityAttribute &&
    (identity.some((value) => !value) ||
      new Set(identity).size !== identity.length)
  )
    throw Error("Row identities are missing or duplicated");
  if (!identity.length) throw Error("Row fixture has no rows");
  const saved = await rows.first().evaluateHandle((row) => {
    const positions = new Map();
    for (let node = row; node; node = node.parentElement)
      positions.set(node, [node.scrollLeft, node.scrollTop]);
    positions.set(document.scrollingElement, [scrollX, scrollY]);
    return positions;
  });
  const observations = [];
  try {
    for (let index = 0; index < identity.length; index++) {
      const row = rows.nth(index);
      await row.evaluate(async (element) => {
        element.scrollIntoView({
          behavior: "instant",
          block: "center",
          inline: "nearest",
        });
        await Promise.all(
          element
            .getAnimations({ subtree: true })
            .filter(
              (animation) =>
                animation.effect?.getTiming().iterations !== Infinity,
            )
            .map((animation) => animation.finished.catch(() => {})),
        );
        let previous = "",
          stable = 0;
        for (let frame = 0; frame < 120 && stable < 3; frame++) {
          await new Promise(requestAnimationFrame);
          const box = element.getBoundingClientRect();
          const current = JSON.stringify([
            box.x,
            box.y,
            box.width,
            box.height,
            scrollX,
            scrollY,
          ]);
          stable = current === previous ? stable + 1 : 0;
          previous = current;
        }
        if (stable < 3) throw Error("Row scroll did not settle");
      });
      const report = await row.evaluate(
        (element, { selector, ignoreTextSelector }) => {
          const rect = element.getBoundingClientRect();
          const viewport = visualViewport;
          const bounds = {
            left: viewport?.offsetLeft || 0,
            top: viewport?.offsetTop || 0,
            right:
              (viewport?.offsetLeft || 0) + (viewport?.width || innerWidth),
            bottom:
              (viewport?.offsetTop || 0) + (viewport?.height || innerHeight),
          };
          const issues = [];
          const overlaps = (a, b) =>
            Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
            Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5;
          const visible = (node) => {
            for (
              let ancestor = node;
              ancestor;
              ancestor = ancestor.parentElement
            ) {
              const style = getComputedStyle(ancestor);
              if (
                style.display === "none" ||
                style.visibility !== "visible" ||
                Number(style.opacity) === 0
              )
                return false;
            }
            return true;
          };
          if (!visible(element) || rect.width <= 0 || rect.height <= 0)
            issues.push("hidden or zero-size row");
          if (
            rect.left < bounds.left - 0.5 ||
            rect.right > bounds.right + 0.5 ||
            rect.top < bounds.top - 0.5 ||
            rect.bottom > bounds.bottom + 0.5
          )
            issues.push("row outside visual viewport");
          for (let node = element; node; node = node.parentElement) {
            const style = getComputedStyle(node);
            if (style.clipPath !== "none" || style.clip !== "auto")
              issues.push("row or ancestor clip path");
            if (node === element) continue;
            const box = node.getBoundingClientRect();
            const clip = {
              left: box.left + node.clientLeft,
              top: box.top + node.clientTop,
              right: box.left + node.clientLeft + node.clientWidth,
              bottom: box.top + node.clientTop + node.clientHeight,
            };
            if (
              /(hidden|clip|auto|scroll)/.test(style.overflowX) &&
              (rect.left < clip.left - 0.5 || rect.right > clip.right + 0.5)
            )
              issues.push("ancestor horizontal clipping");
            if (
              /(hidden|clip|auto|scroll)/.test(style.overflowY) &&
              (rect.top < clip.top - 0.5 || rect.bottom > clip.bottom + 0.5)
            )
              issues.push("ancestor vertical clipping");
          }
          for (const other of document.querySelectorAll(selector))
            if (
              other !== element &&
              visible(other) &&
              overlaps(rect, other.getBoundingClientRect())
            )
              issues.push("rows overlap");
          // Preserve deliberate horizontal ellipsis, but reject vertically cut history text.
          const textNodes = document.createTreeWalker(
            element,
            NodeFilter.SHOW_TEXT,
          );
          for (
            let text = textNodes.nextNode();
            text;
            text = textNodes.nextNode()
          ) {
            if (
              !text.textContent.trim() ||
              !visible(text.parentElement) ||
              (ignoreTextSelector &&
                text.parentElement.closest(ignoreTextSelector))
            )
              continue;
            const range = document.createRange();
            range.selectNodeContents(text);
            for (const line of range.getClientRects()) {
              for (
                let parent = text.parentElement;
                parent;
                parent = parent.parentElement
              ) {
                const style = getComputedStyle(parent);
                if (/(hidden|clip|auto|scroll)/.test(style.overflowY)) {
                  const box = parent.getBoundingClientRect();
                  const top = box.top + parent.clientTop;
                  const bottom = top + parent.clientHeight;
                  if (line.top < top - 0.5 || line.bottom > bottom + 0.5)
                    issues.push("row text vertically clipped");
                }
                if (parent === element) break;
              }
            }
          }
          const overlays = [];
          for (const layer of document.querySelectorAll("body *")) {
            if (
              layer.contains(element) ||
              element.contains(layer) ||
              !visible(layer)
            )
              continue;
            const style = getComputedStyle(layer);
            if (
              !["fixed", "sticky"].includes(style.position) ||
              !overlaps(rect, layer.getBoundingClientRect())
            )
              continue;
            const background =
              style.backgroundColor.match(/[\d.]+/g)?.map(Number) || [];
            let painted =
              background.length === 3 ||
              background[3] > 0 ||
              style.backgroundImage !== "none";
            if (!painted) {
              const walker = document.createTreeWalker(
                layer,
                NodeFilter.SHOW_TEXT,
              );
              for (
                let node = walker.nextNode();
                node;
                node = walker.nextNode()
              ) {
                if (!node.textContent.trim() || !visible(node.parentElement))
                  continue;
                const range = document.createRange();
                range.selectNodeContents(node);
                if (
                  [...range.getClientRects()].some((box) => overlaps(rect, box))
                ) {
                  painted = true;
                  break;
                }
              }
            }
            if (painted) overlays.push(layer.className || layer.tagName);
          }
          if (overlays.length)
            issues.push("fixed/sticky overlay: " + overlays.join(","));
          // Sample the painted edge midpoints, not intentionally rounded list corners.
          const middleX = (rect.left + rect.right) / 2;
          const middleY = (rect.top + rect.bottom) / 2;
          const occluded = [];
          for (const [x, y] of [
            [middleX, rect.top + 1],
            [middleX, rect.bottom - 1],
            [rect.left + 1, middleY],
            [rect.right - 1, middleY],
            [middleX, middleY],
          ]) {
            const hit = document.elementFromPoint(x, y);
            if (!hit || !element.contains(hit))
              occluded.push({ x, y, hit: hit?.tagName });
          }
          if (occluded.length)
            issues.push("row hit area occluded: " + JSON.stringify(occluded));
          return {
            text: element.textContent.trim(),
            rect: rect.toJSON(),
            viewport: bounds,
            issues,
          };
        },
        { selector, ignoreTextSelector },
      );
      observations.push({ index, ...report });
      if (report.issues.length) {
        await page.screenshot({
          path: path.join(output, `${width}-${label}-scroll-failure.png`),
        });
        throw Error(
          "Row cannot scroll fully clear: " +
            JSON.stringify({ index, ...report }),
        );
      }
      if (index === 0 || index === identity.length - 1)
        await page.screenshot({
          path: path.join(output, `${width}-${label}-row-${index + 1}.png`),
        });
    }
    const after = await identities();
    if (JSON.stringify(after) !== JSON.stringify(identity))
      throw Error("Row identities changed during scroll check");
  } finally {
    fs.writeFileSync(
      path.join(output, `${width}-${label}-scroll.json`),
      JSON.stringify({ identity, observations }, null, 2),
    );
    await saved.evaluate(async (positions) => {
      for (const [node, [left, top]] of positions)
        node.scrollTo({ left, top, behavior: "instant" });
      await new Promise(requestAnimationFrame);
      await new Promise(requestAnimationFrame);
    });
    await saved.dispose();
  }
}

module.exports = { checkRowsReachable };
