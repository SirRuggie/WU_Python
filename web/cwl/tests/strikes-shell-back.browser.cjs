/* Actual App shell + isolated read-only API fixtures; no production transport. */
const { createServer } = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const dist = path.resolve(__dirname, "../dist");
const output =
  process.env.WU_STRIKES_SHELL_OUTPUT || "/tmp/wu-strikes-shell-back";
fs.mkdirSync(output, { recursive: true });
const account = {
  player_tag: "#PYY",
  player_name: "Fixture member",
  current_clan_tag: "#PQQ",
  current_clan_name: "Fixture family",
  active_strikes: 0,
  total_strikes: 0,
  marked_for_replacement: false,
  status: "active",
  town_hall: 16,
  weight: 149000,
  quiet_days: 20,
  last_seen_at: "2026-10-01T00:00:00Z",
  observed_wars: 14,
  attacked_wars: 0,
  no_attack_wars: 14,
  observed_raid_weekends: 2,
  attacked_raid_weekends: 0,
  skipped_raid_weekends: 2,
  missed_attacks: 28,
  observed_attacks: 28,
};
const server = createServer((req, res) => {
  const url = new URL(req.url, "http://localhost");
  let file = path.resolve(dist, "." + url.pathname);
  if (!file.startsWith(dist + path.sep)) file = path.join(dist, "index.html");
  if (!fs.existsSync(file) || fs.statSync(file).isDirectory())
    file = path.join(dist, "index.html");
  res.setHeader(
    "Content-Type",
    file.endsWith(".js")
      ? "text/javascript"
      : file.endsWith(".css")
        ? "text/css"
        : "text/html",
  );
  res.end(fs.readFileSync(file));
});
(async () => {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({
    executablePath: "/usr/bin/google-chrome",
    args: ["--no-sandbox"],
  });
  const evidence = [];
  const phase = process.env.WU_STRIKES_PRESS_PHASE || "after";
  assert(["before", "after"].includes(phase));
  const pressEvidence = [];
  try {
    for (const width of [360, 1440]) {
      const page = await browser.newPage({
        viewport: { width, height: width === 360 ? 800 : 1000 },
      });
      const errors = [];
      const reads = [];
      page.on("pageerror", (e) => errors.push(e.message));
      await page.route("**/*", async (route) => {
        const req = route.request(),
          url = new URL(req.url());
        if (url.origin !== origin) return route.abort();
        if (!url.pathname.startsWith("/api/")) return route.continue();
        assert.equal(
          req.method(),
          "GET",
          "Shell Back check must stay read-only",
        );
        reads.push(url.pathname + url.search);
        let data = {
          items: [],
          accounts: [],
          members: [],
          entries: [],
          signups: [],
          unread_count: 0,
        };
        if (url.pathname.endsWith("/auth/me"))
          data = {
            authenticated: true,
            user: { id: "123456789012345678", username: "Fixture" },
            is_owner: false,
            can_edit: true,
            dashboard_permissions: ["strikes", "strikes_add", "strikes_remove"],
            csrf_token: "fixture",
          };
        else if (url.pathname.endsWith("/config")) data = { dev_fixture: true };
        else if (url.pathname.endsWith("/seasons"))
          data = {
            seasons: [],
            member_season: { season_id: null, revision: 0 },
          };
        else if (url.pathname.endsWith("/strikes/accounts"))
          data = {
            accounts: [account],
            clans: [{ tag: "#PQQ", name: "Fixture family" }],
            total: 1,
          };
        else if (url.pathname.endsWith("/strikes/overview"))
          data = { entries: [], total: 0, summary: {}, clans: [], streak: {} };
        else if (url.pathname.endsWith("/strikes/tracking"))
          data = { clans: [] };
        await route.fulfill({
          contentType: "application/json",
          body: JSON.stringify(data),
        });
      });
      const listUrl = origin + "/strikes?activity_view=all&q=Fixture";
      const fixtureBefore = JSON.stringify(account);
      await page
        .context()
        .tracing.start({ screenshots: true, snapshots: true });
      async function readyList() {
        await page.goto(listUrl);
        await page.locator('[data-strike-player="#PYY"]').waitFor();
        await page.waitForLoadState("networkidle");
        await page.evaluate(async () => {
          await document.fonts.ready;
          await new Promise(requestAnimationFrame);
          await new Promise(requestAnimationFrame);
        });
      }
      async function pressScale(locator) {
        await locator.scrollIntoViewIfNeeded();
        const box = await locator.boundingBox();
        await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
        await page.mouse.down();
        const scale = await locator.evaluate(async (node) => {
          await Promise.all(
            node.getAnimations().map((animation) => animation.finished),
          );
          return getComputedStyle(node).scale;
        });
        await page.mouse.up();
        return scale;
      }
      await readyList();
      const refreshScale = await pressScale(
        page.locator(
          ".strikes-workspace > .cwl-page-header .refresh-icon-button",
        ),
      );
      assert.equal(
        refreshScale,
        "0.97",
        "Unrelated Refresh press feedback changed",
      );
      for (const pointName of width === 360
        ? ["bottom", "centre", "left-edge", "right-edge"]
        : ["bottom", "centre"]) {
        await readyList();
        const button = page.locator('[data-strike-player="#PYY"]');
        await button.evaluate((node) =>
          (node.closest(".player-card") || node).scrollIntoView({
            block: "center",
            behavior: "instant",
          }),
        );
        const before = await button.evaluate((node) => {
          const card = node.closest(".strike-activity-cards .player-card");
          const pseudo = getComputedStyle(node, "::after");
          return {
            button: node.getBoundingClientRect().toJSON(),
            card: card?.getBoundingClientRect().toJSON() || null,
            border: card
              ? {
                  left: parseFloat(getComputedStyle(card).borderLeftWidth),
                  right: parseFloat(getComputedStyle(card).borderRightWidth),
                }
              : null,
            pseudo: {
              content: pseudo.content,
              position: pseudo.position,
              inset: [pseudo.top, pseudo.right, pseudo.bottom, pseudo.left],
              width: pseudo.width,
              height: pseudo.height,
            },
          };
        });
        assert.equal(
          !!before.card,
          width === 360,
          "Desktop table must retain its own control geometry",
        );
        const target = before.card || before.button;
        const point =
          pointName === "centre"
            ? {
                x: before.button.x + before.button.width / 2,
                y: before.button.y + before.button.height / 2,
              }
            : pointName === "left-edge"
              ? {
                  x: target.x + (before.border?.left || 0) + 1,
                  y: target.y + target.height / 2,
                }
              : pointName === "right-edge"
                ? {
                    x: target.right - (before.border?.right || 0) - 1,
                    y: target.y + target.height / 2,
                  }
                : { x: target.x + target.width / 2, y: target.bottom - 5 };
        if (before.card) {
          assert.equal(before.pseudo.position, "absolute");
          assert.deepEqual(before.pseudo.inset, ["0px", "0px", "0px", "0px"]);
          assert(target.width >= 44 && target.height >= 44);
        }
        await page.evaluate(() => {
          window.strikePressEvents = [];
          for (const type of ["pointerdown", "pointerup", "click"])
            document.addEventListener(
              type,
              (event) => {
                const target = event.target;
                window.strikePressEvents.push({
                  type,
                  target:
                    target instanceof Element
                      ? target.outerHTML.slice(0, 180)
                      : "",
                  x: event.clientX,
                  y: event.clientY,
                });
              },
              { capture: true },
            );
        });
        await page.screenshot({
          path: path.join(output, `${phase}-${width}-${pointName}-before.png`),
        });
        await page.mouse.move(point.x, point.y);
        await page.mouse.down();
        const held = await button.evaluate(async (node) => {
          await Promise.all(
            node.getAnimations().map((animation) => animation.finished),
          );
          const pseudo = getComputedStyle(node, "::after");
          return {
            scale: getComputedStyle(node).scale,
            pseudoWidth: pseudo.width,
            pseudoHeight: pseudo.height,
          };
        });
        await page.mouse.up();
        if (phase === "after")
          await page.waitForFunction(
            ({ tag, name }) =>
              new URL(location.href).searchParams.get("tag") === tag &&
              document.querySelector(".strikes-detail-context h2")
                ?.textContent === name,
            { tag: account.player_tag, name: account.player_name },
            { timeout: 5000 },
          );
        await page.waitForLoadState("networkidle");
        if (phase === "after" && before.card) {
          assert.equal(
            held.scale,
            "none",
            "Card overlay must not scale while pressed",
          );
          assert.equal(
            held.pseudoWidth,
            before.pseudo.width,
            "Pressed overlay width changed",
          );
          assert.equal(
            held.pseudoHeight,
            before.pseudo.height,
            "Pressed overlay height changed",
          );
        }
        const after = await page.evaluate(() => ({
          url: location.href,
          heading:
            document.querySelector(".strikes-detail-context h2")?.textContent ||
            null,
          events: window.strikePressEvents,
        }));
        const opened =
          new URL(after.url).searchParams.get("tag") === account.player_tag &&
          after.heading === account.player_name;
        await page.screenshot({
          path: path.join(output, `${phase}-${width}-${pointName}-after.png`),
        });
        const result = {
          width,
          pointName,
          point,
          before,
          held,
          after,
          opened,
          refreshScale,
        };
        pressEvidence.push(result);
        fs.writeFileSync(
          path.join(output, "press-evidence.json"),
          JSON.stringify(pressEvidence, null, 2),
        );
        if (width === 1440)
          assert.equal(
            held.scale,
            "0.97",
            "Desktop table press feedback changed",
          );
        if (phase === "after")
          assert(
            opened,
            `${width} ${pointName} did not open exact account route`,
          );
      }
      assert.equal(
        JSON.stringify(account),
        fixtureBefore,
        "Read-only pointer checks changed fixture data",
      );
      await readyList();
      await page.getByRole("button", { name: "Filters", exact: true }).click();
      await page.getByRole("dialog").waitFor();
      await page.goBack();
      await page.waitForFunction(() => !document.querySelector("dialog[open]"));
      assert(new URL(page.url()).searchParams.get("q") === "Fixture");
      await page.locator("[data-strike-player]").first().click();
      await page.getByText("Activity details", { exact: true }).waitFor();
      const detailUrl = page.url();
      await page.goBack();
      await page.locator("[data-strike-player]").first().waitFor();
      assert(new URL(page.url()).searchParams.get("q") === "Fixture");
      await page.goForward();
      await page.getByText("Activity details", { exact: true }).waitFor();
      await page.goto(detailUrl);
      await page.getByText("Activity details", { exact: true }).click();
      await page
        .getByText("Attacked in 0 of 14 known wars", { exact: true })
        .waitFor();
      assert(
        reads.some(
          (r) =>
            r.includes("/strikes/accounts?query=") &&
            r.includes("activity=true"),
        ),
      );
      assert.deepEqual(errors, []);
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await page.screenshot({
        path: path.join(output, `${width}-shell-back.png`),
        fullPage: false,
      });
      evidence.push({
        width,
        backRestoredFilters: true,
        directLinkActivity: true,
        pageErrors: errors,
        reads: reads.filter((r) => r.includes("/strikes/accounts")),
      });
      await page.context().tracing.stop({
        path: path.join(output, `${phase}-${width}-trace.zip`),
      });
      await page.close();
    }
    fs.writeFileSync(
      path.join(output, "evidence.json"),
      JSON.stringify(evidence, null, 2),
    );
    console.log(JSON.stringify({ shellBack: evidence, pressEvidence }));
    assert(
      pressEvidence.every((item) => item.opened),
      "Baseline full-card pointer regression remains",
    );
  } finally {
    await browser.close();
    await new Promise((resolve) => server.close(resolve));
  }
})().catch((error) => {
  console.error(error);
  server.close();
  process.exitCode = 1;
});
