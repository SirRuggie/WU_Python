// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterAssignPanel from "./RosterAssignPanel";
import type { RosterAccount, RosterSnapshot } from "./roster";
it.each(["main", "lazy"] as const)(
  "moves focus to the real panel heading after keeping %s",
  async (pool) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    const accounts = ["main", "lazy"].map((pool) => ({
      tag: pool,
      pool,
      player_name: pool,
      effective_weight: 150000,
      assigned_clan_tag: null,
    })) as RosterAccount[];
    const assign = vi.fn(async () => true);
    function Fixture() {
      const [selected, setSelected] = useState(accounts);
      return (
        <RosterAssignPanel
          roster={
            { revision: 1, accounts, clans: [], undo: null } as RosterSnapshot
          }
          selectedAccounts={selected}
          hiddenTags={[]}
          busy={false}
          trigger={null}
          onClose={() => {}}
          onAssign={assign}
          onKeepPool={(pool) =>
            setSelected((current) =>
              current.filter((account) => account.pool === pool),
            )
          }
        />
      );
    }
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () => root.render(<Fixture />));
      const button = [...document.querySelectorAll("button")].find(
        (button) =>
          button.textContent ===
          `Keep ${pool === "main" ? "Main" : "Lazy"} only`,
      )!;
      button.focus();
      await act(async () => button.click());
      const heading = document.querySelector("dialog h2")!;
      expect(document.activeElement).toBe(heading);
      expect(heading.textContent).toBe("Assign selected accounts");
      expect(
        document.querySelectorAll(".roster-assign-keep-pool"),
      ).toHaveLength(0);
      expect(assign).not.toHaveBeenCalled();
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
