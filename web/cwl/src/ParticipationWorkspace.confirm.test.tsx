// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
const api = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
// A retained result edit is the unsaved work the guards protect (not a live editor).
vi.mock("./ParticipationRecord", () => ({
  default: ({
    account,
    onDirty,
  }: {
    account: { tag: string };
    onDirty: (tag: string, dirty: boolean) => void;
  }) => (
    <button onClick={() => onDirty(account.tag, true)}>
      Retain local result edit
    </button>
  ),
}));
import ParticipationWorkspace from "./ParticipationWorkspace";
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const change = vi.fn(),
  data = {
    accounts: [
      {
        tag: "#PYY",
        player_name: "Fixture",
        pool: "main",
        assigned_clan_tag: "#PQQ",
        assigned_clan_name: "Family",
        attacks: 1,
        stars: 3,
        town_hall: 18,
        notes: "",
        revision: 1,
        in_latest_publication: true,
      },
    ],
    publication_version: 1,
    sync: {
      cycle: "2026-11",
      enabled: false,
      cycle_source: "settings",
      status: "waiting",
      warning: null,
      last_checked_at: null,
      last_success_at: null,
      updated_at: null,
    },
  };
const button = (name: string, within: ParentNode = document) =>
  [...within.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.trim() === name,
  )!;
const writes = () =>
  api.mock.calls.filter((call) => call[1] && call[1] !== "GET");
// Read refresh belongs to the page header. Other actions retain their menu.
async function menuAction(label: string) {
  if (label === "Refresh") {
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '.cwl-page-header [aria-label="Refresh"]',
        )!
        .click(),
    );
    return;
  }
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(
        ".participation-capture .roster-action-trigger",
      )!
      .click(),
  );
  const item = [
    ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
  ].find((e) => e.textContent?.trim() === label)!;
  await act(async () => {
    item.dispatchEvent(
      new MouseEvent("mousedown", { bubbles: true, button: 0 }),
    );
    item.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, button: 0 }));
    item.click();
  });
}
beforeEach(async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  localStorage.clear();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  api.mockReset().mockResolvedValue(data);
  change.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () =>
    root.render(
      <ParticipationWorkspace
        seasonId="1"
        seasons={[
          { id: 1, label: "November", status: "draft", signup_open: true },
          { id: 2, label: "December", status: "draft", signup_open: true },
        ]}
        onSeasonChange={change}
      />,
    ),
  );
  await act(async () => button("Retain local result edit").click());
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
it("Refresh Cancel retains the unsaved result edit, confirmed refresh reads once and never saves", async () => {
  const before = api.mock.calls.length;
  await menuAction("Refresh");
  expect(api.mock.calls).toHaveLength(before);
  await act(async () =>
    button("Cancel", document.querySelector(".confirm-dialog")!).click(),
  );
  expect(api.mock.calls).toHaveLength(before);
  expect(writes()).toHaveLength(0);
  await menuAction("Refresh");
  await menuAction("Refresh");
  await act(async () => {
    const confirm = button(
      "Discard and refresh",
      document.querySelector(".confirm-dialog")!,
    );
    confirm.click();
    confirm.click();
  });
  expect(api.mock.calls).toHaveLength(before + 1);
  expect(writes()).toHaveLength(0);
});
it("season change cancellation and double confirmation preserve callback value and zero writes", async () => {
  async function select() {
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          ".cwl-page-header .roster-menu-trigger",
        )!
        .click(),
    );
    const item = [
      ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
    ].find((e) => e.textContent?.includes("December"))!;
    await act(async () => {
      item.dispatchEvent(
        new MouseEvent("mousedown", { bubbles: true, button: 0 }),
      );
      item.dispatchEvent(
        new MouseEvent("mouseup", { bubbles: true, button: 0 }),
      );
      item.click();
    });
  }
  await select();
  expect(change).not.toHaveBeenCalled();
  await act(async () =>
    button("Cancel", document.querySelector(".confirm-dialog")!).click(),
  );
  expect(change).not.toHaveBeenCalled();
  await select();
  await act(async () => {
    const confirm = button(
      "Discard and change season",
      document.querySelector(".confirm-dialog")!,
    );
    confirm.click();
    confirm.click();
  });
  expect(change).toHaveBeenCalledExactlyOnceWith("2");
  expect(writes()).toHaveLength(0);
});

it("uses a controlled pressed-button pool group without inactive tab panels", async () => {
  const group = host.querySelector("#participation-pools")!;
  expect(group.getAttribute("role")).toBe("group");
  const buttons = [...group.querySelectorAll<HTMLButtonElement>("button")];
  expect(buttons).toHaveLength(2);
  expect(
    buttons.filter((item) => item.getAttribute("aria-pressed") === "true"),
  ).toHaveLength(1);
  expect(group.querySelector('[role="tab"]')).toBeNull();
  expect(api.mock.calls.every((call) => !call[1] || call[1] === "GET")).toBe(
    true,
  );
});
