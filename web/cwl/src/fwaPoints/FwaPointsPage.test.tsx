// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ServerManagement from "../ServerManagement";
import { ApiError } from "../api";
const transport = vi.hoisted(() => vi.fn());
vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  api: transport,
}));
vi.mock("../useCompactPreview", () => ({ default: () => false }));
const endpoint = "/manage/operations/fwa_points";
const section = {
  id: "fwa_points",
  label: "FWA points",
  description: "Shared settings",
  group: "War",
  endpoint,
  allowed: true,
};
const records = [
  { id: "settings", label: "Settings", endpoint: endpoint + "/settings" },
  { id: "P0Y", label: "Fixture one", endpoint: endpoint + "/P0Y" },
  { id: "Q2L", label: "Fixture two", endpoint: endpoint + "/Q2L" },
];
const saved = {
  ...section,
  revision: 7,
  fields: [
    {
      key: "enabled",
      label: "Monitoring enabled",
      type: "boolean",
      value: true,
      readonly: true,
    },
    {
      key: "auto_post",
      label: "Auto-post war plans",
      type: "boolean",
      value: false,
      description:
        "Posts Win, Lose and Blacklisted plans when the result is known.",
    },
  ],
  actions: [
    { id: "enable", label: "Resume monitoring" },
    { id: "disable", label: "Pause monitoring" },
  ],
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const button = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) =>
      node.textContent?.trim() === name ||
      node.getAttribute("aria-label") === name,
  )!;
async function click(name: string) {
  await act(async () => button(name).click());
}
async function render() {
  await act(async () => root.render(<ServerManagement area="fwa-settings" />));
}
async function open() {
  await render();
  await act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("button")]
      .find((node) => node.textContent?.startsWith("FWA points"))!
      .click(),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  window.history.replaceState({}, "", "/server/fwa");
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  window.requestAnimationFrame = (callback) =>
    window.setTimeout(() => callback(0), 0);
  transport.mockReset().mockImplementation(async (url, method, body) => {
    if (url === "/manage") return { sections: [section] };
    if (url === endpoint) return { ...section, documents: records, fields: [] };
    if (url === endpoint + "/settings")
      return method === "PATCH"
        ? {
            ...saved,
            revision: 8,
            fields: saved.fields.map((field) =>
              field.key === "auto_post"
                ? { ...field, value: body.values.auto_post }
                : field,
            ),
          }
        : saved;
    if (url === endpoint + "/P0Y")
      return {
        ...section,
        label: "Fixture one",
        revision: 1,
        readonly: true,
        fields: [
          {
            key: "verdict",
            label: "Latest result",
            type: "text",
            value: "Win",
          },
        ],
      };
    if (url === endpoint + "/Q2L") throw new Error("Fixture unavailable");
    if (method === "POST") return { message: "Saved" };
    return { entries: [] };
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
it("shows saved status and one confirmed action without loading hidden clans or history", async () => {
  await open();
  expect(host.querySelector("h1")?.textContent).toBe("FWA points");
  expect(host.textContent).toContain(
    "Watches points for every family FWA clan.",
  );
  expect(host.textContent).toContain("On");
  expect(button("Pause monitoring")).toBeTruthy();
  expect(button("Resume monitoring")).toBeUndefined();
  expect(host.querySelectorAll('input[type="checkbox"]')).toHaveLength(1);
  expect(button("Save changes")).toBeUndefined();
  expect(
    transport.mock.calls.some(
      ([url]) => url === endpoint + "/P0Y" || url.startsWith("/manage/history"),
    ),
  ).toBe(false);
  await click("Pause monitoring");
  expect(document.querySelector("dialog[open]")).toBeTruthy();
  expect(transport.mock.calls.some(([, method]) => method === "POST")).toBe(
    false,
  );
  await click("Cancel");
  expect(transport.mock.calls.some(([, method]) => method === "POST")).toBe(
    false,
  );
});
it("saves only explicit edits with revision and cancel restores the saved value", async () => {
  await open();
  const checkbox = () =>
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
  await act(async () => checkbox().click());
  expect(button("Save changes")).toBeTruthy();
  await click("Cancel");
  expect(checkbox().checked).toBe(false);
  await act(async () => checkbox().click());
  await act(async () => {
    button("Save changes").click();
    button("Save changes").click();
  });
  const calls = transport.mock.calls.filter(([, method]) => method === "PATCH");
  expect(calls).toHaveLength(1);
  expect(calls[0][2]).toMatchObject({
    revision: 7,
    values: { auto_post: true },
  });
  expect(checkbox().checked).toBe(true);
  expect(button("Save changes")).toBeUndefined();
});
it("preserves edits after a conflict", async () => {
  await open();
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) => {
    if (method === "PATCH") throw new ApiError("changed", 409);
    return original(url, method, body);
  });
  await act(async () =>
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click(),
  );
  await click("Save changes");
  expect(
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked,
  ).toBe(true);
  expect(host.textContent).toContain("Your edits are still here");
});
it("loads clan results only on its tab, isolates failures and replaces the URL", async () => {
  await open();
  const historyLength = window.history.length;
  await click("Clans 2");
  expect(host.textContent).toContain("Win");
  expect(host.textContent).toContain("Not available");
  expect(
    host.querySelector('[role="tab"][aria-selected="true"]')?.textContent,
  ).toBe("Clans 2");
  expect(new URLSearchParams(window.location.search).get("points")).toBe(
    "clans",
  );
  expect(window.history.length).toBe(historyLength);
  await act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  expect(
    host.querySelector('[aria-label="Fixture one record"]')?.textContent,
  ).toContain("Latest resultWin");
  await click("Settings");
  expect(host.querySelector('input[type="checkbox"]')).toBeTruthy();
});
it("restores the FWA points page and tab from the URL on refresh", async () => {
  window.history.replaceState({}, "", "/server/fwa?points=clans");
  await render();
  expect(host.querySelector("h1")?.textContent).toBe("FWA points");
  expect(
    host.querySelector('[role="tab"][aria-selected="true"]')?.textContent,
  ).toBe("Clans 2");
});
it("labels removed history and offers no restore action", async () => {
  await open();
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url.startsWith("/manage/history?")
      ? {
          entries: [
            {
              id: "legacy",
              actor_name: "Fixture staff",
              at: "2026-12-01T12:00:00Z",
              action: "edit",
              status: "saved",
              changed: ["watch_list"],
              before: { watch_list: "old" },
              after: { watch_list: "new" },
              restorable: false,
            },
          ],
        }
      : original(url, method, body),
  );
  const details = host.querySelector<HTMLDetailsElement>(".change-history")!;
  await act(async () => {
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
  expect(host.textContent).toContain("Extra clans (removed)");
  expect(button("Restore this version")).toBeUndefined();
  expect(button("Restore before this change")).toBeUndefined();
});
it("uses the paused saved state and hides a permission-restricted auto-post control", async () => {
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint + "/settings"
      ? { ...saved, fields: [{ ...saved.fields[0], value: false }] }
      : original(url, method, body),
  );
  await open();
  expect(host.textContent).toContain("Paused");
  expect(button("Resume monitoring")).toBeTruthy();
  expect(button("Pause monitoring")).toBeUndefined();
  expect(host.querySelector('input[type="checkbox"]')).toBeNull();
});
it("shows the family-clan recovery link for an empty clan list", async () => {
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint
      ? { ...section, documents: [records[0]], fields: [] }
      : original(url, method, body),
  );
  await open();
  await click("Clans 0");
  expect(host.textContent).toContain(
    "No FWA clans. Set a clan's type to FWA in Family clans.",
  );
  expect(
    host.querySelector<HTMLAnchorElement>('a[href="/clans"]')?.textContent,
  ).toBe("Family clans");
  expect(
    transport.mock.calls.some(
      ([, method]) => method === "POST" || method === "PATCH",
    ),
  ).toBe(false);
});
it("refreshes the watched-clan list from Settings after a family type change", async () => {
  await open();
  const original = transport.getMockImplementation()!;
  const freshClan = {
    id: "R3G",
    label: "New FWA fixture",
    endpoint: endpoint + "/R3G",
  };
  transport.mockImplementation(async (url, method, body) => {
    if (url === endpoint)
      return { ...section, documents: [records[0], freshClan], fields: [] };
    if (url === freshClan.endpoint)
      return {
        ...section,
        label: freshClan.label,
        revision: 1,
        readonly: true,
        fields: [
          {
            key: "verdict",
            label: "Latest result",
            type: "text",
            value: "Lose",
          },
        ],
      };
    return original(url, method, body);
  });
  await click("Refresh");
  expect(button("Clans 1")).toBeTruthy();
  expect(transport.mock.calls.some(([url]) => url === freshClan.endpoint)).toBe(
    false,
  );
  await click("Clans 1");
  expect(host.textContent).toContain("New FWA fixtureLose");
  expect(host.textContent).not.toContain("Fixture one");
  expect(host.textContent).not.toContain("Fixture two");
  expect(transport.mock.calls.filter(([url]) => url === endpoint)).toHaveLength(
    2,
  );
});
it("preserves a still-watched clan record while refreshing its watched list", async () => {
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint
      ? { ...section, documents: [records[0], records[1]], fields: [] }
      : original(url, method, body),
  );
  await click("Refresh");
  expect(button("Clans 1")).toBeTruthy();
  expect(
    host.querySelector('[aria-label="Fixture one record"]')?.textContent,
  ).toContain("Latest resultWin");
  expect(
    host.querySelector('[role="tab"][aria-selected="true"]')?.textContent,
  ).toBe("Clans 1");
  expect(
    host.querySelector('button[aria-current="true"]')?.textContent,
  ).toContain("Fixture one");
});
it("falls back to Settings without reading a clan removed from the refreshed watched list", async () => {
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  const original = transport.getMockImplementation()!;
  const oldReads = transport.mock.calls.filter(
    ([url]) => url === records[1].endpoint,
  ).length;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint
      ? { ...section, documents: [records[0]], fields: [] }
      : original(url, method, body),
  );
  await click("Refresh");
  expect(button("Clans 0")).toBeTruthy();
  expect(
    host.querySelector('[role="tab"][aria-selected="true"]')?.textContent,
  ).toBe("Settings");
  expect(host.querySelector('input[type="checkbox"]')).toBeTruthy();
  expect(host.textContent).toContain(
    "This clan is no longer watched. Showing settings.",
  );
  expect(
    transport.mock.calls.filter(([url]) => url === records[1].endpoint),
  ).toHaveLength(oldReads);
  expect(
    transport.mock.calls.some(
      ([, method]) => method === "POST" || method === "PATCH",
    ),
  ).toBe(false);
});
it("keeps dirty edits and skips refresh reads when the discard confirmation is canceled", async () => {
  await open();
  await act(async () =>
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click(),
  );
  const reads = transport.mock.calls.length;
  await click("Refresh");
  expect(document.querySelector("dialog[open]")).toBeTruthy();
  expect(transport.mock.calls).toHaveLength(reads);
  await act(async () =>
    document
      .querySelector<HTMLDialogElement>("dialog[open]")!
      .querySelector<HTMLButtonElement>("button")!
      .click(),
  );
  expect(
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked,
  ).toBe(true);
  expect(transport.mock.calls).toHaveLength(reads);
});
it("keeps monitoring visible on a clan record and updates only saved settings after confirmation", async () => {
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  expect(host.querySelector(".fwa-points-monitoring")?.textContent).toContain(
    "MonitoringOnPause monitoring",
  );
  const original = transport.getMockImplementation()!;
  let paused = false;
  transport.mockImplementation(async (url, method, body) => {
    if (url === endpoint + "/settings/actions/disable" && method === "POST") {
      paused = true;
      return { message: "Paused" };
    }
    if (url === endpoint + "/settings" && paused)
      return {
        ...saved,
        revision: 8,
        fields: saved.fields.map((field) =>
          field.key === "enabled" ? { ...field, value: false } : field,
        ),
      };
    return original(url, method, body);
  });
  const clanReads = transport.mock.calls.filter(
    ([url]) => url === records[1].endpoint,
  ).length;
  await click("Pause monitoring");
  expect(transport.mock.calls.some(([, method]) => method === "POST")).toBe(
    false,
  );
  const confirm = [
    ...document.querySelectorAll<HTMLButtonElement>("dialog[open] button"),
  ].find((node) => node.textContent === "Pause monitoring")!;
  await act(async () => {
    confirm.click();
    confirm.click();
  });
  const writes = transport.mock.calls.filter(([, method]) => method === "POST");
  expect(writes).toHaveLength(1);
  expect(writes[0][0]).toBe(endpoint + "/settings/actions/disable");
  expect(writes[0][2]).toMatchObject({
    revision: 7,
    values: { enabled: true, auto_post: false },
    request_id: expect.any(String),
  });
  expect(host.querySelector(".fwa-points-monitoring")?.textContent).toContain(
    "MonitoringPausedResume monitoring",
  );
  expect(
    host.querySelector('[aria-label="Fixture one record"]')?.textContent,
  ).toContain("Latest resultWin");
  expect(
    transport.mock.calls.filter(([url]) => url === records[1].endpoint),
  ).toHaveLength(clanReads);
});
it("refreshes the saved monitoring snapshot while preserving an open clan record", async () => {
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint + "/settings"
      ? {
          ...saved,
          revision: 8,
          fields: saved.fields.map((field) =>
            field.key === "enabled" ? { ...field, value: false } : field,
          ),
        }
      : original(url, method, body),
  );
  await click("Refresh");
  expect(host.querySelector(".fwa-points-monitoring")?.textContent).toContain(
    "MonitoringPausedResume monitoring",
  );
  expect(
    host.querySelector('[aria-label="Fixture one record"]')?.textContent,
  ).toContain("Latest resultWin");
});
it("cancels a monitoring change from a clan record without posting or replacing the record", async () => {
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  await click("Pause monitoring");
  const cancel = [
    ...document.querySelectorAll<HTMLButtonElement>("dialog[open] button"),
  ].find((node) => node.textContent === "Cancel")!;
  await act(async () => cancel.click());
  expect(host.querySelector(".fwa-points-monitoring")?.textContent).toContain(
    "MonitoringOnPause monitoring",
  );
  expect(
    host.querySelector('[aria-label="Fixture one record"]')?.textContent,
  ).toContain("Latest resultWin");
  expect(transport.mock.calls.some(([, method]) => method === "POST")).toBe(
    false,
  );
});
it("does not infer a monitoring action from malformed saved status", async () => {
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint + "/settings"
      ? {
          ...saved,
          fields: saved.fields.map((field) =>
            field.key === "enabled" ? { ...field, value: "false" } : field,
          ),
        }
      : original(url, method, body),
  );
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  expect(host.querySelector(".fwa-points-monitoring")?.textContent).toBe(
    "MonitoringNot available",
  );
  expect(button("Pause monitoring")).toBeUndefined();
  expect(button("Resume monitoring")).toBeUndefined();
  expect(transport.mock.calls.some(([, method]) => method === "POST")).toBe(
    false,
  );
});
it("shows unavailable monitoring without actions when the initial settings response omits fields", async () => {
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint + "/settings"
      ? { ...saved, fields: undefined }
      : original(url, method, body),
  );
  await open();
  expect(host.querySelector(".fwa-points-monitoring")?.textContent).toBe(
    "MonitoringNot available",
  );
  expect(button("Pause monitoring")).toBeUndefined();
  expect(button("Resume monitoring")).toBeUndefined();
  expect(transport.mock.calls.some(([, method]) => method === "POST")).toBe(
    false,
  );
});
it("preserves the open clan and disables monitoring actions when refreshed settings omit fields", async () => {
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  const original = transport.getMockImplementation()!;
  transport.mockImplementation(async (url, method, body) =>
    url === endpoint + "/settings"
      ? { ...saved, fields: undefined }
      : original(url, method, body),
  );
  await click("Refresh");
  expect(host.querySelector(".fwa-points-monitoring")?.textContent).toBe(
    "MonitoringNot available",
  );
  expect(
    host.querySelector('[aria-label="Fixture one record"]')?.textContent,
  ).toContain("Latest resultWin");
  expect(button("Pause monitoring")).toBeUndefined();
  expect(button("Resume monitoring")).toBeUndefined();
  expect(transport.mock.calls.some(([, method]) => method === "POST")).toBe(
    false,
  );
});
it("places the selected clan record before the clan list", async () => {
  await open();
  await click("Clans 2");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find(
        (node) =>
          node.textContent?.includes("Fixture one") &&
          node.textContent?.includes("Win"),
      )!
      .click(),
  );
  const record = host.querySelector('[aria-label="Fixture one record"]')!;
  const list = host.querySelector(".fwa-points-clan-list")!;
  expect(host.querySelector(".fwa-points-clans")?.firstElementChild).toBe(
    record,
  );
  expect(
    record.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    list.querySelector('button[aria-current="true"]')?.textContent,
  ).toContain("Fixture one");
});
