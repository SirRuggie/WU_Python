// @vitest-environment happy-dom
import { act, useEffect, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikesWorkspace, { type Entry } from "./StrikesWorkspace";
import StrikeSettingsEditor, {
  type StrikeSettings,
} from "./StrikeSettingsEditor";
import StrikeHistoryRow from "./StrikeHistoryRow";
import StrikesToolbar from "./strikes/StrikesToolbar";
import {
  clickOption,
  openPicker,
  optionTexts,
  pickerByLabel,
  typeInPicker,
} from "./searchPickerTestUtils";
import { ApiError } from "./api";
import { DashboardHistory, dashboardTarget } from "./dashboardHistory";
import {
  slotCandidates241,
  slotClans241,
  slotFixtureReply241,
} from "../tests/fixtures/slotFixture241";
const transport = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: transport,
}));
vi.mock("./StrikeTrackingStatus", () => ({ default: () => null }));
let host: HTMLDivElement, root: Root;
beforeEach(() => {
  history.replaceState({}, "", "/strikes?activity_view=all");
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.useFakeTimers();
  sessionStorage.clear();
  transport.mockReset();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal(
    "confirm",
    vi.fn(() => {
      throw Error("Native confirm forbidden");
    }),
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
const render = async (node: React.ReactNode) => {
  await act(async () => root.render(node));
};
const settle = async () => {
  await act(async () => vi.advanceTimersByTimeAsync(300));
};
const button = (text: string, scope: ParentNode = document) => {
  const b = [...scope.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.trim() === text,
  );
  expect(b, text).toBeTruthy();
  return b!;
};
async function chooseMenu(text: string) {
  if (!document.querySelector('[role="menu"]'))
    await act(async () =>
      document
        .querySelector<HTMLButtonElement>(
          '[aria-label="Actions for Activity"]',
        )!
        .click(),
    );
  const item = [
    ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
  ].find((node) => node.textContent?.trim() === text)!;
  await act(async () => item.click());
}
const click = async (text: string, scope?: ParentNode) => {
  await act(async () => button(text, scope).click());
};
const input = async (selector: string, value: string) => {
  const node = host.querySelector<HTMLInputElement>(selector)!;
  expect(node).toBeTruthy();
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(node, value);
    node.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const countText = (element: Element | null) => {
  const walker = document.createTreeWalker(element!, NodeFilter.SHOW_TEXT);
  const parts: string[] = [];
  while (walker.nextNode()) parts.push(walker.currentNode.textContent || "");
  return parts.join(" ").replace(/\s+/g, " ").trim();
};
const settings: StrikeSettings = {
  revision: 8,
  strike_limit: 7,
  leaves: [],
  excluded_roles: [{ id: "9", name: "Old integration", managed: true }],
  roles: [
    { id: "3", name: "Captain", position: 30, color: 0xffaa00 },
    { id: "2", name: "Helper bot", managed: true },
    { id: "1", name: "External-looking name", managed: false, position: 1 },
  ],
};
function SettingsFixture() {
  const [value, setValue] = useState(settings);
  return (
    <StrikeSettingsEditor
      settings={value}
      onSaved={setValue}
      onDirty={() => {}}
      onBusy={() => {}}
    />
  );
}
it("preserves server role order, hides only managed additions, and retains a conflicting limit/role draft until confirmed reload", async () => {
  transport.mockRejectedValueOnce(new ApiError("Conflict", 409));
  await render(<SettingsFixture />);
  const picker = pickerByLabel(host, "Find exempt role");
  await openPicker(picker);
  expect(optionTexts(picker)).toEqual(["Captain", "External-looking name"]);
  expect(host.textContent).toContain("Old integration");
  await typeInPicker(picker, "Captain");
  expect(optionTexts(picker)).toEqual(["Captain"]);
  await clickOption(picker, "Captain");
  await input('input[type="number"]', "11");
  await click("Save settings");
  expect(transport).toHaveBeenCalledWith("/strikes/settings/roles", "PUT", {
    revision: 8,
    role_ids: ["9", "3"],
    strike_limit: 11,
  });
  expect(host.textContent).toContain("Changed by someone else · Refresh");
  expect(
    host.querySelector<HTMLInputElement>('input[type="number"]')!.value,
  ).toBe("11");
  expect(button("Save settings").disabled).toBe(true);
  await click("Refresh");
  await click("Keep editing");
  expect(host.textContent).toContain("Captain");
  transport.mockResolvedValueOnce({
    ...settings,
    revision: 10,
    strike_limit: 12,
  });
  await click("Refresh");
  await click("Refresh", document.querySelector("dialog")!);
  expect(
    host.querySelector<HTMLInputElement>('input[type="number"]')!.value,
  ).toBe("12");
  expect(host.textContent).not.toContain("Changed by someone else");
});
it("uses its successful revision receipt for the next save without a racing settings read", async () => {
  transport
    .mockResolvedValueOnce({
      revision: 9,
      strike_limit: 10,
    })
    .mockResolvedValueOnce({
      revision: 10,
      strike_limit: 11,
    });
  await render(<SettingsFixture />);
  await input('input[type="number"]', "10");
  await click("Save settings");
  expect(button("Save settings").disabled).toBe(true);
  await input('input[type="number"]', "11");
  await click("Save settings");
  expect(transport.mock.calls[1][2].revision).toBe(9);
  expect(transport.mock.calls).toHaveLength(2);
});
it("shows the FWA-only role hint and lets staff remove and add the saved role", async () => {
  const rep = { id: "769130325460254740", name: "FWA Rep", managed: false };
  const initial: StrikeSettings = {
    ...settings,
    excluded_roles: [...settings.excluded_roles, rep],
    roles: [...settings.roles, rep],
  };
  function RepSettingsFixture() {
    const [value, setValue] = useState(initial);
    return (
      <StrikeSettingsEditor
        settings={value}
        onSaved={setValue}
        onDirty={() => {}}
        onBusy={() => {}}
      />
    );
  }
  transport.mockResolvedValueOnce({ revision: 9, strike_limit: 7 });
  await render(<RepSettingsFixture />);
  expect(host.textContent).toContain("FWA Rep · FWA clans only");
  expect(host.textContent).not.toContain(
    "replaced by the FWA Rep account list",
  );
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>('[aria-label="Remove FWA Rep"]')!
      .click(),
  );
  await click("Save settings");
  expect(transport).toHaveBeenLastCalledWith("/strikes/settings/roles", "PUT", {
    revision: 8,
    role_ids: ["9"],
    strike_limit: 7,
  });
  const picker = pickerByLabel(host, "Find exempt role");
  await openPicker(picker);
  await typeInPicker(picker, "FWA Rep");
  expect(optionTexts(picker)).toEqual(["FWA Rep"]);
  await clickOption(picker, "FWA Rep");
  transport.mockResolvedValueOnce({ revision: 10, strike_limit: 7 });
  await click("Save settings");
  expect(transport).toHaveBeenLastCalledWith("/strikes/settings/roles", "PUT", {
    revision: 9,
    role_ids: ["9", rep.id],
    strike_limit: 7,
  });
});

it("hides unavailable role IDs from labels and tooltips and shows invalid limit recovery", async () => {
  const roleId = "769130325460254740";
  await render(
    <StrikeSettingsEditor
      settings={{
        ...settings,
        excluded_roles: [{ id: roleId, name: `Role ${roleId}` }],
        roles: [{ id: roleId, name: `Role ${roleId}` }],
      }}
      onSaved={() => {}}
      onDirty={() => {}}
      onBusy={() => {}}
    />,
  );
  expect(host.textContent).toContain("Unavailable role");
  expect(host.textContent).not.toContain(roleId);
  expect(host.querySelector("[title]")).toBeNull();
  expect(
    host.querySelector('[aria-label="Remove Unavailable role"]'),
  ).not.toBeNull();
  expect(
    [...host.querySelectorAll("[aria-label]")].every(
      (node) => !node.getAttribute("aria-label")?.includes(roleId),
    ),
  ).toBe(true);
  await input('input[type="number"]', "0");
  expect(host.querySelector('[role="alert"]')?.textContent).toBe(
    "Enter 1 to 20.",
  );
  expect(button("Save settings").disabled).toBe(true);
  expect(button("Save settings").classList.contains("primary")).toBe(false);
});

it("loads the family once, filters locally and clears protected data on authorization loss", async () => {
  transport.mockResolvedValue({
    clans: [],
    accounts: [
      {
        player_tag: "#P2Y",
        player_name: "Aspen",
        active_strikes: 7,
        total_strikes: 28,
        status: "risk",
        quiet_days: null,
        marked_for_replacement: true,
      },
    ],
  });
  await render(
    <StrikesWorkspace
      permissions={["strikes_remove"]}
      isOwner={false}
      userId="1"
    />,
  );
  await settle();
  expect(host.textContent).toContain("Showing 1 of 1");
  expect(host.textContent).toContain("Aspen");
  await input('input[type="search"]', "No match");
  await settle();
  expect(host.textContent).not.toContain("Aspen");
  expect(
    transport.mock.calls.filter((call) =>
      String(call[0]).startsWith("/strikes/accounts"),
    ),
  ).toHaveLength(1);
  await act(async () =>
    window.dispatchEvent(new Event("dashboard-access-changed")),
  );
  expect(host.textContent).not.toContain("Aspen");
});
it.each([
  ["active", "strike", "Active"],
  ["expired", "strike", "Expired"],
  ["removed", "strike", "Removed"],
  ["recorded", "miss", "One attack missed (no strike)"],
  ["mismatch", "mismatch", "Mismatch war (no strike)"],
  ["recorded", "no_attack", "No-attack war (no strike)"],
  ["recorded", "cwl", "CWL miss (no strike)"],
  ["exempt", "strike", "Exempt (no strike)"],
] as const)(
  "shows %s / %s status with an icon and no repeated account identity",
  async (status, kind, text) => {
    const item: Entry = {
      id: "row1",
      player_tag: "#P2Y",
      player_name: "Aspen",
      kind,
      status,
      source: "war",
      war_end: "2026-10-01T00:00:00Z",
      expires_at: new Date(Date.now() + 9 * 86400000).toISOString(),
      reason: "<script>external text</script>",
      opponent_name: "Opponent",
    };
    await render(
      <StrikeHistoryRow
        item={item}
        showIdentity={false}
        canRemove={status === "active"}
        removing={false}
        onRemove={() => {}}
      />,
    );
    expect(host.textContent).toContain(text);
    expect(
      host.querySelector(".strike-row-more")?.getAttribute("aria-label"),
    ).toBe(
      `Details and actions for ${new Date(item.war_end!).toLocaleDateString(undefined, { month: "numeric", day: "numeric" })} vs Opponent`,
    );
    expect(host.querySelector("svg")).not.toBeNull();
    expect(host.textContent).not.toContain("Aspen");
    expect(host.textContent).not.toContain("#P2Y");
    expect(host.querySelector("script")).toBeNull();
    if (status === "active") {
      expect(host.textContent).toContain("expires in 9 days");
      expect(host.textContent).not.toContain("Remove strike");
      await act(async () =>
        host.querySelector<HTMLButtonElement>(".strike-row-more")!.click(),
      );
      expect(
        host.querySelector(`time[datetime="${item.expires_at}"]`),
      ).not.toBeNull();
    }
  },
);
it.each([
  ["lose", "Lose war (no strike)"],
  ["blacklisted", "Blacklisted war (no strike)"],
  ["no_plan", "No war plan (no strike)"],
  ["lazy_clan", "Lazy clan (no strike)"],
] as const)(
  "shows the %s neutral label in the selected Find war summary",
  async (reason, label) => {
    await render(
      <StrikesToolbar
        canAdd={false}
        busy={false}
        loading={false}
        status="all"
        selectedAccount={null}
        selectedWar={{
          war_key: "war-123",
          clan_tag: "#CLAN",
          clan_name: "Family",
          opponent_name: "Opponent",
          war_end: "2026-10-01T00:00:00Z",
          missed_accounts: 0,
          strikes: 0,
          one_missed: 0,
          plan_neutral: true,
          neutral_reason: reason,
          war_plan_reason: label,
        }}
        showWarSearch={false}
        onBack={() => {}}
        onStatus={() => {}}
        onAdd={() => {}}
        onToggleWarSearch={() => {}}
        onRefresh={() => {}}
        onClearWar={() => {}}
      />,
    );
    expect(host.textContent).toContain(label);
  },
);
it.each([1, 2])(
  "shows selected import counts for %s strikes and reports actual duplicate/history outcomes",
  async (count) => {
    const entries = [
      ...Array(count).fill(true),
      ...Array(count).fill(false),
    ].map((will_strike, i) => ({
      key: `entry${i}`,
      war_key: "war-one",
      player_tag: `#P${i}Y`,
      player_name: "Aspen",
      clan_name: "Oak",
      war_end: "2026-10-01T00:00:00Z",
      missed_attacks: will_strike ? 2 : 1,
      will_strike,
    }));
    sessionStorage.setItem(
      "wu:strikes:import:1",
      JSON.stringify({
        preview: {
          preview_id: "preview",
          wars: [
            {
              war_key: "war-one",
              war_type: "regular",
              clan_name: "Oak",
              opponent_name: "Elm",
              war_end: "2026-10-01T00:00:00Z",
              strikes: count,
              exempt: 0,
              history_only: count,
              duplicates: 0,
            },
          ],
          wars_scanned: 3,
          complete_wars: count,
          incomplete_wars: count,
          deferred_count: count,
          entries,
          coverage: [
            {
              clan_name: "Oak",
              wars: count,
              skipped: count,
              deferred_accounts: count,
            },
          ],
        },
        excluded: [],
      }),
    );
    transport.mockImplementation(async (path: string) => {
      if (path === "/strikes/settings") return settings;
      if (path === "/strikes/import/apply")
        return {
          added_strikes: 1,
          deferred_count: count,
          duplicates: 1,
          history_only: 1,
          applied: 2,
          strikes: 1,
          skipped: 1,
        };
      return { entries: [], total: 0, clans: [] };
    });
    await render(<StrikesWorkspace permissions={[]} isOwner userId="1" />);
    await settle();
    expect(host.querySelector(".strikes-import-apply")).toBeNull();
    const clan = host.querySelector<HTMLDetailsElement>(
      ".strikes-import-clan",
    )!;
    expect(clan.open).toBe(false);
    await act(async () => {
      clan.open = true;
      host
        .querySelector<HTMLInputElement>(".strikes-import-war-select input")!
        .click();
    });
    expect(countText(host.querySelector(".strikes-import-apply"))).toContain(
      `1 war selected · ${count * 2} records`,
    );
    expect(countText(host)).toMatch(
      new RegExp(`\\b${count} ${count === 1 ? "needs" : "need"} review\\b`),
    );
    expect(host.textContent).not.toContain("Review selected records");
    expect(countText(host.querySelector(".strikes-import-summary"))).toContain(
      `Last 60 days · ${count} ${count === 1 ? "war" : "wars"}`,
    );
    expect(countText(host.querySelector(".strikes-coverage"))).toMatch(
      new RegExp("\\b" + `${count} ${count === 1 ? "war" : "wars"}` + "\\b"),
    );
    const boxes = [
      ...host.querySelectorAll<HTMLInputElement>(
        ".strikes-import-row input[type=checkbox]",
      ),
    ];
    await act(async () => boxes.slice(count).forEach((box) => box.click()));
    expect(countText(host.querySelector(".strikes-import-apply"))).toContain(
      `1 war selected · ${count} ${count === 1 ? "record" : "records"}`,
    );
    expect(host.textContent).toContain("ClashPerk");
    await click(`Add ${count} ${count === 1 ? "strike" : "strikes"}`);
    expect(transport).toHaveBeenCalledWith("/strikes/import/apply", "POST", {
      preview_id: "preview",
      war_keys: ["war-one"],
      excluded_keys: entries.slice(count).map((entry) => entry.key),
    });
    expect(host.textContent).toContain(
      "1 strike added · 1 skipped as duplicate · 1 history-only",
    );
  },
);
it("paginates 28 detail records independently of the account page, retains filters across pages, and keeps removal behind row actions", async () => {
  transport.mockImplementation(async (path: string) => {
    if (path.endsWith("/declaration-misses"))
      return { count: 0, months: [], items: [] };
    if (path.startsWith("/strikes/accounts"))
      return {
        total: 300,
        strike_limit: 4,
        summary: { over_limit: 1, new_this_week: 1 },
        clans: [],
        accounts: [
          {
            player_tag: "#P2Y",
            player_name: "Unique Aspen",
            discord_id: "12345",
            current_clan_name: "Oak",
            active_strikes: 28,
            total_strikes: 28,
          },
        ],
      };
    if (path.startsWith("/strikes/overview")) {
      const offset = Number(
        new URL(path, "https://test").searchParams.get("offset"),
      );
      return {
        total: 28,
        clans: [],
        entries: Array.from({ length: offset ? 3 : 25 }, (_, i) => ({
          id: `row${offset + i}`,
          player_tag: "#P2Y",
          player_name: "Unique Aspen",
          kind: "strike",
          status: "active",
          source: "war",
          war_end: "2026-10-01T00:00:00Z",
          expires_at: "2026-12-01T00:00:00Z",
          reason: "Missed both attacks",
        })),
      };
    }
    if (path.endsWith("/remove")) return {};
    throw Error(path);
  });
  await render(
    <StrikesWorkspace
      permissions={["strikes_remove"]}
      isOwner={false}
      userId="1"
    />,
  );
  await settle();
  await act(async () =>
    host.querySelector<HTMLButtonElement>("[data-strike-player]")!.click(),
  );
  await settle();
  expect(host.querySelectorAll(".strike-compact-row")).toHaveLength(25);
  expect(host.textContent!.split("Unique Aspen")).toHaveLength(2);
  expect(host.textContent!.split("#P2Y")).toHaveLength(2);
  expect(host.textContent).not.toContain("12345");
  expect(host.textContent).not.toContain("Confirm removal");
  expect(
    [...host.querySelectorAll("select option")].map(
      (option) => option.textContent,
    ),
  ).toEqual(
    expect.arrayContaining([
      "Active strikes",
      "Expired strikes",
      "Removed strikes",
      "One attack missed (no strike)",
      "CWL miss (no strike)",
      "Exempt (no strike)",
      "Everything",
    ]),
  );
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".strike-row-more")!.click(),
  );
  await click("Remove strike");
  expect(
    host.querySelector<HTMLInputElement>(".strike-row-details form input")
      ?.maxLength,
  ).toBe(500);
  await click("Cancel");
  await click("Next");
  await settle();
  expect(host.querySelectorAll(".strike-compact-row")).toHaveLength(3);
  expect(
    transport.mock.calls
      .filter(([path]) => path.startsWith("/strikes/overview"))
      .at(-1)![0],
  ).toContain("offset=25");
  await click("← Players");
  await settle();
  expect(transport.mock.calls.at(-1)![0]).toBe(
    "/strikes/accounts?activity=true",
  );
});
it("finds wars beyond the first page and discloses incomplete upstream name search", async () => {
  transport.mockImplementation(async (path: string) =>
    path.startsWith("/strikes/wars")
      ? { wars: [], total: 70, name_search_incomplete: true }
      : { accounts: [], total: 0, clans: [] },
  );
  await render(
    <StrikesWorkspace
      permissions={["strikes_remove"]}
      isOwner={false}
      userId="1"
    />,
  );
  await settle();
  await chooseMenu("Find war");
  await settle();
  expect(host.textContent).toContain("Some opponent names are unavailable");
  await click("Next wars");
  await settle();
  expect(transport.mock.calls.at(-1)![0]).toContain("offset=25");
  await input('[placeholder="Opponent, clan, or date"]', "Remote opponent");
  await settle();
  expect(transport.mock.calls.at(-1)![0]).toContain("query=Remote+opponent");
  expect(transport.mock.calls.at(-1)![0]).toContain("offset=0");
});
it("sends the selected leave revision and retains the date and accounts after a conflict", async () => {
  transport.mockImplementation(async (path: string, method?: string) => {
    if (path === "/strikes/settings") return settings;
    if (path.startsWith("/strikes/members?"))
      return { members: [{ id: "42", name: "Member", accounts: [] }] };
    if (path === "/strikes/members/42/accounts")
      return {
        member: {
          id: "42",
          name: "Member",
          accounts: [{ tag: "#P2Y", name: "Aspen" }],
        },
      };
    if (path === "/strikes/settings/leaves/42") return { revision: 6 };
    if (method === "POST") throw new ApiError("Conflict", 409);
    return { accounts: [], total: 0, clans: [] };
  });
  await render(<StrikesWorkspace permissions={[]} isOwner userId="1" />);
  await settle();
  await click("Leave");
  await settle();
  await input('[placeholder="Name or Discord ID"]', "Member");
  await settle();
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".search-picker-trigger")!.click(),
  );
  await act(async () =>
    [...host.querySelectorAll<HTMLElement>('[role="option"]')]
      .find((option) => option.textContent?.includes("Member"))!
      .click(),
  );
  await input('input[type="date"]', "2027-01-01");
  await click("Save leave");
  expect(transport).toHaveBeenCalledWith("/strikes/settings/leaves", "POST", {
    discord_id: "42",
    player_tags: ["#P2Y"],
    resume_date: "2027-01-01",
    revision: 6,
  });
  expect(host.textContent).toContain("Changed by someone else · Refresh");
  expect(
    host.querySelector<HTMLInputElement>('input[type="date"]')!.value,
  ).toBe("2027-01-01");
  expect(
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked,
  ).toBe(true);
  await click("Refresh");
  await click("Keep editing");
  expect(
    host.querySelector<HTMLInputElement>('input[type="date"]')!.value,
  ).toBe("2027-01-01");
});

it("does not expose retired opponent exclusions", async () => {
  await render(<SettingsFixture />);
  expect(host.textContent).not.toContain("No-attack opponents");
  expect(host.querySelector("textarea")).toBeNull();
});
it.each([1, 6, 7, 8])(
  "shows the active strike count correctly at %s",
  async (count) => {
    transport.mockImplementation(async (path: string) =>
      path.startsWith("/strikes/accounts")
        ? {
            total: 1,
            strike_limit: 7,
            summary: { over_limit: count >= 7 ? 1 : 0, new_this_week: 0 },
            clans: [],
            accounts: [
              {
                player_tag: "#P2Y",
                player_name: "Aspen",
                active_strikes: count,
                total_strikes: count,
                over_limit: count >= 7,
              },
            ],
          }
        : { members: [] },
    );
    await render(
      <StrikesWorkspace
        permissions={["strikes_remove"]}
        isOwner={false}
        userId="1"
      />,
    );
    await settle();
    expect(host.querySelector(".strike-activity-count")?.textContent).toContain(
      `${count} ${count === 1 ? "strike" : "strikes"}`,
    );
  },
);

it.each([1, 3])(
  "renders %s account, record, and total strike labels",
  async (count) => {
    transport.mockImplementation(async (path: string) => {
      if (path.startsWith("/strikes/accounts"))
        return {
          total: count,
          strike_limit: 7,
          summary: { over_limit: 0, new_this_week: 0 },
          clans: [],
          accounts: [
            {
              player_tag: "#P2Y",
              player_name: "Count player",
              active_strikes: count,
              total_strikes: count,
            },
          ],
        };
      if (path.startsWith("/strikes/overview"))
        return { total: count, entries: [], clans: [] };
      return { members: [] };
    });
    await render(
      <StrikesWorkspace
        permissions={["strikes_remove"]}
        isOwner={false}
        userId="1"
      />,
    );
    await settle();
    expect(host.querySelectorAll("[data-strike-player]")).toHaveLength(1);
    await act(async () =>
      host.querySelector<HTMLButtonElement>("[data-strike-player]")!.click(),
    );
    await settle();
    expect(countText(host.querySelector(".strikes-list-head"))).toMatch(
      new RegExp(
        "\\b" + `${count} ${count === 1 ? "record" : "records"}` + "\\b",
      ),
    );
    expect(countText(host)).toMatch(
      new RegExp(
        "\\b" +
          `${count} ${count === 1 ? "strike" : "strikes"} in the last 90 days` +
          "\\b",
      ),
    );
  },
);

it("returns from a routed account to the filtered roster when browser history clears the tag", async () => {
  const account = {
    player_tag: "#P2Y",
    player_name: "Routed Aspen",
    active_strikes: 0,
    total_strikes: 0,
    status: "active",
    quiet_days: null,
    marked_for_replacement: false,
  };
  transport.mockImplementation(async (path: string) =>
    path.startsWith("/strikes/accounts")
      ? { accounts: [account], clans: [] }
      : { entries: [], total: 0, clans: [] },
  );
  const memory = new Map<string, unknown>();
  const props = {
    permissions: ["strikes_remove"],
    isOwner: false,
    userId: "1",
    memory,
    activityState: "activity_view=all&q=Routed",
    onAccountRoute: vi.fn(),
  };
  await render(<StrikesWorkspace {...props} targetTag="#P2Y" />);
  await settle();
  expect(host.querySelector(".strikes-detail-context")?.textContent).toContain(
    "Routed Aspen",
  );
  await render(<StrikesWorkspace {...props} targetTag="" />);
  await settle();
  expect(host.querySelector(".strikes-detail-context")).toBeNull();
  expect(
    host.querySelector<HTMLInputElement>('input[type="search"]')?.value,
  ).toBe("Routed");
  expect(host.querySelectorAll("[data-strike-player]")).toHaveLength(1);
});

it("keeps a saved quarantine visible and identifies its hold without claiming no strikes", async () => {
  const held = {
    war_key: "held",
    clan_tag: "#Q2Y",
    clan_name: "Oak",
    opponent_name: "Held opponent",
    war_end: "2026-10-01T00:00:00Z",
    strikes: 1,
    missed_accounts: 1,
    one_missed: 0,
    incomplete: true,
    manual_review_required: true,
    review_revision: 2,
    review_message: "Missing final",
  };
  transport.mockImplementation(async (path: string) =>
    path.startsWith("/strikes/wars")
      ? { wars: [held], total: 1 }
      : path.startsWith("/strikes/accounts")
        ? { accounts: [], clans: [] }
        : { entries: [], total: 0, clans: [] },
  );
  await render(
    <StrikesWorkspace permissions={["strikes"]} isOwner={false} userId="1" />,
  );
  await settle();
  await chooseMenu("Find war");
  await settle();
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(".strikes-war-results button")!
      .click(),
  );
  await settle();
  expect(host.querySelector(".strikes-selected-war")?.textContent).toContain(
    "Quarantined · Streak hold",
  );
  expect(
    host.querySelector(".strikes-selected-war")?.textContent,
  ).not.toContain("No automatic strikes");
  expect(
    host.querySelector(".strike-review-resolution")?.textContent,
  ).toContain("Missing final");
});
it("retains historical strike details when the activity directory has no such account", async () => {
  const historical = {
    player_tag: "#P2Y",
    player_name: "Historical fixture",
    active_strikes: 0,
    total_strikes: 3,
  };
  transport.mockImplementation(async (path: string) =>
    path.startsWith("/strikes/accounts")
      ? {
          accounts: path.includes("activity=true") ? [] : [historical],
          clans: [],
        }
      : { entries: [], total: 0, clans: [] },
  );
  await render(
    <StrikesWorkspace
      permissions={["strikes_remove"]}
      isOwner={false}
      userId="1"
      targetTag="#P2Y"
    />,
  );
  await settle();
  expect(host.querySelector(".strikes-detail-context")?.textContent).toContain(
    "Historical fixture",
  );
  expect(
    transport.mock.calls.some(([path]) =>
      String(path).includes("activity=true"),
    ),
  ).toBe(true);
});
it("refreshes canonical historical counts after removal and preserves direct-link status", async () => {
  let active = 2;
  transport.mockImplementation(async (path: string) => {
    if (path.endsWith("/remove")) {
      active = 1;
      return {};
    }
    if (path.startsWith("/strikes/accounts"))
      return {
        clans: [],
        accounts: path.includes("activity=true")
          ? []
          : [
              {
                player_tag: "#P2Y",
                player_name: "Historical",
                discord_id: "12345",
                active_strikes: active,
                total_strikes: 2,
                link_status: "unlinked",
              },
            ],
      };
    if (path.startsWith("/strikes/overview"))
      return {
        total: 1,
        clans: [],
        entries: [
          {
            id: "historic",
            player_tag: "#P2Y",
            player_name: "Historical",
            kind: "strike",
            status: active === 2 ? "active" : "removed",
            source: "manual",
            reason: "Fixture",
          },
        ],
      };
    return { entries: [], total: 0, clans: [] };
  });
  await render(
    <StrikesWorkspace
      permissions={["strikes_remove"]}
      isOwner={false}
      userId="1"
      targetTag="#P2Y"
    />,
  );
  await settle();
  expect(host.querySelector(".strikes-detail-context")?.textContent).toContain(
    "No Discord account linked",
  );
  expect(host.querySelector(".strikes-detail-context")?.textContent).toContain(
    "2 active",
  );
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".strike-row-more")!.click(),
  );
  await click("Remove strike");
  await input(".strike-row-details form input", "Correction");
  await act(async () =>
    host
      .querySelector(".strike-row-details form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  await settle();
  expect(host.querySelector(".strikes-detail-context")?.textContent).toContain(
    "1 active",
  );
  expect(
    host.querySelector(".strikes-detail-context")?.textContent,
  ).not.toContain("2 active");
});

it("keeps a dirty leave draft until section navigation is confirmed, then clears it without saving", async () => {
  transport.mockImplementation(async (path: string) => {
    if (path === "/strikes/settings") return settings;
    return { members: [], accounts: [], entries: [], total: 0, clans: [] };
  });
  await render(<StrikesWorkspace permissions={[]} isOwner userId="1" />);
  await settle();
  const sections = host.querySelector('[aria-label="Strike sections"]')!;
  expect(
    [...sections.querySelectorAll("button")].map((node) => node.textContent),
  ).toEqual(["Accounts", "Leave", "Settings"]);
  await click("Leave", sections);
  await settle();
  await input('input[type="date"]', "2027-01-01");
  await click("Settings", sections);
  expect(host.querySelector('input[type="date"]')).not.toBeNull();
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Discard unsaved changes?",
  );
  await click("Keep editing", document.querySelector("dialog")!);
  expect(
    host.querySelector<HTMLInputElement>('input[type="date"]')?.value,
  ).toBe("2027-01-01");
  expect(button("Leave", sections).getAttribute("aria-selected")).toBe("true");
  await click("Settings", sections);
  await click("Discard", document.querySelector("dialog")!);
  await settle();
  expect(button("Settings", sections).getAttribute("aria-selected")).toBe(
    "true",
  );
  expect(host.querySelector('input[type="date"]')).toBeNull();
  await click("Leave", sections);
  await settle();
  expect(
    host.querySelector<HTMLInputElement>('input[type="date"]')?.value,
  ).toBe("");
  expect(
    transport.mock.calls.every(([, method]) => !method || method === "GET"),
  ).toBe(true);
});
it("offers a fill for the open slot and all accounts of its member, without a raw ID", async () => {
  const account = {
    player_tag: "#P2Y",
    player_name: "Filler fixture",
    current_clan_tag: "#PQQ",
    current_clan_name: "Family",
    weight: 143000,
    discord_id: "100000000000000001",
    discord_name: "slayer",
    active_strikes: 1,
    total_strikes: 1,
  };
  transport.mockImplementation(async (path: string) =>
    path.startsWith("/strikes/accounts")
      ? { accounts: [account], clans: [] }
      : { entries: [], total: 0, clans: [] },
  );
  const onFindReplacement = vi.fn(),
    onMemberAccounts = vi.fn();
  await render(
    <StrikesWorkspace
      permissions={["strikes_remove"]}
      isOwner={false}
      userId="1"
      targetTag="#P2Y"
      onFindReplacement={onFindReplacement}
      onMemberAccounts={onMemberAccounts}
    />,
  );
  await settle();
  const named = (label: string) =>
    [...host.querySelectorAll("button")].find(
      (node) => node.textContent === label,
    )!;
  expect(host.textContent).not.toContain("Find replacements in this clan");
  const actions = named("Find a fill for this slot").parentElement!;
  expect(actions.className).toBe("strikes-detail-actions");
  expect(named("All accounts of @slayer").parentElement).toBe(actions);
  await act(async () => named("Find a fill for this slot").click());
  expect(onFindReplacement).toHaveBeenCalledWith("#PQQ", "#P2Y", 143000);
  await act(async () => named("All accounts of @slayer").click());
  expect(onMemberAccounts).toHaveBeenCalledWith("100000000000000001");
});

it.each(["/strikes", "/replacements"])(
  "keeps real workspace slot filters/results mounted through dashboard Back/Forward from%s without changing unrelated account routes",
  async (path) => {
    const state =
      "activity_view=replacements&slot_weight=179000&slot_weight=179000&slot_clan=%23PQQ";
    history.replaceState({}, "", `${path}?${state}`);
    const navigation = new DashboardHistory(history);
    const memory = new Map<string, unknown>();
    const accounts = slotCandidates241().map((row) => ({
      ...row,
      status: "risk",
      quiet_days: null,
    }));
    transport.mockImplementation(async (path: string) => {
      if (path.startsWith("/strikes/replacements"))
        return slotFixtureReply241(
          new URL(path, "http://fixture").searchParams,
        );
      if (path.startsWith("/strikes/accounts"))
        return { accounts, clans: slotClans241 };
      if (path.includes("ids=")) return { options: [] };
      return { entries: [], total: 0, clans: [] };
    });
    let directRoute!: (tag: string) => void;
    function RoutedWorkspace() {
      const [route, setRoute] = useState(() =>
        dashboardTarget(location.search, location.pathname),
      );
      useEffect(() => {
        const pop = (event: PopStateEvent) => {
          if (navigation.pop(event.state, () => true))
            setRoute(dashboardTarget(location.search, location.pathname));
        };
        window.addEventListener("popstate", pop);
        return () => window.removeEventListener("popstate", pop);
      }, []);
      directRoute = (tag) => {
        navigation.write(
          {
            view: "strikes",
            season: "",
            strikeTag: tag,
            strikeState: route.strikeState,
          },
          true,
        );
        setRoute(dashboardTarget(location.search, location.pathname));
      };
      return (
        <StrikesWorkspace
          permissions={["strikes_remove"]}
          isOwner={false}
          userId="1"
          memory={memory}
          markedDefault={route.view === "replacements"}
          targetTag={route.strikeTag || route.replacementTag || ""}
          activityState={route.strikeState}
          onActivityState={(strikeState, push) => {
            navigation.write(
              { view: "strikes", season: "", strikeState },
              push,
            );
            setRoute(dashboardTarget(location.search, location.pathname));
          }}
          onAccountRoute={(tag) => {
            navigation.write(
              {
                view: "strikes",
                season: "",
                strikeTag: tag,
                strikeState: route.strikeState,
              },
              true,
            );
            setRoute(dashboardTarget(location.search, location.pathname));
          }}
        />
      );
    }
    await render(<RoutedWorkspace />);
    await settle();
    const section = host.querySelector(".strike-find-slots");
    expect(section).not.toBeNull();
    const originalInput = host.querySelector<HTMLInputElement>(
      'input[name="recruit-weights"]',
    );
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(".strike-slot-group li button")!
        .click(),
    );
    await settle();
    expect(host.querySelector(".strikes-detail-context")).not.toBeNull();
    expect(host.querySelector(".strike-find-slots")).toBe(section);
    await act(async () => history.back());
    await settle();
    expect(host.querySelector(".strikes-detail-context")).toBeNull();
    expect(host.querySelector(".strike-find-slots")).toBe(section);
    await act(async () => history.forward());
    await settle();
    expect(host.querySelector(".strikes-detail-context")).not.toBeNull();
    expect(host.querySelector(".strike-find-slots")).toBe(section);
    expect(host.querySelector('input[name="recruit-weights"]')).toBe(
      originalInput,
    );
    expect(originalInput?.value).toBe("179, 179");
    expect(new URLSearchParams(location.search).getAll("slot_weight")).toEqual([
      "179000",
      "179000",
    ]);
    expect(new URLSearchParams(location.search).get("clans")).toBe("#PQQ");
    expect(
      host.querySelectorAll(".strike-slot-group li").length,
    ).toBeGreaterThan(0);
    await act(async () => directRoute(accounts[0].player_tag));
    await settle();
    expect(host.querySelector(".strikes-detail-context")).not.toBeNull();
    expect(host.querySelector(".strike-find-slots")).toBeNull();
  },
);
