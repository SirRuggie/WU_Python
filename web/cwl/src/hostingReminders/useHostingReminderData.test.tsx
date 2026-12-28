// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { DashboardPermissions } from "../DashboardPermissions";
import { api } from "../api";
import { useHostingReminderData } from "./useHostingReminderData";
vi.mock("../api", () => ({ api: vi.fn() }));
let result: ReturnType<typeof useHostingReminderData>;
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
    settings: { enabled: true },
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
      settings: { enabled: true },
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
          settings: { enabled: true },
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
