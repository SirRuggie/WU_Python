/* Actual App shell + read-only API fixtures: a phone tap on a search-panel option must select it. */
const { createServer } = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const dist = path.resolve(__dirname, "../dist");
const output = process.env.WU_SEARCH_PANEL_OUTPUT || "/tmp/wu-search-panel-tap";
fs.mkdirSync(output, { recursive: true });
const account = (tag, name, clanTag, clanName, weight, id, discord) => ({
  player_tag: tag,
  player_name: name,
  current_clan_tag: clanTag,
  current_clan_name: clanName,
  active_strikes: 3,
  total_strikes: 3,
  marked_for_replacement: true,
  status: "risk",
  town_hall: 14,
  weight,
  quiet_days: 2,
  last_seen_at: "2026-11-01T12:00:00Z",
  observed_wars: 3,
  attacked_wars: 3,
  no_attack_wars: 0,
  observed_raid_weekends: 0,
  attacked_raid_weekends: 0,
  skipped_raid_weekends: 0,
  missed_attacks: 0,
  observed_attacks: 0,
  discord_id: id,
  discord_name: discord,
});
const accounts = [
  account(
    "#PYY",
    "Filler one",
    "#PQQ",
    "Fixture FWA Alpha",
    143000,
    "100000000000000001",
    "slayer",
  ),
  account(
    "#P22",
    "Filler two",
    "#PRR",
    "Fixture FWA Beta",
    173000,
    "100000000000000002",
    "wizard",
  ),
];
const clans = [
  { tag: "#PQQ", name: "Fixture FWA Alpha", is_fwa: true },
  { tag: "#PRR", name: "Fixture FWA Beta", is_fwa: true },
];
const profiles = accounts.map((a) => ({
  id: a.discord_id,
  display_name: a.discord_name + " fixture",
  username: a.discord_name,
  avatar_url: null,
}));
const candidate = (a) => ({
  player_tag: a.player_tag,
  player_name: a.player_name,
  clan_name: a.current_clan_name,
  weight: a.weight,
  weight_difference: 0,
  town_hall: 14,
  priority: "replace_first",
  active_strikes: 3,
  discord_id: a.discord_id,
  discord_name: a.discord_name,
});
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
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    args: ["--no-sandbox"],
  });
  try {
    const context = await browser.newContext({
      viewport: { width: 360, height: 800 },
      hasTouch: true,
      isMobile: true,
    });
    const page = await context.newPage();
    const errors = [];
    let slotFetches = 0;
    const externalRequests = [];
    const fixtureBefore = JSON.stringify(accounts);
    page.on("request", (request) => {
      if (request.url().includes("/strikes/replacements")) slotFetches++;
    });
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", async (route) => {
      const req = route.request(),
        url = new URL(req.url());
      if (url.origin !== origin) {
        externalRequests.push(req.url());
        return route.abort();
      }
      if (!url.pathname.startsWith("/api/")) return route.continue();
      assert.equal(req.method(), "GET", "check must stay read-only");
      let data = { items: [], entries: [], signups: [], unread_count: 0 };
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
        data = { seasons: [], member_season: { season_id: null, revision: 0 } };
      else if (url.pathname.endsWith("/strikes/accounts"))
        data = { accounts, clans, total: accounts.length };
      else if (url.pathname.endsWith("/strikes/members"))
        data = url.searchParams.has("query")
          ? {
              members: profiles.map((profile) => ({
                id: profile.id,
                name: profile.display_name,
                discord_profile: { username: profile.username },
              })),
            }
          : { options: profiles };
      else if (url.pathname.endsWith("/strikes/replacements")) {
        const weights = url.searchParams.getAll("weight").map(Number);
        const wanted = url.searchParams.getAll("clan");
        data = {
          candidates: [],
          top: [],
          groups: [],
          clans,
          total: 0,
          slots: weights.map((weight) => ({
            weight,
            weight_label: weight / 1000 + "k",
            total: accounts.filter(
              (a) => !wanted.length || wanted.includes(a.current_clan_tag),
            ).length,
            candidates: accounts
              .filter(
                (a) => !wanted.length || wanted.includes(a.current_clan_tag),
              )
              .map(candidate),
          })),
        };
      } else if (url.pathname.endsWith("/strikes/overview"))
        data = { entries: [], total: 0, summary: {}, clans: [], streak: {} };
      else if (url.pathname.endsWith("/strikes/tracking")) data = { clans: [] };
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(data),
      });
    });
    await page.goto(origin + "/strikes?activity_view=replacements");
    const inline = page.getByRole("region", {
      name: "Find slots",
      exact: true,
    });
    const weights = inline.locator('[name="recruit-weights"]');
    await weights.waitFor();
    assert.equal(
      await page
        .getByRole("button", { name: "Find slots", exact: true })
        .count(),
      0,
    );
    assert.equal(slotFetches, 0, "Empty inline search stays idle");
    await weights.fill("143, 173");
    await page.locator(".strike-slot-group").first().waitFor();
    assert.equal(
      slotFetches,
      1,
      "Typing automatically runs one read-only search",
    );

    // 241 moved clan selection inline. The checkbox still receives a real tap.
    await inline
      .locator(".strike-shared-filter")
      .first()
      .locator("summary")
      .tap();
    await inline.getByRole("searchbox", { name: "Find a clan" }).fill("Alpha");
    const clan = inline.getByRole("checkbox", { name: /Fixture FWA Alpha/ });
    await clan.tap();
    assert.equal(await clan.isChecked(), true);
    await page.waitForFunction(
      () => new URL(location.href).searchParams.get("clans") === "#PQQ",
    );
    await inline
      .locator(".strike-shared-filter")
      .first()
      .locator("summary")
      .tap();
    await page.waitForFunction(() =>
      [...document.querySelectorAll(".strike-slot-group li")].every(
        (node) => !node.textContent.includes("Filler two"),
      ),
    );
    assert((await inline.locator(".strike-slot-group li").count()) > 0);

    // Member selection now uses SearchPicker's phone sheet, not Select member.
    await inline.locator(".search-picker-trigger").tap();
    const picker = page.getByRole("dialog", { name: "Recruit", exact: true });
    await picker
      .getByRole("combobox", { name: "Search recruit", exact: true })
      .fill("slayer");
    await picker
      .getByRole("option", { name: /slayer/ })
      .first()
      .tap();
    await picker.waitFor({ state: "hidden" });
    assert.match(
      await inline.locator(".search-picker-trigger").textContent(),
      /slayer/,
    );
    await page.waitForFunction(
      () =>
        new URL(location.href).searchParams.get("slot_member") ===
        "100000000000000001",
    );
    await page.locator(".strike-slot-group").first().waitFor();
    const searchUrl = page.url();
    const selectedResults = await inline
      .locator(".strike-slot-group")
      .allTextContents();
    await page.screenshot({ path: path.join(output, "360-selected.png") });

    // Current history belongs to Filters and account details. Back from either
    // must return to the inline search with its selections and results intact.
    await page.getByRole("button", { name: "Filters · 1", exact: true }).tap();
    await page
      .getByRole("dialog", { name: "Filter accounts", exact: true })
      .waitFor();
    await page.goBack();
    await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    assert.equal(page.url(), searchUrl);
    assert.equal(await weights.inputValue(), "143, 173");
    assert.deepEqual(
      await inline.locator(".strike-slot-group").allTextContents(),
      selectedResults,
    );
    await inline.locator(".strike-slot-group li button").first().tap();
    await page.waitForFunction(
      () => new URL(location.href).searchParams.get("tag") === "#PYY",
    );
    await page.getByText("Activity details", { exact: true }).waitFor();
    await page.goBack();
    await inline.waitFor();
    await page.waitForFunction(
      () => !new URL(location.href).searchParams.has("tag"),
    );
    assert.equal(page.url(), searchUrl);
    assert.equal(await weights.inputValue(), "143, 173");
    await inline
      .locator(".strike-shared-filter")
      .first()
      .locator("summary")
      .tap();
    assert.equal(
      await inline
        .getByRole("checkbox", { name: /Fixture FWA Alpha/ })
        .isChecked(),
      true,
    );
    assert.match(
      await inline.locator(".search-picker-trigger").textContent(),
      /slayer/,
    );
    assert.deepEqual(
      await inline.locator(".strike-slot-group").allTextContents(),
      selectedResults,
    );

    // Settle the automatic search before checking that resizing itself does
    // not fetch, introduce a modal, or lose draft/selection/results/URL state.
    await weights.fill("150, 160");
    await inline.getByRole("heading", { name: "150k", exact: true }).waitFor();
    await inline.getByRole("heading", { name: "160k", exact: true }).waitFor();
    const fetchesBefore = slotFetches;
    const resizeUrl = page.url();
    const resizeResults = await inline
      .locator(".strike-slot-group")
      .allTextContents();
    for (const width of [1100, 360, 1100, 360]) {
      await page.setViewportSize({ width, height: 800 });
      await page.waitForTimeout(150);
      assert.equal(
        await page.locator("dialog[open]").count(),
        0,
        "resizing does not open a panel",
      );
      assert.equal(
        await weights.inputValue(),
        "150, 160",
        "resizing keeps typed weights",
      );
      assert.equal(
        await inline
          .getByRole("checkbox", { name: /Fixture FWA Alpha/ })
          .isChecked(),
        true,
      );
      assert.match(
        await inline.locator(".search-picker-trigger").textContent(),
        /slayer/,
      );
      assert.deepEqual(
        await inline.locator(".strike-slot-group").allTextContents(),
        resizeResults,
      );
      assert.equal(page.url(), resizeUrl);
    }
    assert.equal(slotFetches, fetchesBefore, "resizing does not fetch");
    assert.deepEqual(externalRequests, []);
    assert.equal(
      JSON.stringify(accounts),
      fixtureBefore,
      "Read-only search changed fixture data",
    );
    await page.screenshot({ path: path.join(output, "360-resized.png") });
    assert.deepEqual(errors, []);
    const evidence = {
      slotFetches,
      resizeFetches: slotFetches - fetchesBefore,
      externalRequests,
      errors,
      searchUrl,
      resizeUrl,
      selectedResults,
      resizeResults,
    };
    fs.writeFileSync(
      path.join(output, "evidence.json"),
      JSON.stringify(evidence, null, 2),
    );
    console.log(JSON.stringify(evidence));
  } finally {
    await browser.close();
    await new Promise((resolve) => server.close(resolve));
  }
})().catch((error) => {
  console.error(error);
  server.close();
  process.exitCode = 1;
});
