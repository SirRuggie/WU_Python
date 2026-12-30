// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { createPortal } from "react-dom";
import { expect, it, vi } from "vitest";
import RosterHeader from "./RosterHeader";
import type { RosterSnapshot } from "./roster";
const fixture = vi.hoisted(() => ({
  api: vi.fn(),
  report: null as
    | null
    | ((count: number, danger: boolean, ready: boolean) => void),
}));
vi.mock("./api", async (load) => ({
  ...(await load<object>()),
  api: fixture.api,
}));
vi.mock("./useCompactPreview", () => ({ default: () => true }));
vi.mock("./SignupActivity", () => ({
  default: ({ onSummary }: { onSummary: typeof fixture.report }) => {
    fixture.report = onSummary;
    return null;
  },
}));
const roster = {
  revision: 1,
  accounts: [],
  clans: [],
  undo: null,
} as unknown as RosterSnapshot;
it.each(["draft", "long", "show"])(
  "R1 phone %s actions retain the required DOM order",
  async (state) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    fixture.api.mockResolvedValue({
      published:
        state === "long"
          ? { version: 3, published_at: "2026-12-28T12:00:00Z" }
          : null,
      draft_changed: true,
    });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    function Harness() {
      const [target, setTarget] = useState<HTMLDivElement | null>(null);
      return (
        <>
          <RosterHeader
            seasonId="1"
            seasons={[]}
            roster={roster}
            pool="all"
            canRoster
            canSignups
            canPublish
            uiLocked={false}
            archived={false}
            onSeasonChange={() => {}}
            onRefresh={() => {}}
            onAutoPlace={() => {}}
            onFinalize={() => {}}
            onAccessError={() => {}}
            onFillSignupSpot={() => false}
            onSignupDetails={() => false}
            signupControls={<span>Signup status</span>}
            headerShowAction={state === "show"}
            onSignupActionsTarget={setTarget}
          />
          {target &&
            createPortal(
              <>
                {state === "show" && <button>Show signups</button>}
                <span className="staff-signup-bar-actions">
                  <button>Settings</button>
                </span>
              </>,
              target,
            )}
        </>
      );
    }
    try {
      await act(async () => root.render(<Harness />));
      const settings = [...host.querySelectorAll("button")].find(
        (node) => node.textContent === "Settings",
      )!;
      const review = [...host.querySelectorAll("button")].find(
        (node) => node.textContent === "Review ›",
      )!;
      expect(
        settings.compareDocumentPosition(review) &
          (state === "show"
            ? Node.DOCUMENT_POSITION_PRECEDING
            : Node.DOCUMENT_POSITION_FOLLOWING),
      ).toBeTruthy();
      expect(!!settings.closest(".publication-awareness")).toBe(
        state === "draft",
      );
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
it("V10 waits for publication and signup reads before its first attention announcement", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  let finish!: (value: unknown) => void;
  fixture.api.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () =>
      root.render(
        <RosterHeader
          seasonId="1"
          seasons={[]}
          roster={roster}
          pool="all"
          canRoster
          canSignups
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
    const status = host.querySelector('[role="status"].sr-only')!;
    expect(status.textContent).toBe("");
    await act(async () => fixture.report!(1, false, false));
    expect(status.textContent).toBe("");
    await act(async () => finish({ published: null, draft_changed: false }));
    expect(status.textContent).toBe("");
    await act(async () => fixture.report!(3, false, true));
    expect(status.textContent).toBe("3 roster items need attention.");
    await act(async () => fixture.report!(3, false, true));
    expect(status.textContent).toBe("3 roster items need attention.");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
