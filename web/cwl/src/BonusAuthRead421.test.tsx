// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ParticipationWorkspace from "./ParticipationWorkspace";
import BonusWorkspace from "./BonusWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
import { ApiError } from "./api";
import { createBonusStatusReader } from "./bonusStatus";

const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
const status = (name: string) => ({
  season_id: 1,
  cycle: "2027-01",
  archived: false,
  main_minimum: 3,
  pools: {
    main: [
      {
        tag: "#C2Y",
        name,
        active: true,
        candidates: 4,
        meets_rule: 3,
        results_state: "captured",
        allowance_ready: true,
        draw_state: "approved",
      },
    ],
    lazy: [],
  },
});
let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  localStorage.clear();
  api.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it.each(
  ["list", "clan"].flatMap((page) =>
    [401, 403].flatMap((denied) =>
      ["cached", "pending"].map((initial) => ({ page, denied, initial })),
    ),
  ),
)(
  "$page clears $initial status and its shared cache on $denied",
  async ({ page, denied, initial }) => {
    let rejectPrimary!: (cause: unknown) => void;
    const primary = new Promise((_, reject) => {
      rejectPrimary = reject;
    });
    let finishStatus!: (value: unknown) => void;
    const pending = new Promise((resolve) => {
      finishStatus = resolve;
    });
    const protectedValue = status("Protected hosting clan");
    api.mockImplementation((route: string) =>
      route.endsWith("/bonus-status")
        ? initial === "cached"
          ? Promise.resolve(protectedValue)
          : pending
        : primary,
    );
    const readBonusStatus = createBonusStatusReader();
    if (initial === "cached") await readBonusStatus("1");
    const props = {
      seasonId: "1",
      seasons: [
        { id: 1, label: "January 2027", status: "draft", signup_open: true },
      ],
      onSeasonChange: () => {},
      readBonusStatus,
      urlState: "pool=main&clan=%23C2Y&open=steps",
    };
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          {page === "list" ? (
            <ParticipationWorkspace {...props} onBonus={() => {}} />
          ) : (
            <BonusWorkspace {...props} />
          )}
        </DashboardPermissions.Provider>,
      ),
    );
    expect(host.querySelector(".bonus-step-bar")).toBeNull();
    await act(async () =>
      rejectPrimary(new ApiError("Access expired", denied)),
    );
    expect(host.querySelector(".bonus-step-bar")).toBeNull();
    if (initial === "pending")
      await act(async () => finishStatus(protectedValue));
    expect(host.querySelector(".bonus-step-bar")).toBeNull();
    expect(host.textContent).not.toContain("Protected hosting clan");
    const prior = api.mock.calls.filter(([route]) =>
      route.endsWith("/bonus-status"),
    ).length;
    const currentValue = status("Current hosting clan");
    api.mockResolvedValueOnce(currentValue);
    expect(await readBonusStatus("1")).toEqual(currentValue);
    expect(
      api.mock.calls.filter(([route]) => route.endsWith("/bonus-status")),
    ).toHaveLength(prior + 1);
  },
);
