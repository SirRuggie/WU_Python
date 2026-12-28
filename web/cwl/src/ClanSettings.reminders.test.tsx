// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanSettings from "./ClanSettings";
import type { RosterClan } from "./roster";
import type { Season } from "./api";

const mocks = vi.hoisted(() => ({
  read: vi.fn(),
  api: vi.fn(),
  refresh: vi.fn().mockResolvedValue(undefined),
  target: null as unknown,
}));
vi.mock("./hostingReminders/useHostingReminderData", () => ({
  useHostingReminderData: mocks.read,
}));
vi.mock("./HostingClanControls", async (original) => ({
  ...(await original<object>()),
  default: (props: {
    onAdded: (clan: RosterClan) => void;
    onNotice: (message: string) => void;
  }) => (
    <button
      onClick={() => {
        props.onAdded({ ...main, pool: "lazy" });
        props.onNotice(`${main.name} added as a hosting clan.`);
      }}
    >
      Fixture add lazy
    </button>
  ),
}));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: mocks.api,
}));
vi.mock("./hostingReminders/HostingReminderPanel", () => ({
  default: (props: { target: unknown; onSaved: (message: string) => void }) => {
    mocks.target = props.target;
    return (
      <button onClick={() => props.onSaved("Reminder schedule saved.")}>
        Fixture save
      </button>
    );
  },
}));
const main: RosterClan = {
  tag: "#P2Y",
  name: "FifteenCharClan",
  pool: "main",
  capacity: 15,
  effective_capacity: 15,
  assigned_count: 0,
  archived: false,
  min_weight: null,
  max_weight: null,
};
const season = {
  id: 1,
  label: "January",
  cwl_month: "2027-01",
  status: "draft",
} as Season;
const family = {
  tag: main.tag,
  name: main.name,
  type: "CWL",
  revision: "family-1",
};
const settings = {
  enabled: true,
  channel_id: "123456789012345678",
  war_started: true,
  minutes: [480, 60],
  audience: "remaining",
};
let host: HTMLDivElement;
let root: Root;
let data: ReturnType<typeof state>;
function state() {
  return {
    overview: {
      clans: [
        {
          clan: family,
          settings,
          revision: "r1",
          health: { category: "tracking", label: "Monitoring", detail: "" },
        },
      ],
      unavailable: [],
    },
    familyClans: [family],
    lazy: {
      settings,
      season: { cycle: "2027-01" },
      clans: [
        { tag: main.tag, name: main.name, own_reminders: false, health: "ok" },
      ],
    },
    loading: false,
    error: "",
    refresh: mocks.refresh,
    retry: mocks.refresh,
    canReadClans: true,
    canReadLazy: true,
    visibility: "same",
  };
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  data = state();
  mocks.read.mockImplementation(() => data);
  mocks.refresh.mockClear();
  mocks.api.mockReset();
  mocks.api.mockResolvedValue({
    channels: [{ id: settings.channel_id, name: "war-reminders", type: 0 }],
  });
  mocks.target = null;
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});
async function render(
  options: Partial<React.ComponentProps<typeof ClanSettings>> = {},
) {
  await act(async () =>
    root.render(
      <ClanSettings
        season={season}
        memberMonth="2027-01"
        seasonId="1"
        clans={[main]}
        pool="main"
        busy={false}
        archived={false}
        remindersWritable
        onPoolChange={() => {}}
        onDirty={() => {}}
        onLeave={() => true}
        onSave={async () => true}
        {...options}
      />,
    ),
  );
}
const button = (label: string) =>
  [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => item.textContent?.trim() === label,
  )!;
it("renders a reminder sibling and summary without a nested action in the clan button", async () => {
  await render({
    clans: [main, { ...main, tag: "#Q2Y", name: "Needs setup", pool: null }],
  });
  const clanButton = host.querySelector('[data-clan="#P2Y"]')!;
  const reminder = host.querySelector('[data-reminder-clan="#P2Y"]')!;
  expect(reminder.parentElement).toBe(clanButton.parentElement);
  expect(clanButton.contains(reminder)).toBe(false);
  expect(reminder.textContent).toContain("Reminders on");
  expect(host.querySelector('[data-reminder-clan="#Q2Y"]')).toBeNull();
  expect(host.textContent).toContain("1 on");
  expect(mocks.api).not.toHaveBeenCalled();
  await act(async () => button("Edit").click());
  expect(mocks.target).toMatchObject({
    kind: "clan",
    mode: "edit",
    missingFamily: false,
    clan: { tag: main.tag, type: "CWL", revision: "family-1" },
  });
  expect(mocks.api).toHaveBeenCalledWith("/announcement-channels");
});
it("shows one retry block after a failed read and makes no missing-clan assertion", async () => {
  data.error = "Reminder status unavailable";
  await render();
  expect(host.querySelectorAll('[role="alert"]')).toHaveLength(1);
  expect(host.querySelector("[data-reminder-clan]")).toBeNull();
  expect(host.textContent).not.toContain("Not in Family clans");
  await act(async () => button("Try again").click());
  expect(mocks.refresh).toHaveBeenCalledTimes(1);
});
it("keeps loading height and clan settings available without reminder actions", async () => {
  data.loading = true;
  await render();
  expect(host.textContent).toContain("Loading reminder status");
  expect(host.querySelector('[data-clan="#P2Y"]')).not.toBeNull();
  expect(host.querySelector("[data-reminder-clan]")).toBeNull();
});
it("read-only staff see Lazy states without actions or a channel-choice request", async () => {
  data.canReadClans = false;
  await render({
    pool: "lazy",
    clans: [{ ...main, pool: "lazy" }],
    remindersWritable: false,
  });
  expect(host.textContent).toContain("Shared Lazy schedule on");
  expect(host.querySelector("[data-reminder-clan]")?.textContent).toContain(
    "Reminders on",
  );
  expect(button("Edit shared")).toBeUndefined();
  expect(mocks.api).not.toHaveBeenCalled();
});
it("Lazy attention opens a Review under the Lazy scope without a Family grant", async () => {
  data.canReadClans = false;
  data.lazy.clans[0].health = "attention";
  await render({ pool: "lazy", clans: [{ ...main, pool: "lazy" }] });
  expect(host.textContent).toContain("#war-reminders");
  await act(async () => button("Review").click());
  expect(mocks.target).toMatchObject({
    kind: "clan",
    mode: "review",
    scope: "lazy",
  });
});
it("hides summaries and rows for a past season", async () => {
  data.visibility = "hidden";
  await render();
  expect(host.querySelector(".hosting-reminder-summary")).toBeNull();
  expect(host.querySelector("[data-reminder-clan]")).toBeNull();
});

it("adds the shared-schedule message only after an explicit Lazy add when the schedule is on", async () => {
  const notice = vi.fn();
  await render({
    pool: "lazy",
    clans: [{ ...main, pool: "lazy" }],
    onHostingChanged: async () => undefined,
    onHostingBusy: () => {},
    onNotice: notice,
  });
  await act(async () => button("Fixture add lazy").click());
  expect(notice).toHaveBeenLastCalledWith(
    `${main.name} added as a hosting clan. War reminders use the shared Lazy schedule.`,
  );
  expect(mocks.refresh).toHaveBeenCalledTimes(1);
  data.lazy.settings.enabled = false;
  await render({
    pool: "lazy",
    clans: [{ ...main, pool: "lazy" }],
    onHostingChanged: async () => undefined,
    onHostingBusy: () => {},
    onNotice: notice,
  });
  await act(async () => button("Fixture add lazy").click());
  expect(notice).toHaveBeenLastCalledWith(
    `${main.name} added as a hosting clan.`,
  );
});
it("refreshes status and emits one success notice after the panel saves", async () => {
  const notice = vi.fn();
  await render({ onNotice: notice });
  await act(async () => button("Edit").click());
  await act(async () => button("Fixture save").click());
  expect(mocks.refresh).toHaveBeenCalledTimes(1);
  expect(notice).toHaveBeenCalledOnce();
  expect(notice).toHaveBeenLastCalledWith("Reminder schedule saved.");
  expect(button("Fixture save")).toBeUndefined();
});
