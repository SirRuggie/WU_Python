// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanLogsOverview from "./ClanLogsOverview";
import { logTypes } from "./logTypes";
import { api, ApiError } from "../api";
vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  api: vi.fn(),
}));
const clan = {
  tag: "#AAA",
  name: "Alpha",
  type: "FWA",
  logo: "",
  revision: "clan-r1",
};
const channel = { id: "111111111111111111", name: "war-room", type: 0 };
const generated_at = "2026-12-09T12:00:00Z";
const fixtureClans = [clan];
const fixtureChannels = [channel];
const transport = vi.mocked(api);
const openFwaSettings = vi.fn();
let host: HTMLDivElement, root: Root;
const response = (
  _type: string,
  enabled = true,
  revision = "r1",
  auto_post: boolean | undefined = true,
) => ({
  generated_at,
  auto_post,
  clans: [
    {
      ...clan,
      settings: { enabled },
      revision,
      state: "sent",
      channel_id: channel.id,
      sent_at: generated_at,
      chat_channel_id: channel.id,
      last_alert: { state: "sent", sent_at: generated_at },
    },
  ],
});
function render(
  type = "fwa-war-plans",
  key = "view",
  inApp = true,
  onOpenFwaSettings = openFwaSettings,
) {
  history.replaceState({}, "", "/clans/logs?type=" + type);
  return act(async () =>
    root.render(
      <ClanLogsOverview
        key={key}
        active
        clans={fixtureClans}
        channels={fixtureChannels}
        channelsReady
        choicesError=""
        onRetryChoices={vi.fn()}
        canViewWarPlans
        onOpenFwaPointsSettings={inApp ? onOpenFwaSettings : undefined}
        returnTag={null}
        onAdd={vi.fn()}
        onOpenLog={vi.fn()}
        registry={logTypes.filter((item) => item.id === type)}
      />,
    ),
  );
}
const control = () => host.querySelector<HTMLInputElement>('[role="switch"]');
const clickSwitch = () => act(async () => control()!.click());
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  transport.mockReset();
  openFwaSettings.mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
it.each([
  ["fwa-war-plans", "fwa-war-plans", "FWA war plans"],
  ["th-upgrades", "th-upgrade-alerts", "TH upgrades"],
])(
  "saves only the selected %s clan enabled flag with its exact revision",
  async (type, slug, label) => {
    transport.mockImplementation(async (_path, method) =>
      method
        ? { settings: { enabled: false }, revision: "r2" }
        : response(type),
    );
    await render(type);
    expect(control()?.getAttribute("aria-label")).toBe(label + " for Alpha");
    await clickSwitch();
    expect(transport).toHaveBeenCalledWith(
      "/manage/" + slug + "/%23AAA",
      "PUT",
      { revision: "r1", settings: { enabled: false } },
    );
    expect(control()?.checked).toBe(false);
    expect(host.querySelector(".overview-row-line")?.textContent).toContain(
      "#war-room",
    );
    expect(transport.mock.calls.filter((call) => call[1])).toHaveLength(1);
    expect(
      transport.mock.calls.some(([path]) => path.includes("/operations/")),
    ).toBe(false);
  },
);
it("suppresses duplicate selections while a per-clan save is pending", async () => {
  let finish!: () => void;
  transport.mockImplementation(async (_path, method) =>
    method
      ? await new Promise((resolve) => {
          finish = () =>
            resolve({ settings: { enabled: false }, revision: "r2" });
        })
      : response("fwa-war-plans"),
  );
  await render();
  await act(async () => {
    control()!.click();
    control()!.click();
  });
  expect(control()?.disabled).toBe(true);
  expect(transport.mock.calls.filter((call) => call[1])).toHaveLength(1);
  await act(async () => finish());
  expect(control()?.checked).toBe(false);
});
it("reloads a conflicting row and leaves the conflict visible without retrying its save", async () => {
  let reads = 0;
  transport.mockImplementation(async (_path, method) => {
    if (method)
      throw new ApiError("Settings changed. Reload before saving.", 409);
    return response("fwa-war-plans", ++reads === 1, reads === 1 ? "r1" : "r2");
  });
  await render();
  await clickSwitch();
  expect(control()?.checked).toBe(false);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "Settings changed",
  );
  expect(reads).toBe(2);
  expect(transport.mock.calls.filter((call) => call[1])).toHaveLength(1);
});
it.each([401, 403])(
  "clears protected rows after a %i save failure",
  async (status) => {
    transport.mockImplementation(async (_path, method) => {
      if (method) throw new ApiError("Access unavailable.", status);
      return response("fwa-war-plans");
    });
    await render();
    await clickSwitch();
    expect(control()).toBeNull();
    expect(host.querySelector(".overview-row")).toBeNull();
    expect(host.textContent).toContain("Access unavailable.");
  },
);
it("retains the prior state and visible error after an uncertain save without automatically retrying", async () => {
  transport.mockImplementation(async (_path, method) => {
    if (method)
      throw new Error("Connection lost. Reload to check the saved value.");
    return response("fwa-war-plans");
  });
  await render();
  await clickSwitch();
  expect(control()?.checked).toBe(true);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "Connection lost",
  );
  expect(transport.mock.calls.filter((call) => call[1])).toHaveLength(1);
});
it("waits for a submitted save before reading a remounted overview", async () => {
  let enabled = true,
    finish!: () => void;
  transport.mockImplementation(async (_path, method) =>
    method
      ? await new Promise((resolve) => {
          finish = () => {
            enabled = false;
            resolve({ settings: { enabled }, revision: "r2" });
          };
        })
      : response("fwa-war-plans", enabled, enabled ? "r1" : "r2"),
  );
  await render();
  await clickSwitch();
  await act(async () => root.render(null));
  await render("fwa-war-plans", "returned");
  expect(control()).toBeNull();
  expect(transport.mock.calls.filter((call) => !call[1])).toHaveLength(1);
  await act(async () => finish());
  expect(control()?.checked).toBe(false);
  expect(transport.mock.calls.filter((call) => call[1])).toHaveLength(1);
});
it("supersedes an older overview response when the save completes", async () => {
  let reads = 0,
    enabled = true,
    finishOld!: () => void,
    finishSave!: () => void;
  transport.mockImplementation(async (_path, method) => {
    if (method)
      return await new Promise((resolve) => {
        finishSave = () => {
          enabled = false;
          resolve({ settings: { enabled }, revision: "r2" });
        };
      });
    if (++reads === 2)
      return await new Promise((resolve) => {
        finishOld = () => resolve(response("fwa-war-plans"));
      });
    return response("fwa-war-plans", enabled, enabled ? "r1" : "r2");
  });
  await render();
  await clickSwitch();
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        '[aria-label="Refresh war plans summaries"]',
      )!
      .click(),
  );
  await act(async () => finishSave());
  expect(control()?.checked).toBe(false);
  await act(async () => finishOld());
  expect(control()?.checked).toBe(false);
  expect(reads).toBe(3);
});
it.each([true, undefined, false])(
  "only shows the family master notice when its value is known Off (%s)",
  async (autoPost) => {
    transport.mockResolvedValue(
      response("fwa-war-plans", true, "r1", autoPost),
    );
    await render();
    expect(host.querySelectorAll('[role="switch"]')).toHaveLength(1);
    const links = [...host.querySelectorAll("a")].filter(
      (link) => link.textContent === "FWA points settings",
    );
    expect(links).toHaveLength(autoPost === false ? 1 : 0);
    if (autoPost === false)
      expect(host.textContent).toContain("Auto-post is off for all FWA clans");
  },
);
it("shows unavailable settings without inventing On or allowing a save", async () => {
  const value = response("fwa-war-plans");
  transport.mockResolvedValue({
    ...value,
    clans: [{ ...value.clans[0], settings: null, revision: null }],
    unavailable: [clan.tag],
  });
  await render();
  expect(control()).toBeNull();
  expect(host.querySelector(".overview-row-state")?.textContent).toBe(
    "Unknown",
  );
  expect(transport.mock.calls.filter((call) => call[1])).toHaveLength(0);
});
it("uses known summary totals and last sent in the shared summary block", async () => {
  transport.mockResolvedValue({
    ...response("fwa-war-plans"),
    counts: { sent: 4, skipped: 2, failed: 1 },
    days: 3,
  });
  await render();
  const summary = [...host.querySelectorAll(".overview-last-sent")].map(
    (item) => item.textContent,
  );
  expect(
    summary.some((line) =>
      line?.includes("Last 3 days: 4 sent · 2 skipped · 1 failed"),
    ),
  ).toBe(true);
  expect(summary.some((line) => line?.startsWith("Last sent: Alpha"))).toBe(
    true,
  );
});
it("omits summary lines when the time window or delivery data is unknown", async () => {
  const value = response("fwa-war-plans");
  transport.mockResolvedValue({
    ...value,
    counts: { sent: 4, skipped: 2, failed: 1 },
    clans: [{ ...value.clans[0], state: "idle", sent_at: null }],
  });
  await render();
  expect(host.querySelector(".overview-last-sent")).toBeNull();
});
it("does not show a family Off notice from an unavailable family setting", async () => {
  transport.mockResolvedValue({
    ...response("fwa-war-plans", true, "r1", false),
    unavailable: ["auto_post"],
  });
  await render();
  expect(host.textContent).not.toContain("Auto-post is off for all FWA clans");
  expect(control()?.checked).toBe(true);
});

it("uses the gold dashboard link and handles a plain selection in app", async () => {
  transport.mockResolvedValue(response("fwa-war-plans", true, "r1", false));
  await render();
  const link = host.querySelector<HTMLAnchorElement>(
    'a[href="/server/fwa?points=settings"]',
  )!;
  expect(link.classList.contains("overview-edit-link")).toBe(true);
  const click = new MouseEvent("click", {
    bubbles: true,
    cancelable: true,
    button: 0,
  });
  await act(async () => {
    link.dispatchEvent(click);
  });
  expect(click.defaultPrevented).toBe(true);
  expect(openFwaSettings).toHaveBeenCalledTimes(1);
});
it.each([
  { ctrlKey: true },
  { metaKey: true },
  { shiftKey: true },
  { altKey: true },
  { button: 1 },
])(
  "preserves native link behavior for a modified selection (%j)",
  async (modifiers) => {
    transport.mockResolvedValue(response("fwa-war-plans", true, "r1", false));
    await render();
    const link = host.querySelector<HTMLAnchorElement>(
      'a[href="/server/fwa?points=settings"]',
    )!;
    const click = new MouseEvent("click", {
      bubbles: true,
      cancelable: true,
      ...modifiers,
    });
    await act(async () => {
      link.dispatchEvent(click);
    });
    expect(click.defaultPrevented).toBe(false);
    expect(openFwaSettings).not.toHaveBeenCalled();
    expect(link.getAttribute("href")).toBe("/server/fwa?points=settings");
  },
);

it("retains a working gold anchor for existing standalone callers", async () => {
  transport.mockResolvedValue(response("fwa-war-plans", true, "r1", false));
  await render("fwa-war-plans", "standalone", false);
  const link = host.querySelector<HTMLAnchorElement>(
    'a[href="/server/fwa?points=settings"]',
  )!;
  expect(link.classList.contains("overview-edit-link")).toBe(true);
  const click = new MouseEvent("click", {
    bubbles: true,
    cancelable: true,
    button: 0,
  });
  await act(async () => {
    link.dispatchEvent(click);
  });
  expect(click.defaultPrevented).toBe(false);
  expect(openFwaSettings).not.toHaveBeenCalled();
});

it("uses the latest navigation callback without reading the overview again on rerender", async () => {
  transport.mockResolvedValue(response("fwa-war-plans", true, "r1", false));
  const first = vi.fn(),
    second = vi.fn();
  await render("fwa-war-plans", "same-view", true, first);
  await render("fwa-war-plans", "same-view", true, second);
  expect(transport.mock.calls.filter((call) => !call[1])).toHaveLength(1);
  await act(async () =>
    host
      .querySelector<HTMLAnchorElement>(
        'a[href="/server/fwa?points=settings"]',
      )!
      .click(),
  );
  expect(first).not.toHaveBeenCalled();
  expect(second).toHaveBeenCalledTimes(1);
});
