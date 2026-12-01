/* npm run test:layout: isolated fixture, working-tree backend and frontend, no live services. */
const { spawn, spawnSync } = require("node:child_process");
const { mkdtempSync, existsSync, rmSync } = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const root = path.resolve(__dirname, "../../..");
const temp = mkdtempSync(path.join(os.tmpdir(), "wu-card-layout-"));
const chrome = process.env.CHROME_PATH || "/usr/bin/google-chrome";
if (!existsSync(chrome)) {
  console.log(
    `SKIP test:layout: Chrome not found at ${chrome}. Set CHROME_PATH to an installed Chrome.`,
  );
  rmSync(temp, { recursive: true, force: true });
  process.exit(2);
}
const port = Number(process.env.WU_LAYOUT_PLAYER_PORT || 8952);
const python =
  process.env.WU_TEST_PYTHON || path.join(root, ".venv/bin/python");
if (!existsSync(python)) {
  console.error(
    `Cannot run test:layout: Python interpreter not found at ${python}. Set WU_TEST_PYTHON to the backend test environment.`,
  );
  rmSync(temp, { recursive: true, force: true });
  process.exit(1);
}

function spawnFixture(interpreter, args, options) {
  const selectedPort = Number(args.at(-1));
  const probe = spawnSync(
    interpreter,
    [
      "-I",
      "-c",
      "import socket,sys; s=socket.socket(); s.bind(('127.0.0.1',int(sys.argv[1]))); s.close()",
      String(selectedPort),
    ],
    { encoding: "utf8" },
  );
  if (probe.status !== 0)
    throw new Error(
      `Fixture port ${selectedPort} is occupied; refusing to contact another server`,
    );
  return spawn(interpreter, args, options);
}

const server = spawnFixture(
  python,
  [
    "-I",
    path.join(__dirname, "fixtures/player_cards.py"),
    path.join(root, "web/cwl/dist"),
    String(port),
  ],
  {
    env: { PATH: process.env.PATH, HOME: temp, WU_FIXTURE_BACKEND: root },
    stdio: ["ignore", "pipe", "inherit"],
  },
);
let started = false;
const timer = setTimeout(() => {
  console.error("Fixture startup timed out");
  server.kill();
  process.exitCode = 1;
}, 30000);
server.stdout.on("data", (chunk) => {
  if (started || !chunk.toString().includes('"ready": true')) return;
  started = true;
  clearTimeout(timer);
  const test = spawn(
    process.execPath,
    [path.join(__dirname, "player-card-line2.browser.cjs"), String(port)],
    { stdio: "inherit", env: process.env },
  );
  test.on("exit", (code) => {
    if (code) {
      process.exitCode = code;
      server.kill();
      return;
    }
    const tourPort = Number(process.env.WU_LAYOUT_TOUR_PORT || 8976);
    const tourServer = spawnFixture(
      python,
      [
        "-I",
        path.join(__dirname, "fixtures/tour_deadline.py"),
        path.join(root, "web/cwl/dist"),
        String(tourPort),
      ],
      {
        env: { PATH: process.env.PATH, HOME: temp, WU_FIXTURE_BACKEND: root },
        stdio: ["ignore", "ignore", "inherit"],
      },
    );
    const runTour = async () => {
      try {
        await new Promise((resolve) => setTimeout(resolve, 300));
        let ready = false;
        for (let i = 0; i < 100; i++) {
          if (tourServer.exitCode !== null)
            throw new Error("Tour fixture exited before readiness");
          try {
            ready = (await fetch(`http://127.0.0.1:${tourPort}/api/cwl/config`))
              .ok;
          } catch {
            /* starting */
          }
          if (ready) break;
          await new Promise((resolve) => setTimeout(resolve, 200));
        }
        if (!ready) throw new Error("Tour fixture startup timed out");
        for (const script of [
          "member-tour.browser.cjs",
          "member-tour-cleanup.browser.cjs",
          "signup-card.browser.cjs",
          "signup-location.browser.cjs",
          "signup-polish.browser.cjs",
          "owner-prank-art.browser.cjs",
        ]) {
          const code = await new Promise((resolve) => {
            const child = spawn(
              process.execPath,
              [path.join(__dirname, script), String(tourPort)],
              { stdio: "inherit", env: process.env },
            );
            child.on("exit", resolve);
          });
          if (code) {
            process.exitCode = code;
            break;
          }
        }
        if (!process.exitCode) {
          const staffPort = Number(process.env.WU_LAYOUT_STAFF_PORT || 8981);
          const staffServer = spawnFixture(
            python,
            [
              "-I",
              path.join(__dirname, "fixtures/staff_nav.py"),
              path.join(root, "web/cwl/dist"),
              String(staffPort),
            ],
            {
              env: {
                PATH: process.env.PATH,
                HOME: temp,
                WU_FIXTURE_BACKEND: root,
              },
              stdio: ["ignore", "ignore", "inherit"],
            },
          );
          try {
            let ready = false;
            for (let attempt = 0; attempt < 100; attempt++) {
              if (staffServer.exitCode !== null)
                throw new Error("Staff fixture exited");
              try {
                ready = (
                  await fetch(`http://127.0.0.1:${staffPort}/api/cwl/config`)
                ).ok;
              } catch {
                /* Fixture startup. */
              }
              if (ready) break;
              await new Promise((resolve) => setTimeout(resolve, 200));
            }
            if (!ready) throw new Error("Staff fixture startup timed out");
            const code = await new Promise((resolve) => {
              const child = spawn(
                process.execPath,
                [
                  path.join(__dirname, "staff-nav.browser.cjs"),
                  String(staffPort),
                ],
                { stdio: "inherit", env: process.env },
              );
              child.on("exit", resolve);
            });
            if (code) process.exitCode = code;
          } finally {
            staffServer.kill();
          }
        }
        // Keep the production-shaped 125-account density gate in the standard suite,
        // while functional readability scenarios retain their fixture banner/status.
        if (!process.exitCode) {
          const code = await new Promise((resolve, reject) => {
            const child = spawn(
              process.execPath,
              [
                path.join(__dirname, "run-less-on-top-layout.cjs"),
                "--roster-density-only",
              ],
              {
                stdio: "inherit",
                env: {
                  ...process.env,
                  WU_LAYOUT_DIST: path.join(root, "web/cwl/dist"),
                  WU_LAYOUT_OUTPUT: path.join(
                    root,
                    ".local",
                    "layout-roster-density",
                  ),
                },
              },
            );
            child.once("exit", resolve);
            child.once("error", reject);
          });
          if (code !== 0) process.exitCode = code || 1;
        }
        if (!process.exitCode) {
          const readabilityPort = Number(
            process.env.WU_LAYOUT_READABILITY_PORT || 8986,
          );
          await new Promise((resolve, reject) => {
            const probe = require("node:net").createServer();
            probe.once("error", reject);
            probe.listen(readabilityPort, "127.0.0.1", () =>
              probe.close(resolve),
            );
          });
          const readabilityServer = spawnFixture(
            python,
            [
              "-I",
              path.join(__dirname, "fixtures/roster_readability.py"),
              path.join(root, "web/cwl/dist"),
              String(readabilityPort),
            ],
            {
              env: {
                PATH: process.env.PATH,
                HOME: temp,
                WU_FIXTURE_BACKEND: root,
              },
              stdio: ["ignore", "ignore", "inherit"],
            },
          );
          try {
            let ready = false;
            for (let attempt = 0; attempt < 100; attempt++) {
              if (readabilityServer.exitCode !== null)
                throw new Error("Readability fixture exited");
              try {
                ready = (
                  await fetch(
                    `http://127.0.0.1:${readabilityPort}/api/cwl/config`,
                  )
                ).ok;
              } catch {
                /* Fixture startup. */
              }
              if (ready) break;
              await new Promise((resolve) => setTimeout(resolve, 200));
            }
            if (!ready)
              throw new Error("Readability fixture startup timed out");
            for (const script of [
              "roster-readability.browser.cjs",
              "cwl-step-status.browser.cjs",
            ]) {
              const code = await new Promise((resolve) => {
                const child = spawn(
                  process.execPath,
                  [path.join(__dirname, script), String(readabilityPort)],
                  { stdio: "inherit", env: process.env },
                );
                child.on("exit", resolve);
              });
              if (code) {
                process.exitCode = code;
                break;
              }
            }
          } finally {
            readabilityServer.kill();
          }
        }
        if (!process.exitCode) {
          const hotfixPort = Number(process.env.WU_LAYOUT_HOTFIX_PORT || 8988);
          await new Promise((resolve, reject) => {
            const probe = require("node:net").createServer();
            probe.once("error", reject);
            probe.listen(hotfixPort, "127.0.0.1", () => probe.close(resolve));
          });
          const hotfixServer = spawnFixture(
            python,
            [
              "-I",
              path.join(__dirname, "fixtures/roster_hotfix.py"),
              path.join(root, "web/cwl/dist"),
              String(hotfixPort),
            ],
            {
              env: {
                PATH: process.env.PATH,
                HOME: temp,
                WU_FIXTURE_BACKEND: root,
              },
              stdio: ["ignore", "ignore", "inherit"],
            },
          );
          try {
            let ready = false;
            for (let attempt = 0; attempt < 100; attempt++) {
              if (hotfixServer.exitCode !== null)
                throw new Error("Hotfix fixture exited");
              try {
                ready = (
                  await fetch(`http://127.0.0.1:${hotfixPort}/api/cwl/config`)
                ).ok;
              } catch {
                /* Starting isolated fixture. */
              }
              if (ready) break;
              await new Promise((resolve) => setTimeout(resolve, 200));
            }
            if (!ready) throw new Error("Hotfix fixture startup timed out");
            const code = await new Promise((resolve) => {
              const child = spawn(
                process.execPath,
                [
                  path.join(__dirname, "roster-hotfix.browser.cjs"),
                  String(hotfixPort),
                ],
                { stdio: "inherit", env: process.env },
              );
              child.on("exit", resolve);
            });
            if (code) process.exitCode = code;
          } finally {
            hotfixServer.kill();
          }
        }
        if (!process.exitCode) {
          const totalsPort = Number(process.env.WU_LAYOUT_TOTALS_PORT || 8987);
          await new Promise((resolve, reject) => {
            const probe = require("node:net").createServer();
            probe.once("error", reject);
            probe.listen(totalsPort, "127.0.0.1", () => probe.close(resolve));
          });
          const totalsServer = spawnFixture(
            python,
            [
              "-I",
              path.join(__dirname, "fixtures/weight_totals.py"),
              path.join(root, "web/cwl/dist"),
              String(totalsPort),
            ],
            {
              env: {
                PATH: process.env.PATH,
                HOME: temp,
                WU_FIXTURE_BACKEND: root,
              },
              stdio: ["ignore", "ignore", "inherit"],
            },
          );
          try {
            let ready = false;
            for (let attempt = 0; attempt < 100; attempt++) {
              if (totalsServer.exitCode !== null)
                throw new Error("Weight totals fixture exited");
              try {
                ready = (
                  await fetch(`http://127.0.0.1:${totalsPort}/api/cwl/config`)
                ).ok;
              } catch {
                /* Starting isolated fixture. */
              }
              if (ready) break;
              await new Promise((resolve) => setTimeout(resolve, 200));
            }
            if (!ready)
              throw new Error("Weight totals fixture startup timed out");
            const code = await new Promise((resolve) => {
              const child = spawn(
                process.execPath,
                [
                  path.join(__dirname, "weight-totals.browser.cjs"),
                  String(totalsPort),
                ],
                { stdio: "inherit", env: process.env },
              );
              child.on("exit", resolve);
            });
            if (code !== 0) process.exitCode = code || 1;
          } finally {
            totalsServer.kill();
          }
        }
        if (!process.exitCode) {
          const moderationPort = Number(
            process.env.WU_LAYOUT_MODERATION_PORT || 8983,
          );
          await new Promise((resolve, reject) => {
            const probe = require("node:net").createServer();
            probe.once("error", reject);
            probe.listen(moderationPort, "127.0.0.1", () =>
              probe.close(resolve),
            );
          });
          const moderationServer = spawnFixture(
            python,
            [
              "-I",
              path.join(__dirname, "fixtures/moderation_logs.py"),
              path.join(root, "web/cwl/dist"),
              String(moderationPort),
            ],
            {
              env: {
                PATH: process.env.PATH,
                HOME: temp,
                WU_FIXTURE_BACKEND: root,
              },
              stdio: ["ignore", "ignore", "inherit"],
            },
          );
          try {
            let ready = false;
            for (let attempt = 0; attempt < 100; attempt++) {
              if (moderationServer.exitCode !== null)
                throw new Error("Moderation fixture exited");
              try {
                ready = (
                  await fetch(
                    `http://127.0.0.1:${moderationPort}/api/cwl/config`,
                  )
                ).ok;
              } catch {
                /* Starting isolated fixture. */
              }
              if (ready) break;
              await new Promise((resolve) => setTimeout(resolve, 200));
            }
            if (!ready) throw new Error("Moderation fixture startup timed out");
            const code = await new Promise((resolve) => {
              const child = spawn(
                process.execPath,
                [
                  path.join(__dirname, "moderation-logs.browser.cjs"),
                  String(moderationPort),
                ],
                { stdio: "inherit", env: process.env },
              );
              child.on("exit", resolve);
            });
            if (code !== 0) process.exitCode = code || 1;
          } finally {
            moderationServer.kill();
          }
        }
      } catch (error) {
        console.error(error);
        process.exitCode = 1;
      } finally {
        tourServer.kill();
        server.kill();
      }
    };
    void runTour();
  });
});
server.on("exit", (code) => {
  clearTimeout(timer);
  if (!started) process.exitCode = code || 1;
  rmSync(temp, { recursive: true, force: true });
});
process.on("SIGINT", () => server.kill());
