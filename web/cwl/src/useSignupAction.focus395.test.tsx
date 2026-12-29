// @vitest-environment happy-dom
import { act, useRef } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import useSignupAction from "./useSignupAction";
import { DashboardPermissions } from "./DashboardPermissions";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
it.each(["read-failure", "write", "refresh"] as const)(
  "deferred %s restores only when focus stays in the fallback",
  async (phase) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    for (const moved of [false, true]) {
      const season = {
        id: 1,
        label: "2027-01",
        status: "draft",
        signup_open: true,
      };
      const state = {
        seasons: [season],
        member_season: { season_id: 1, revision: 1 },
      };
      let settle!: () => void;
      const pending = new Promise<void>((resolve) => {
        settle = resolve;
      });
      let reads = 0;
      api
        .mockReset()
        .mockImplementation(async (_path: string, method?: string) => {
          if (method === "PATCH") {
            if (phase === "write") await pending;
            return { ok: true };
          }
          reads++;
          if (phase === "read-failure" && reads === 2) {
            await pending;
            throw new Error("Synthetic read refused");
          }
          return state;
        });
      function Fixture() {
        const heading = useRef<HTMLHeadingElement>(null);
        const action = useSignupAction(
          season,
          async () => {
            if (phase === "refresh") await pending;
          },
          { focusFallback: () => heading.current },
        );
        return (
          <>
            <h1 tabIndex={-1} ref={heading}>
              Season
            </h1>
            <button
              disabled={action.busy}
              onClick={(event) =>
                void action.begin("close", event.currentTarget)
              }
            >
              Begin
            </button>
            <button>Another control</button>
            <p role="alert">{action.error}</p>
            {action.dialog}
          </>
        );
      }
      const host = document.createElement("div");
      document.body.append(host);
      const root = createRoot(host);
      try {
        await act(async () =>
          root.render(
            <DashboardPermissions.Provider
              value={{ owner: true, permissions: [] }}
            >
              <Fixture />
            </DashboardPermissions.Provider>,
          ),
        );
        const begin = host.querySelector<HTMLButtonElement>("button")!;
        const other = [...host.querySelectorAll("button")].find(
          (button) => button.textContent === "Another control",
        )!;
        begin.focus();
        await act(async () => begin.click());
        if (phase !== "read-failure")
          await act(async () =>
            [...document.querySelectorAll<HTMLButtonElement>("dialog button")]
              .find((button) => button.textContent === "Close signups")!
              .click(),
          );
        if (moved) other.focus();
        else if (phase === "read-failure") begin.blur();
        else host.querySelector<HTMLHeadingElement>("h1")!.focus();
        await act(async () => settle());
        await act(
          async () => new Promise((resolve) => setTimeout(resolve, 35)),
        );
        expect(document.activeElement).toBe(moved ? other : begin);
        expect(
          api.mock.calls.filter(([, method]) => method === "PATCH"),
        ).toHaveLength(phase === "read-failure" ? 0 : 1);
      } finally {
        await act(async () => root.unmount());
        host.remove();
      }
    }
  },
);
