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
const clans = ["Alpha", "Beta", "Fresh"].map((name, index) => ({
  tag: ["#AAA", "#BBB", "#CCC"][index],
  name,
  type: "FWA",
  logo: "",
  revision: "clan-r1",
}));
const channels = [{ id: "111111111111111111", name: "war-room", type: 0 }];
const generated_at = "2026-12-08T12:00:00Z";
const settings = (index: number) => ({
  enabled: index === 0,
  channel_id: index === 2 ? "" : channels[0].id,
  war_started: true,
  minutes: [60],
  audience: "remaining",
});
const overview = () => ({
  generated_at,
  clans: clans.map((clan, index) => ({
    clan,
    settings: settings(index),
    revision: "settings-r1",
    health: {
      category: index === 2 ? "not_configured" : index ? "off" : "tracking",
      label: "State",
      detail: "",
    },
    checked_at: generated_at,
    last_delivery: index
      ? null
      : { at: generated_at, status: "sent", event: "battle" },
  })),
  counts: { sent: 7, skipped: 1, failed: 0, uncertain: 0 },
  days: 3,
});
const transport = vi.mocked(api);
let host: HTMLDivElement, root: Root;
const open = vi.fn();
const props = {
  active: true,
  clans,
  channels,
  channelsReady: true,
  choicesError: "",
  onRetryChoices: vi.fn(),
  canViewWarPlans: true,
  returnTag: null,
  onAdd: vi.fn(),
  onOpenLog: open,
};
const button = (name: string) =>
  [...host.querySelectorAll<HTMLButtonElement>("button, a")].find(
    (item) =>
      (name.startsWith("Filters")
        ? item.getAttribute("aria-label")
        : item.textContent?.replace(/\s+/g, " ").trim()) === name,
  )!;
async function render() {
  await act(async () => root.render(<ClanLogsOverview {...props} />));
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/clans/logs?type=war-reminders");
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  open.mockReset();
  transport.mockReset();
  transport.mockImplementation(async (path, method) => {
    if (method)
      return {
        settings: { ...settings(0), enabled: false },
        revision: "settings-r2",
      };
    if (path.includes("fwa-war-plans"))
      return {
        generated_at,
        auto_post: true,
        unavailable: [],
        clans: clans.map((clan, i) => ({
          ...clan,
          state: "sent",
          settings: { enabled: i === 0 },
          revision: "settings-r1",
          channel_id: i === 2 ? null : channels[0].id,
          sent_at: generated_at,
        })),
      };
    if (path.includes("th-upgrade-alerts"))
      return {
        generated_at,
        clans: clans.map((clan, i) => ({
          ...clan,
          chat_channel_id: i === 2 ? "" : channels[0].id,
          settings: { enabled: i === 0 },
          revision: "settings-r1",
          last_alert: i === 2 ? null : { state: "sent", sent_at: generated_at },
        })),
      };
    return overview();
  });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
it("uses shared cards, count chips and unset fold for every type", async () => {
  await render();
  for (const [label, id, editable] of [
    ["War reminders", "war-reminders", true],
    ["War feed", "war-feed", true],
    ["FWA war plans", "fwa-war-plans", true],
    ["TH upgrades", "th-upgrades", true],
  ] as const) {
    await act(async () => button(label).click());
    expect(location.search).toContain("type=" + id);
    expect(host.querySelectorAll(".overview-row")).toHaveLength(3);
    expect(
      host.querySelector(".overview-not-set-up summary")?.textContent,
    ).toContain("1 clan not set up");
    const fresh = [...host.querySelectorAll(".overview-row")].find((row) =>
      row.textContent?.includes("Fresh"),
    )!;
    expect(fresh.textContent?.replace(/\s+/g, " ")).toContain(
      "Not set up · Select a channel",
    );
    expect(fresh.textContent).not.toMatch(
      /War start|before end|When a|No alerts|No channel|State/,
    );
    expect(fresh.querySelectorAll("a")).toHaveLength(1);
    expect(fresh.querySelector("input")).toBeNull();
    expect(host.querySelectorAll('input[role="switch"]').length > 0).toBe(
      editable,
    );
    expect(host.querySelectorAll("details.clan-log-family")).toHaveLength(0);
    const status = host.querySelector('[aria-label$=" status"]')!;
    expect(status.textContent).toContain("All 3");
    expect(status.textContent).toContain("Not set up 1");
  }
  expect(transport.mock.calls.every((call) => !call[1])).toBe(true);
});
it("restores search and status and exposes the visible order to the editor", async () => {
  history.replaceState(
    {},
    "",
    "/clans/logs?type=war-feed&status=enabled&q=Alpha",
  );
  await render();
  expect(
    host.querySelector<HTMLInputElement>('input[type="search"]')?.value,
  ).toBe("Alpha");
  expect(host.querySelectorAll(".overview-row")).toHaveLength(1);
  await act(async () => button("Edit").click());
  expect(open).toHaveBeenCalledWith(clans[0], "War feed", ["#AAA"]);
});
it("shows unset rows directly for Not set up with one setup link", async () => {
  history.replaceState(
    {},
    "",
    "/clans/logs?type=war-reminders&status=not_set_up",
  );
  await render();
  expect(host.querySelector(".overview-not-set-up")).toBeNull();
  expect(host.querySelectorAll(".overview-row")).toHaveLength(1);
  await act(async () =>
    host.querySelector<HTMLAnchorElement>("a.overview-setup-link")!.click(),
  );
  expect(open).toHaveBeenCalledWith(clans[2], "War reminders", ["#CCC"]);
});
it("preserves the existing toggle payload and revision", async () => {
  await render();
  await act(async () =>
    host.querySelector<HTMLInputElement>('input[role="switch"]')!.click(),
  );
  expect(transport.mock.calls.find(([, method]) => method === "PUT")).toEqual([
    "/manage/clans/%23AAA/war-reminders",
    "PUT",
    { settings: { ...settings(0), enabled: false }, revision: "settings-r1" },
  ]);
});
it("keeps last good cards on an outage and clears them on denial", async () => {
  await render();
  transport.mockRejectedValueOnce(new Error("Fixture unavailable"));
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        '[aria-label="Refresh reminder summaries"]',
      )!
      .click(),
  );
  expect(host.querySelectorAll(".overview-row")).toHaveLength(3);
  expect(host.textContent).toContain("Showing the last loaded overview.");
  transport.mockRejectedValueOnce(new ApiError("Denied", 403));
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        '[aria-label="Refresh reminder summaries"]',
      )!
      .click(),
  );
  expect(host.querySelectorAll(".overview-row")).toHaveLength(0);
});
it("permits new registry types and hides types outside access", async () => {
  const extra = {
    id: "fixture",
    name: "Fixture log",
    group: "Other",
    endpoint: "/fixture",
    applies: () => true,
    load: () => [
      {
        id: "fixture",
        name: "Fixture log",
        group: "Other",
        clan: clans[0],
        enabled: true,
        channelId: channels[0].id,
        needsChannel: true,
        cadence: "Fixture cadence",
        postedAt: null,
        editor: "/clans/%23AAA/channels",
      },
    ],
  };
  await act(async () =>
    root.render(
      <ClanLogsOverview
        {...props}
        canViewWarPlans={false}
        registry={[...logTypes, extra]}
      />,
    ),
  );
  expect(button("FWA war plans")).toBeUndefined();
  await act(async () => button("Fixture log").click());
  expect(host.querySelectorAll(".overview-row")).toHaveLength(1);
  expect(host.textContent).toContain("Fixture cadence");
  expect(
    transport.mock.calls.some(([path]) => path.includes("fwa-war-plans")),
  ).toBe(false);
});

it("keeps native setup links on clan Channels with the current origin", async () => {
  history.replaceState(
    {},
    "",
    "/clans/logs?type=fwa-war-plans&status=not_set_up",
  );
  let scroll = 20;
  await act(async () =>
    root.render(
      <ClanLogsOverview
        {...props}
        editorHref={(clan, section, tags) =>
          `/clans/${encodeURIComponent(clan.tag)}/channels?from=${encodeURIComponent(`/clans/logs?type=fwa-war-plans&status=not_set_up&scroll=${scroll}`)}&section=${encodeURIComponent(section)}&tags=${tags.join(",")}`
        }
      />,
    ),
  );
  const link = host.querySelector<HTMLAnchorElement>("a.overview-setup-link")!;
  expect(link.getAttribute("href")).toContain("/clans/%23CCC/channels?from=");
  expect(decodeURIComponent(link.getAttribute("href")!)).toContain("scroll=20");
  scroll = 90;
  await act(async () =>
    link.dispatchEvent(new Event("pointerdown", { bubbles: true })),
  );
  expect(decodeURIComponent(link.getAttribute("href")!)).toContain("scroll=90");
  link.dispatchEvent(new MouseEvent("click", { bubbles: true, ctrlKey: true }));
  expect(open).not.toHaveBeenCalled();
});
it("uses per-clan Channels for unset FWA without a route override", async () => {
  history.replaceState(
    {},
    "",
    "/clans/logs?type=fwa-war-plans&status=not_set_up",
  );
  await render();
  expect(
    host.querySelector("a.overview-setup-link")?.getAttribute("href"),
  ).toBe("/clans/%23CCC/channels");
});

it("keeps configured FWA Edit on its global settings when an origin callback is supplied", async () => {
  history.replaceState({}, "", "/clans/logs?type=fwa-war-plans");
  const editorHref = vi.fn(() => "/clans/%23CCC/channels?from=fixture-origin");
  await act(async () =>
    root.render(<ClanLogsOverview {...props} editorHref={editorHref} />),
  );
  const configured = host.querySelector<HTMLAnchorElement>(
    '[aria-label="Edit war plans for Alpha"]',
  )!;
  expect(configured.getAttribute("href")).toBe("/server/fwa?points=settings");
  const unset = host.querySelector<HTMLAnchorElement>("a.overview-setup-link")!;
  expect(unset.getAttribute("href")).toBe(
    "/clans/%23CCC/channels?from=fixture-origin",
  );
  await act(async () => unset.click());
  expect(open).toHaveBeenCalledWith(clans[2], "Channels", [
    "#AAA",
    "#BBB",
    "#CCC",
  ]);
});
it("uses one state slot and Edit part across all four card types, with shared switches", async () => {
  for (const type of [
    "war-reminders",
    "war-feed",
    "fwa-war-plans",
    "th-upgrades",
  ]) {
    history.replaceState({}, "", "/clans/logs?type=" + type);
    await act(async () =>
      root.render(<ClanLogsOverview key={type} {...props} />),
    );
    const row = host.querySelector<HTMLLIElement>(".overview-row")!;
    expect(row.querySelector(".overview-row-name strong")?.textContent).toBe(
      "Alpha",
    );
    expect(row.querySelector(".overview-row-line")).not.toBeNull();
    expect(row.querySelector(".overview-edit-link")).not.toBeNull();
    const slot = row.querySelector(".overview-row-state")!;
    expect(slot.querySelector('[role="switch"]')).not.toBeNull();
    expect(slot.querySelector(".roster-ui-status")).toBeNull();
    expect(row.querySelector(".upgrade-history")).toBeNull();
    expect(row.textContent).not.toContain("Auto-post on for all FWA clans");
    expect(row.textContent).not.toContain("(estimated)");
  }
});
it("preserves the estimate in the accessible time description", async () => {
  history.replaceState({}, "", "/clans/logs?type=fwa-war-plans");
  await render();
  expect(
    host
      .querySelector('time[aria-description="Estimated post time"]')
      ?.getAttribute("title"),
  ).toContain("Estimated post time");
  expect(host.textContent).not.toContain("(estimated)");
});
it("keeps an unset TH channel link separate from the configured editor section", async () => {
  const registry = logTypes.map((type) =>
    type.id === "th-upgrades"
      ? {
          ...type,
          overview: { ...type.overview!, section: "War feed" as const },
        }
      : type,
  );
  history.replaceState({}, "", "/clans/logs?type=th-upgrades");
  await act(async () =>
    root.render(
      <ClanLogsOverview
        {...props}
        registry={registry}
        editorHref={(clan, section) =>
          "/fixture/" + encodeURIComponent(clan.tag) + "/" + section
        }
      />,
    ),
  );
  const configured = host.querySelector<HTMLAnchorElement>(
    '[data-clan-edit="#AAA"]',
  )!;
  expect(configured.getAttribute("href")).toContain("/War feed");
  const setup = host.querySelector<HTMLAnchorElement>(".overview-setup-link")!;
  expect(setup.getAttribute("href")).toContain("/Channels");
});

it("places counted status scopes in the shared toolbar before Filters", async () => {
  await render();
  const toolbar = host.querySelector(".list-toolbar")!;
  const children = [...toolbar.children];
  expect(children[0].querySelector('input[type="search"]')).not.toBeNull();
  expect(children[0].querySelector("svg")).not.toBeNull();
  expect(children[1].getAttribute("role")).toBe("group");
  expect(children[1].textContent).toContain("All 3");
  expect(children[1].textContent).toContain("On 1");
  expect(children[1].textContent).toContain("Off 1");
  expect(children[1].textContent).toContain("Not set up 1");
  expect(children[1].textContent).toContain("Needs attention");
  expect(children[2].classList.contains("list-toolbar-tools")).toBe(true);
  expect(children[2].firstElementChild?.getAttribute("aria-label")).toBe(
    "Filters",
  );
  await act(async () => button("Off 1").click());
  expect(location.search).toContain("status=off");
  expect(host.querySelectorAll(".overview-row")).toHaveLength(1);
  expect(host.querySelector(".overview-row")?.textContent).toContain("Beta");
  expect(transport.mock.calls.every((call) => !call[1])).toBe(true);
});
