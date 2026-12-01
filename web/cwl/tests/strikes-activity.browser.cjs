const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const origin = `http://127.0.0.1:${Number(process.argv[2])}`;
const output =
  process.env.WU_ACTIVITY_LAYOUT_OUTPUT || "/tmp/wu-activity-layout";
fs.mkdirSync(output, { recursive: true });
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    headless: true,
    args: ["--no-sandbox"],
  });
  const measurements = [];
  for (const count of [26, 65, 125])
    for (const [width, height] of [
      [320, 800],
      [360, 800],
      [390, 800],
      [360, 500],
      [1440, 1000],
    ]) {
      const page = await browser.newPage({ viewport: { width, height } }),
        errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      await page.route("**/*", (r) =>
        new URL(r.request().url()).origin === origin ? r.continue() : r.abort(),
      );
      async function snap(name) {
        const measure = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          width: innerWidth,
          rows: document.querySelectorAll(".strike-activity-row").length,
          firstRowY: (() => {
            const first = document.querySelector(".strike-activity-row");
            // The mobile row target is the entire account card, including its top padding.
            return (
              (
                first?.closest(".strike-activity-cards .player-card") || first
              )?.getBoundingClientRect().top ?? null
            );
          })(),
          small: [
            ...document.querySelectorAll(
              ".strike-activity-roster button,.strike-activity-roster select,.strike-activity-roster input:not([type=checkbox]),.strike-activity-roster summary,.strike-review-resolution button,.strike-review-resolution textarea,.confirm-dialog button",
            ),
          ]
            .filter(
              (e) =>
                e.checkVisibility() &&
                (() => {
                  const box = e.getBoundingClientRect();
                  if (!e.matches(".strike-activity-cards .strike-activity-row"))
                    return box.height < 44;
                  const card = e.closest(".player-card");
                  const overlay = getComputedStyle(e, "::after");
                  if (
                    card &&
                    getComputedStyle(e).position === "static" &&
                    getComputedStyle(card).position === "relative" &&
                    overlay.content === '""' &&
                    overlay.position === "absolute" &&
                    [
                      overlay.top,
                      overlay.right,
                      overlay.bottom,
                      overlay.left,
                    ].every((value) => value === "0px") &&
                    parseFloat(overlay.width) >= 44
                  )
                    return parseFloat(overlay.height) < 44;
                  return box.height < 44;
                })(),
            )
            .map((e) => e.textContent),
          text: [
            ...document.querySelectorAll(
              ".strike-activity-roster *, .strike-review-resolution *, .confirm-dialog *",
            ),
          ]
            .filter(
              (e) =>
                e.checkVisibility() &&
                [...e.childNodes].some(
                  (n) => n.nodeType === 3 && n.textContent.trim(),
                ),
            )
            .map((e) => parseFloat(getComputedStyle(e).fontSize)),
          rowsAligned: [
            ...document.querySelectorAll(".strike-activity-row"),
          ].every((row) => {
            const name = row.getBoundingClientRect(),
              strike = row
                .closest(".player-card, tr")
                .querySelector(".strike-activity-count")
                .getBoundingClientRect();
            return (
              Math.abs(
                (name.top + name.bottom) / 2 - (strike.top + strike.bottom) / 2,
              ) < 10
            );
          }),
        }));
        assert(measure.scroll <= width, "horizontal overflow");
        if (name === "default" && (width === 360 || width === 1440))
          assert(
            measure.firstRowY <= (width === 360 ? 500 : 460),
            `first player at ${measure.firstRowY}`,
          );
        assert.equal(measure.small.length, 0, "44px target");
        assert(
          measure.text.every((size) => size >= 12),
          "12px text",
        );
        assert(measure.rowsAligned, "strike count stays beside identity");
        measurements.push({ count, width, name, ...measure });
        if (count === 125 && (height === 800 || width === 1440))
          await page.screenshot({
            path: path.join(output, `${width}-${name}.png`),
            fullPage: name === "all-chips" || name === "review",
          });
      }
      await page.goto(`${origin}/strikes?count=${count}`);
      await page.locator(".strike-activity-row").first().waitFor();
      assert.equal(
        await page.locator(".strike-activity-row").count(),
        Math.min(25, Math.ceil(count / 5)),
      );
      await snap("default");
      await page.getByRole("button", { name: "Filters", exact: true }).click();
      await page
        .getByRole("dialog")
        .locator(".strike-shared-filter")
        .first()
        .locator("summary")
        .click();
      await page
        .getByRole("dialog")
        .getByRole("checkbox", { name: /^WU North/ })
        .check();
      await page.getByRole("button", { name: "Done", exact: true }).click();
      await snap("filtered-clan");
      assert(new URL(page.url()).searchParams.get("clans").includes("#PYY"));
      await page.goto(
        `${origin}/strikes?count=${count}&activity_view=replacements`,
      );
      await page.locator(".strike-activity-row").first().waitFor();
      if (width <= 760)
        assert.equal(
          await page
            .getByRole("combobox", { name: "View", exact: true })
            .inputValue(),
          "replacements",
        );
      else
        assert.equal(
          await page
            .getByRole("button", { name: /^Replacements/ })
            .getAttribute("aria-pressed"),
          "true",
        );
      assert.equal(
        await page
          .locator(".strike-activity-count")
          .allTextContents()
          .then((rows) => rows.some((row) => /^0 /.test(row.trim()))),
        false,
      );
      await snap("replacements");
      if (
        count === 125 &&
        ((width === 360 && height === 800) || width === 1440)
      ) {
        const shared = page
          .locator(".strike-find-slots .strike-shared-filter")
          .nth(1);
        await shared.locator("summary").click();
        await shared.getByRole("checkbox", { name: /^TH13\b/ }).check();
        await page.getByText("Showing 13 of 125", { exact: true }).waitFor();
        assert.equal(await page.locator(".strike-activity-row").count(), 13);
        await shared.locator("summary").click();
        const firstY = await page
          .locator(".strike-activity-row")
          .first()
          .evaluate(
            (row) =>
              (row.closest(".player-card") || row).getBoundingClientRect().top,
          );
        assert(firstY < height, `shared filter first row at ${firstY}`);
        await page
          .getByRole("button", { name: "Filters · 1", exact: true })
          .click();
        const panel = page.getByRole("dialog", { name: "Filter accounts" });
        await panel
          .locator(".strike-shared-filter")
          .nth(1)
          .locator("summary")
          .click();
        assert(
          await panel.getByRole("checkbox", { name: /^TH13\b/ }).isChecked(),
        );
        await panel
          .getByText("13 matching accounts", { exact: true })
          .first()
          .waitFor();
        await panel.getByRole("checkbox", { name: /^TH14\b/ }).check();
        assert.equal(
          await page.locator(".strike-activity-summary").textContent(),
          "Showing 25 of 125",
        );
        await page.goBack();
        await panel.waitFor({ state: "hidden" });
        assert.equal(new URL(page.url()).searchParams.get("th"), "13,14");
        assert.match(
          await shared.locator("summary").textContent(),
          /2 Town Halls/,
        );
        await page.locator('[name="recruit-weights"]').fill("143");
        await page.locator(".strike-slot-group").first().waitFor();
        assert.equal(
          await page.locator(".strike-activity-summary").textContent(),
          "Showing 25 of 125",
        );
        await page.goto(
          `${origin}/strikes?count=${count}&activity_view=replacements`,
        );
        await page.locator(".strike-activity-row").first().waitFor();
      }
      // A tab's defining predicate is fixed; switching All removes it explicitly.
      if (width <= 760)
        await page
          .getByRole("combobox", { name: "View", exact: true })
          .selectOption("all");
      else await page.getByRole("button", { name: /^All / }).click();
      await page
        .getByRole("button", { name: "Find account or member", exact: true })
        .click();
      await page.getByRole("searchbox").fill("CastleFox");
      await snap("all-chips");
      assert(
        (
          await page
            .locator(
              ".strike-activity-one-summary, .strike-activity-card-reason",
            )
            .allTextContents()
        ).some((text) => text.includes("Quiet 48d")),
      );
      await page.getByRole("searchbox").fill("Healthy Birch");
      await snap("healthy");
      assert.deepEqual(
        await page
          .locator(".strike-activity-one-summary, .strike-activity-card-reason")
          .allTextContents(),
        ["Quiet 0d · 7 of 14 wars · 2 of 2 raids"],
      );
      await page.getByRole("searchbox").fill("New tracker Aspen");
      assert(
        (
          await page
            .locator(
              ".strike-activity-one-summary, .strike-activity-card-reason",
            )
            .innerText()
        ).includes("No activity yet"),
      );
      assert(
        !(
          await page
            .locator(
              ".strike-activity-one-summary, .strike-activity-card-reason",
            )
            .innerText()
        ).includes("Quiet"),
      );
      if (
        count === 125 &&
        ((width === 360 && height === 800) || width === 1440)
      ) {
        await page.goto(`${origin}/strikes?count=125&review=1`);
        await page
          .getByRole("button", { name: "Actions for Activity", exact: true })
          .click();
        await page
          .getByRole("menuitem", { name: "Find war", exact: true })
          .click();
        await page
          .getByRole("button", { name: /Unfinalized opponent/ })
          .click();
        await page
          .getByRole("heading", { name: "Staff review required" })
          .waitFor();
        await page
          .getByRole("button", { name: "Resolve review", exact: true })
          .click();
        await page
          .getByRole("textbox", { name: "Review reason" })
          .fill("Fixture staff reviewed missing final");
        await snap("review");
        await page
          .getByRole("button", {
            name: "Resolve and release hold",
            exact: true,
          })
          .click();
        await page.getByRole("dialog").waitFor();
        await snap("review-confirm");
        await page
          .getByRole("dialog")
          .getByRole("button", { name: "Resolve review", exact: true })
          .click();
        await page
          .getByText("War review resolved. The streak hold is released.", {
            exact: true,
          })
          .waitFor();
      }
      assert.equal(errors.length, 0, errors.join("\n"));
      await page.close();
    }
  for (const width of [360, 1440])
    for (const scope of ["add", "manage"]) {
      const page = await browser.newPage({
        viewport: { width, height: width === 360 ? 800 : 1000 },
      });
      await page.route("**/*", (route) =>
        new URL(route.request().url()).origin === origin
          ? route.continue()
          : route.abort(),
      );
      await page.goto(`${origin}/strikes?count=26&scope=${scope}&left=all`);
      await page.locator(".strike-activity-row").first().waitFor();
      if (width <= 760)
        await page
          .getByRole("combobox", { name: "View", exact: true })
          .selectOption("all");
      else await page.getByRole("button", { name: /^All 26$/ }).click();
      await page
        .getByRole("button", { name: "Actions for Activity", exact: true })
        .click();
      if (scope === "add")
        assert.equal(
          await page
            .getByRole("menuitem", { name: "Select accounts", exact: true })
            .count(),
          0,
        );
      else {
        await page
          .getByRole("menuitem", { name: "Select accounts", exact: true })
          .click();
        assert.equal(
          await page
            .getByRole("button", { name: "Actions for Activity", exact: true })
            .getAttribute("aria-expanded"),
          "false",
        );
        // Current-clan eligibility deliberately excludes the one visible recent leaver.
        assert.equal(
          await page
            .getByRole("checkbox", {
              name: "Select Fixture player 5",
              exact: true,
            })
            .isDisabled(),
          true,
        );
        await page
          .getByRole("button", { name: "Select all (25)", exact: true })
          .click();
        await page.getByText(/25 selected/).waitFor();
        const expectedTags = Array.from({ length: 26 }, (_, index) =>
          index === 0
            ? "#P22YQC"
            : `#P${index
                .toString(8)
                .padStart(6, "0")
                .replace(
                  /[134567]/g,
                  (char) =>
                    ({ 1: "Y", 3: "Q", 4: "G", 5: "R", 6: "J", 7: "C" })[char],
                )}`,
        )
          .filter((_, index) => index !== 4)
          .sort();
        const selectedTags = async () =>
          (
            await page
              .locator('[aria-label="Selected accounts"] li')
              .allTextContents()
          )
            .map((text) => text.match(/#[0289PYLQGRJCUV]+/)?.[0])
            .sort();
        assert.deepEqual(
          await selectedTags(),
          expectedTags,
          "Every eligible fixture tag, including the next page, is listed exactly",
        );
        assert.equal(
          await page.locator('[aria-label="Selected accounts"] li').count(),
          25,
          "Confirmation must list every eligible account including the next page",
        );
        assert.equal(
          await page.locator('input[aria-label^="Select "]:checked').count(),
          24,
        );
        assert.equal(
          (
            await page.locator('[aria-label="Selected accounts"]').innerText()
          ).includes("Fixture player 5"),
          false,
        );
        await page
          .getByRole("textbox", { name: "Note", exact: true })
          .fill("Fixture note — verify before marking");
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
        await page.screenshot({
          path: path.join(output, `${width}-bulk-selection.png`),
        });
        await page
          .getByRole("button", { name: "Next accounts", exact: true })
          .click();
        await page.waitForFunction(
          () => document.querySelectorAll(".strike-activity-row").length === 1,
        );
        assert.equal(
          await page.locator('input[aria-label^="Select "]:checked').count(),
          1,
        );
        await page.getByText(/25 selected/).waitFor();
        assert.deepEqual(
          await selectedTags(),
          expectedTags,
          "Pagination retains the exact eligible selection",
        );
        assert.equal(
          await page.locator('[aria-label="Selected accounts"] li').count(),
          25,
          "Confirmation must list every eligible account including the next page",
        );
        await page
          .getByRole("button", { name: "Cancel selection", exact: true })
          .click();
      }
      await page.close();
    }
  fs.writeFileSync(
    path.join(output, "measurements.json"),
    JSON.stringify(measurements, null, 2),
  );
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
