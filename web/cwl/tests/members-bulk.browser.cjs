const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const origin =
  "http://127.0.0.1:" +
  (process.env.WU_MEMBERS_PREVIEW_PORT ||
    fs
      .readFileSync(
        path.resolve(__dirname, "../../../.local/p93-preview-port"),
        "utf8",
      )
      .trim());
const out =
  process.env.WU_MEMBERS_EVIDENCE_DIR ||
  path.resolve(__dirname, "../../../.local/p93-bulk-layout");
fs.mkdirSync(out, { recursive: true });
(async () => {
  const browser = await chromium.launch({
    executablePath: "/usr/bin/google-chrome",
    headless: true,
    args: ["--no-sandbox"],
  });
  const results = [];
  try {
    for (const width of [320, 360, 390, 1440]) {
      const page = await browser.newPage({ viewport: { width, height: 800 } });
      const posts = [],
        errors = [];
      page.on("request", (r) => {
        if (r.method() === "POST" && r.url().includes("/manage/members/"))
          posts.push({
            path: new URL(r.url()).pathname,
            body: r.postDataJSON(),
          });
      });
      page.on("pageerror", (e) => errors.push(e.message));
      await page.route("**/*", (r) =>
        new URL(r.request().url()).origin === origin ? r.continue() : r.abort(),
      );
      await page.goto(origin + "/server/members");
      await page
        .getByRole("button", { name: /Open local test session/i })
        .click();
      await page.locator(".members-person").first().waitFor();
      const selected = await page
        .locator(".members-person")
        .evaluateAll((rows) =>
          rows.slice(0, 2).map((row) => row.dataset.memberId),
        );
      await page.locator(".members-person input").nth(0).check();
      await page.locator(".members-person input").nth(1).check();
      const bar = page.getByRole("region", {
        name: "Selected people",
        exact: true,
      });
      await bar.waitFor();
      assert.equal(
        await bar.evaluate((e) => getComputedStyle(e).position),
        "sticky",
      );
      await page
        .getByRole("searchbox", { name: "Find a person", exact: true })
        .fill("Cedar");
      await bar
        .getByRole("button", { name: "2 selected · 2 hidden", exact: true })
        .waitFor();
      await bar
        .getByRole("button", { name: "2 selected · 2 hidden", exact: true })
        .click();
      assert.equal(await page.locator(".members-person").count(), 2);
      if (width < 768) {
        assert.equal(
          await bar.evaluate((e) => e.scrollWidth > e.clientWidth),
          false,
          "Phone bulk bar must not scroll sideways",
        );
        await bar.getByRole("button", { name: "Actions", exact: true }).click();
        await page
          .getByRole("menuitem", { name: "Add role", exact: true })
          .click();
      } else
        await bar
          .getByRole("button", { name: "Add role", exact: true })
          .click();
      let dialog = page.locator("dialog.confirm-dialog[open]").last();
      await dialog
        .getByRole("button", { name: "Roles Select a role", exact: true })
        .click();
      await page
        .getByRole("listbox", { name: "Roles results", exact: true })
        .getByRole("option", { name: "Fixture role 1", exact: true })
        .click();
      await dialog
        .getByRole("button", { name: "Review changes", exact: true })
        .click();
      await page
        .getByText("Add Fixture role 1 to 2 members", { exact: true })
        .waitFor();
      assert(
        !posts.some((r) => r.path.endsWith("/role-confirm")),
        "Bulk work started before confirmation",
      );
      dialog = page.locator("dialog.confirm-dialog[open]").last();
      await dialog
        .getByRole("button", { name: "Add role", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Stop run", exact: true })
        .waitFor();
      const preview = posts.find((r) => r.path.endsWith("/role-preview"));
      const confirm = posts.find((r) => r.path.endsWith("/role-confirm"));
      assert.equal(
        preview.body.role_id,
        "333333333333333331",
        "The reviewed role ID is unchanged",
      );
      assert.deepEqual(
        [...preview.body.member_ids].sort(),
        [...selected].sort(),
      );
      assert.deepEqual([...confirm.body.selected].sort(), [...selected].sort());
      assert.equal(
        posts.filter((r) => r.path.endsWith("/role-confirm")).length,
        1,
      );
      await page.getByRole("button", { name: "Stop run", exact: true }).click();
      await page.getByText("Role changes · Stopped", { exact: true }).waitFor();
      assert.equal(posts.filter((r) => r.path.endsWith("/stop")).length, 1);
      assert.deepEqual(errors, []);
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await page.screenshot({
        path: path.join(out, "bulk-" + width + ".png"),
        fullPage: true,
      });
      results.push({
        width,
        selected: 2,
        hidden: 2,
        exactSentIds: true,
        confirmation: true,
        stop: true,
        errors,
      });
      if (width < 768) {
        await page.reload();
        await page.locator(".members-person").first().waitFor();
        await page.locator(".members-person input").first().check();
        const actions = bar.getByRole("button", {
          name: "Actions",
          exact: true,
        });
        await actions.click();
        await page
          .getByRole("menuitem", { name: "Select page", exact: true })
          .click();
        await actions.click();
        await page
          .getByRole("menuitem", { name: "Unselect page", exact: true })
          .waitFor();
        await page.keyboard.press("Escape");
        await actions.click();
        await page
          .getByRole("menuitem", { name: /^Select all .* matching$/ })
          .click();
        await page
          .getByRole("searchbox", { name: "Find a person", exact: true })
          .fill("Last fixture person");
        const count = bar.locator(".members-selection-short");
        await page.waitForFunction(() =>
          document
            .querySelector(".members-selection-short")
            ?.textContent?.includes("hidden"),
        );
        assert.equal(await count.textContent(), "1,411 · 1,410 hidden");
        assert(
          await count.evaluate((e) => {
            const r = e.getBoundingClientRect(),
              p = e.parentElement.getBoundingClientRect();
            return r.width <= p.width && r.left >= p.left && r.right <= p.right;
          }),
          "Entire short count must fit in its button",
        );
        assert.equal(
          await bar.evaluate((e) => e.scrollWidth > e.clientWidth),
          false,
        );
        assert.equal(
          await count.locator("..").getAttribute("aria-label"),
          "1,411 selected · 1,410 hidden",
        );
        await page.screenshot({
          path: path.join(out, "hidden-count-" + width + ".png"),
          fullPage: true,
        });
      }
      await page.close();
    }
    fs.writeFileSync(
      path.join(out, "results.json"),
      JSON.stringify(results, null, 2),
    );
    console.log(
      "Four hidden-inclusive bulk confirmation/Stop/sticky cases pass",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
