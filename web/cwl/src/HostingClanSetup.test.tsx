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
it("new-clan selection has defaults, requires valid settings, and writes POST then refresh then PATCH with the fresh revision", async () => {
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
  await changeInput("Minimum weight", "170");
  await changeInput("Maximum weight", "160");
  expect(button("Add clan").disabled).toBe(true);
  await changeInput("Maximum weight", "180");
  await click("Add clan");
  expect(order).toEqual(["POST", "GET roster", "PATCH", "GET roster"]);
  expect(api).toHaveBeenCalledWith("/clans", "POST", {
    tag: choice.tag,
    pool: null,
  });
  expect(api).toHaveBeenCalledWith("/seasons/1/lineup/%23P2Y/rules", "PATCH", {
    revision: 8,
    pool: "lazy",
    capacity: 30,
    min_weight: 170000,
    max_weight: 180000,
  });
  expect(added).toHaveBeenCalledWith(
    expect.objectContaining({ pool: "lazy", capacity: 30 }),
  );
  expect(notice.mock.calls.filter(([value]) => value)).toEqual([
    ["New host added as a hosting clan."],
  ]);
  expect(host.querySelector('[role="dialog"]')).toBeNull();
});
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
  expect(button("Save settings").disabled).toBe(true);
  expect(
    [
      ...host.querySelectorAll<HTMLInputElement>(
        ".clan-settings-k-input input",
      ),
    ].map((input) => input.value),
  ).toEqual(["150", "170"]);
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
  expect(host.textContent).toContain("Hosted before.");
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
  expect(button("Save settings").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
for (const status of [409, 500]) {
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
      "New host added. Its settings were not saved.",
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
    "Hosting clans changed elsewhere. Your edits are preserved.",
  );
  expect(button("Try again").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  await click("Discard edits and use latest settings");
  expect(host.textContent).toContain("Main CWL");
  expect(button("Save settings").disabled).toBe(true);
});
it("a lost PATCH response is reconciled by reads and never overwrites a later staff edit", async () => {
  patch = async () => {
    snapshot = {
      ...snapshot,
      revision: 12,
      clans: [{ ...hostClan, pool: "main", capacity: 15 }],
    };
    throw new TypeError("Network lost");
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
    throw new TypeError("Network lost");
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
    "1 players are assigned here. Assign them elsewhere first.",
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
  expect(button("Save settings").disabled).toBe(true);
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
it("an unconfirmed add check keeps uncertainty visible when no host can be read", async () => {
  post = async () => {
    throw new TypeError("Network lost");
  };
  snapshot = { ...snapshot, clans: [] };
  await renderControls();
  await choose();
  await capacity();
  await click("Add clan");
  await click("Check add");
  expect(host.textContent).toContain("The add could not be confirmed.");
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
          ".clan-settings-k-input input",
        ),
      ].map((input) => input.value),
    ).toEqual([
      saved.min_weight ? String(saved.min_weight / 1000) : "",
      saved.max_weight ? String(saved.max_weight / 1000) : "",
    ]);
    expect(button("Save settings").disabled).toBe(true);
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

it("changing the selected clan preserves dirty fields until explicit discard", async () => {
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
  await click("Other host · #PYY");
  expect(host.textContent).toContain("You have unsaved clan settings.");
  await click("Keep editing");
  expect(button("New host · #P2Y").getAttribute("aria-pressed")).toBe("true");
  expect(host.textContent).toContain("30v30");
  await click("Other host · #PYY");
  await click("Discard");
  expect(button("Other host · #PYY").getAttribute("aria-pressed")).toBe("true");
  expect(button("Add clan").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
});
it("switching selection mode requires discard and retains the intended mode", async () => {
  await renderControls();
  await choose();
  await capacity();
  await click("By clan tag");
  await click("Keep editing");
  expect(host.textContent).toContain("30v30");
  await click("By clan tag");
  await click("Discard");
  expect(host.querySelector('input[placeholder="#CLANTAG"]')).not.toBeNull();
  expect(host.textContent).not.toContain("Minimum weight");
  expect(api.mock.calls.filter((call) => call[1])).toHaveLength(0);
});

it("an ambiguous POST survives close and reopen without another POST", async () => {
  post = async () => {
    throw new TypeError("Network lost");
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
  await click("Add hosting clan");
  expect(button("Check add")).toBeDefined();
  await click("Check add");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});
it("a confirmed POST with failed refresh survives close and reopen until saved rules are revealed", async () => {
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
  await click("Add hosting clan");
  await click("Try again");
  expect(host.textContent).toContain("Main CWL");
  expect(button("Save settings").disabled).toBe(true);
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
    throw new TypeError("Network lost");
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
  await click("Check add");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});

it("an unresolved attempt cannot POST again after returning when directory and roster reads fail", async () => {
  const attempts = new Map();
  post = async () => {
    throw new TypeError("Network lost");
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
  await click("Check add");
  expect(host.textContent).toContain("The add could not be confirmed.");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});
