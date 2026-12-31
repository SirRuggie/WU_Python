// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterBalance from "./RosterBalance";
import { ApiError } from "./api";
import type { RosterSnapshot } from "./roster";
const { transport } = vi.hoisted(() => ({ transport: vi.fn() }));
vi.mock("./api", async (load) => ({
  ...(await load<object>()),
  api: transport,
}));
vi.mock("./ActionPanel", () => ({
  default: ({
    children,
    footer,
  }: {
    children: ReactNode;
    footer: ReactNode;
  }) => (
    <section>
      {children}
      {footer}
    </section>
  ),
}));

it.each(
  [true, false].flatMap((automatic) =>
    [null, 400, 401, 403, 404, 409, 500, 0].map((status) => ({
      automatic,
      status,
    })),
  ),
)(
  "403 automatic=$automatic Apply has one saving message until response/reload, outcome=$status",
  async ({ automatic, status }) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    HTMLElement.prototype.scrollIntoView = vi.fn();
    vi.useFakeTimers();
    let accept!: (value: unknown) => void;
    let reject!: (error: unknown) => void;
    let reload!: () => void;
    transport.mockReset().mockImplementation((path: string) =>
      path.endsWith("/publication")
        ? Promise.resolve({ published: null })
        : path.endsWith("/auto-preview")
          ? Promise.resolve({
              revision: 1,
              placements: [{ tag: "#A", assigned_clan_tag: "#X" }],
              unassigned: [],
            })
          : new Promise((yes, no) => {
              accept = yes;
              reject = no;
            }),
    );
    const roster = {
      revision: 1,
      undo: null,
      accounts: [
        {
          tag: "#A",
          player_name: "Fixture",
          assigned_clan_tag: null,
          effective_weight: 150000,
          pool: "main",
          kept: false,
        },
      ],
      clans: ["X", "Y"].map((tag) => ({
        tag: `#${tag}`,
        name: `Clan ${tag}`,
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        archived: false,
      })),
    } as RosterSnapshot;
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const closed = vi.fn();
    const saved = vi.fn(
      () =>
        new Promise<void>((yes) => {
          reload = yes;
        }),
    );
    const button = (label: string) =>
      [...host.querySelectorAll<HTMLButtonElement>("button")].find(
        (row) => row.textContent?.trim() === label,
      )!;
    try {
      await act(async () =>
        root.render(
          <RosterBalance
            roster={roster}
            seasonId="1"
            tags={["#A"]}
            trigger={null}
            automatic={automatic}
            pool="main"
            onClose={closed}
            onSaved={saved}
            onBusy={vi.fn()}
          />,
        ),
      );
      if (!automatic)
        for (const input of host.querySelectorAll<HTMLInputElement>(
          ".roster-plan-clan input",
        ))
          await act(async () => input.click());
      await act(async () => button("Preview placements").click());
      await act(async () => vi.advanceTimersByTime(1000));
      const apply = button("Apply 1 move");
      await act(async () => {
        apply.click();
        apply.click();
      });
      expect(host.querySelectorAll(".roster-saving-status")).toHaveLength(1);
      expect(
        host.querySelectorAll('.roster-saving-status[role="status"]'),
      ).toHaveLength(1);
      expect(apply.textContent).toContain("Saving…");
      expect(apply.disabled).toBe(true);
      expect(
        transport.mock.calls.filter(([path]) => path.endsWith("/auto-apply")),
      ).toHaveLength(1);
      if (status === null) {
        await act(async () => accept({ applied: 1 }));
        expect(host.querySelector(".roster-saving-status")).not.toBeNull();
        expect(closed).not.toHaveBeenCalled();
        await act(async () => reload());
        expect(closed).toHaveBeenCalledTimes(1);
      } else {
        await act(async () =>
          reject(
            status
              ? new ApiError("Original apply error", status)
              : new TypeError("Original apply error"),
          ),
        );
        expect(host.textContent).toContain("Original apply error");
        expect(closed).not.toHaveBeenCalled();
      }
      expect(host.querySelector(".roster-saving-status")).toBeNull();
    } finally {
      await act(async () => root.unmount());
      host.remove();
      vi.useRealTimers();
    }
  },
);
