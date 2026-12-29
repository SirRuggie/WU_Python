// @vitest-environment happy-dom
import { act, StrictMode, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import HostingClanControls, { ArchiveHostingClan } from "./HostingClanControls";
import ClanSettings from "./ClanSettings";
import { DashboardPermissions } from "./DashboardPermissions";
import { ApiError } from "./api";
import type { Pool } from "./api";
import type { RosterClan, RosterSnapshot } from "./roster";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("./ActionPanel", () => ({
  default: ({ children, footer, onClose, busy }: any) => (
    <div role="dialog">
      <button aria-label="Close panel" disabled={busy} onClick={onClose}>
        Close
      </button>
      {children}
      {footer}
    </div>
  ),
}));
vi.mock("./ConfirmDialog", () => ({
  default: ({
    onConfirm,
    onCancel,
    disabled,
    text,
    confirmLabel = "Archive clan",
    cancelLabel = "Cancel",
  }: any) => (
    <div role="dialog">
      {text}
      <button disabled={disabled} onClick={onConfirm}>
        {confirmLabel}
      </button>
      <button onClick={onCancel}>{cancelLabel}</button>
    </div>
  ),
}));
const choice = { tag: "#P2Y", name: "New host" };
const hostClan: RosterClan = {
  ...choice,
  pool: null,
  capacity: null,
  effective_capacity: 30,
  assigned_count: 0,
  min_weight: null,
  max_weight: null,
  archived: false,
};
let root: Root, host: HTMLDivElement;
let snapshot: RosterSnapshot;
let directory: unknown;
let failDirectory: boolean;
let changed = vi.fn(async (): Promise<RosterSnapshot> => snapshot);
let post: () => Promise<unknown>;
let patch: (body: any) => Promise<unknown>;
const notice = vi.fn(),
  added = vi.fn();
const button = (text: string) =>
  [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => item.textContent?.trim() === text,
  )!;
const click = async (text: string) => act(async () => button(text).click());
const changeInput = async (label: string, value: string) => {
  const input = [...host.querySelectorAll<HTMLInputElement>("input")].find(
    (item) =>
      host.querySelector(`label[for="${item.id}"]`)?.textContent === label,
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const capacity = async () => {
  const menu = [
    ...host.querySelectorAll<HTMLButtonElement>(".roster-menu-trigger"),
  ].find((item) =>
    item.closest(".roster-menu")?.textContent?.includes("Clan size"),
  )!;
  await act(async () => menu.click());
  const option = [
    ...host.querySelectorAll<HTMLElement>('[role="menuitem"]'),
  ].find((item) => item.textContent === "30v30")!;
  await act(async () => option.click());
};
async function renderControls(
  permissions = ["cwl_settings", "cwl_roster"],
  pool: Pool = "lazy",
  seasonId = "1",
) {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: false, permissions }}>
        <HostingClanControls
          clans={[]}
          seasonId={seasonId}
          pool={pool}
          onChanged={changed}
          onBusy={() => {}}
          disabled={false}
          onNotice={notice}
          onAdded={added}
        />
      </DashboardPermissions.Provider>,
    ),
  );
}
async function choose() {
  await click("Add hosting clan");
  await click("New host · #P2Y");
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLElement.prototype.scrollIntoView = vi.fn();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  snapshot = { revision: 8, clans: [hostClan], accounts: [], undo: null };
  directory = [];
  failDirectory = false;
  notice.mockReset();
  added.mockReset();
  changed = vi.fn(async () => snapshot);
  post = async () => ({});
  patch = async (body) => {
    snapshot = {
      ...snapshot,
      revision: snapshot.revision + 1,
      clans: [{ ...hostClan, ...body }],
    };
    return {};
  };
  api
    .mockReset()
    .mockImplementation(
      async (path: string, method?: string, body?: unknown) => {
        if (method === "POST") return post();
        if (method === "PATCH") return patch(body);
        if (path === "/approved-clans") return { clans: [choice] };
        if (path === "/clans") {
          if (failDirectory) throw new Error("Directory unavailable");
          return { clans: directory };
        }
        return choice;
      },
    );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
it.each(["170", "170k", "170000", "170,000"])(
  "new-clan selection normalizes %s and writes POST then refresh then PATCH with the fresh revision",
  async (minimum) => {
    const order: string[] = [];
    post = async () => {
      order.push("POST");
      return {};
    };
    const originalPatch = patch;
    patch = async (body) => {
      order.push("PATCH");
      return originalPatch(body);
    };
    changed.mockImplementation(async () => {
      order.push("GET roster");
      return snapshot;
    });
    await renderControls();
    await choose();
    expect(host.textContent).toContain("Lazy CWL");
    expect(button("Add clan").disabled).toBe(true);
    expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
    await capacity();
    await changeInput("Minimum weight", minimum);
    await changeInput("Maximum weight", "160");
    expect(button("Add clan").disabled).toBe(true);
    await changeInput("Maximum weight", "180");
    await click("Add clan");
    expect(order).toEqual(["POST", "GET roster", "PATCH", "GET roster"]);
    expect(api).toHaveBeenCalledWith("/clans", "POST", {
      tag: choice.tag,
      pool: null,
    });
    expect(api).toHaveBeenCalledWith(
      "/seasons/1/lineup/%23P2Y/rules",
      "PATCH",
      {
        revision: 8,
        pool: "lazy",
        capacity: 30,
        min_weight: 170000,
        max_weight: 180000,
      },
    );
    expect(added).toHaveBeenCalledWith(
      expect.objectContaining({ pool: "lazy", capacity: 30 }),
    );
    expect(notice.mock.calls.filter(([value]) => value)).toEqual([
      ["New host added as a hosting clan."],
    ]);
    expect(host.querySelector('[role="dialog"]')).toBeNull();
  },
);
it("blocks double submission and close while either write is pending", async () => {
  let resolve!: () => void;
  post = () =>
    new Promise((done) => {
      resolve = () => done({});
    });
  await renderControls();
  await choose();
  await capacity();
  await act(async () => {
    button("Add clan").click();
    button("Add clan").click();
  });
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(
    host.querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .disabled,
  ).toBe(true);
  await act(async () => resolve());
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
});
it("returning saved rules are shown after POST, preserved on close, and reveal the actual saved pool", async () => {
  directory = [{ ...choice, archived: true }];
  const saved: RosterClan = {
    ...hostClan,
    pool: "main",
    capacity: 15,
    min_weight: 150000,
    max_weight: 170000,
  };
  snapshot = { ...snapshot, clans: [saved] };
  await renderControls();
  await choose();
  expect(host.textContent).toContain(
    "Hosted before. Add it to see its saved settings.",
  );
  expect(host.textContent).not.toContain("Minimum weight");
  await click("Add clan");
  expect(host.textContent).toContain("Main CWL");
  expect(button("Done").disabled).toBe(false);
  expect(
    [
      ...host.querySelectorAll<HTMLInputElement>(
        ".clan-settings-weight-input input",
      ),
    ].map((input) => input.value),
  ).toEqual(["150k", "170k"]);
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  expect(snapshot.clans[0]).toEqual(saved);
  expect(added).toHaveBeenCalledWith(saved);
});
it("returning without saved rules requires an explicit second save using defaults", async () => {
  directory = [{ ...choice, archived: true }];
  await renderControls();
  await choose();
  await click("Add clan");
  expect(button("Save settings").disabled).toBe(true);
  expect(host.textContent).toContain("Lazy CWL");
  await capacity();
  await click("Save settings");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
});
it("directory failure uses the returning flow", async () => {
  failDirectory = true;
  await renderControls();
  await choose();
  expect(host.textContent).toContain("Add it to see its saved settings.");
  expect(host.textContent).not.toContain("Hosted before.");
  await click("Add clan");
  expect(button("Save settings").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("a failed returning refresh retries the read, reveals saved rules and never PATCHes defaults", async () => {
  directory = [{ ...choice, archived: true }];
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", capacity: 15, min_weight: 150000 }],
  };
  changed
    .mockRejectedValueOnce(new Error("Offline"))
    .mockImplementation(async () => snapshot);
  await renderControls();
  await choose();
  await click("Add clan");
  expect(host.textContent).toContain(
    "New host added. Its settings were not saved.",
  );
  await click("Try again");
  expect(host.textContent).toContain("Main CWL");
  expect(button("Done").disabled).toBe(false);
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
for (const status of [0, 408, 409, 500]) {
  it(`PATCH ${status} keeps fields and retry sends only PATCH with a new read revision`, async () => {
    let fail = true;
    const originalPatch = patch;
    patch = async (body) => {
      if (fail) throw new ApiError("Save failed", status);
      return originalPatch(body);
    };
    await renderControls();
    await choose();
    await capacity();
    await click("Add clan");
    expect(host.textContent).toContain(
      status === 409
        ? "New host added. Its settings were not saved."
        : "Settings save could not be confirmed. Select Try again to check the saved settings.",
    );
    snapshot = { ...snapshot, revision: 12 };
    fail = false;
    await click("Try again");
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
    expect(
      api.mock.calls.filter((call) => call[1] === "PATCH").at(-1)?.[2],
    ).toMatchObject({ revision: 12 });
  });
}
it("concurrent saved rules after the POST require review before any PATCH", async () => {
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", capacity: 15, min_weight: 155000 }],
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  expect(host.textContent).toContain(
    "Hosting clans changed elsewhere. Select Use latest settings to replace your edits.",
  );
  expect(button("Try again").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  await click("Use latest settings");
  expect(host.textContent).toContain("Main CWL");
  expect(button("Done").disabled).toBe(false);
});
it("a lost PATCH response is reconciled by reads and never overwrites a later staff edit", async () => {
  patch = async () => {
    snapshot = {
      ...snapshot,
      revision: 12,
      clans: [{ ...hostClan, pool: "main", capacity: 15 }],
    };
    throw new ApiError("Network lost", 0);
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await click("Try again");
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
  expect(button("Try again").disabled).toBe(true);
});
it("a lost POST response checks saved state before continuing and sends no second POST", async () => {
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  expect(button("Check add").disabled).toBe(false);
  await click("Check add");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  await click("Save settings");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});
it("a rejected POST permits correction without attempting settings", async () => {
  post = async () => {
    throw new ApiError("Invalid clan", 400);
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  expect(host.textContent).toContain("Invalid clan");
  expect(changed).not.toHaveBeenCalled();
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("abandoning the season during POST prevents the PATCH and late feedback", async () => {
  let finish!: () => void;
  post = () =>
    new Promise((resolve) => {
      finish = () => resolve({});
    });
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await act(async () => root.render(<p>Another season</p>));
  await act(async () => finish());
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  expect(added).not.toHaveBeenCalled();
});
for (const permissions of [
  ["cwl_settings"],
  ["cwl_roster"],
  ["cwl_settings", "cwl_signups"],
  ["cwl_settings", "cwl_roster"],
]) {
  it(`preserves granted actions for ${permissions.join("+")}`, async () => {
    await renderControls(permissions);
    const canAdd =
      permissions.includes("cwl_settings") &&
      (permissions.includes("cwl_roster") ||
        permissions.includes("cwl_signups"));
    expect(!!button("Add hosting clan")).toBe(canAdd);
    if (!canAdd) {
      expect(api).not.toHaveBeenCalled();
      return;
    }
    await choose();
    const setup = permissions.includes("cwl_roster");
    expect(host.textContent?.includes("Minimum weight")).toBe(setup);
    if (setup) await capacity();
    await click("Add clan");
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
    expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(
      setup ? 1 : 0,
    );
  });
}
it("archive blocks assigned players and stays available at zero", async () => {
  const render = async (count: number) =>
    act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          <ArchiveHostingClan
            clan={{ ...hostClan, assigned_count: count }}
            disabled={false}
            onChanged={async () => {
              await changed();
            }}
            onBusy={() => {}}
          />
        </DashboardPermissions.Provider>,
      ),
    );
  await render(1);
  expect(button("Archive hosting clan").disabled).toBe(true);
  expect(host.textContent).toContain(
    "1 player is assigned here. Assign them elsewhere first.",
  );
  await render(0);
  expect(button("Archive hosting clan").disabled).toBe(false);
});
for (const inactive of ["archived", "awaiting", "missing"] as const) {
  it(`clears the editor after a clan becomes ${inactive} and enables Add in the same pool`, async () => {
    const render = async (clans: RosterClan[]) =>
      act(async () =>
        root.render(
          <DashboardPermissions.Provider
            value={{ owner: true, permissions: [] }}
          >
            <ClanSettings
              clans={clans}
              pool="main"
              archived={false}
              busy={false}
              onHostingChanged={changed}
              onHostingBusy={() => {}}
              onPoolChange={() => {}}
              onDirty={() => {}}
              onLeave={() => true}
              onSave={async () => true}
            />
          </DashboardPermissions.Provider>,
        ),
      );
    await render([{ ...hostClan, pool: "main" }]);
    await act(async () =>
      host.querySelector<HTMLButtonElement>("[data-clan]")!.click(),
    );
    expect(button("Add hosting clan").disabled).toBe(true);
    await render(
      inactive === "missing"
        ? []
        : [{ ...hostClan, pool: "main", [inactive]: true }],
    );
    expect(button("Add hosting clan").disabled).toBe(false);
    expect(host.querySelector('[role="dialog"]')).toBeNull();
  });
}
it("archive reports one page notice and returns focus to the hosting list", async () => {
  function Harness() {
    const [clans, setClans] = useState<RosterClan[]>([
      { ...hostClan, pool: "main" },
    ]);
    return (
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ClanSettings
          clans={clans}
          pool="main"
          archived={false}
          busy={false}
          onHostingChanged={async () => {
            setClans([]);
          }}
          onNotice={notice}
          onHostingBusy={() => {}}
          onPoolChange={() => {}}
          onDirty={() => {}}
          onLeave={() => true}
          onSave={async () => true}
        />
      </DashboardPermissions.Provider>
    );
  }
  const frames: FrameRequestCallback[] = [];
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    frames.push(callback);
    return frames.length;
  });
  await act(async () => root.render(<Harness />));
  await act(async () =>
    host.querySelector<HTMLButtonElement>("[data-clan]")!.click(),
  );
  await click("Archive hosting clan");
  await click("Archive clan");
  while (frames.length) frames.shift()!(0);
  expect(notice.mock.calls.filter(([value]) => value)).toEqual([
    ["New host archived."],
  ]);
  expect(document.activeElement?.getAttribute("aria-label")).toBe(
    "Hosting clans list",
  );
});

it("StrictMode replay keeps lookup and setup continuations active", async () => {
  await act(async () =>
    root.render(
      <StrictMode>
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          <HostingClanControls
            clans={[]}
            seasonId="1"
            pool="lazy"
            onChanged={changed}
            onBusy={() => {}}
            disabled={false}
          />
        </DashboardPermissions.Provider>
      </StrictMode>,
    ),
  );
  await choose();
  await capacity();
  await click("Add clan");
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
});
it("returning fields remain hidden while the saved-settings refresh is pending", async () => {
  directory = [{ ...choice, archived: true }];
  let resolve!: (value: RosterSnapshot) => void;
  changed.mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  await renderControls();
  await choose();
  await click("Add clan");
  expect(host.textContent).toContain("Loading saved settings");
  expect(host.textContent).not.toContain("Minimum weight");
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", capacity: 15 }],
  };
  await act(async () => resolve(snapshot));
  expect(host.textContent).toContain("Main CWL");
  expect(button("Done").disabled).toBe(false);
});
it("permission loss during POST prevents settings writes and success feedback", async () => {
  let resolve!: () => void;
  post = () =>
    new Promise((done) => {
      resolve = () => done({});
    });
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await renderControls(["cwl_signups"]);
  await act(async () => resolve());
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  expect(added).not.toHaveBeenCalled();
});
it("closing a returning clan opens its saved pool and highlights and scrolls its row", async () => {
  const frames: FrameRequestCallback[] = [];
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    frames.push(callback);
    return frames.length;
  });
  directory = [{ ...choice, archived: true }];
  const saved: RosterClan = { ...hostClan, pool: "main", capacity: 15 };
  function Harness() {
    const [pool, setPool] = useState<Pool>("lazy");
    const [clans, setClans] = useState<RosterClan[]>([]);
    return (
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ClanSettings
          seasonId="1"
          clans={clans}
          pool={pool}
          busy={false}
          archived={false}
          onHostingChanged={async () => {
            setClans([saved]);
            return { ...snapshot, clans: [saved] };
          }}
          onHostingBusy={() => {}}
          onDirty={() => {}}
          onLeave={(action) => {
            action();
            return true;
          }}
          onPoolChange={setPool}
          onSave={async () => true}
          onNotice={notice}
        />
      </DashboardPermissions.Provider>
    );
  }
  await act(async () => root.render(<Harness />));
  await choose();
  await click("Add clan");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  while (frames.length) frames.shift()!(0);
  expect(
    host.querySelector(".clan-settings-row.is-selected")?.textContent,
  ).toContain("New host");
  expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalledWith({
    block: "center",
    behavior: "auto",
  });
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("a successful add check that finds no host returns to selection with the draft kept", async () => {
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  snapshot = { ...snapshot, clans: [] };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await click("Check add");
  expect(host.textContent).toContain(
    "New host was not added. Select Add clan to try again.",
  );
  expect(button("Add clan").disabled).toBe(false);
  expect(host.textContent).toContain("30v30");
  expect(host.textContent).not.toContain("New host added.");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});

for (const saved of [
  {
    pool: "main" as const,
    capacity: null,
    min_weight: 150000,
    max_weight: null,
  },
  { pool: null, capacity: 15, min_weight: null, max_weight: 170000 },
  { pool: null, capacity: null, min_weight: 150000, max_weight: 170000 },
]) {
  it(`preserves every incomplete returning-rule value ${JSON.stringify(saved)}`, async () => {
    directory = [{ ...choice, archived: true }];
    const row: RosterClan = { ...hostClan, ...saved };
    snapshot = { ...snapshot, clans: [row] };
    await renderControls();
    await choose();
    await click("Add clan");
    const menus = [
      ...host.querySelectorAll<HTMLButtonElement>(".roster-menu-trigger"),
    ];
    if (saved.pool) expect(menus[0].textContent).toContain("Main CWL");
    else expect(menus[0].textContent).not.toContain("Lazy CWL");
    if (saved.capacity) expect(menus[1].textContent).toContain("15v15");
    expect(
      [
        ...host.querySelectorAll<HTMLInputElement>(
          ".clan-settings-weight-input input",
        ),
      ].map((input) => input.value),
    ).toEqual([
      saved.min_weight ? `${saved.min_weight / 1000}k` : "",
      saved.max_weight ? `${saved.max_weight / 1000}k` : "",
    ]);
    expect(button("Done").disabled).toBe(false);
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
        .click(),
    );
    expect(snapshot.clans[0]).toEqual(row);
    expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(
      0,
    );
  });
}
it("setting a missing size preserves a returning clan's saved Main pool and weights", async () => {
  directory = [{ ...choice, archived: true }];
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", min_weight: 150000 }],
  };
  await renderControls();
  await choose();
  await click("Add clan");
  await capacity();
  await click("Save settings");
  expect(api.mock.calls.find((call) => call[1] === "PATCH")?.[2]).toMatchObject(
    {
      pool: "main",
      capacity: 30,
      min_weight: 150000,
      max_weight: null,
    },
  );
});

it("Change preserves dirty fields until explicit discard, then exposes the clan list", async () => {
  api.mockImplementation(
    async (path: string, method?: string, body?: unknown) => {
      if (method === "POST") return post();
      if (method === "PATCH") return patch(body);
      if (path === "/approved-clans")
        return { clans: [choice, { tag: "#PYY", name: "Other host" }] };
      if (path === "/clans") return { clans: [] };
      return choice;
    },
  );
  await renderControls();
  await choose();
  await capacity();
  expect(button("Other host · #PYY")).toBeUndefined();
  expect(host.querySelector('input[type="search"]')).toBeNull();
  await click("Change");
  expect(host.textContent).toContain("You have unsaved clan settings.");
  await click("Keep editing");
  expect(host.textContent).toContain("30v30");
  await click("Change");
  await click("Discard");
  await click("Other host · #PYY");
  expect(host.querySelector(".hosting-clan-selected")?.textContent).toContain(
    "Other host",
  );
  expect(button("Add clan").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
});
it("Change permits mode switching only after the dirty draft is discarded", async () => {
  await renderControls();
  await choose();
  await capacity();
  await click("Change");
  await click("Keep editing");
  expect(host.textContent).toContain("30v30");
  await click("Change");
  await click("Discard");
  await click("By clan tag");
  expect(host.querySelector('input[placeholder="#CLANTAG"]')).not.toBeNull();
  expect(host.textContent).not.toContain("Minimum weight");
  expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
});

it("an unresolved add remains recoverable after Discard when its close read fails", async () => {
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  changed.mockRejectedValueOnce(new Error("Offline"));
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  await click("Discard");
  expect(notice).toHaveBeenLastCalledWith(
    "The add of New host is not confirmed. Refresh the roster.",
  );
  await click("Add hosting clan");
  await click("New host · #P2Y");
  await click("Check add");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("a confirmed POST with failed refresh is confirmed by the single close read", async () => {
  changed
    .mockRejectedValueOnce(new Error("Offline"))
    .mockImplementation(async () => snapshot);
  directory = [{ ...choice, archived: true }];
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", capacity: 15 }],
  };
  await renderControls();
  await choose();
  await click("Add clan");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  expect(changed).toHaveBeenCalledTimes(2);
  expect(notice).toHaveBeenLastCalledWith(
    "New host added. Set its size and weights.",
  );
  expect(added).toHaveBeenCalledWith(snapshot.clans[0]);
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("directory reads exclude active hosts even while the displayed roster is stale", async () => {
  directory = [{ ...choice, archived: false }];
  await renderControls();
  await click("Add hosting clan");
  expect(button("New host · #P2Y")).toBeUndefined();
  await click("By clan tag");
  await changeInput("Clan tag", choice.tag);
  await click("Look up clan");
  expect(host.textContent).toContain("This clan is already hosting.");
  expect(button("Add clan").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
});
it("the app-owned attempt record survives a route remount", async () => {
  const attempts = new Map();
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  const render = async (key: string) =>
    act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          <HostingClanControls
            key={key}
            attempts={attempts}
            clans={[]}
            seasonId="1"
            pool="lazy"
            onChanged={changed}
            onBusy={() => {}}
            disabled={false}
          />
        </DashboardPermissions.Provider>,
      ),
    );
  await render("before");
  await choose();
  await capacity();
  await click("Add clan");
  await render("after");
  await click("Add hosting clan");
  await click("New host · #P2Y");
  await click("Check add");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});

it("an unresolved attempt cannot POST again after returning when directory and roster reads fail", async () => {
  const attempts = new Map();
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  const render = async (active: boolean) =>
    act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          {active ? (
            <HostingClanControls
              attempts={attempts}
              clans={[]}
              seasonId="1"
              pool="lazy"
              onChanged={changed}
              onBusy={() => {}}
              disabled={false}
            />
          ) : (
            <p>Another page</p>
          )}
        </DashboardPermissions.Provider>,
      ),
    );
  await render(true);
  await choose();
  await capacity();
  await click("Add clan");
  await render(false);
  failDirectory = true;
  changed.mockRejectedValue(new Error("Roster unavailable"));
  await render(true);
  await click("Add hosting clan");
  await click("New host · #P2Y");
  await click("Check add");
  expect(host.textContent).toContain("Could not check. Try again.");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});

for (const status of [0, 408, 502]) {
  it(`POST ${status} with no saved clan permits only an explicit new Add after a successful absent check`, async () => {
    let attempts = 0;
    snapshot = { ...snapshot, clans: [] };
    post = async () => {
      attempts++;
      if (attempts === 1) throw new ApiError("Clash unavailable", status);
      snapshot = { ...snapshot, revision: 12, clans: [hostClan] };
      return {};
    };
    await renderControls();
    await choose();
    await capacity();
    await changeInput("Minimum weight", "170");
    await click("Add clan");
    expect(button("Check add")).toBeDefined();
    await click("Check add");
    expect(host.textContent).toContain(
      "New host was not added. Select Add clan to try again.",
    );
    expect(host.textContent).toContain("30v30");
    expect(
      host.querySelector<HTMLInputElement>(".clan-settings-weight-input input")
        ?.value,
    ).toBe("170");
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
    expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(
      0,
    );
    await click("Add clan");
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(2);
    expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(
      1,
    );
    expect(
      api.mock.calls.find((call) => call[1] === "PATCH")?.[2],
    ).toMatchObject({
      revision: 12,
      pool: "lazy",
      capacity: 30,
      min_weight: 170000,
    });
  });
}
it("a failed add check keeps uncertainty and never allows an automatic second POST", async () => {
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  changed.mockRejectedValue(new Error("Roster unavailable"));
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await click("Check add");
  expect(host.textContent).toContain("Could not check. Try again.");
  expect(button("Check add")).toBeDefined();
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});
it("staff can add clan B while A is unresolved, then select active A through either recovery route", async () => {
  const other = { tag: "#PYY", name: "Other host" };
  const otherHost = { ...hostClan, ...other };
  snapshot = { ...snapshot, clans: [] };
  api.mockImplementation(async (path: string, method?: string, body?: any) => {
    if (method === "POST") {
      if (body.tag === choice.tag) {
        snapshot = { ...snapshot, clans: [hostClan] };
        directory = [{ ...choice, archived: false }];
        throw new ApiError("Response lost after save", 0);
      }
      snapshot = {
        ...snapshot,
        revision: 11,
        clans: [...snapshot.clans, otherHost],
      };
      return {};
    }
    if (method === "PATCH") {
      snapshot = {
        ...snapshot,
        revision: 12,
        clans: snapshot.clans.map((clan) =>
          clan.tag === other.tag ? { ...clan, ...body } : clan,
        ),
      };
      return {};
    }
    if (path === "/approved-clans") return { clans: [choice, other] };
    if (path === "/clans") return { clans: directory };
    return choice;
  });
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  changed.mockRejectedValueOnce(new Error("Close check unavailable"));
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  await click("Discard");
  await click("Add hosting clan");
  expect(button("Other host · #PYY")).toBeDefined();
  expect(button("New host · #P2Y")).toBeDefined();
  expect(button("Check add")).toBeUndefined();
  await click("Other host · #PYY");
  await capacity();
  await click("Add clan");
  expect(
    api.mock.calls
      .filter((call) => call[1] === "POST")
      .map((call) => call[2].tag),
  ).toEqual([choice.tag, other.tag]);
  expect(
    api.mock.calls.filter((call) => call[1] === "PATCH").map((call) => call[0]),
  ).toEqual(["/seasons/1/lineup/%23PYY/rules"]);
  await click("Add hosting clan");
  await click("New host · #P2Y");
  expect(button("Check add")).toBeDefined();
  changed.mockRejectedValueOnce(new Error("Close check unavailable"));
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  await click("Add hosting clan");
  await click("By clan tag");
  await changeInput("Clan tag", choice.tag);
  await click("Look up clan");
  expect(button("Check add")).toBeDefined();
  await click("Check add");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(2);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
});
it("a returning clan archived by another staff member before Save never receives a PATCH", async () => {
  directory = [{ ...choice, archived: true }];
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", capacity: 15 }],
  };
  await renderControls();
  await choose();
  await click("Add clan");
  await changeInput("Minimum weight", "150");
  snapshot = {
    ...snapshot,
    revision: 12,
    clans: [{ ...snapshot.clans[0], archived: true }],
  };
  await click("Save settings");
  expect(host.textContent).toContain("New host is no longer a hosting clan.");
  expect(button("Add clan")).toBeDefined();
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("an archive between the new-clan POST and its fresh roster read stops the automatic PATCH", async () => {
  post = async () => {
    snapshot = { ...snapshot, clans: [{ ...hostClan, archived: true }] };
    return {};
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  expect(host.textContent).toContain("New host is no longer a hosting clan.");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("directory loading has neutral copy and blocks Add until the read completes", async () => {
  let finish!: (value: unknown) => void;
  api.mockImplementation(async (path: string) => {
    if (path === "/approved-clans") return { clans: [choice] };
    if (path === "/clans")
      return new Promise((resolve) => {
        finish = resolve;
      });
    return choice;
  });
  await renderControls();
  await choose();
  expect(host.textContent).toContain("Loading…");
  expect(host.textContent).not.toContain("Hosted before.");
  expect(button("Add clan").disabled).toBe(true);
  await act(async () => finish({ clans: [] }));
  expect(host.textContent).not.toContain("Loading…");
  await capacity();
  expect(button("Add clan").disabled).toBe(false);
  expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
});

it.each(["155", "155k", "155000", "155,000"])(
  "a committed status-0 PATCH for %s reconciles saved k formatting without a second PATCH",
  async (minimum) => {
    const apply = patch;
    patch = async (body) => {
      await apply(body);
      throw new ApiError("Network lost", 0);
    };
    await renderControls();
    await choose();
    await capacity();
    await changeInput("Minimum weight", minimum);
    await click("Add clan");
    expect(button("Try again")).toBeDefined();
    expect(host.textContent).toContain("Settings save could not be confirmed.");
    expect(host.textContent).not.toContain("Its settings were not saved.");
    await click("Try again");
    expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(
      1,
    );
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
    expect(host.querySelector('[role="dialog"]')).toBeNull();
    expect(snapshot.clans[0]).toMatchObject({
      pool: "lazy",
      capacity: 30,
      min_weight: 155000,
    });
  },
);
for (const source of ["family", "tag"] as const) {
  it(`a late directory result blocks an ordinary active host selected through ${source}`, async () => {
    let finish!: (value: unknown) => void;
    api.mockImplementation(async (path: string) => {
      if (path === "/approved-clans") return { clans: [choice] };
      if (path === "/clans")
        return new Promise((resolve) => {
          finish = resolve;
        });
      return choice;
    });
    await renderControls();
    await click("Add hosting clan");
    if (source === "family") await click("New host · #P2Y");
    else {
      await click("By clan tag");
      await changeInput("Clan tag", "#P2Y");
      await click("Look up clan");
    }
    expect(button("Add clan").disabled).toBe(true);
    await act(async () => finish({ clans: [{ ...choice, archived: false }] }));
    expect(host.textContent).toContain("This clan is already hosting.");
    expect(button("Add clan").disabled).toBe(true);
    expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
  });
}
it("archive confirmation omits the obsolete current-season assignment promise", async () => {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: ["cwl_settings", "cwl_roster"] }}
      >
        <ArchiveHostingClan
          clan={hostClan}
          disabled={false}
          onChanged={async () => {}}
          onBusy={() => {}}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  await click("Archive hosting clan");
  expect(host.textContent).not.toContain("This season's assignments stay.");
  expect(host.textContent).toContain(
    "Archive New host from hosting in every season while keeping existing assignments and history?",
  );
});

it("a status-0 saved add retains the typed draft when another staff member already saved rules", async () => {
  post = async () => {
    snapshot = {
      ...snapshot,
      clans: [{ ...hostClan, pool: "main", capacity: 15, min_weight: 155000 }],
    };
    throw new ApiError("Network lost", 0);
  };
  await renderControls();
  await choose();
  await capacity();
  await changeInput("Minimum weight", "170");
  await click("Add clan");
  await click("Check add");
  expect(host.textContent).toContain("30v30");
  expect(
    host.querySelector<HTMLInputElement>(".clan-settings-weight-input input")
      ?.value,
  ).toBe("170");
  expect(host.textContent).toContain(
    "Select Use latest settings to replace your edits.",
  );
  expect(button("Save settings").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  await click("Use latest settings");
  expect(host.textContent).toContain("15v15");
  expect(host.textContent).toContain("Main CWL");
});

it("Done closes unchanged returning settings without PATCH and edits restore Save settings", async () => {
  directory = [{ ...choice, archived: true }];
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", capacity: 15 }],
  };
  await renderControls();
  await choose();
  await click("Add clan");
  expect(button("Done").disabled).toBe(false);
  await changeInput("Minimum weight", "150");
  expect(button("Done")).toBeUndefined();
  expect(button("Save settings").disabled).toBe(false);
  await changeInput("Minimum weight", "");
  await click("Done");
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("closing an unfinished settings save reports setup still needed", async () => {
  patch = async () => {
    throw new ApiError("Conflict", 409);
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  expect(notice).toHaveBeenLastCalledWith(
    "New host added. Set its size and weights.",
  );
});
it("Saving remains visible through the write and its roster refresh", async () => {
  let finishPost!: () => void;
  let finishRead!: (value: RosterSnapshot) => void;
  post = () =>
    new Promise((resolve) => {
      finishPost = () => resolve({});
    });
  changed.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finishRead = resolve;
      }),
  );
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  expect(button("Saving…").disabled).toBe(true);
  await act(async () => finishPost());
  expect(button("Saving…").disabled).toBe(true);
  await act(async () => finishRead(snapshot));
  expect(button("Saving…")).toBeUndefined();
});
it("lookup and restored settings focus the selected clan", async () => {
  await renderControls();
  await click("Add hosting clan");
  await click("By clan tag");
  await changeInput("Clan tag", choice.tag);
  await click("Look up clan");
  expect(document.activeElement).toBe(
    host.querySelector(".hosting-clan-selected"),
  );
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  directory = [{ ...choice, archived: true }];
  snapshot = {
    ...snapshot,
    clans: [{ ...hostClan, pool: "main", capacity: 15 }],
  };
  await choose();
  await click("Add clan");
  expect(document.activeElement).toBe(
    host.querySelector(".hosting-clan-selected"),
  );
});
it("an unconfirmed PATCH stays unconfirmed and focused when the retry read fails", async () => {
  const apply = patch;
  patch = async (body) => {
    await apply(body);
    throw new ApiError("Network lost", 0);
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  changed.mockRejectedValueOnce(new Error("Refresh before you edit"));
  await click("Try again");
  const error = host.querySelector('[role="alert"]');
  expect(error?.classList.contains("error")).toBe(true);
  expect(document.activeElement).toBe(error);
  expect(error?.textContent).toContain(
    "Settings save could not be confirmed. Select Try again",
  );
  expect(error?.textContent).not.toContain("Its settings were not saved.");
  expect(error?.textContent).not.toContain("Refresh before you edit");
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
  await click("Try again");
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
  expect(host.querySelector('[role="dialog"]')).toBeNull();
});
it("the assigned-player reason is the blocked Archive button description", async () => {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: ["cwl_settings", "cwl_roster"] }}
      >
        <ArchiveHostingClan
          clan={{ ...hostClan, assigned_count: 1 }}
          disabled={false}
          onChanged={async () => {}}
          onBusy={() => {}}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  const control = button("Archive hosting clan");
  const id = control.getAttribute("aria-describedby");
  expect(id).toBeTruthy();
  expect(document.getElementById(id!)?.textContent).toBe(
    "1 player is assigned here. Assign them elsewhere first.",
  );
});
it("hosting feedback appears once directly above the clan list", async () => {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: false, permissions: ["cwl_settings", "cwl_roster"] }}
      >
        <ClanSettings
          seasonId="1"
          clans={[hostClan]}
          pool="lazy"
          busy={false}
          archived={false}
          onPoolChange={() => {}}
          onDirty={() => {}}
          onLeave={(action) => {
            action();
            return true;
          }}
          onSave={async () => true}
          notice="New host archived."
        />
      </DashboardPermissions.Provider>,
    ),
  );
  const list = host.querySelector(".clan-settings-list")!;
  expect(list.previousElementSibling?.getAttribute("role")).toBe("status");
  expect(list.previousElementSibling?.textContent).toBe("New host archived.");
  expect(
    [...host.querySelectorAll('[role="status"]')].filter(
      (item) => item.textContent === "New host archived.",
    ),
  ).toHaveLength(1);
});

for (const exit of ["Close", "Discard"] as const) {
  for (const outcome of ["saved", "absent", "unavailable"] as const) {
    it(`${exit} reads an uncertain add once and reports the exact ${outcome} outcome without writing`, async () => {
      if (exit === "Close") directory = [{ ...choice, archived: true }];
      post = async () => {
        throw new ApiError("Network lost", 0);
      };
      snapshot = { ...snapshot, clans: outcome === "saved" ? [hostClan] : [] };
      if (outcome === "unavailable")
        changed.mockRejectedValue(new Error("Offline"));
      await renderControls();
      await choose();
      if (exit === "Discard") await capacity();
      await click("Add clan");
      await act(async () =>
        host
          .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
          .click(),
      );
      if (exit === "Discard") {
        expect(changed).not.toHaveBeenCalled();
        await click("Discard");
      }
      expect(changed).toHaveBeenCalledTimes(1);
      expect(notice).toHaveBeenLastCalledWith(
        outcome === "saved"
          ? "New host added. Set its size and weights."
          : outcome === "absent"
            ? "New host was not added."
            : "The add of New host is not confirmed. Refresh the roster.",
      );
      expect(host.querySelector('[role="dialog"]')).toBeNull();
      expect(host.querySelector('[role="alert"]')).toBeNull();
      expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(
        1,
      );
      expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(
        0,
      );
      if (outcome === "saved") expect(added).toHaveBeenCalledWith(hostClan);
      else expect(added).not.toHaveBeenCalled();
    });
  }
}
it("Keep editing after an uncertain Close performs no read, and Discard waits for one read before closing", async () => {
  const leave = vi.fn(() => {
    throw new Error(
      "External discard remount must not be used for this pending read",
    );
  });
  let finishRead!: (value: RosterSnapshot) => void;
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  changed.mockImplementation(
    () =>
      new Promise((resolve) => {
        finishRead = resolve;
      }),
  );
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <HostingClanControls
          clans={[]}
          seasonId="1"
          pool="lazy"
          onChanged={changed}
          onBusy={() => {}}
          onNotice={notice}
          onLeave={leave}
          disabled={false}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  await choose();
  await capacity();
  await click("Add clan");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  await click("Keep editing");
  expect(changed).not.toHaveBeenCalled();
  expect(host.textContent).toContain("30v30");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  await click("Discard");
  expect(changed).toHaveBeenCalledTimes(1);
  expect(button("Checking…").disabled).toBe(true);
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Close panel"]')!
      .click(),
  );
  expect(changed).toHaveBeenCalledTimes(1);
  expect(notice).not.toHaveBeenCalledWith(
    "New host added. Set its size and weights.",
  );
  await act(async () => finishRead(snapshot));
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(leave).not.toHaveBeenCalled();
  expect(notice).toHaveBeenLastCalledWith(
    "New host added. Set its size and weights.",
  );
});
for (const mode of ["family", "tag"] as const) {
  it(`Change restores keyboard focus to the ${mode} input after discard`, async () => {
    await renderControls();
    await click("Add hosting clan");
    if (mode === "family") await click("New host · #P2Y");
    else {
      await click("By clan tag");
      await changeInput("Clan tag", choice.tag);
      await click("Look up clan");
    }
    await capacity();
    await click("Change");
    await click("Discard");
    const field =
      mode === "family"
        ? [...host.querySelectorAll<HTMLInputElement>("input")].find(
            (item) =>
              host.querySelector(`label[for="${item.id}"]`)?.textContent ===
              "Search family clans",
          )
        : host.querySelector('input[placeholder="#CLANTAG"]');
    expect(document.activeElement).toBe(field);
    expect(field).not.toBeNull();
    expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
  });
}
it("a successful Check add for a new clan restores focus to the selected clan", async () => {
  post = async () => {
    throw new ApiError("Network lost", 0);
  };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  expect(document.activeElement).toBe(host.querySelector('[role="alert"]'));
  await click("Check add");
  expect(document.activeElement).toBe(
    host.querySelector(".hosting-clan-selected"),
  );
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("a long hosting list keeps its single notice sticky while the new row is highlighted", async () => {
  const frames: FrameRequestCallback[] = [];
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
    frames.push(cb);
    return frames.length;
  });
  const earlier = Array.from({ length: 12 }, (_, i) => ({
    ...hostClan,
    tag: `#EARLIER${i}`,
    name: `Earlier ${i}`,
    pool: "lazy" as const,
    capacity: 30,
  }));
  const fresh = { ...hostClan, pool: "lazy" as const, capacity: 30 };
  function Harness() {
    const [clans, setClans] = useState<RosterClan[]>(earlier);
    return (
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ClanSettings
          seasonId="1"
          clans={clans}
          pool="lazy"
          busy={false}
          archived={false}
          onPoolChange={() => {}}
          onDirty={() => {}}
          onLeave={(action) => {
            action();
            return true;
          }}
          onSave={async () => true}
          onHostingBusy={() => {}}
          onHostingChanged={async () => {
            const rows = [...earlier, fresh];
            setClans(rows);
            return { ...snapshot, clans: rows };
          }}
        />
      </DashboardPermissions.Provider>
    );
  }
  await act(async () => root.render(<Harness />));
  await choose();
  await capacity();
  await click("Add clan");
  await act(async () => {
    while (frames.length) frames.shift()!(0);
  });
  const row = host.querySelector(".clan-settings-row.is-selected");
  expect(row?.textContent).toContain("New host");
  expect(host.querySelectorAll(".clan-settings-row")).toHaveLength(13);
  const messages = host.querySelectorAll(
    ".clan-settings-notice.is-highlighted",
  );
  expect(messages).toHaveLength(1);
  expect(messages[0].textContent).toContain("New host added");
});

it("distinguishes all-hosting, no match and failed Family reads", async () => {
  api.mockImplementation(async (path: string) => {
    if (path === "/approved-clans") return { clans: [choice] };
    if (path === "/clans") return { clans: [{ ...choice, archived: false }] };
    return choice;
  });
  await renderControls();
  await click("Add hosting clan");
  expect(host.textContent).toContain("All family clans are hosting.");
  await changeInput("Search family clans", "another");
  expect(host.textContent).toContain("No family clans match.");
  await click("Close");
  api.mockImplementation(async (path: string) => {
    if (path === "/approved-clans") throw new Error("Offline");
    return { clans: [] };
  });
  await click("Add hosting clan");
  expect(host.textContent).toContain("The family clans list could not load.");
  expect(host.textContent).not.toContain("All family clans are hosting.");
});

it("Enter looks up the clan and an invalid lookup uses the input error", async () => {
  await renderControls();
  await click("Add hosting clan");
  await click("By clan tag");
  api.mockRejectedValueOnce(new Error("Enter a valid clan tag."));
  await changeInput("Clan tag", "bad");
  const field = host.querySelector<HTMLInputElement>(
    'input[placeholder="#CLANTAG"]',
  )!;
  await act(async () =>
    field.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true }),
    ),
  );
  expect(
    api.mock.calls.some(([path]) => path === "/clans/lookup?tag=bad"),
  ).toBe(true);
  expect(field.getAttribute("aria-invalid")).toBe("true");
  expect(host.querySelector(".roster-ui-input-error")?.textContent).toBe(
    "Enter a valid clan tag.",
  );
  expect(
    host.querySelector(".roster-ui-input-error")?.getAttribute("role"),
  ).toBe("alert");
  expect(document.activeElement).toBe(field);
  expect(field.getAttribute("aria-describedby")).toBe(
    host.querySelector(".roster-ui-input-error")!.id,
  );
  await click("Close");
  expect(host.textContent).not.toContain("Enter a valid clan tag.");
});

it("explains why unsaved settings prevent Archive", async () => {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <ArchiveHostingClan
          clan={{ ...hostClan, assigned_count: 0 }}
          disabled
          disabledReason="Save or discard your clan settings before archiving."
          onChanged={async () => {}}
          onBusy={() => {}}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  const archive = button("Archive hosting clan");
  expect(archive.disabled).toBe(true);
  const reason = document.getElementById(
    archive.getAttribute("aria-describedby")!,
  );
  expect(reason?.textContent).toBe(
    "Save or discard your clan settings before archiving.",
  );
});

it("a saved settings write with a failed final refresh uses status feedback", async () => {
  await renderControls();
  await choose();
  await capacity();
  changed
    .mockImplementationOnce(async () => snapshot)
    .mockRejectedValueOnce(new Error("Read failed"));
  await click("Add clan");
  const status = [...host.querySelectorAll('[role="status"]')].find((item) =>
    item.textContent?.includes(
      "Settings saved. Select Refresh roster to finish.",
    ),
  );
  expect(status?.classList.contains("success")).toBe(true);
  expect(status?.classList.contains("error")).toBe(false);
  expect(button("Refresh roster")).toBeDefined();
  expect(host.textContent).toContain("Clan size (required)");
  expect(host.textContent).not.toContain("Saving…");
  expect(
    [
      ...host.querySelectorAll<HTMLInputElement>(
        ".clan-settings-weight-input input",
      ),
    ].every((input) => input.disabled),
  ).toBe(true);
});
