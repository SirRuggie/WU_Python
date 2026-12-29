// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { DashboardPermissions } from "../DashboardPermissions";
import { api } from "../api";
import { useHostingReminderData } from "./useHostingReminderData";
vi.mock("../api", () => ({ api: vi.fn() }));
let result: ReturnType<typeof useHostingReminderData>;
const reminderDefaults = { channel_id: "", war_started: true, minutes: [] };
const season = {
  id: 1,
  cwl_month: "2027-01",
  status: "open",
  label: "January",
  signup_open: true,
};
function View({ active = true, id = 1 }: { active?: boolean; id?: number }) {
  result = useHostingReminderData({
    active,
    rosterReady: true,
    season: { ...season, id },
    memberMonth: "2027-01",
    pool: "lazy",
  });
  return null;
}
let cleanup: (() => void) | undefined;
afterEach(async () => {
  await act(async () => cleanup?.());
  vi.clearAllMocks();
});
async function setup(permissions: string[]) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  cleanup = () => {
    root.unmount();
    host.remove();
  };
  const render = async (active = true, id = 1) => {
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: false, permissions }}>
          <View active={active} id={id} />
        </DashboardPermissions.Provider>,
      ),
    );
  };
  return render;
}
it("makes no forbidden calls and reads once until an explicit retry", async () => {
  vi.mocked(api).mockResolvedValue({
    settings: { ...reminderDefaults, enabled: true },
    clans: [],
    season: { cycle: "2027-01" },
  });
  const render = await setup(["cwl_reminders"]);
  await render();
  expect(vi.mocked(api).mock.calls.map((c) => c[0])).toEqual([
    "/manage/lazy-cwl-reminders",
  ]);
  await render();
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => result.refresh());
  expect(api).toHaveBeenCalledTimes(2);
  await render(false);
  expect(result.lazy).toBeNull();
});
it("hides all data without its permission", async () => {
  const render = await setup(["clans"]);
  await render();
  expect(api).not.toHaveBeenCalled();
  expect(result.lazy).toBeNull();
});
it("ignores responses from the previous season and suppresses rows on failure", async () => {
  let first: (value: unknown) => void = () => {};
  vi.mocked(api)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          first = resolve;
        }),
    )
    .mockRejectedValueOnce(new Error("offline"));
  const render = await setup(["cwl_reminders"]);
  await render();
  await render(true, 2);
  expect(result.error).toBe("Reminder status unavailable");
  expect(result.lazy).toBeNull();
  await act(async () =>
    first({
      settings: { ...reminderDefaults, enabled: true },
      clans: [],
      season: { cycle: "2027-01" },
    }),
  );
  expect(result.error).toBe("Reminder status unavailable");
  expect(result.lazy).toBeNull();
});

it.each(["/manage/war-reminders/overview", "/manage/clans"])(
  "keeps Lazy rows available when the optional %s read fails",
  async (failingPath) => {
    vi.mocked(api).mockImplementation(async (path) => {
      if (path === failingPath) throw new Error("Unavailable");
      if (path === "/manage/lazy-cwl-reminders")
        return {
          settings: { ...reminderDefaults, enabled: true },
          clans: [],
          season: { cycle: "2027-01" },
        };
      return { clans: [] };
    });
    const render = await setup(["cwl_reminders", "clans"]);
    await render();
    expect(result.lazy?.settings.enabled).toBe(true);
    expect(result.error).toBe("");
    expect(
      failingPath.endsWith("overview") ? result.overview : result.familyClans,
    ).toBeNull();
  },
);

it("keeps the last status visible while refreshing the same season", async () => {
  const latest = {
    settings: { ...reminderDefaults, enabled: true },
    clans: [],
    season: { cycle: "2027-01" },
  };
  let finish: (value: unknown) => void = () => {};
  vi.mocked(api)
    .mockResolvedValueOnce(latest)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
  const render = await setup(["cwl_reminders"]);
  await render();
  await act(async () => {
    void result.refresh();
  });
  expect(result.loading).toBe(false);
  expect(result.lazy?.settings.enabled).toBe(true);
  await act(async () =>
    finish({ ...latest, settings: { ...reminderDefaults, enabled: false } }),
  );
  expect(result.lazy?.settings.enabled).toBe(false);
});

it("requires only the Lazy response when both optional Family reads fail", async () => {
  vi.mocked(api).mockImplementation(async (path) => {
    if (path !== "/manage/lazy-cwl-reminders") throw new Error("Unavailable");
    return {
      settings: { ...reminderDefaults, enabled: true },
      clans: [],
      season: { cycle: "2027-01" },
    };
  });
  const render = await setup(["cwl_reminders", "clans"]);
  await render();
  expect(result.error).toBe("");
  expect(result.lazy?.settings.enabled).toBe(true);
  expect(result.overview).toBeNull();
  expect(result.familyClans).toBeNull();
});

it("reports an invalid month from the Lazy endpoint without showing a schedule", async () => {
  vi.mocked(api).mockResolvedValue({
    settings: { ...reminderDefaults, enabled: true },
    clans: [],
    season: { cycle: "unknown" },
  });
  const render = await setup(["cwl_reminders"]);
  await render();
  expect(result.visibility).toBe("unknown");
  expect(result.error).toBe("Reminder status unavailable");
  expect(result.lazy).toBeNull();
});

it("rejects a malformed Lazy row without exposing it to the hosting list", async () => {
  vi.mocked(api).mockResolvedValue({
    settings: { ...reminderDefaults, enabled: true },
    clans: [null],
    season: { cycle: "2027-01" },
  });
  const render = await setup(["cwl_reminders"]);
  await render();
  expect(result.error).toBe("Reminder status unavailable");
  expect(result.lazy).toBeNull();
});

it("starts a fresh list read after save while notices can share the pending read", async () => {
  let first: (value: unknown) => void = () => {};
  const old = {
    settings: { ...reminderDefaults, enabled: true },
    clans: [],
    season: { cycle: "2027-01" },
  };
  vi.mocked(api)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          first = resolve;
        }),
    )
    .mockResolvedValueOnce({
      ...old,
      settings: { ...old.settings, enabled: false },
    });
  const render = await setup(["cwl_reminders"]);
  await render();
  const notice = result.readLazyForNotice!();
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => result.refresh());
  expect(api).toHaveBeenCalledTimes(2);
  expect(result.lazy?.settings.enabled).toBe(false);
  await act(async () => first(old));
  await notice;
  expect(result.lazy?.settings.enabled).toBe(false);
});
