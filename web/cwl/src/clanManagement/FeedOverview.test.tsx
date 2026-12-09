// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanFeatureOverview, { type OverviewProps } from "./ClanFeatureOverview";
import { logOverviewFeature, logTypes } from "../clanLogs/logTypes";
import { api, ApiError } from "../api";
import { clanPath, clanRoute, clanSections } from "./routes";
const feature = logOverviewFeature(
  logTypes.find((type) => type.id === "war-feed")!,
  { clans: [], canViewWarPlans: false },
);
function FeedOverview(props: OverviewProps) {
  return <ClanFeatureOverview {...props} feature={feature} />;
}
vi.mock("../api", () => ({
  api: vi.fn(),
  ApiError: class extends Error {
    status: number;
    constructor(message: string, status: number) {
      super(message);
      this.status = status;
    }
  },
}));
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const settings = {
  enabled: true,
  channel_id: "111111111111111111",
  cwl_channel_id: "",
};
const row = {
  clan: { tag: "#AAA", name: "Alpha", type: "FWA" },
  settings,
  revision: "one",
  health: { category: "tracking", label: "Tracking", detail: "" },
  checked_at: null,
  last_delivery: null,
};
const overview = { clans: [row], generated_at: "2026-12-01T12:00:00Z" };
const channels = [{ id: settings.channel_id, name: "war-room", type: 0 }];
async function render(active = true) {
  await act(async () =>
    root.render(
      <FeedOverview
        active={active}
        channels={channels}
        channelsReady
        choicesError=""
        onRetryChoices={vi.fn()}
        onOpen={vi.fn()}
        returnTag={null}
        onAdd={vi.fn()}
      />,
    ),
  );
}
const sw = () => host.querySelector<HTMLInputElement>('input[role="switch"]')!;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.useFakeTimers();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.mocked(api).mockReset().mockResolvedValue(overview);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});
it("exposes both feed route forms after reminders", () => {
  expect(clanSections.indexOf("War feed")).toBe(
    clanSections.indexOf("War reminders") + 1,
  );
  expect(clanRoute("/clans/war-feed")).toEqual({ tab: "feed" });
  expect(clanPath({ tab: "feed" })).toBe("/clans/logs?type=war-feed");
  expect(clanRoute("/clans/%23AAA/war-feed")).toEqual({
    tab: "clans",
    tag: "#AAA",
    section: "War feed",
  });
});
it("uses the feed endpoint and names destinations without exposing IDs", async () => {
  await render();
  expect(api).toHaveBeenCalledWith("/manage/war-feed/overview");
  expect(host.textContent).toContain("War feed across your family");
  expect(host.textContent).toContain("#war-room · One board for each war");
  expect(host.textContent).not.toContain(settings.channel_id);
});
it("keeps toggle failures visible, restores the saved switch, and reloads a 409", async () => {
  await render();
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Changed elsewhere", 409));
  await act(async () => sw().click());
  expect(api).toHaveBeenNthCalledWith(
    2,
    "/manage/clans/%23AAA/war-feed",
    "PUT",
    { settings: { ...settings, enabled: false }, revision: "one" },
  );
  expect(sw().checked).toBe(true);
  expect(host.textContent).toContain("Changed elsewhere");
  expect(api).toHaveBeenLastCalledWith("/manage/war-feed/overview");
});
it("refreshes only while active and preserves rows with saves in flight", async () => {
  await render();
  let resolve!: (value: unknown) => void;
  vi.mocked(api).mockImplementation(async (_path, method) => {
    if (method === "PUT")
      return new Promise((done) => {
        resolve = done;
      });
    return {
      ...overview,
      clans: [{ ...row, settings: { ...settings, enabled: true } }],
    };
  });
  await act(async () => sw().click());
  expect(sw().checked).toBe(false);
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(sw().checked).toBe(false);
  await act(async () =>
    resolve({ settings: { ...settings, enabled: false }, revision: "two" }),
  );
  await render(false);
  const count = vi.mocked(api).mock.calls.length;
  await act(async () => vi.advanceTimersByTimeAsync(60000));
  expect(api).toHaveBeenCalledTimes(count);
});
