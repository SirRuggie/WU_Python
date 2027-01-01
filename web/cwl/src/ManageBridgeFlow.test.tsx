// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { it, expect, vi } from "vitest";
import ManageBridgeWorkspace from "./ManageBridgeWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./ChannelCombobox", () => ({ default: () => null }));
vi.mock("./DiscordMessagePreview", () => ({ default: () => null }));
it.each(["sent", "pending"])(
  "Declaration cue requires confirmed delivery (%s), not just queue acceptance",
  async (status) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    const pool = {
      channel_id: "123",
      title: "Roster",
      body: "Read this",
      media_url: null,
      buttons: [],
      role_ids: [],
      enabled: true,
      delivery: null,
      roster_url: null,
    };
    api.mockImplementation(async (path: string) =>
      path.includes("manage-bridge")
        ? {
            cycle: "2026-11",
            generation: "r1",
            worker_ready: true,
            published_version: 2,
            pools: { main: { ...pool, delivery: { status } }, lazy: pool },
          }
        : path.includes("roles")
          ? { roles: [] }
          : { channels: [] },
    );
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const next = vi.fn();
    try {
      await act(async () =>
        root.render(
          <DashboardPermissions.Provider
            value={{ owner: true, permissions: [] }}
          >
            <ManageBridgeWorkspace
              seasonId="1"
              publicationVersion={2}
              onDeclaration={next}
            />
          </DashboardPermissions.Provider>,
        ),
      );
      const button = [...host.querySelectorAll("a")].find(
        (b) => b.textContent === "Next: Declaration check ›",
      );
      expect(!!button).toBe(status === "sent");
      if (button) {
        await act(async () => button.click());
        expect(next).toHaveBeenCalledOnce();
      }
      expect(api.mock.calls.every((c) => !c[1])).toBe(true);
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);

it.each([
  { status: "sent", phase: "sending", complete: false },
  { status: "sent", phase: "stopped", complete: false },
  { status: "sent", phase: "complete", complete: true },
  { status: "pending", phase: "complete", complete: false },
  { status: "uncertain", phase: "complete", complete: false },
])(
  "reports workflow completion from the entire Lazy sequence ($status/$phase)",
  async ({ status, phase, complete: expected }) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    const pool = {
      channel_id: "123",
      title: "Roster",
      body: "Read this",
      media_url: null,
      buttons: [],
      role_ids: [],
      enabled: true,
      delivery: { status: "sent" },
      roster_url: null,
      sequence: {
        sequence_id: "fixture-main",
        status: "complete",
        announcement_confirmed: true,
        version: 2,
        channel_id: "123",
        error: null,
        clans: [],
        closing: { status: "posted" },
      },
    };
    const lazy = {
      ...pool,
      delivery: { status },
      sequence: {
        ...pool.sequence,
        sequence_id: "fixture-lazy",
        status: phase,
        closing: { status: phase === "complete" ? "posted" : "pending" },
      },
    };
    api.mockImplementation(async (path: string) =>
      path.includes("manage-bridge")
        ? {
            cycle: "2026-11",
            generation: "r1",
            worker_ready: true,
            published_version: 2,
            pools: { main: pool, lazy },
          }
        : path.includes("roles")
          ? { roles: [] }
          : { channels: [] },
    );
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const complete = vi.fn();
    try {
      await act(async () =>
        root.render(
          <DashboardPermissions.Provider
            value={{ owner: true, permissions: [] }}
          >
            <ManageBridgeWorkspace
              seasonId="1"
              publicationVersion={2}
              onAnnouncementsComplete={complete}
            />
          </DashboardPermissions.Provider>,
        ),
      );
      expect(complete).toHaveBeenLastCalledWith(expected);
      expect(host.textContent?.includes("✓ Main and Lazy sent")).toBe(expected);
      expect(api.mock.calls.every((call) => !call[1])).toBe(true);
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
