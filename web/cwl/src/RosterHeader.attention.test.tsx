// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterHeader from "./RosterHeader";
import type { RosterSnapshot } from "./roster";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", () => ({ api, ApiError: class extends Error {} }));
const change = {
  id: 1,
  action: "member_withdrawal",
  tag: "#P",
  player_name: "Ann",
  user_id: "1",
  from_pool: "main",
  to_pool: null,
  assigned_clan_tag: "#C",
  assigned_clan_name: "Clan",
  created_at: "2026-12-01T00:00:00Z",
};
it("summarizes only loaded actionable issues and ignores stale season or revoked reads", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  Object.defineProperty(document, "hidden", {
    configurable: true,
    value: false,
  });
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
  const reads = new Map<
    string,
    { resolve: (value: unknown) => void; reject: (error: Error) => void }
  >();
  api.mockImplementation((path: string) =>
    path.endsWith("/signup-activity")
      ? new Promise((resolve, reject) => reads.set(path, { resolve, reject }))
      : Promise.resolve({ published: null, draft_changed: false }),
  );
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const render = async (
    id: string,
    canSignups = true,
    roster: RosterSnapshot = {
      accounts: [],
      clans: [],
      revision: 1,
      undo: null,
    },
  ) =>
    act(async () =>
      root.render(
        <RosterHeader
          seasonId={id}
          seasons={[
            {
              id: Number(id),
              label: "December 2026",
              signup_open: true,
              status: "draft",
            },
          ]}
          roster={roster}
          pool="all"
          canRoster
          canSignups={canSignups}
          canPublish={false}
          uiLocked={false}
          archived={false}
          onSeasonChange={() => {}}
          onRefresh={() => {}}
          onAutoPlace={() => {}}
          onAccessError={() => {}}
          onFillSignupSpot={() => false}
          onSignupDetails={() => false}
        />,
      ),
    );
  const attention = () =>
    host.querySelector(".roster-header-attention") as HTMLDetailsElement;
  try {
    await render("1");
    expect(attention().hidden).toBe(true);
    await act(async () =>
      reads.get("/seasons/1/signup-activity")!.resolve({ items: [] }),
    );
    expect(attention().hidden).toBe(true);
    await render("2");
    await act(async () =>
      reads.get("/seasons/2/signup-activity")!.resolve({ items: [change] }),
    );
    expect(attention().hidden).toBe(false);
    expect(
      attention().querySelector(".roster-header-disclosure-toggle")
        ?.textContent,
    ).toBe("Needs attention (1)");
    expect(attention().dataset.danger).toBe("false");
    const disclosure = attention().querySelector(
      ".roster-header-disclosure-toggle",
    ) as HTMLButtonElement;
    await act(async () => disclosure.click());
    const activityTrigger = attention().querySelector(
      ".signup-activity-line",
    ) as HTMLButtonElement;
    vi.spyOn(activityTrigger, "getClientRects").mockReturnValue([
      new DOMRect(0, 0, 100, 44),
    ] as unknown as DOMRectList);
    await act(async () => activityTrigger.click());
    const dialog = document.querySelector("dialog[open]") as HTMLDialogElement;
    expect(dialog).not.toBeNull();
    expect(attention().contains(dialog)).toBe(false);
    const modalFocus = document.activeElement;
    await act(async () =>
      modalFocus!.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Escape",
          bubbles: true,
          cancelable: true,
        }),
      ),
    );
    expect(disclosure.getAttribute("aria-expanded")).toBe("true");
    expect(document.activeElement).toBe(modalFocus);
    await act(async () =>
      dialog.dispatchEvent(
        new Event("cancel", { bubbles: false, cancelable: true }),
      ),
    );
    await act(
      async () =>
        new Promise<void>((resolve) => requestAnimationFrame(() => resolve())),
    );
    expect(document.querySelector("dialog[open]")).toBeNull();
    expect(disclosure.getAttribute("aria-expanded")).toBe("true");
    expect(document.activeElement).toBe(activityTrigger);

    await render("6", true, {
      accounts: [],
      clans: [
        {
          tag: "#C",
          name: "Clan",
          pool: "main",
          archived: false,
          capacity: 15,
          effective_capacity: 15,
          assigned_count: 14,
          min_weight: null,
          max_weight: null,
        },
      ],
      revision: 1,
      undo: null,
    } as RosterSnapshot);
    await act(async () =>
      reads.get("/seasons/6/signup-activity")!.resolve({ items: [change] }),
    );
    expect(attention().dataset.danger).toBe("true");
    expect(attention().textContent).toContain("14 / 15 players");

    await render("3");
    await act(async () =>
      reads.get("/seasons/3/signup-activity")!.reject(new Error("Unavailable")),
    );
    expect(attention().dataset.danger).toBe("true");
    expect(attention().textContent).toContain("Could not check signup changes");
    await render("4");
    await render("5");
    await act(async () =>
      reads.get("/seasons/4/signup-activity")!.resolve({ items: [change] }),
    );
    expect(attention().hidden).toBe(true);
    await render("5", false);
    await act(async () =>
      reads.get("/seasons/5/signup-activity")!.reject(new Error("Revoked")),
    );
    expect(attention().hidden).toBe(true);
    expect(
      api.mock.calls.filter(([path]) =>
        String(path).endsWith("/signup-activity"),
      ),
    ).toHaveLength(6);
    expect(
      api.mock.calls.every(([, method]) => !method || method === "GET"),
    ).toBe(true);
  } finally {
    act(() => root.unmount());
    host.remove();
    api.mockReset();
  }
});
