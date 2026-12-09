// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import ClanLogsOverview from "./ClanLogsOverview";
import { logTypes } from "./logTypes";
import { api } from "../api";
vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  api: vi.fn(),
}));
it("refreshes stale FWA cards after a save settles across the keyed overview remount", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const clan = {
    tag: "#AAA",
    name: "Alpha",
    type: "FWA",
    logo: "",
    revision: "clan-r1",
  };
  const channel = { id: "111111111111111111", name: "war-room", type: 0 };
  const registry = logTypes.filter((type) => type.id === "fwa-war-plans");
  let server = true;
  let finish!: () => void;
  const transport = vi.mocked(api);
  transport.mockReset();
  transport.mockImplementation(async (path, method) => {
    if (path === "/manage/operations/fwa_points/settings") {
      if (method === "PATCH")
        return await new Promise((resolve) => {
          finish = () => {
            server = false;
            resolve({
              id: "fwa_points",
              revision: "r2",
              fields: [
                {
                  key: "auto_post",
                  type: "boolean",
                  value: false,
                  label: "Auto-post",
                },
              ],
            });
          };
        });
      return {
        id: "fwa_points",
        revision: server ? "r1" : "r2",
        fields: [
          {
            key: "auto_post",
            type: "boolean",
            value: server,
            label: "Auto-post",
          },
        ],
      };
    }
    if (path === "/manage/fwa-war-plans/overview")
      return {
        generated_at: "2026-12-09T12:00:00Z",
        auto_post: server,
        clans: [
          {
            ...clan,
            state: "sent",
            channel_id: channel.id,
            sent_at: "2026-12-09T11:00:00Z",
          },
        ],
      };
    throw new Error("Unexpected fixture request " + path);
  });
  const props = {
    active: true,
    clans: [clan],
    channels: [channel],
    channelsReady: true,
    choicesError: "",
    onRetryChoices: vi.fn(),
    canViewWarPlans: true,
    returnTag: null,
    onAdd: vi.fn(),
    onOpenLog: vi.fn(),
    registry,
  };
  try {
    history.replaceState({}, "", "/clans/logs?type=fwa-war-plans");
    await act(async () =>
      root.render(<ClanLogsOverview key="first" {...props} />),
    );
    await act(async () =>
      host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
    );
    await act(async () => root.render(null));
    await act(async () =>
      root.render(<ClanLogsOverview key="returned" {...props} />),
    );
    expect(host.querySelector(".overview-row-state")?.textContent).toBe("On");
    expect(host.querySelector('[role="switch"]')).toBeNull();
    await act(async () => finish());
    expect(host.querySelector(".overview-row-state")?.textContent).toBe("Off");
    expect(
      host.querySelector<HTMLInputElement>('[role="switch"]')!.checked,
    ).toBe(false);
    expect(
      transport.mock.calls.filter((call) => call[1] === "PATCH"),
    ).toHaveLength(1);
    expect(
      transport.mock.calls.filter(
        ([path]) => path === "/manage/fwa-war-plans/overview",
      ),
    ).toHaveLength(3);
  } finally {
    act(() => root.unmount());
    host.remove();
  }
});
it("replaces an overview read begun before Auto-post saved and ignores its stale response", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const clan = {
    tag: "#AAA",
    name: "Alpha",
    type: "FWA",
    logo: "",
    revision: "clan-r1",
  };
  const channel = { id: "111111111111111111", name: "war-room", type: 0 };
  let server = true,
    reads = 0;
  let finishSave!: () => void, finishOld!: () => void;
  const overview = (value: boolean) => ({
    generated_at: "2026-12-09T12:00:00Z",
    auto_post: value,
    clans: [
      {
        ...clan,
        state: "sent",
        channel_id: channel.id,
        sent_at: "2026-12-09T11:00:00Z",
      },
    ],
  });
  const settings = (value: boolean) => ({
    id: "fwa_points",
    revision: value ? "r1" : "r2",
    fields: [{ key: "auto_post", type: "boolean", value, label: "Auto-post" }],
  });
  const transport = vi.mocked(api);
  transport.mockReset();
  transport.mockImplementation(async (path, method) => {
    if (path === "/manage/operations/fwa_points/settings") {
      if (method === "PATCH")
        return await new Promise((resolve) => {
          finishSave = () => {
            server = false;
            resolve(settings(false));
          };
        });
      return settings(server);
    }
    if (path === "/manage/fwa-war-plans/overview") {
      reads++;
      if (reads === 2)
        return await new Promise((resolve) => {
          finishOld = () => resolve(overview(true));
        });
      return overview(server);
    }
    throw new Error("Unexpected fixture request " + path);
  });
  try {
    history.replaceState({}, "", "/clans/logs?type=fwa-war-plans");
    await act(async () =>
      root.render(
        <ClanLogsOverview
          active
          clans={[clan]}
          channels={[channel]}
          channelsReady
          choicesError=""
          onRetryChoices={vi.fn()}
          canViewWarPlans
          returnTag={null}
          onAdd={vi.fn()}
          onOpenLog={vi.fn()}
          registry={logTypes.filter((type) => type.id === "fwa-war-plans")}
        />,
      ),
    );
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '[aria-label="Refresh war plans summaries"]',
        )!
        .click(),
    );
    await act(async () =>
      host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
    );
    await act(async () => finishSave());
    expect(host.querySelector(".overview-row-state")?.textContent).toBe("Off");
    await act(async () => finishOld());
    expect(host.querySelector(".overview-row-state")?.textContent).toBe("Off");
    expect(
      host.querySelector<HTMLInputElement>('[role="switch"]')!.checked,
    ).toBe(false);
    expect(
      transport.mock.calls.filter((call) => call[1] === "PATCH"),
    ).toHaveLength(1);
    expect(reads).toBe(3);
  } finally {
    act(() => root.unmount());
    host.remove();
  }
});
