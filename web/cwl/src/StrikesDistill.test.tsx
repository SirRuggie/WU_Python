// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikesWorkspace from "./StrikesWorkspace";

const transport = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: transport,
}));
let host: HTMLDivElement;
let root: Root;
const account = {
  player_tag: "#P2Y",
  player_name: "Portal fixture",
  current_clan_tag: "#Q2Y",
  current_clan_name: "Local Alpha",
  active_strikes: 1,
  total_strikes: 1,
  marked_for_replacement: false,
  status: "active",
  observed_wars: 3,
  attacked_wars: 0,
  missed_attacks: 6,
  observed_attacks: 6,
  quiet_days: 7,
};
const clans = [
  {
    clan_tag: "#Q2Y",
    clan_name: "Local Alpha",
    status: "behind",
    current_war_state: "warEnded",
    error: "Missing final war check",
  },
];
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/strikes?activity_view=all");
  sessionStorage.clear();
  transport.mockReset();
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
const tracking = () =>
  host.querySelector<HTMLElement>(
    ".strikes-tracking-account-panel, details.strikes-tracking",
  )!;
const trackingOpen = () =>
  tracking() instanceof HTMLDetailsElement
    ? (tracking() as HTMLDetailsElement).open
    : !tracking().hidden;
const overviewTracking = () => {
  const toggle = host.querySelector<HTMLButtonElement>(
    ".strike-activity-tracking-slot .strikes-tracking-accounts-toggle",
  )!;
  expect(toggle).not.toBeNull();
  expect(toggle.getAttribute("aria-expanded")).toBe(String(trackingOpen()));
  expect(toggle.getAttribute("aria-controls")).toBe(tracking().id);
  expect(
    tracking().closest(".strike-activity-tracking-content"),
  ).not.toBeNull();
  expect(host.querySelectorAll(".strikes-tracking-account-panel")).toHaveLength(
    1,
  );
  expect(host.querySelector("details.strikes-tracking")).toBeNull();
  return toggle;
};
const readCount = () =>
  transport.mock.calls.filter(([path]) => path === "/strikes/tracking").length;
const postCount = () =>
  transport.mock.calls.filter(([path]) => path === "/strikes/tracking/retry")
    .length;
it("restores a saved query without Membership as current while preserving the view-memory fields", async () => {
  const memory = new Map<string, unknown>([
    ["status", "all"],
    ["scroll", 123],
    ["selectedAccount", null],
  ]);
  const current = {
    ...account,
    player_tag: "#P2Y",
    player_name: "Current fixture",
  };
  const left = {
    ...account,
    player_tag: "#PQQ",
    player_name: "Recent leaver fixture",
    left_clan: true,
    last_clan_tag: "#Q2Y",
    current_clan_tag: null,
  };
  transport.mockImplementation(async (path: string) =>
    path.startsWith("/strikes/accounts")
      ? {
          accounts: [current, left],
          clans: [{ tag: "#Q2Y", name: "Local Alpha" }],
        }
      : { entries: [], accounts: [], clans: [], total: 0 },
  );
  const savedQuery = "activity_view=all&sort=name";
  await act(async () =>
    root.render(
      <StrikesWorkspace
        permissions={[]}
        isOwner
        userId="1"
        activityState={savedQuery}
        memory={memory}
      />,
    ),
  );
  expect(host.textContent).toContain("Current fixture");
  expect(host.textContent).not.toContain("Recent leaver fixture");
  await act(async () =>
    root.render(
      <StrikesWorkspace
        permissions={[]}
        isOwner
        userId="1"
        activityState={`${savedQuery}&left=all`}
        memory={memory}
      />,
    ),
  );
  expect(host.textContent).toContain("Current fixture");
  expect(host.textContent).toContain("Recent leaver fixture");
  expect(memory.get("status")).toBe("all");
  expect(memory.get("scroll")).toBe(123);
  expect(memory.get("selectedAccount")).toBeNull();
  expect(
    transport.mock.calls.every((call) => !call[1] || call[1] === "GET"),
  ).toBe(true);
});
const clickText = async (text: string, scope: ParentNode = host) => {
  const button = [...scope.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) => node.textContent?.trim() === text,
  )!;
  expect(button, text).toBeTruthy();
  await act(async () => button.click());
};

it.each(["success", "error"])(
  "preserves tracking open state and an in-flight retry through real overview/detail navigation (%s)",
  async (outcome) => {
    let finish: (() => void) | undefined;
    transport.mockImplementation(async (path: string) => {
      if (path === "/strikes/tracking/retry")
        return new Promise((resolve, reject) => {
          finish = () =>
            outcome === "success"
              ? resolve({})
              : reject(new Error("Retry fixture failed"));
        });
      if (path === "/strikes/tracking") return { clans };
      if (path.startsWith("/strikes/accounts"))
        return {
          accounts: [account],
          clans: [],
          activity_as_of: "Activity as of 03:21 UTC",
        };
      return { entries: [], accounts: [], clans: [], total: 0 };
    });
    await act(async () =>
      root.render(<StrikesWorkspace permissions={[]} isOwner userId="1" />),
    );
    expect(readCount()).toBe(1);
    expect(trackingOpen()).toBe(false);
    const toggle = overviewTracking();
    expect(tracking().querySelector(".strikes-tracking-body")).toBeNull();
    expect(
      host.querySelector(".strikes-navigation .strikes-tracking"),
    ).toBeNull();
    await act(async () => {
      toggle.click();
      host.querySelector<HTMLButtonElement>(".strike-activity-row")!.click();
    });
    expect(tracking().closest(".strikes-navigation")).not.toBeNull();
    expect(trackingOpen()).toBe(true);
    expect(
      tracking().querySelector(".strikes-tracking-body")?.textContent,
    ).toContain("Local Alpha");
    const oldDisclosure = tracking() as HTMLDetailsElement;
    expect(oldDisclosure.tagName).toBe("DETAILS");
    expect(readCount()).toBe(1);
    expect(postCount()).toBe(0);
    await clickText("← Players");
    overviewTracking();
    expect(trackingOpen()).toBe(true);
    // A late native toggle from the detached detail view cannot close the overview.
    await act(async () => {
      oldDisclosure.open = false;
      oldDisclosure.dispatchEvent(new Event("toggle"));
    });
    overviewTracking();
    expect(trackingOpen()).toBe(true);
    await clickText("Retry", tracking());
    expect(postCount()).toBe(1);
    expect(tracking().textContent).toContain("Queuing…");

    await act(async () =>
      host.querySelector<HTMLButtonElement>(".strike-activity-row")!.click(),
    );
    expect(host.querySelectorAll(".strikes-tracking")).toHaveLength(1);
    expect(tracking().closest(".strikes-navigation")).not.toBeNull();
    expect(trackingOpen()).toBe(true);
    expect(tracking().textContent).toContain("Queuing…");
    expect(
      [...tracking().querySelectorAll("button")].every((node) => node.disabled),
    ).toBe(true);
    expect(readCount()).toBe(1);
    expect(postCount()).toBe(1);

    await clickText("← Players");
    overviewTracking();
    expect(trackingOpen()).toBe(true);
    expect(tracking().textContent).toContain("Queuing…");
    expect(readCount()).toBe(1);
    expect(postCount()).toBe(1);
    await act(async () => finish!());
    expect(tracking().textContent).not.toContain("Queuing…");
    expect(trackingOpen()).toBe(true);
    if (outcome === "error") {
      expect(tracking().textContent).toContain("Retry fixture failed");
      expect(readCount()).toBe(1);
    } else {
      expect(tracking().textContent).not.toContain("Retry fixture failed");
      expect(readCount()).toBe(2);
    }
    expect(postCount()).toBe(1);
    const line = host.querySelector(".strike-activity-status-line")!;
    expect(line.querySelector(".strike-activity-summary")?.textContent).toBe(
      "Showing 1 of 1",
    );
    expect(line.querySelector(".strike-activity-as-of")?.textContent).toBe(
      "Activity as of 03:21 UTC",
    );
    expect(
      line
        .querySelector(".strike-activity-as-of")!
        .classList.contains("notice"),
    ).toBe(false);
  },
);
