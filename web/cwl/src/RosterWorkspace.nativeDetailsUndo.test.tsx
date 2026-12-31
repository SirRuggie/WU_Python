// @vitest-environment happy-dom
import { act, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import RosterWorkspace from "./RosterWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
import type { RosterAccount, RosterSnapshot } from "./roster";
const state = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: state.api,
}));
vi.mock("./RosterHeader", () => ({
  default: ({
    onSeasonChange,
  }: {
    onSeasonChange: (season: string) => void;
  }) => (
    <>
      <h1 tabIndex={-1}>Roster heading</h1>
      <button onClick={() => onSeasonChange("2")}>Next fixture season</button>
    </>
  ),
}));
vi.mock("./SignupActivity", () => ({ default: () => null }));
vi.mock("./RosterAccountCard", () => ({
  default: ({
    account,
    selected,
    onToggle,
    onAssign,
    onDetails,
  }: {
    account: RosterAccount;
    selected: boolean;
    onToggle: () => void;
    onAssign: (trigger: HTMLElement) => void;
    onDetails: () => void;
  }) => (
    <div id={`roster-account-${account.tag}`}>
      <button aria-pressed={selected} onClick={onToggle}>
        Select {account.tag}
      </button>
      <button onClick={(event) => onAssign(event.currentTarget)}>
        Row {account.tag}
      </button>
      <button onClick={onDetails}>Details {account.tag}</button>
    </div>
  ),
}));
vi.mock("./RosterAssignPanel", () => ({
  default: ({
    onAssign,
    onClose,
  }: {
    onAssign: (destination: string | null) => Promise<boolean>;
    onClose: () => void;
  }) => {
    useEffect(
      () => () => {
        document.querySelector<HTMLHeadingElement>("h1")?.focus();
      },
      [],
    );
    return (
      <div>
        <button
          onClick={async () => {
            if (await onAssign("#CLAN")) onClose();
          }}
        >
          Confirm assign
        </button>
        <button
          onClick={async () => {
            if (await onAssign(null)) onClose();
          }}
        >
          Confirm unassign
        </button>
      </div>
    );
  },
}));
const accounts = Array.from({ length: 55 }, (_, index) => ({
  tag: `#P${String(index).padStart(2, "0")}`,
  user_id: String(index),
  player_name: `Player ${index}`,
  pool: "main",
  town_hall: 16,
  source_weight: 150000,
  source_status: "current",
  source_name: "fixture",
  effective_weight: 150000,
  assigned_clan_tag: null,
  kept: false,
})) as RosterAccount[];
let snapshot: RosterSnapshot;
let reloadFailure: Error | null;
let undoAvailable: boolean;
let root: ReturnType<typeof createRoot>;
let host: HTMLDivElement;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 0;
  });
  HTMLElement.prototype.scrollIntoView = vi.fn();
  sessionStorage.clear();
  localStorage.clear();
  history.replaceState(null, "", "/cwl/roster");
  snapshot = {
    revision: 1,
    accounts: structuredClone(accounts),
    clans: [],
    undo: null,
    metadata_updating: false,
  };
  reloadFailure = null;
  undoAvailable = true;
  state.api.mockImplementation(
    async (path: string, method = "GET", body?: Record<string, unknown>) => {
      if (method === "PATCH") {
        const tags = (body?.tags as string[] | undefined) ?? [
          decodeURIComponent(path.split("/").at(-1)!),
        ];
        snapshot = {
          ...snapshot,
          revision: snapshot.revision + 1,
          accounts: snapshot.accounts.map((account) =>
            tags.includes(account.tag)
              ? {
                  ...account,
                  assigned_clan_tag: body?.assigned_clan_tag as string | null,
                  kept: !!body?.assigned_clan_tag,
                }
              : account,
          ),
        };
        snapshot.undo = undoAvailable
          ? ({
              id: 1,
              revision: snapshot.revision,
              label: "Accounts moved",
            } as RosterSnapshot["undo"])
          : null;
        return {};
      }
      if (method === "POST" && path.endsWith("/undo")) {
        snapshot = {
          ...snapshot,
          revision: snapshot.revision + 1,
          accounts: structuredClone(accounts),
          undo: null,
        };
        return {};
      }
      if (path.includes("/roster")) {
        if (reloadFailure) throw reloadFailure;
        return structuredClone(snapshot);
      }
      return {};
    },
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  state.api.mockReset();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
async function mount(extra: Record<string, unknown> = {}) {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <RosterWorkspace
          seasonId="1"
          seasons={[]}
          onSeasonChange={() => {}}
          {...extra}
        />
      </DashboardPermissions.Provider>,
    ),
  );
}
function button(text: string) {
  const result = [
    ...document.querySelectorAll<HTMLButtonElement>("button"),
  ].find((item) => item.textContent?.trim() === text);
  expect(result, text).toBeDefined();
  return result!;
}
async function click(text: string) {
  await act(async () => button(text).click());
}
it.each([false, true])(
  "keeps native Details focused after Undo and Escape closes it (desktop: %s)",
  async (desktop) => {
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: query.includes("min-width") ? desktop : !desktop,
      addEventListener() {},
      removeEventListener() {},
    }));
    HTMLDialogElement.prototype.show = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      frames.push(callback);
      return frames.length;
    });
    await mount();
    await click("Details #P00");
    const dialog = document.querySelector(
      "dialog.details-frame",
    ) as HTMLDialogElement;
    expect(dialog.open).toBe(true);
    expect(dialog.hasAttribute("role")).toBe(false);
    await click("Change clan");
    await click("Confirm assign");
    const undo = button("Undo");
    undo.focus();
    await act(async () => undo.click());
    await act(async () => {
      while (frames.length) frames.shift()!(0);
    });
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(dialog.textContent).toContain("Last placement change undone.");
    expect(dialog.querySelector(".roster-undo-dismiss")).not.toBeNull();
    await act(async () =>
      document.activeElement!.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Escape",
          bubbles: true,
          cancelable: true,
        }),
      ),
    );
    expect(document.querySelector("dialog.details-frame")).toBeNull();
    const result = host.querySelector(".roster-undo-toast")!;
    expect(result.getAttribute("aria-live")).toBe("off");
    await click("Details #P00");
    const reopened = document.querySelector<HTMLDialogElement>(
      "dialog.details-frame",
    )!;
    await act(async () =>
      reopened
        .querySelector<HTMLButtonElement>(".roster-undo-dismiss")!
        .click(),
    );
    expect(reopened.contains(document.activeElement)).toBe(true);
    await act(async () =>
      document.activeElement!.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Escape",
          bubbles: true,
          cancelable: true,
        }),
      ),
    );
    expect(document.querySelector("dialog.details-frame")).toBeNull();
    expect(host.querySelector(".roster-undo-toast")).toBeNull();
  },
);

it.each(["unassign", "remove"] as const)(
  "395 restores useful focus after a successful Details %s retry",
  async (action) => {
    HTMLDialogElement.prototype.show = HTMLDialogElement.prototype.showModal =
      function () {
        this.open = true;
      };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      frames.push(callback);
      return frames.length;
    });
    vi.stubGlobal("cancelAnimationFrame", () => {});
    snapshot.accounts = snapshot.accounts.slice(0, 3);
    snapshot.accounts[0] = {
      ...snapshot.accounts[0],
      assigned_clan_tag: "#CLAN",
      kept: true,
    };
    const original = state.api.getMockImplementation()!;
    let refused = false;
    state.api.mockImplementation(async (path, method, body) => {
      if (
        (action === "unassign" && method === "PATCH") ||
        (action === "remove" && method === "DELETE")
      ) {
        if (!refused) {
          refused = true;
          throw new Error("Save refused");
        }
        if (action === "remove") {
          snapshot = {
            ...snapshot,
            revision: snapshot.revision + 1,
            accounts: snapshot.accounts.filter(
              (account) => account.tag !== "#P00",
            ),
          };
          return {};
        }
      }
      return original(path, method, body);
    });
    await mount();
    await act(async () => button("Details #P00").focus());
    await click("Details #P00");
    await click(action === "unassign" ? "Unassign from clan" : "Remove signup");
    const confirm = () =>
      document.querySelector<HTMLButtonElement>(
        "dialog.confirm-dialog .primary, dialog.confirm-dialog .confirm-danger",
      )!;
    await act(async () => confirm().click());
    expect(
      document.querySelector("dialog.confirm-dialog [role=alert]")?.textContent,
    ).toContain("Save refused");
    await act(async () => confirm().click());
    await act(async () => {
      while (frames.length) frames.shift()!(0);
    });
    if (action === "unassign") {
      const details = document.querySelector("dialog.details-frame")!;
      expect(details.contains(document.activeElement)).toBe(true);
      expect(document.activeElement?.textContent).toBe("Change clan");
    } else {
      expect(document.querySelector("dialog.details-frame")).toBeNull();
      expect(document.activeElement).toBe(
        host.querySelector(".roster-list-heading"),
      );
    }
  },
);

it("395 preserves a connected Details opener on an ordinary close", async () => {
  HTMLDialogElement.prototype.show = HTMLDialogElement.prototype.showModal =
    function () {
      this.open = true;
    };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.push(callback);
    return frames.length;
  });
  await mount();
  const opener = button("Details #P00");
  await act(async () => opener.focus());
  await click("Details #P00");
  const close =
    document.querySelector<HTMLButtonElement>(
      "dialog.details-frame .details-close",
    ) ||
    [
      ...document.querySelectorAll<HTMLButtonElement>(
        "dialog.details-frame button",
      ),
    ].find((button) => button.textContent?.includes("Accounts & signups"))!;
  expect(close).toBeTruthy();
  await act(async () => close.click());
  await act(async () => {
    while (frames.length) frames.shift()!(0);
  });
  expect(document.activeElement).toBe(opener);
});

it("403 Filler keeps native Details Back, Close and account navigation off through PATCH and reload", async () => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.show = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  await mount();
  await click("Details #P01");
  const dialog = document.querySelector<HTMLDialogElement>(
    "dialog.details-frame",
  )!;
  const name = dialog.getAttribute("aria-label");
  const original = state.api.getMockImplementation()!;
  let finishPatch!: () => void;
  let finishReload!: () => void;
  let saved = false;
  state.api.mockImplementation(async (path, method = "GET", body) => {
    if (method === "PATCH" && path.includes("/roster-filler/")) {
      await new Promise<void>((resolve) => {
        finishPatch = resolve;
      });
      saved = true;
      snapshot = {
        ...snapshot,
        revision: 2,
        accounts: snapshot.accounts.map((account) =>
          account.tag === "#P01"
            ? { ...account, roster_filler: true }
            : account,
        ),
      };
      return { revision: 2, roster_filler: true, mark_revision: 1 };
    }
    if (saved && method === "GET" && path.includes("/roster?"))
      await new Promise<void>((resolve) => {
        finishReload = resolve;
      });
    return original(path, method, body);
  });
  const checkbox = dialog.querySelector<HTMLInputElement>(
    ".roster-filler-control input",
  )!;
  await act(async () => {
    checkbox.click();
    checkbox.click();
  });
  const navigation = [
    ...dialog.querySelectorAll<HTMLButtonElement>(
      ".details-frame-navigation button",
    ),
  ];
  expect(navigation).toHaveLength(3);
  expect(navigation.every((row) => row.disabled)).toBe(true);
  await act(async () => {
    navigation.forEach((row) => row.click());
    dialog.dispatchEvent(new Event("cancel", { cancelable: true }));
    dialog.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: "Escape",
        bubbles: true,
        cancelable: true,
      }),
    );
  });
  expect(dialog.open).toBe(true);
  expect(dialog.getAttribute("aria-label")).toBe(name);
  expect(document.querySelectorAll(".roster-saving-status")).toHaveLength(1);
  const live = dialog.querySelector("[data-roster-save-announcement]")!;
  expect(live.closest('[aria-busy="true"]')).toBeNull();
  expect(live.closest("dialog")).toBe(dialog);
  await act(async () => finishPatch());
  expect(navigation.every((row) => row.disabled)).toBe(true);
  expect(dialog.querySelector(".roster-saving-status")).not.toBeNull();
  await act(async () => finishReload());
  expect(document.querySelector(".roster-saving-status")).toBeNull();
  expect(navigation.every((row) => !row.disabled)).toBe(true);
  expect(
    state.api.mock.calls.filter(
      ([path, method]) =>
        method === "PATCH" && path.includes("/roster-filler/"),
    ),
  ).toHaveLength(1);
  await act(async () => navigation[2].click());
  expect(dialog.getAttribute("aria-label")).not.toBe(name);
});

it.each(["unassign", "pool", "remove"] as const)(
  "403 rework %s confirm owns saving, Cancel lock and a single failure",
  async (action) => {
    HTMLDialogElement.prototype.show = HTMLDialogElement.prototype.showModal =
      function () {
        this.open = true;
      };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
    snapshot.accounts = snapshot.accounts.slice(0, 3);
    snapshot.accounts[0] = {
      ...snapshot.accounts[0],
      assigned_clan_tag: "#CLAN",
      kept: true,
    };
    await mount();
    await click("Details #P00");
    await click(
      action === "unassign"
        ? "Unassign from clan"
        : action === "remove"
          ? "Remove signup"
          : "Switch to Lazy CWL",
    );
    const modal = document.querySelector<HTMLDialogElement>(
      "dialog.confirm-dialog",
    )!;
    const original = state.api.getMockImplementation()!;
    let reject!: (error: unknown) => void;
    state.api.mockImplementation((path, method, body) =>
      method && method !== "GET"
        ? new Promise((_yes, no) => {
            reject = no;
          })
        : original(path, method, body),
    );
    const confirm = modal.querySelector<HTMLButtonElement>(
      ".primary,.confirm-danger",
    )!;
    const cancel = [
      ...modal.querySelectorAll<HTMLButtonElement>("button"),
    ].find((button) => button.textContent === "Cancel")!;
    await act(async () => {
      confirm.click();
      confirm.click();
    });
    expect(cancel.disabled).toBe(true);
    expect(confirm.disabled).toBe(true);
    expect(document.querySelectorAll(".roster-saving-status")).toHaveLength(1);
    const live = document.querySelector("[data-roster-save-announcement]")!;
    expect(live.closest("dialog")).toBe(modal);
    expect(live.closest('[aria-busy="true"]')).toBeNull();
    await act(async () => {
      cancel.click();
      modal.dispatchEvent(new Event("cancel", { cancelable: true }));
    });
    expect(modal.open).toBe(true);
    await act(async () => reject(new Error("Only the front error")));
    expect(document.querySelector(".roster-saving-status")).toBeNull();
    const alerts = [...document.querySelectorAll('[role="alert"]')].filter(
      (node) => node.textContent?.includes("Only the front error"),
    );
    expect(alerts).toHaveLength(1);
    expect(alerts[0].closest("dialog")).toBe(modal);
    expect(cancel.disabled).toBe(false);
    await act(async () => cancel.click());
    const remaining = [...document.querySelectorAll('[role="alert"]')].filter(
      (node) => node.textContent?.includes("Only the front error"),
    );
    expect(remaining).toHaveLength(1);
    expect(
      remaining[0].closest("dialog")?.classList.contains("details-frame"),
    ).toBe(true);
    expect(
      state.api.mock.calls.filter(([, method]) => method && method !== "GET"),
    ).toHaveLength(1);
  },
);

it("403 rework removal replaces an earlier signup-switch result", async () => {
  HTMLDialogElement.prototype.show = HTMLDialogElement.prototype.showModal =
    function () {
      this.open = true;
    };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const original = state.api.getMockImplementation()!;
  state.api.mockImplementation(async (path, method, body) => {
    if (method === "POST" && path.endsWith("/staff-signup-changes")) {
      snapshot = {
        ...snapshot,
        revision: 2,
        accounts: snapshot.accounts.map((account) =>
          account.tag === "#P00"
            ? { ...account, pool: "lazy" as const }
            : account,
        ),
        undo: { id: 99, revision: 2, label: "1 switched to Lazy" },
      };
      return { count: 1 };
    }
    if (method === "DELETE") {
      snapshot = {
        ...snapshot,
        revision: 3,
        accounts: snapshot.accounts.filter((account) => account.tag !== "#P00"),
        undo: null,
      };
      return {};
    }
    return original(path, method, body);
  });
  await mount();
  await click("Details #P00");
  await click("Switch to Lazy CWL");
  await act(async () =>
    document
      .querySelector<HTMLButtonElement>("dialog.confirm-dialog .primary")!
      .click(),
  );
  expect(document.body.textContent).toContain("1 switched to Lazy");
  await click("Remove signup");
  await act(async () =>
    document
      .querySelector<HTMLButtonElement>(
        "dialog.confirm-dialog .confirm-danger",
      )!
      .click(),
  );
  expect(document.body.textContent).not.toContain("1 switched to Lazy");
  expect(document.body.textContent).toContain("Signup removed.");
});
