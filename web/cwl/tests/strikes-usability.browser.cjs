/* Own browser-only StrikesPreview transport; no production or live writes. */
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const origin = `http://127.0.0.1:${Number(process.argv[2])}`;
const output =
  process.env.WU_STRIKES_LAYOUT_OUTPUT || "/tmp/wu-strikes-usability";
fs.mkdirSync(output, { recursive: true });
// Phones list accounts as cards; wider layouts keep the table rows.
const ENTRY = ".strike-activity-entry, .strike-activity-card";
const { checkRowsReachable } = require("./layout-visibility.cjs");
// Phones list the views in a select; wider layouts keep the pill tabs.
async function chooseView(page, label) {
  const select = page.getByLabel("View", { exact: true });
  if (await select.count()) {
    const value = await select.evaluate(
      (node, wanted) =>
        [...node.options].find((option) =>
          option.textContent.startsWith(wanted),
        ).value,
      label,
    );
    await select.selectOption(value);
  } else {
    await page.getByRole("button", { name: new RegExp(`^${label} `) }).click();
  }
  await page.locator("[data-strike-player]").first().waitFor();
}
async function activeView(page) {
  const select = page.getByLabel("View", { exact: true });
  if (await select.count())
    return select.evaluate((node) => node.selectedOptions[0].textContent);
  return page
    .locator('.strike-activity-tabs button[aria-pressed="true"]')
    .textContent();
}
async function findSlotsPanel(page, width, count) {
  await chooseView(page, "Replacements");
  await page.locator("[data-strike-player]").first().waitFor();
  // Since 241, Find slots is an inline, debounced read-only search. The old
  // component-only test's opener, modal and submit button no longer exist.
  const panel = page.locator(".strike-find-slots");
  const weights = panel.locator('[name="recruit-weights"]');
  await weights.waitFor();
  await page.evaluate(() => {
    const original = window.fetch;
    window.findSlotsFixtureRequests = [];
    window.fetch = (...args) => {
      window.findSlotsFixtureRequests.push({
        url: String(args[0]),
        method: args[1]?.method || "GET",
      });
      return original(...args);
    };
  });
  const measure = () =>
    page.evaluate(
      (ENTRY) => ({
        firstAccountTop: document.querySelector(ENTRY).getBoundingClientRect()
          .top,
        inlinePanelHeight: document
          .querySelector(".strike-find-slots")
          .getBoundingClientRect().height,
        topbarHeight:
          document.querySelector(".topbar")?.getBoundingClientRect().height ||
          0,
        requests: window.findSlotsFixtureRequests.slice(),
      }),
      ENTRY,
    );
  const initial = await measure();
  assert.equal(
    await page.getByRole("button", { name: "Find slots", exact: true }).count(),
    0,
  );
  assert.equal(await panel.locator("button.primary, dialog").count(), 0);
  assert.equal(
    initial.requests.length,
    0,
    "Empty inline search never searches",
  );
  await weights.fill("143, 173, 150");
  await page.locator(".strike-slot-group").first().waitFor();
  const results = await page.locator(".strike-slot-group").allTextContents();
  const searchedUrl = page.url();
  const searched = await measure();
  assert.equal(
    searched.requests.filter((request) =>
      request.url.includes("/strikes/replacements"),
    ).length,
    1,
  );
  assert(searched.requests.every((request) => request.method === "GET"));
  await page.screenshot({
    path: path.join(output, `${width}-${count}-slots-inline-results.png`),
  });
  // Filters remain a separate modal. Opening/closing must not rerun the slot
  // search, change its URL or lose its already displayed results.
  await page.getByRole("button", { name: "Filters", exact: true }).click();
  await page.getByRole("dialog").waitFor();
  assert.equal(
    await page
      .getByRole("dialog")
      .getByRole("searchbox", { name: "Find clan" })
      .count(),
    0,
  );
  const filtersContentHeight = await page
    .locator("dialog .strike-activity-more")
    .evaluate((node) => node.scrollHeight);
  await page.getByRole("button", { name: "Close panel", exact: true }).click();
  await page.waitForFunction(() => !document.querySelector("dialog[open]"));
  assert.equal(await weights.inputValue(), "143, 173, 150");
  assert.deepEqual(
    await page.locator(".strike-slot-group").allTextContents(),
    results,
  );
  assert.deepEqual((await measure()).requests, searched.requests);
  assert.equal(page.url(), searchedUrl);
  const row = page.locator(ENTRY).first();
  await row.evaluate((node) =>
    node.scrollIntoView({ block: "center", behavior: "instant" }),
  );
  const reachable = await row.evaluate((node) => {
    const r = node.getBoundingClientRect();
    const points = [
      [r.left + 8, r.top + 8],
      [r.right - 8, r.top + 8],
      [r.left + 8, r.bottom - 8],
      [r.right - 8, r.bottom - 8],
    ];
    return {
      top: r.top,
      bottom: r.bottom,
      left: r.left,
      right: r.right,
      viewport: innerHeight,
      scrollWidth: document.documentElement.scrollWidth,
      uncovered: points.every(([x, y]) =>
        ((hit) => hit === node || node.contains(hit))(
          document.elementFromPoint(x, y),
        ),
      ),
    };
  });
  await page.screenshot({
    path: path.join(output, `${width}-${count}-slots-first-row-reachable.png`),
  });
  assert(
    reachable.top >= 0 &&
      reachable.bottom <= reachable.viewport &&
      reachable.left >= 0 &&
      reachable.right <= width &&
      reachable.scrollWidth <= width &&
      reachable.uncovered,
    JSON.stringify(reachable),
  );
  const record = { width, count, ...initial, filtersContentHeight, reachable };
  if (width === 360) {
    assert(filtersContentHeight > 0, JSON.stringify(record));
    // Preserve the old activity density limit; exclude measured App topbar
    // and inline search occupancy that were absent from the original fixture.
    assert(
      initial.firstAccountTop -
        initial.topbarHeight -
        initial.inlinePanelHeight <=
        450,
      JSON.stringify(record),
    );
  }
  return record;
}
(async () => {
  const browser = await chromium.launch({
    executablePath: "/usr/bin/google-chrome",
    args: ["--no-sandbox"],
  });
  const evidence = [];
  const disclosureEvidence = [];
  try {
    for (const width of [320, 360, 390, 1440])
      for (const count of [26, 65, 125, 560]) {
        const context = await browser.newContext({
          viewport: { width, height: width === 1440 ? 1000 : 800 },
          permissions: ["clipboard-read", "clipboard-write"],
        });
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", (error) => errors.push(error.message));
        await page.route("**/*", (route) =>
          new URL(route.request().url()).origin === origin
            ? route.continue()
            : route.abort(),
        );
        await page.goto(`${origin}/strikes?count=${count}`);
        await page.locator("[data-strike-player]").first().waitFor();
        assert.match(await activeView(page), /^Not attacking/);
        assert(
          await page
            .locator(".strike-activity-rule")
            .filter({ hasText: "3+ wars without attacking" })
            .count(),
        );
        if (count === 560 && [360, 1440].includes(width))
          await page.screenshot({
            path: path.join(output, `${width}-not-attacking.png`),
          });
        await chooseView(page, "All");
        assert.equal(await page.locator("[data-strike-player]").count(), 25);
        const metrics = await page.evaluate(
          (ENTRY) => ({
            width: innerWidth,
            scrollWidth: document.documentElement.scrollWidth,
            // The old component fixture had no App topbar. Keep the existing
            // activity-content density limits, excluding only its measured occupancy.
            shellTopbarHeight:
              document.querySelector(".topbar")?.getBoundingClientRect()
                .height || 0,
            firstRowBottom: document
              .querySelector(ENTRY)
              .getBoundingClientRect().bottom,
            toolbar: document
              .querySelector(".strike-activity-toolbar")
              .getBoundingClientRect().height,
            firstRowTop: document.querySelector(ENTRY).getBoundingClientRect()
              .top,
            row: document.querySelector(ENTRY).getBoundingClientRect().height,
            rowsInViewport: [...document.querySelectorAll(ENTRY)].filter(
              (row) => {
                const r = row.getBoundingClientRect();
                return r.top >= 0 && r.bottom <= innerHeight;
              },
            ).length,
            childrenFit: [...document.querySelectorAll(ENTRY)].every((row) =>
              [...row.querySelectorAll("td")]
                .filter((cell) => getComputedStyle(cell).display !== "none")
                .every(
                  (cell) =>
                    cell.getBoundingClientRect().bottom <=
                    row.getBoundingClientRect().bottom + 1,
                ),
            ),
            headings: [
              ...document.querySelectorAll(".strike-activity-table th"),
            ].map((node) => node.textContent.trim().replace(/ [↑↓]$/, "")),
          }),
          ENTRY,
        );
        await page.screenshot({
          path: path.join(output, `${width}-${count}-initial.png`),
        });
        assert(metrics.scrollWidth <= width, JSON.stringify(metrics));
        assert(metrics.childrenFit, "Cell content overflows row geometry");
        assert(metrics.toolbar <= 60, JSON.stringify(metrics));
        if (width < 1000) {
          assert(
            metrics.firstRowTop - metrics.shellTopbarHeight <= 450,
            JSON.stringify(metrics),
          );
          assert(
            metrics.firstRowTop >= metrics.shellTopbarHeight &&
              metrics.firstRowBottom <= 800,
            JSON.stringify(metrics),
          );
        } else {
          // 1462: desktop density is scroll reachability, not the initial fold.
          // Keep the rendered 44.5px rows and exercise every visible account.
          const rowHeights = await page
            .locator(ENTRY)
            .evaluateAll((rows) =>
              rows.map((row) => row.getBoundingClientRect().height),
            );
          // The first row shares a collapsed half-border with the heading;
          // subsequent unchanged rows include the whole border (45px).
          assert.equal(metrics.row, 44.5);
          assert(
            rowHeights.every(
              (height, index) => height === (index === 0 ? 44.5 : 45),
            ),
            JSON.stringify(rowHeights),
          );
          await checkRowsReachable(page, {
            selector: ENTRY,
            width,
            label: `activity-${count}`,
            output,
          });
        }
        assert(metrics.row >= (width < 900 ? 70 : 44));
        assert(
          metrics.row <= (width < 900 ? 100 : 75),
          JSON.stringify(metrics),
        );
        if (width >= 760)
          assert.deepEqual(metrics.headings, [
            "Player",
            "TH",
            "Clan",
            "Member",
            "Weight",
            "Strikes",
            "Quiet",
            "Wars",
            "Raids",
            "Priority",
          ]);
        await page
          .getByRole("button", { name: "Filters", exact: true })
          .click();
        await page.getByRole("dialog").waitFor();
        assert.equal(
          await page.getByRole("searchbox", { name: "Find clan" }).count(),
          0,
        );
        await page
          .getByRole("button", { name: "Close panel", exact: true })
          .click();
        await page.waitForFunction(
          () => !document.querySelector("dialog[open]"),
        );
        await page.screenshot({
          path: path.join(output, `${width}-${count}.png`),
        });
        await page.evaluate(() =>
          window.scrollTo(
            0,
            document
              .querySelector(
                ".strike-activity-table tbody, .strike-activity-cards",
              )
              .getBoundingClientRect().top +
              scrollY -
              (innerWidth >= 900 ? 89 : 54),
          ),
        );
        await page.waitForTimeout(80);
        const scrolled = await page.evaluate(
          (ENTRY) => ({
            // The shell intentionally pins the mobile toolbar at 70px; read
            // the rendered CSS boundary rather than assuming viewport zero.
            expectedToolbarTop: parseFloat(
              getComputedStyle(
                document.querySelector(".strike-activity-toolbar"),
              ).top,
            ),
            topbarBottom:
              document.querySelector(".topbar")?.getBoundingClientRect()
                .bottom || 0,
            toolbarBottom: document
              .querySelector(".strike-activity-toolbar")
              .getBoundingClientRect().bottom,
            expectedHeaderTop: document.querySelector(
              ".strike-activity-table th",
            )
              ? parseFloat(
                  getComputedStyle(
                    document.querySelector(".strike-activity-table th"),
                  ).top,
                )
              : null,
            toolbarTop: document
              .querySelector(".strike-activity-toolbar")
              .getBoundingClientRect().top,
            headerTop: document
              .querySelector(".strike-activity-table th")
              ?.getBoundingClientRect().top,
            rows: [...document.querySelectorAll(ENTRY)].filter((row) => {
              const r = row.getBoundingClientRect();
              return (
                r.top >= (innerWidth >= 900 ? 88 : 54) &&
                r.bottom <= innerHeight
              );
            }).length,
          }),
          ENTRY,
        );
        await page.screenshot({
          path: path.join(output, `${width}-${count}-pinned.png`),
        });
        assert(
          Math.abs(scrolled.toolbarTop - scrolled.expectedToolbarTop) <= 1 &&
            scrolled.toolbarTop >= scrolled.topbarBottom,
          JSON.stringify(scrolled),
        );
        if (width >= 900)
          assert(
            Math.abs(scrolled.headerTop - scrolled.expectedHeaderTop) <= 1 &&
              scrolled.headerTop >= scrolled.toolbarBottom - 1,
            JSON.stringify(scrolled),
          );
        if (count === 560)
          await page.screenshot({
            path: path.join(output, `${width}-560-scrolled.png`),
          });
        Object.assign(metrics, { scrolledRowsInViewport: scrolled.rows });
        await page.evaluate(() => window.scrollTo(0, 0));
        if ([125, 560].includes(count) && [360, 1440].includes(width)) {
          disclosureEvidence.push(await findSlotsPanel(page, width, count));
          await chooseView(page, "All");
        }
        if (count === 560 && [360, 1440].includes(width)) {
          for (const [label, name] of [
            ["Inactive", "inactive"],
            ["Replacements", "replacements"],
          ]) {
            await chooseView(page, label);
            await page.screenshot({
              path: path.join(output, `${width}-${name}.png`),
            });
          }
        }
        // Filters use a modal; inline slot weights never reopen a modal.
        if (await page.locator("dialog[open]").count()) {
          await page
            .locator("dialog[open]")
            .getByRole("button", { name: "Close panel", exact: true })
            .click();
          await page.waitForFunction(
            () => !document.querySelector("dialog[open]"),
          );
        }
        assert.deepEqual(errors, []);
        evidence.push({ ...metrics, count });
        await page.unrouteAll({ behavior: "wait" });
        if (count === 560 && [360, 1440].includes(width)) {
          await page.evaluate(() =>
            window.scrollTo(0, document.body.scrollHeight),
          );
          // Locator.click scrolls this already-visible sticky trigger, which
          // intentionally dismisses a mobile menu. Use the visible native
          // pointer target to exercise the same action as a person at the bottom.
          const triggerBox = await page
            .getByRole("button", { name: "Actions for Activity", exact: true })
            .boundingBox();
          assert(
            triggerBox &&
              triggerBox.x >= 0 &&
              triggerBox.y >= 0 &&
              triggerBox.x + triggerBox.width <= width &&
              triggerBox.y + triggerBox.height <= (width === 1440 ? 1000 : 800),
            JSON.stringify(triggerBox),
          );
          await page.mouse.click(
            triggerBox.x + triggerBox.width / 2,
            triggerBox.y + triggerBox.height / 2,
          );
          await page
            .getByRole("menuitem", { name: "Find war", exact: true })
            .click();
          const search = page.getByPlaceholder("Opponent, clan, or date");
          await search.waitFor();
          assert(
            await search.evaluate((node) => node === document.activeElement),
          );
          const box = await search.boundingBox();
          assert(
            box.y >= 0 && box.y + box.height <= (width === 1440 ? 1000 : 800),
            JSON.stringify(box),
          );
          await page.getByRole("menu").waitFor({ state: "hidden" });
          await page.screenshot({
            path: path.join(output, `${width}-find-war-focused.png`),
          });
        }
        await context.close();
      }
    fs.writeFileSync(
      path.join(output, "measurements.json"),
      JSON.stringify(evidence, null, 2),
    );
    fs.writeFileSync(
      path.join(output, "find-slots-disclosure.json"),
      JSON.stringify(disclosureEvidence, null, 2),
    );
    console.log(JSON.stringify(evidence));
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
