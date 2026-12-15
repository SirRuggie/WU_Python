// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanManagement from "./ClanManagement";
import { api, apiUpload } from "./api";
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  api: vi.fn(),
  apiUpload: vi.fn(),
}));
vi.mock("./clanManagement/ReminderOverview", () => ({ default: () => null }));
vi.mock("./ClanHistory", () => ({ default: () => null }));
const clan = {
  tag: "#AAA",
  revision: "clan-one",
  name: "Test clan",
  type: "CWL",
  logo: "",
  banner: "",
  leader_id: "",
  leader_role_id: "",
  role_id: "",
  chat_channel_id: "",
  announcement_id: "",
  rules_channel_id: "",
  leadership_channel_id: "",
  thread_id: "",
  profile: "",
  th_requirements: "",
  emoji: "",
};
const reminders = {
  settings: {
    enabled: false,
    channel_id: "",
    minutes: [60],
    war_started: false,
    audience: "remaining",
  },
  revision: "reminder-one",
  history: [],
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const onDirty = vi.fn();
const button = (text: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.trim() === text,
  )!;
async function click(text: string) {
  await act(async () => button(text).click());
}
async function open() {
  await act(async () => root.render(<ClanManagement onDirty={onDirty} />));
  await act(async () =>
    host.querySelector<HTMLElement>(".clan-directory-card")!.click(),
  );
}
async function editBoth() {
  const name = host.querySelector<HTMLInputElement>('input[maxlength="120"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(name, "Changed clan");
    name.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>('#clan-settings [role="tab"]')]
      .find((b) => b.textContent === "War reminders")!
      .click(),
  );
  await click("+ 12h");
}
it("uses Add clan in the directory and only the dirty Save in the editor", async () => {
  await act(async () => root.render(<ClanManagement onDirty={onDirty} />));
  const primary = () =>
    host.querySelectorAll("button.primary, button.is-primary");
  expect(primary()).toHaveLength(1);
  expect(primary()[0].textContent?.trim()).toBe("+ Add clan");
  await act(async () =>
    host.querySelector<HTMLElement>(".clan-directory-card")!.click(),
  );
  expect(primary()).toHaveLength(0);
  const name = host.querySelector<HTMLInputElement>('input[maxlength="120"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(name, "Changed clan");
    name.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(primary()).toHaveLength(1);
  expect(primary()[0].textContent?.trim()).toBe("Save");
  expect(vi.mocked(api).mock.calls.filter((call) => call[1])).toHaveLength(0);
});

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.stubGlobal(
    "confirm",
    vi.fn(() => {
      throw new Error("Native confirm forbidden");
    }),
  );
  vi.stubGlobal(
    "prompt",
    vi.fn(() => {
      throw new Error("Native prompt forbidden");
    }),
  );
  vi.mocked(api)
    .mockReset()
    .mockImplementation(async (url, method, body) => {
      if (url === "/manage/clan-choices")
        return { roles: [], channels: [] } as never;
      if (url.endsWith("/overview")) return { clans: [] } as never;
      if (url === "/manage/clans")
        return {
          clans: [clan],
          types: ["CWL", "FWA"],
          town_halls: ["16"],
        } as never;
      if (url.endsWith("/war-reminders"))
        return (
          method === "PUT"
            ? {
                ...reminders,
                settings: (body as { settings: unknown }).settings,
                revision: "reminder-two",
              }
            : reminders
        ) as never;
      if (method === "PATCH")
        return {
          ...clan,
          ...(body as { values: object }).values,
          revision: "clan-two",
        } as never;
      throw new Error("Unexpected " + url);
    });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
it("defaults to Clans, exposes collapsible sections and one save for both revisions", async () => {
  await open();
  expect(button("Clans").getAttribute("aria-selected")).toBe("true");
  expect(host.querySelectorAll(".clan-section-toggle")).toHaveLength(9);
  await editBoth();
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "2 unsaved changes",
  );
  expect(host.querySelectorAll(".clan-actions")).toHaveLength(1);
  await click("Save");
  expect(api).toHaveBeenCalledWith("/manage/clans/%23AAA", "PATCH", {
    revision: "clan-one",
    values: { name: "Changed clan" },
  });
  expect(api).toHaveBeenCalledWith(
    "/manage/clans/%23AAA/war-reminders",
    "PUT",
    {
      revision: "reminder-one",
      settings: { ...reminders.settings, minutes: [720, 60] },
    },
  );
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "0 unsaved changes",
  );
  expect(window.confirm).not.toHaveBeenCalled();
  expect(window.prompt).not.toHaveBeenCalled();
});
it("keeps clan edits on conflict while saving reminder edits", async () => {
  await open();
  await editBoth();
  const implementation = vi.mocked(api).getMockImplementation()!;
  vi.mocked(api).mockImplementation(async (...args) => {
    if (args[1] === "PATCH") throw new Error("Changed by someone else");
    return implementation(...args);
  });
  await click("Save");
  expect(host.textContent).toContain("Clan details: Changed by someone else");
  expect(
    host.querySelector<HTMLInputElement>('input[maxlength="120"]')!.value,
  ).toBe("Changed clan");
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "1 unsaved changes",
  );
});
it("confirms leaving a dirty clan and names the clan in the removal dialog", async () => {
  await open();
  await editBoth();
  await click("‹ All clans");
  expect(document.querySelector("dialog")!.textContent).toContain(
    "Discard unsaved clan changes?",
  );
  await click("Cancel");
  expect(host.querySelector(".clan-editor")).not.toBeNull();
  await click("Remove clan");
  expect(document.querySelector("dialog")!.textContent).toContain(
    "Remove Test clan? You can restore it from History.",
  );
  expect(api).not.toHaveBeenCalledWith(
    expect.anything(),
    "DELETE",
    expect.anything(),
  );
});
it("keeps reminder edits on conflict after clan details save successfully", async () => {
  await open();
  await editBoth();
  const implementation = vi.mocked(api).getMockImplementation()!;
  vi.mocked(api).mockImplementation(async (...args) => {
    if (args[1] === "PUT") throw new Error("Reminder revision conflict");
    return implementation(...args);
  });
  await click("Save");
  expect(host.textContent).toContain(
    "War reminders changed or could not be saved",
  );
  expect(
    host.querySelector<HTMLInputElement>('input[maxlength="120"]')!.value,
  ).toBe("Changed clan");
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "1 unsaved changes",
  );
  expect(button("Save").disabled).toBe(false);
});
it("toggles section cards without discarding their edits", async () => {
  await open();
  await editBoth();
  const toggle = [
    ...host.querySelectorAll<HTMLButtonElement>(".clan-section-toggle"),
  ].find((b) => b.textContent?.startsWith("War reminders"))!;
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  await act(async () => toggle.click());
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(host.querySelector("#clan-panel-4")!.hasAttribute("hidden")).toBe(
    true,
  );
  await act(async () => toggle.click());
  expect(host.querySelector(".clan-actions")!.textContent).toContain(
    "2 unsaved changes",
  );
});

it("restores a shared clan section link and emits section navigation", async () => {
  const onNavigate = vi.fn();
  await act(async () =>
    root.render(
      <ClanManagement
        onDirty={onDirty}
        initialRoute={{ tab: "clans", tag: "#AAA", section: "Channels" }}
        onNavigate={onNavigate}
      />,
    ),
  );
  expect(
    host.querySelector('#clan-settings [role="tab"][aria-selected="true"]')!
      .textContent,
  ).toBe("Channels");
  expect(host.querySelector(".clan-editor h2")!.textContent).toBe("Test clan");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>('#clan-settings [role="tab"]')]
      .find((b) => b.textContent === "Roles")!
      .click(),
  );
  expect(onNavigate).toHaveBeenCalledWith({
    tab: "clans",
    tag: "#AAA",
    section: "Roles",
  });
  await click("‹ All clans");
  expect(onNavigate).toHaveBeenLastCalledWith({
    tab: "clans",
    directory: { query: "", category: "" },
  });
});

it.each([
  ["text/plain", 12],
  ["image/png", 10 * 1024 * 1024 + 1],
])(
  "rejects unsupported or oversized artwork before uploading (%s)",
  async (type, size) => {
    await open();
    await act(async () =>
      [
        ...host.querySelectorAll<HTMLButtonElement>(
          '#clan-settings [role="tab"]',
        ),
      ]
        .find((button) => button.textContent === "Artwork")!
        .click(),
    );
    const file = new File(["sample"], "sample.png", { type });
    Object.defineProperty(file, "size", { value: size });
    const input = host.querySelector<HTMLInputElement>('input[type="file"]')!;
    Object.defineProperty(input, "files", {
      configurable: true,
      value: [file],
    });
    await act(async () =>
      input.dispatchEvent(new Event("change", { bubbles: true })),
    );
    expect(apiUpload).not.toHaveBeenCalled();
    expect(host.textContent).toContain(
      "Select PNG, JPG, GIF or WEBP up to 10 MB.",
    );
  },
);

it("warns about FWA consumers before committing a type change", async () => {
  await open();
  const select = [...host.querySelectorAll<HTMLSelectElement>("select")].find(
    (el) => [...el.options].some((option) => option.value === "FWA"),
  )!;
  await act(async () => {
    select.value = "FWA";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click("Save");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Clan weights and FWA strike rules",
  );
  expect(vi.mocked(api).mock.calls.some((call) => call[1] === "PATCH")).toBe(
    false,
  );
  await click("Cancel");
  expect(vi.mocked(api).mock.calls.some((call) => call[1] === "PATCH")).toBe(
    false,
  );
});

it("updates the route when Add switches out of Reminders", async () => {
  const onNavigate = vi.fn();
  await act(async () =>
    root.render(
      <ClanManagement
        onDirty={onDirty}
        initialRoute={{ tab: "overview" }}
        onNavigate={onNavigate}
      />,
    ),
  );
  await click("+ Add clan");
  expect(onNavigate).toHaveBeenLastCalledWith({ tab: "clans" });
});

it("returns to the directory route after confirmed removal", async () => {
  const onNavigate = vi.fn();
  const fallback = vi.mocked(api).getMockImplementation()!;
  vi.mocked(api).mockImplementation(async (url, method, body) =>
    method === "DELETE" ? ({} as never) : fallback(url, method, body),
  );
  await act(async () =>
    root.render(<ClanManagement onDirty={onDirty} onNavigate={onNavigate} />),
  );
  await act(async () =>
    host.querySelector<HTMLElement>(".clan-directory-card")!.click(),
  );
  await click("Remove clan");
  await act(async () =>
    document.querySelector<HTMLButtonElement>("dialog .primary")!.click(),
  );
  expect(onNavigate).toHaveBeenLastCalledWith({ tab: "clans" });
  expect(host.textContent).toContain("Clan removed from the family directory.");
});

it("Add clan closes the current clean editor", async () => {
  await open();
  expect(host.querySelector('input[maxlength="120"]')).not.toBeNull();
  await click("+ Add clan");
  expect(host.querySelector('input[maxlength="120"]')).toBeNull();
  expect(host.textContent).toContain("Look up");
});

it("legacy Farming does not claim removal from exact-FWA consumers", async () => {
  const fallback = vi.mocked(api).getMockImplementation()!;
  vi.mocked(api).mockImplementation(async (url, method, body) =>
    url === "/manage/clans"
      ? ({
          clans: [{ ...clan, type: "Farming" }],
          types: ["Farming", "CWL", "FWA"],
          town_halls: ["16"],
        } as never)
      : fallback(url, method, body),
  );
  await open();
  const select = [...host.querySelectorAll<HTMLSelectElement>("select")].find(
    (el) => [...el.options].some((option) => option.value === "FWA"),
  )!;
  await act(async () => {
    select.value = "CWL";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click("Save");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "CWL hosting classification",
  );
  expect(document.querySelector("dialog")?.textContent).not.toContain(
    "removes this clan from Clan weights",
  );
  await click("Cancel");
});

it("reminder summary pluralizes saved times while off", async () => {
  await open();
  expect(host.textContent).toContain("Off · 1 time saved");
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>('#clan-settings [role="tab"]')]
      .find((b) => b.textContent === "War reminders")!
      .click(),
  );
  await click("+ 12h");
  expect(host.textContent).toContain("Off · 2 times saved");
});
it("opens TH upgrade Channels using the directory record and returns to the filtered list", async () => {
  const prior = vi.mocked(api).getMockImplementation()!;
  vi.mocked(api).mockImplementation(async (...args) => {
    if (args[0] === "/manage/clans")
      return {
        clans: [{ ...clan, type: "FWA" }],
        types: ["FWA"],
        town_halls: ["16"],
      } as never;
    if (args[0] === "/manage/th-upgrade-alerts/overview")
      return {
        generated_at: "2026-12-02T00:00:00Z",
        clans: [
          {
            tag: clan.tag,
            name: "Summary clan",
            type: "FWA",
            chat_channel_id: "",
            last_alert: null,
          },
        ],
      } as never;
    return prior(...args);
  });
  const onNavigate = vi.fn();
  await act(async () =>
    root.render(
      <ClanManagement
        initialRoute={{
          tab: "logs",
          list: {
            type: "th-upgrades",
            status: "not_set_up",
            query: "",
            category: "",
          },
        }}
        onDirty={onDirty}
        onNavigate={onNavigate}
      />,
    ),
  );
  const link = host.querySelector<HTMLAnchorElement>(".overview-setup-link")!;
  await act(async () => link.click());
  expect(onNavigate).toHaveBeenLastCalledWith(
    expect.objectContaining({
      tab: "clans",
      tag: clan.tag,
      section: "Channels",
      from: expect.stringContaining("type=th-upgrades"),
    }),
  );
  expect(
    host.querySelector('#clan-settings [aria-selected="true"]')?.textContent,
  ).toBe("Channels");
  expect(host.textContent).toContain("Test clan");
  expect(button("Save").disabled).toBe(true);
  await click("‹ TH upgrades");
  expect(onNavigate).toHaveBeenLastCalledWith(
    {
      tab: "logs",
      list: {
        type: "th-upgrades",
        status: "not_set_up",
        query: "",
        category: "",
      },
    },
    false,
  );
  expect(
    vi
      .mocked(api)
      .mock.calls.some(([, method]) => method === "PATCH" || method === "PUT"),
  ).toBe(false);
});

it.each(["FWA", "fwa", "CWL"])(
  "loads Come home only for a saved FWA clan on Details (%s)",
  async (type) => {
    const original = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (url, method, body) => {
      if (url === "/manage/clans")
        return {
          clans: [{ ...clan, type }],
          types: ["FWA", "CWL"],
          town_halls: [],
        } as never;
      if (url.includes("/home-roster?"))
        return {
          snapshot: { status: "saved", saved_at: "2026-12-02T00:00:00Z" },
          clan_tag: clan.tag,
          clan_name: clan.name,
          players: [],
          checked_at: "2026-12-02T01:00:00Z",
        } as never;
      return original(url, method, body);
    });
    const seasons = [
      {
        id: 5,
        label: "December 2026",
        status: "draft",
        signup_open: false,
        home_snapshot: {
          status: "saved" as const,
          saved_at: "2026-12-02T00:00:00Z",
        },
      },
    ];
    await act(async () =>
      root.render(
        <ClanManagement
          onDirty={onDirty}
          seasons={seasons}
          currentSeasonId={5}
          initialRoute={{ tab: "clans", tag: clan.tag, section: "Roles" }}
        />,
      ),
    );
    expect(api).not.toHaveBeenCalledWith(
      expect.stringContaining("/home-roster?"),
    );
    await act(async () =>
      [
        ...host.querySelectorAll<HTMLButtonElement>(
          '#clan-settings [role="tab"]',
        ),
      ]
        .find((item) => item.textContent === "Details")!
        .click(),
    );
    expect(host.querySelector('[aria-label="Come home"]') !== null).toBe(
      type.toUpperCase() === "FWA",
    );
    expect(vi.mocked(api).mock.calls.filter((call) => call[1])).toHaveLength(0);
    if (type.toUpperCase() === "FWA") {
      const panel = host.querySelector('[id="clan-panel-0"]')!;
      expect(panel.firstElementChild?.getAttribute("aria-label")).toBe(
        "Come home",
      );
      expect(host.textContent).toContain("Everyone in this snapshot is home.");
    }
  },
);

it("keeps Logs read-only while preserving the existing editor actions", async () => {
  await open();
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>('#clan-settings [role="tab"]')]
      .find((item) => item.textContent === "Logs")!
      .click(),
  );
  expect(host.querySelector(".clan-actions")).toBeNull();
  expect(host.querySelector(".clan-danger-zone")).toBeNull();
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>('#clan-settings [role="tab"]')]
      .find((item) => item.textContent === "Details")!
      .click(),
  );
  expect(host.querySelector(".clan-actions")).toBeTruthy();
  expect(host.querySelector(".clan-danger-zone")).toBeTruthy();
});

it("keeps a dirty editor discoverable on Logs without offering a save there", async () => {
  await open();
  await editBoth();
  await act(async () =>
    [...host.querySelectorAll<HTMLButtonElement>('#clan-settings [role="tab"]')]
      .find((item) => item.textContent === "Logs")!
      .click(),
  );
  expect(host.querySelector(".clan-actions")?.textContent).toContain(
    "Unsaved changes",
  );
  expect(host.querySelector(".clan-actions")?.textContent).not.toContain(
    "Save",
  );
  const before = vi
    .mocked(api)
    .mock.calls.filter((call) => call[1] && call[1] !== "GET").length;
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".clan-actions button")!.click(),
  );
  expect(host.querySelector(".clan-actions")?.textContent).toContain(
    "2 unsaved changes",
  );
  expect(
    vi.mocked(api).mock.calls.filter((call) => call[1] && call[1] !== "GET"),
  ).toHaveLength(before);
});

async function awaitingType(from: string, to: string) {
  const prior = vi.mocked(api).getMockImplementation()!;
  vi.mocked(api).mockImplementation(async (url, method, body) =>
    url === "/manage/clans"
      ? ({
          clans: [{ ...clan, type: from }],
          types: ["CWL", "FWA", "Awaiting"],
          town_halls: ["16"],
        } as never)
      : prior(url, method, body),
  );
  await act(async () => root.render(<ClanManagement onDirty={onDirty} />));
  if (from === "Awaiting")
    await act(async () => {
      [...host.querySelectorAll<HTMLButtonElement>("button")]
        .find((b) => b.textContent?.startsWith("Awaiting"))!
        .click();
    });
  await act(async () =>
    host.querySelector<HTMLElement>(".clan-directory-card")!.click(),
  );
  const select = [...host.querySelectorAll<HTMLSelectElement>("select")].find(
    (el) => [...el.options].some((option) => option.value === "Awaiting"),
  )!;
  await act(async () => {
    select.value = to;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
it("requires Awaiting confirmation and cancels without any write", async () => {
  await awaitingType("CWL", "Awaiting");
  await click("Save");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Move to Awaiting?",
  );
  expect(document.querySelector("dialog")?.textContent).toContain(
    "This clan is hidden from lists, auto-place, reminders and posts. Its history stays.",
  );
  await click("Cancel");
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(0);
});
it("double confirmation submits one revision checked save", async () => {
  await awaitingType("CWL", "Awaiting");
  await click("Save");
  const confirmButton = button("Move to Awaiting");
  await act(async () => {
    confirmButton.click();
    confirmButton.click();
  });
  const writes = vi
    .mocked(api)
    .mock.calls.filter(([, method]) => method === "PATCH");
  expect(writes).toHaveLength(1);
  expect(writes[0][2]).toEqual({
    revision: "clan-one",
    values: { type: "Awaiting" },
  });
});
it("moves from Awaiting without confirmation", async () => {
  await awaitingType("Awaiting", "CWL");
  await click("Save");
  expect(document.querySelector("dialog")).toBeNull();
  expect(
    vi.mocked(api).mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(1);
});
