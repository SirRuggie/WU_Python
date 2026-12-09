// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanFeatureOverview, { type OverviewProps } from "./ClanFeatureOverview";
import { logOverviewFeature, logTypes } from "../clanLogs/logTypes";
import { ThUpgradeHistoryEditor, type UpgradeAlert } from "./ThUpgradeHistory";
import { api, ApiError } from "../api";
import { clanPath, clanRoute } from "./routes";
const feature = logOverviewFeature(
  logTypes.find((type) => type.id === "th-upgrades")!,
  { clans: [], canViewWarPlans: false },
);
function ThUpgradeOverview(props: OverviewProps) {
  return <ClanFeatureOverview {...props} feature={feature} />;
}
vi.mock("../api", () => ({
  api: vi.fn(),
  ApiError: class extends Error {
    constructor(
      message: string,
      public status: number,
    ) {
      super(message);
    }
  },
}));
const channel = "111111111111111111";
const alert: UpgradeAlert = {
  player_tag: "#P0Y",
  player_name: "AxeL <img>",
  town_hall: 16,
  state: "sent",
  ping_kind: "user",
  claimed_at: "2026-12-02T01:00:00Z",
  sent_at: "2026-12-02T01:01:00Z",
  failed_at: null,
  message_url: "https://discord.com/channels/1/2/3",
};
const row = (
  tag: string,
  name: string,
  last_alert: UpgradeAlert | null,
  chat_channel_id = channel,
) => ({
  tag,
  name,
  type: "FWA",
  chat_channel_id,
  last_alert,
  settings: { enabled: true },
  revision: "r1",
});
const data = {
  clans: [
    row("#AAA", "Alpha", alert),
    row("#BBB", "Beta", { ...alert, state: "claimed", message_url: null }),
    row("#CCC", "Gamma", null, ""),
    row("#DDD", "Delta", null),
    row("#EEE", "Epsilon", { ...alert, state: "failed", message_url: null }),
  ],
  generated_at: "2026-12-02T03:00:00Z",
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const onOpen = vi.fn();
let editorMode = false;
async function render(active = true, returnTag: string | null = null) {
  await act(async () =>
    root.render(
      editorMode ? (
        <ThUpgradeHistoryEditor
          clan={{
            tag: "#AAA",
            name: "Alpha",
            type: "FWA",
            logo: "",
            revision: "r1",
          }}
          active={active}
        />
      ) : (
        <ThUpgradeOverview
          active={active}
          channels={[{ id: channel, name: "chat", type: 0 }]}
          channelsReady
          choicesError=""
          onRetryChoices={vi.fn()}
          onOpen={onOpen}
          returnTag={returnTag}
          onAdd={vi.fn()}
        />
      ),
    ),
  );
}
const recent = () => host.querySelector<HTMLDetailsElement>(".upgrade-recent")!;
async function openRecent() {
  await act(async () => {
    recent().open = true;
    recent().dispatchEvent(new Event("toggle"));
  });
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.useFakeTimers();
  history.replaceState({}, "", "/clans/logs?type=th-upgrades");
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  editorMode = false;
  onOpen.mockReset();
  vi.mocked(api)
    .mockReset()
    .mockImplementation(async (path) =>
      path.endsWith("/recent") ? { alerts: [alert] } : data,
    );
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});
it("parses the TH upgrade route and links to editor history with focus return", async () => {
  expect(clanRoute("/clans/th-upgrades")).toEqual({ tab: "upgrades" });
  expect(clanPath({ tab: "upgrades" })).toBe("/clans/logs?type=th-upgrades");
  expect(clanRoute("/clans/%23AAA/th-upgrades")).toEqual({
    tab: "clans",
    tag: "#AAA",
    section: "TH upgrades",
  });
  await render(true, "#AAA");
  await act(async () => vi.advanceTimersByTimeAsync(20));
  const link = host.querySelector<HTMLAnchorElement>(
    '[aria-label="Edit TH upgrades for Alpha"]',
  )!;
  expect(link.getAttribute("href")).toBe("/clans/%23AAA/th-upgrades");
  expect(document.activeElement).toBe(link);
  await act(async () => link.click());
  expect(onOpen).toHaveBeenCalledWith(
    expect.objectContaining({ tag: "#AAA" }),
    true,
  );
});
it("shows shared switches and escaped names without IDs", async () => {
  await render();
  expect(host.querySelectorAll('[role="switch"]')).toHaveLength(4);
  expect(host.textContent).toContain(
    "#chat · When a Town Hall upgrade is seen",
  );
  expect(host.textContent).toContain("Not set up · Select a channel");
  expect(host.textContent).toContain("Check the channel");
  expect(host.textContent).toContain("Alert failed");
  expect(host.textContent).not.toContain("Recent alerts");
  expect(host.textContent).not.toContain(channel);
  expect(host.querySelector("img")).toBeNull();
  expect(host.querySelector(".upgrade-latest")).toBeNull();
  expect(host.querySelector(".upgrade-latest p details")).toBeNull();

  expect(host.querySelectorAll('a[target="_blank"]')).toHaveLength(0);
  expect(vi.mocked(api).mock.calls.every((call) => call[1] === undefined)).toBe(
    true,
  );
});
it("fetches recent alerts only on first open and preserves them across the overview poll", async () => {
  editorMode = true;
  await render();
  expect(api).toHaveBeenCalledTimes(1);
  await openRecent();
  expect(api).toHaveBeenCalledWith("/manage/th-upgrade-alerts/%23AAA/recent");
  const discordLinks = [
    ...host.querySelectorAll<HTMLAnchorElement>('a[target="_blank"]'),
  ];
  expect(discordLinks.map((link) => link.getAttribute("aria-label"))).toEqual([
    "Open AxeL <img>'s TH16 alert in Discord",
    "Open AxeL <img>'s TH16 alert in Discord from recent alerts for Alpha",
  ]);
  expect(discordLinks.map((link) => link.textContent)).toEqual([
    "Open in Discord",
    "Open in Discord",
  ]);
  await act(async () => vi.advanceTimersByTimeAsync(30000));
  expect(recent().open).toBe(true);
  expect(
    vi.mocked(api).mock.calls.filter(([path]) => path.endsWith("/recent")),
  ).toHaveLength(1);
  await act(async () => {
    recent().open = false;
    recent().dispatchEvent(new Event("toggle"));
  });
  await openRecent();
  expect(
    vi.mocked(api).mock.calls.filter(([path]) => path.endsWith("/recent")),
  ).toHaveLength(1);
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        '[aria-label="Refresh recent alerts for Alpha"]',
      )!
      .click(),
  );
  expect(
    vi.mocked(api).mock.calls.filter(([path]) => path.endsWith("/recent")),
  ).toHaveLength(2);
});
it("clears all protected rows on an expired recent session and ignores a late tab response", async () => {
  editorMode = true;
  await render();
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Expired", 401));
  await openRecent();
  expect(host.textContent).not.toContain("Alpha");
  expect(host.textContent).toContain("session or permission changed");
  let done!: (value: unknown) => void;
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        done = resolve;
      }),
  );
  await act(async () =>
    host.querySelector<HTMLButtonElement>("button")!.click(),
  );
  await render(false);
  await act(async () => done(data));
  expect(host.textContent).not.toContain("Alpha");
});
it("uses the same visible status chips and unset fold as other log types", async () => {
  await render();
  const status = host.querySelector('[aria-label="TH upgrades status"]')!;
  expect(status.textContent).toContain("Not set up 1");
  expect(status.textContent).toContain("Needs attention 3");
  expect(
    host.querySelector(".overview-not-set-up summary")?.textContent,
  ).toContain("1 clan not set up");
  await act(async () =>
    [...status.querySelectorAll("button")]
      .find((button) => button.textContent?.startsWith("Needs attention"))!
      .click(),
  );
  const rows = [...host.querySelectorAll(".overview-row")]
    .map((row) => row.textContent)
    .join(" ");
  expect(rows).not.toContain("Alpha");
  expect(rows).not.toContain("Delta");
  expect(host.textContent).toContain("Beta");
  expect(host.textContent).toContain("Gamma");
});
it("omits malformed sent message links and displays recent read failures", async () => {
  editorMode = true;
  vi.mocked(api).mockResolvedValueOnce({
    ...data,
    clans: [
      row("#AAA", "Alpha", { ...alert, message_url: "javascript:alert(1)" }),
    ],
  });
  await render();
  expect(host.querySelector('a[target="_blank"]')).toBeNull();
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Clan removed", 404));
  await openRecent();
  expect(host.textContent).toContain("Clan removed");
  expect(host.textContent).not.toContain("No alerts yet");
});
it("resumes an interrupted first history read on tab return and rejects its late response", async () => {
  editorMode = true;
  await render();
  let resolveOld!: (value: unknown) => void;
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolveOld = done;
      }),
  );
  await openRecent();
  expect(host.textContent).toContain("Loading recent alerts…");
  await render(false);
  vi.mocked(api).mockImplementation(async (path) =>
    path.endsWith("/recent")
      ? { alerts: [{ ...alert, player_name: "Returned history" }] }
      : data,
  );
  await render(true);
  expect(host.textContent).toContain("Returned history");
  await act(async () =>
    resolveOld({ alerts: [{ ...alert, player_name: "Stale history" }] }),
  );
  expect(host.textContent).not.toContain("Stale history");
  expect(host.textContent).toContain("Returned history");
});
