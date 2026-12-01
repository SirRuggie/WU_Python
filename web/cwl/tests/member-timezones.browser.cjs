const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const port = Number(process.argv[2]);
assert(port >= 8900 && port <= 8999);
const origin = `http://127.0.0.1:${port}`;
const output =
  process.env.WU_MEMBER_ZONE_OUTPUT || "/tmp/wu-member-timezones-ui";
fs.mkdirSync(output, { recursive: true });
(async () => {
  const browser = await chromium.launch({
    executablePath: "/usr/bin/google-chrome",
    headless: true,
    args: ["--no-sandbox"],
  });
  const evidence = [];
  try {
    for (const [width, height] of [
      [320, 800],
      [360, 800],
      [390, 800],
      [1440, 1000],
    ]) {
      const page = await browser.newPage({ viewport: { width, height } });
      const errors = [],
        writes = [],
        profileFields = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (
          r.url().startsWith(origin + "/api/") &&
          !["GET", "HEAD"].includes(r.method())
        )
          writes.push({ method: r.method(), path: new URL(r.url()).pathname });
        if (r.url() === origin + "/api/cwl/manage/member-timezones/save")
          profileFields.push(r.postDataJSON().fields);
      });
      page.on("dialog", (d) => d.accept());
      await page.route("**/*", (route) =>
        new URL(route.request().url()).origin === origin
          ? route.continue()
          : route.abort(),
      );
      await page.request.post(origin + "/qa/member-timezones", {
        data: { reset: true, denied: false, conflict: false },
      });
      await page.goto(origin + "/server/member-timezones");
      await page
        .getByRole("button", { name: "Open local test session" })
        .click();
      await page
        .getByRole("heading", { name: "Members", exact: true })
        .waitFor();
      await page
        .getByRole("button", { name: "Open person: Ada Champion", exact: true })
        .waitFor()
        .catch(async (error) => {
          console.error(
            JSON.stringify({
              width,
              rowNames: await page
                .locator(".members-person-open")
                .evaluateAll((nodes) =>
                  nodes.map((node) => node.getAttribute("aria-label")),
                ),
              alerts: await page.getByRole("alert").allTextContents(),
            }),
          );
          throw error;
        });
      const scope = page.locator(".members-workspace");
      assert.equal(await page.locator(".members-person").count(), 25);
      await page.getByText("Showing 1-25 of 1,411", { exact: true }).waitFor();
      // Unified Members hides bots by default; explicitly retain the old all-member total check.
      await page.getByRole("button", { name: "Filters", exact: true }).click();
      await page.getByRole("checkbox", { name: "Bots", exact: true }).check();
      await page.getByText("Showing 1-25 of 1,448", { exact: true }).waitFor();
      await page.getByRole("checkbox", { name: "Bots", exact: true }).uncheck();
      await page
        .getByRole("dialog", { name: "Filter members", exact: true })
        .getByRole("button", { name: "Close panel", exact: true })
        .click();
      assert.equal(new URL(page.url()).pathname, "/server/members");
      const compact = await page
        .locator(".members-person")
        .first()
        .evaluate((e) => ({
          height: e.getBoundingClientRect().height,
          rows: document.querySelectorAll(".members-person").length,
          actionsAbove:
            document.querySelector(".members-filters").getBoundingClientRect()
              .top < e.getBoundingClientRect().top,
        }));
      assert(
        compact.height >= 44 && compact.actionsAbove,
        JSON.stringify(compact),
      );
      // The accepted rich directory retired source chips; preserve each fixture's
      // current zone/flag output rather than expecting removed table controls.
      const zoneOutputs = await scope
        .locator(".members-person-zone")
        .allTextContents();
      assert(zoneOutputs.some((text) => text.includes("GMT-5")));
      assert(zoneOutputs.some((text) => text.includes("NZT")));
      // Cedar is Unknown by nickname, but has a saved profile; saved GMT-5 wins.
      assert(
        (
          await scope
            .locator(".members-person")
            .filter({ hasText: "Cedar" })
            .textContent()
        ).includes("GMT-5"),
      );
      assert(zoneOutputs.some((text) => text.includes("No time zone")));
      assert(zoneOutputs.some((text) => text.includes("Needs flag")));
      assert(!writes.some((r) => r.path.endsWith("/preview")));
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: `${output}/${width}-overview.png`,
        fullPage: false,
      });
      await page
        .getByRole("button", { name: "Open person: Ada Champion", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Edit time zone and flag", exact: true })
        .click();
      const editor = page.locator(".mt-editor");
      const country = editor.getByRole("button", { name: /^Country / });
      const zone = editor.getByRole("button", { name: /^Time zone / });
      const zoneOptions = page.getByRole("listbox", {
        name: "Time zone results",
        exact: true,
      });
      for (const code of ["AU", "US"]) {
        await country.click();
        await page
          .getByRole("listbox", { name: "Country results", exact: true })
          .getByRole("option", {
            name: code === "AU" ? "Australia" : "United States",
            exact: true,
          })
          .click();
        await zone.click();
        await zoneOptions.waitFor();
        const labels = await zoneOptions.getByRole("option").allTextContents();
        // The retired native select counted one non-choice placeholder; SearchPicker does not.
        assert.equal(labels.length, code === "AU" ? 3 : 6);
        assert(
          labels.every(
            (label) => label.trim() && label !== "Select a time zone",
          ),
        );
        assert.deepEqual(
          labels.map((label) => label.split(" · ")[0]).sort(),
          (code === "AU"
            ? ["GMT+10", "GMT+9:30", "GMT+8"]
            : ["GMT-5", "GMT-6", "GMT-7", "GMT-8", "GMT-9", "GMT-10"]
          ).sort(),
        );
        assert(
          labels.some((text) =>
            text.includes(code === "AU" ? "AWST" : "EST/EDT"),
          ),
        );
        await page.screenshot({ path: `${output}/${width}-${code}-zones.png` });
        const search = page.getByRole("combobox", {
          name: "Search time zone",
          exact: true,
        });
        const discard = page.getByRole("dialog", {
          name: "Discard unsaved changes?",
          exact: true,
        });
        const beforeEscape = {
          url: page.url(),
          country: await country.textContent(),
          zone: await zone.textContent(),
          writes: writes.length,
        };
        await search.click();
        await page.keyboard.press("Escape");
        await zoneOptions.waitFor({ state: "hidden" });
        assert.equal(await discard.count(), 0);
        assert.equal(
          await zone.evaluate((node) => node === document.activeElement),
          true,
        );
        if (code === "AU" && (width === 360 || width === 1440)) {
          await page.screenshot({
            path: `${output}/${width}-picker-escape.png`,
          });
          await page.keyboard.press("Escape");
          await discard.waitFor({ state: "visible" });
          await page.screenshot({
            path: `${output}/${width}-details-escape.png`,
          });
          await discard
            .getByRole("button", { name: "Cancel", exact: true })
            .click();
          await discard.waitFor({ state: "hidden" });
        }
        assert.deepEqual(
          {
            url: page.url(),
            country: await country.textContent(),
            zone: await zone.textContent(),
            writes: writes.length,
          },
          beforeEscape,
        );
      }
      await page
        .getByRole("button", { name: "Show all zones", exact: true })
        .click();
      await zone.click();
      await zoneOptions.waitFor();
      assert.equal(await zoneOptions.getByRole("option").count(), 25);
      await zoneOptions.getByRole("option", { name: /^GMT-5(?:\s|$)/ }).click();
      await page
        .getByLabel("Which one do you want to name it?", { exact: true })
        .selectOption("#PQQ");
      assert.equal(
        await page.getByLabel("In-game name", { exact: true }).inputValue(),
        "Second Main",
      );
      await page.request.post(origin + "/qa/member-timezones", {
        data: { conflict: true },
      });
      await page
        .getByRole("button", { name: "Save profile", exact: true })
        .click();
      await page
        .getByRole("alert")
        .filter({ hasText: "Member profile changed" })
        .waitFor();
      assert.deepEqual(profileFields[0], {
        zone_id: "gmt-5",
        country: "US",
        name_source_tag: "#PQQ",
      });
      assert.equal(
        await page.getByLabel("In-game name", { exact: true }).inputValue(),
        "Second Main",
      );
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: `${output}/${width}-conflict.png`,
        fullPage: false,
      });
      await page.request.post(origin + "/qa/member-timezones", {
        data: { conflict: false },
      });
      await page
        .getByRole("button", { name: "Save profile", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Edit time zone and flag", exact: true })
        .waitFor();
      await page
        .getByRole("button", { name: "Back to members", exact: true })
        .click();
      await page.waitForFunction(() =>
        document.activeElement?.matches(".members-person-open"),
      );
      assert.equal(
        await page.evaluate(() =>
          document.activeElement
            ?.closest(".members-person")
            ?.getAttribute("data-member-id"),
        ),
        "123456789012345670",
      );
      await page
        .getByRole("button", { name: "Fix nicknames", exact: true })
        .click();
      await page
        .getByRole("heading", { name: "Fix nicknames", exact: true })
        .waitFor();
      const review = scope.locator('[aria-label="Nickname review"]');
      assert.equal(await review.locator(".mt-list li").count(), 25);
      const chips = await review
        .locator(".filter-chips button")
        .allTextContents();
      const counts = chips.map((text) =>
        Number(text.match(/([\d,]+)$/)[1].replaceAll(",", "")),
      );
      assert.equal(
        counts.reduce((a, b) => a + b, 0),
        1411,
        "bots excluded from review counts",
      );
      await review.getByRole("button", { name: /^Check name/ }).click();
      assert(
        !(await review.locator("input[type=checkbox]").first().isChecked()),
      );
      assert((await review.textContent()).includes("Cedar"));
      await page.screenshot({
        path: `${output}/${width}-check-name.png`,
        fullPage: false,
      });
      await review.getByRole("button", { name: /^Will change/ }).click();
      await review.locator("input[type=checkbox]").nth(1).uncheck();
      const rename = review.getByRole("button", { name: /^Rename \d+$/ });
      const confirmed = Number((await rename.textContent()).match(/\d+/)[0]);
      await review.getByRole("button", { name: "Next review members" }).click();
      assert.equal(await review.locator(".mt-list li").count(), 25);
      await review.getByRole("button", { name: /^Needs flag/ }).click();
      assert((await review.textContent()).includes(`${confirmed} hidden`));
      await review.getByRole("button", { name: `${confirmed} hidden` }).click();
      await page.screenshot({
        path: `${output}/${width}-preview.png`,
        fullPage: false,
      });
      await review.locator(".mt-list li").last().scrollIntoViewIfNeeded();
      const actionBox = await rename.boundingBox();
      assert(
        actionBox &&
          actionBox.y >= 0 &&
          actionBox.y + actionBox.height <= height,
        JSON.stringify(actionBox),
      );
      assert(actionBox.height >= 44);
      const tiny = await review.evaluate((node) =>
        [...node.querySelectorAll("*")]
          .filter(
            (e) =>
              e.getBoundingClientRect().height &&
              [...e.childNodes].some(
                (n) => n.nodeType === 3 && n.textContent.trim(),
              ) &&
              parseFloat(getComputedStyle(e).fontSize) < 12,
          )
          .map((e) => e.textContent),
      );
      assert.equal(tiny.length, 0, JSON.stringify(tiny));
      await review.getByRole("button", { name: "Clear", exact: true }).click();
      await review.getByRole("button", { name: /^Will change/ }).click();
      await review.locator("input[type=checkbox]").nth(0).check();
      await review.locator("input[type=checkbox]").nth(1).check();
      assert(
        !writes.some((r) => r.path.endsWith("/confirm")),
        "No confirm before explicit Rename",
      );
      await review
        .getByRole("button", { name: "Rename 2", exact: true })
        .click();
      await page.getByRole("heading", { name: /Renaming/ }).waitFor();
      await page.getByRole("button", { name: "Stop run", exact: true }).click();
      await page.getByRole("heading", { name: /Stopped\./ }).waitFor();
      assert(!(await scope.textContent()).includes("700731132936978456"));
      await page.getByRole("button", { name: /^Check manually/ }).click();
      await page.screenshot({
        path: `${output}/${width}-results.png`,
        fullPage: false,
      });
      await page
        .getByRole("button", { name: "Back to members", exact: true })
        .click();
      await page
        .getByRole("searchbox", { name: "Find a person", exact: true })
        .fill("Server owner");
      await page
        .getByRole("button", { name: /Open person: Server owner/ })
        .click();
      await page
        .getByRole("button", { name: "Edit time zone and flag", exact: true })
        .click();
      await page
        .locator(".mt-editor")
        .getByText("The server owner cannot be changed by this tool.", {
          exact: true,
        })
        .waitFor();
      await page.screenshot({ path: `${output}/${width}-owner-guard.png` });
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      await page
        .getByRole("button", { name: "Back to members", exact: true })
        .click();
      const geometry = await scope.evaluate((node) => ({
        overflow: document.documentElement.scrollWidth > innerWidth,
        small: [...node.querySelectorAll("button,select,summary")]
          .filter(
            (e) =>
              e.getBoundingClientRect().height &&
              e.getBoundingClientRect().height < 44,
          )
          .map((e) => e.textContent),
      }));
      assert(!geometry.overflow, `Overflow at${width}`);
      assert.equal(geometry.small.length, 0, JSON.stringify(geometry));
      assert.equal(errors.length, 0, errors.join("\n"));
      assert(
        writes.every((r) =>
          /\/dev\/login$|\/manage\/member-timezones\/(save|import|preview|confirm|runs\/fixture-run\/stop)$/.test(
            r.path,
          ),
        ),
        JSON.stringify(writes),
      );
      evidence.push({ width, height, compact, geometry, errors, writes });
      await page.close();
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(
    output + "/measurements.json",
    JSON.stringify(evidence, null, 2),
  );
  console.log(JSON.stringify(evidence));
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
