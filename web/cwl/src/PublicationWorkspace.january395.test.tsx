// @vitest-environment happy-dom
import { act, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import PublicationWorkspace from "./PublicationWorkspace";
import { DashboardPermissions } from "./DashboardPermissions";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./ClanRosterImages", () => ({ default: () => null }));
vi.mock("./ManageBridgeWorkspace", () => ({ default: () => null }));
vi.mock("./StaffPlayerButton", () => ({ default: () => null }));
vi.mock("./useStaffDetailsPage", () => ({ default: () => {} }));
vi.mock("./PublicationChanges", () => ({
  default: ({
    onReady,
    onStatus,
  }: {
    onReady: (v: boolean) => void;
    onStatus: (v: string) => void;
  }) => {
    useEffect(() => {
      onReady(true);
      onStatus("ready");
    }, [onReady, onStatus]);
    return null;
  },
}));
const season = { id: 1, label: "2027-01", status: "draft", signup_open: true };
const preview = {
  draft_revision: 4,
  next_version: 1,
  published: null,
  last_publication: null,
  draft_changed: false,
  preview: {
    accounts: [
      {
        tag: "#A",
        player_name: "A",
        pool: "main",
        assigned_clan_tag: null,
        effective_weight: null,
      },
      {
        tag: "#B",
        player_name: "B",
        pool: "main",
        assigned_clan_tag: "#C",
        effective_weight: 1,
      },
    ],
    clans: [
      {
        tag: "#C",
        name: "C",
        pool: "main",
        capacity: 2,
        effective_capacity: 2,
      },
    ],
    assigned_count: 1,
    unassigned_count: 1,
  },
};
let cleanup: () => Promise<void>;
afterEach(async () => {
  await cleanup?.();
  api.mockReset();
});
async function mount(settings = true) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const onFix = vi.fn();
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{
          owner: false,
          permissions: ["cwl_publish", ...(settings ? ["cwl_settings"] : [])],
        }}
      >
        <PublicationWorkspace
          seasonId="1"
          seasons={[season]}
          onSeasonChange={() => {}}
          onFix={onFix}
          step="review"
          onStepChange={() => {}}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  cleanup = async () => {
    await act(async () => root.unmount());
    host.remove();
  };
  return { host, onFix };
}
it("uses one ordered warning source for page and publish dialog, rereading signup state first", async () => {
  let open = true;
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons: [{ ...season, signup_open: open }] }
      : preview,
  );
  const { host, onFix } = await mount();
  const warnings = () =>
    [...host.querySelectorAll(".publication-check-chips > *")].map((e) =>
      e.textContent?.replace(/ ›$/, "").trim(),
    );
  expect(warnings()).toEqual([
    "Signups are still open",
    "1 account unplaced",
    "1 missing weight",
    "1 clan under clan size · 1 open place",
  ]);
  const under = [...host.querySelectorAll("button")].find((e) =>
    e.textContent?.includes("under clan size"),
  )!;
  await act(async () => under.click());
  expect(onFix).toHaveBeenCalledWith("under_capacity", "main");
  expect(host.querySelector(".publication-check-chips a")).not.toBeNull();
  await act(async () => {
    const box = host.querySelector<HTMLInputElement>(".publication-ack input")!;
    box.click();
  });
  open = false;
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((e) => e.textContent === "Publish roster")!
      .click(),
  );
  expect(api.mock.calls.filter(([path]) => path === "/seasons")).toHaveLength(
    2,
  );
  expect(
    [...document.querySelectorAll(".publication-confirm-warnings li")].map(
      (e) => e.textContent,
    ),
  ).toEqual(warnings());
  expect(document.querySelector("dialog")?.textContent).not.toContain(
    "Signups are still open",
  );
  expect(
    api.mock.calls.every(([, method]) => !method || method === "GET"),
  ).toBe(true);
});
it("shows unavailable signup state on a failed read and limits Seasons navigation by permission", async () => {
  api.mockImplementation(async (path: string) => {
    if (path === "/seasons") throw Error("offline");
    return {
      ...preview,
      preview: {
        ...preview.preview,
        accounts: [],
        clans: [],
        unassigned_count: 0,
      },
    };
  });
  const { host } = await mount(false);
  expect(host.textContent).toContain("Signup state unavailable");
  expect(host.textContent).not.toContain("Checks clear");
  expect(host.querySelector(".publication-check-chips a")).toBeNull();
});
it("Refresh rechecks the signup flag instead of using the initial season prop", async () => {
  let open = false;
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons: [{ ...season, signup_open: open }] }
      : preview,
  );
  const { host } = await mount();
  expect(host.textContent).not.toContain("Signups are still open");
  open = true;
  await act(async () =>
    host.querySelector<HTMLButtonElement>('[aria-label="Refresh"]')!.click(),
  );
  expect(host.textContent).toContain("Signups are still open");
});

it.each([false, true])(
  "returns Cancel focus to the Publish opener after its deferred signup read (fails=%s)",
  async (fails) => {
    const data = {
      ...preview,
      preview: { ...preview.preview, unassigned_count: 0 },
    };
    api.mockImplementation(async (path: string) =>
      path === "/seasons"
        ? { seasons: [{ ...season, signup_open: false }] }
        : data,
    );
    const { host } = await mount();
    const opener = [...host.querySelectorAll("button")].find(
      (b) => b.textContent === "Publish roster",
    )!;
    opener.focus();
    let resolve!: (value: unknown) => void, reject!: (error: Error) => void;
    api.mockImplementation(async (path: string) =>
      path === "/seasons"
        ? new Promise((yes, no) => {
            resolve = yes;
            reject = no;
          })
        : data,
    );
    await act(async () => opener.click());
    expect(opener.disabled).toBe(true);
    opener.blur();
    await act(async () => {
      if (fails) reject(new Error("offline"));
      else resolve({ seasons: [{ ...season, signup_open: false }] });
    });
    expect(document.querySelector("dialog")).not.toBeNull();
    await act(async () =>
      [...document.querySelectorAll<HTMLButtonElement>("dialog button")]
        .find((b) => b.textContent === "Cancel")!
        .click(),
    );
    expect(document.activeElement).toBe(opener);
    expect(
      api.mock.calls.every(([, method]) => !method || method === "GET"),
    ).toBe(true);
  },
);

it("keeps an unset-size clan out of under-capacity warnings and shows static setup warnings", async () => {
  const data = {
    ...preview,
    preview: {
      ...preview.preview,
      accounts: [preview.preview.accounts[1]],
      clans: [
        { ...preview.preview.clans[0], capacity: null, effective_capacity: 50 },
      ],
      assigned_count: 1,
      unassigned_count: 0,
    },
  };
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons: [{ ...season, signup_open: false }] }
      : data,
  );
  const { host, onFix } = await mount();
  const checks = host.querySelector(".publication-check-chips")!;
  expect(checks.textContent).toContain("C is not set up");
  expect(checks.textContent).not.toContain("Checks clear");
  const setup = checks.querySelector<HTMLElement>(
    ".publication-static-warning",
  )!;
  expect(setup.textContent).toBe("C is not set up");
  expect(setup.tagName).toBe("SPAN");
  expect(setup.querySelector("button, a")).toBeNull();
  const readsBeforeSetupClick = api.mock.calls.length;
  await act(async () => setup.click());
  expect(api.mock.calls).toHaveLength(readsBeforeSetupClick);
  expect(onFix).not.toHaveBeenCalled();
  expect(
    host.querySelector(".publication-check-chips")?.textContent,
  ).not.toContain("under clan size");
  const publish = [...host.querySelectorAll("button")].find(
    (button) => button.textContent === "Publish roster",
  )!;
  await act(async () => publish.click());
  expect(document.querySelector("dialog")).not.toBeNull();
  expect(document.querySelector("dialog")?.textContent).not.toContain(
    "under clan size",
  );
  const confirmation = document.querySelector(".publication-confirm-warnings")!;
  expect(confirmation.textContent).toBe("C is not set up");
  expect(confirmation.querySelector("li")?.textContent).toBe("C is not set up");
  expect(confirmation.querySelector("button, a")).toBeNull();
  const readsBeforeConfirmationClick = api.mock.calls.length;
  await act(async () =>
    (confirmation.querySelector("li") as HTMLElement).click(),
  );
  expect(api.mock.calls).toHaveLength(readsBeforeConfirmationClick);
  expect(onFix).not.toHaveBeenCalled();
  expect(
    api.mock.calls.every(([, method]) => !method || method === "GET"),
  ).toBe(true);
});

it("shows Checking on the first signup read and keeps known warnings through slow Refresh and Publish", async () => {
  let resolve!: (value: unknown) => void;
  const state = { seasons: [{ ...season, signup_open: true }] };
  const data = {
    ...preview,
    preview: { ...preview.preview, unassigned_count: 0 },
  };
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? new Promise((yes) => {
          resolve = yes;
        })
      : data,
  );
  const { host } = await mount();
  expect(host.textContent).toContain("Checking signups…");
  expect(host.textContent).not.toContain("Signup state unavailable");
  expect(host.textContent).not.toContain("Checks clear");
  await act(async () => resolve(state));
  for (const action of ["Refresh", "Publish roster"]) {
    let finish!: (value: unknown) => void;
    api.mockImplementation(async (path: string) =>
      path === "/seasons"
        ? new Promise((yes) => {
            finish = yes;
          })
        : data,
    );
    await act(async () =>
      action === "Refresh"
        ? host
            .querySelector<HTMLButtonElement>('[aria-label="Refresh"]')!
            .click()
        : [...host.querySelectorAll("button")]
            .find((b) => b.textContent === "Publish roster")!
            .click(),
    );
    expect(host.textContent).toContain("Signups are still open");
    expect(host.textContent).not.toContain("Signup state unavailable");
    await act(async () => finish(state));
  }
  const dialog = document.querySelector("dialog")!;
  const descriptions = dialog
    .getAttribute("aria-describedby")!
    .split(" ")
    .map((id) => document.getElementById(id)!);
  expect(
    descriptions.some(
      (element) => !!element.querySelector(".publication-confirm-warnings"),
    ),
  ).toBe(true);
  expect(
    host.querySelectorAll(".publication-warning-content").length,
  ).toBeGreaterThan(0);
});

it("only replaces a known signup flag with Unavailable after failure and shows Checking on its retry", async () => {
  const data = {
    ...preview,
    preview: { ...preview.preview, unassigned_count: 0 },
  };
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons: [{ ...season, signup_open: false }] }
      : data,
  );
  const { host } = await mount();
  let reject!: (error: Error) => void, resolve!: (value: unknown) => void;
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? new Promise((yes, no) => {
          resolve = yes;
          reject = no;
        })
      : data,
  );
  await act(async () =>
    host.querySelector<HTMLButtonElement>('[aria-label="Refresh"]')!.click(),
  );
  expect(host.textContent).not.toContain("Signup state unavailable");
  await act(async () => reject(new Error("offline")));
  expect(host.textContent).toContain("Signup state unavailable");
  expect(host.textContent).not.toContain("Checks clear");
  await act(async () =>
    host.querySelector<HTMLButtonElement>('[aria-label="Refresh"]')!.click(),
  );
  expect(host.textContent).toContain("Checking signups…");
  expect(host.textContent).not.toContain("Signup state unavailable");
  await act(async () =>
    resolve({ seasons: [{ ...season, signup_open: false }] }),
  );
  expect(host.textContent).not.toContain("Checking signups…");
  expect(host.textContent).not.toContain("Signup state unavailable");
});
