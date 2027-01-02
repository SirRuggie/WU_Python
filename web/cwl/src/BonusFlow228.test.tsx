// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
const api = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
const permission = vi.hoisted(() => ({ value: true }));
vi.mock("./DashboardPermissions", () => ({
  useDashboardPermission: () => permission.value,
}));
import BonusWorkspace from "./BonusWorkspace";
import { ApiError } from "./api";
import {
  bonusStepBlockers,
  reviewBlocked,
  type BonusBlockerLine,
  type BonusReviewGuard,
} from "./bonusRaffle";

const INACTIVE = "Hosting clan is no longer an active Lazy clan in this season";
const account = (tag: string, name: string, clan: string, patch = {}) => ({
  tag,
  player_name: name,
  pool: "lazy",
  fwa_member: true,
  fwa_membership_known: true,
  assigned_clan_tag: clan,
  assigned_clan_name: clan === "#2YQ" ? "Lazy One" : "Lazy Two",
  town_hall: 16,
  attacks: 4,
  stars: 9,
  source_status: "complete",
  source_complete: true,
  representative_status: "not_listed",
  ...patch,
});
const base = {
  season_status: "draft",
  cycle: "2026-11",
  revision: 1,
  policies: { main: 3, lazy: null },
  policy: {},
  clans: [
    { tag: "#2YQ", name: "Lazy One", slots: null },
    { tag: "#8QQ", name: "Lazy Two", slots: null },
  ],
  lazy_hosts: [
    { tag: "#2YQ", name: "Lazy One", slots: null },
    { tag: "#8QQ", name: "Lazy Two", slots: null },
  ],
  accounts: [
    account("#P1", "Alpha", "#2YQ"),
    account("#P2", "Bravo", "#2YQ", {
      attacks: 3,
      stars: 7,
      exclusion:
        "Does not meet the Lazy CWL participation rule; Missed CWL sync",
    }),
    account("#P3", "Charlie", "#8QQ"),
  ],
  draws: [],
  history: [],
  cycle_confirmed: [],
  active_other_cycles: [],
  sync: { enabled: true, warning: null, last_checked_at: null },
  publication_version: 1,
};
const status = {
  season_id: 1,
  cycle: "2026-11",
  archived: false,
  main_minimum: 3,
  pools: {
    main: [],
    lazy: [
      {
        tag: "#2YQ",
        name: "Lazy One",
        active: true,
        candidates: 8,
        meets_rule: 5,
        results_state: "captured",
        allowance_ready: false,
        draw_state: "none",
      },
      {
        tag: "#8QQ",
        name: "Lazy Two",
        active: true,
        candidates: 3,
        meets_rule: 3,
        results_state: "captured",
        allowance_ready: true,
        draw_state: "saved",
      },
    ],
  },
};
const previewData = {
  allowance_source: "staff",
  cycle: "2026-11",
  pool: "lazy",
  clan_tag: "#2YQ",
  clan_name: "Lazy One",
  minimum: null,
  slots: 5,
  available: 5,
  confirmed: 0,
  eligible: [account("#P1", "Alpha", "#2YQ")],
  excluded: [],
  blocking_reasons: [],
  fingerprint: "fp",
};
const allowance = {
  status: "ready",
  total: 6,
  base: 4,
  wins: 2,
  completed_wars: 7,
  rounds: 7,
  league: "Crystal League I",
  team_size: 15,
  reason: "",
  rules_version: "1",
};
const savedDraw = (patch = {}) => ({
  id: 7,
  pool: "lazy",
  clan_tag: "#8QQ",
  cycle: "2026-11",
  created_at: "2026-11-11T10:00:00Z",
  approved_at: null,
  cancelled_at: null,
  cancel_reason: null,
  snapshot: {
    ...previewData,
    clan_tag: "#8QQ",
    clan_name: "Lazy Two",
    slots: 2,
    eligible: [account("#P3", "Charlie", "#8QQ")],
    winners: [account("#P3", "Charlie", "#8QQ")],
  },
  messages: ["Winners"],
  delivery: null,
  ...patch,
});
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const urlState = vi.fn();
const results = vi.fn();
// The Draw preview is a read; every other non-GET call is a write.
const isPreview = (call: unknown[]) => String(call[0]).endsWith("/preview");
const writes = () =>
  api.mock.calls.filter(
    (call) => call[1] && call[1] !== "GET" && !isPreview(call),
  );
const previews = () => api.mock.calls.filter(isPreview);
const button = (name: string, within: ParentNode = document) =>
  [...within.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.trim() === name,
  )!;
async function mount(data: object = base, state = "pool=lazy&clan=%232YQ") {
  api
    .mockReset()
    .mockImplementation((route: string) =>
      Promise.resolve(
        route.endsWith("/bonus-status")
          ? status
          : route.endsWith("/preview")
            ? previewData
            : route === "/announcement-channels"
              ? { channels: [] }
              : route === "/announcement-roles"
                ? { roles: [] }
                : data,
      ),
    );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () =>
    root.render(
      <BonusWorkspace
        seasonId="1"
        seasons={[
          { id: 1, label: "November", status: "draft", signup_open: true },
        ]}
        onSeasonChange={() => {}}
        urlState={state}
        onUrlState={urlState}
        onResults={results}
      />,
    ),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  localStorage.clear();
  permission.value = true;
  urlState.mockReset();
  results.mockReset();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
// The All clans option is tested on its own.
const clanSelect = () =>
  host.querySelector<HTMLSelectElement>('select[name="clan"]')!;
const cards = () =>
  [...clanSelect().options].filter((option) => option.value !== "all");
const optionTexts = () => cards().map((option) => option.textContent);
const pickClan = (value: string) =>
  act(async () => {
    clanSelect().value = value;
    clanSelect().dispatchEvent(new Event("change", { bubbles: true }));
  });
const pickIndex = (index: number) => pickClan(cards()[index].value);
const isSelected = (index: number) =>
  clanSelect().value === cards()[index].value;
const typeCount = async (value: string) => {
  const input = host.querySelector<HTMLInputElement>(
    ".bonus-inline-count input",
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const blockerText = () =>
  [...host.querySelectorAll(".bonus-blockers li")].map(
    (item) => item.textContent,
  );
const panels = () => [
  ...host.querySelectorAll<HTMLElement>("section[data-step-panel]"),
];
const openPanel = () => panels()[0]?.getAttribute("data-step-panel");
const stepLink = (id: string) =>
  host.querySelector<HTMLAnchorElement>(`.bonus-step[data-step="${id}"] a`)!;

describe("Bonus page loading", () => {
  it("starts the status read before the full clan data resolves", async () => {
    let finish!: (value: object) => void;
    const held = new Promise<object>((resolve) => (finish = resolve));
    api
      .mockReset()
      .mockImplementation((route: string) =>
        route.endsWith("/bonus-status") ? Promise.resolve(status) : held,
      );
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () =>
      root.render(
        <BonusWorkspace
          seasonId="1"
          seasons={[
            { id: 1, label: "January", status: "draft", signup_open: true },
          ]}
          onSeasonChange={() => {}}
          urlState="pool=lazy&clan=%232YQ"
        />,
      ),
    );
    expect(api.mock.calls.map(([route]) => route)).toEqual([
      "/seasons/1/bonus-raffle",
      "/seasons/1/bonus-status",
    ]);
    expect(host.textContent).not.toContain("Alpha");
    await act(async () => finish(base));
    expect(host.textContent).toContain("Alpha");
  });

  it("renders the candidate list while the status request is pending", async () => {
    let release!: (value: object) => void;
    const held = new Promise<object>((resolve) => (release = resolve));
    api
      .mockReset()
      .mockImplementation((route: string) =>
        route.endsWith("/bonus-status") ? held : Promise.resolve(base),
      );
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () =>
      root.render(
        <BonusWorkspace
          seasonId="1"
          seasons={[
            { id: 1, label: "November", status: "draft", signup_open: true },
          ]}
          onSeasonChange={() => {}}
          urlState="pool=lazy&clan=%232YQ"
          onUrlState={urlState}
          onResults={results}
        />,
      ),
    );
    expect(host.textContent).toContain("Alpha");
    expect(optionTexts()).not.toContain("Lazy One · 5 of 8 meet · Draft");
    await act(async () => release(status));
    expect(optionTexts()).toContain("Lazy One · 5 of 8 meet · Draft");
  });
});

describe("Bonus candidate cards", () => {
  it("use the shared card, and staff without bonus access cannot open Review", async () => {
    permission.value = false;
    await mount();
    const alpha = host.querySelector<HTMLButtonElement>(
      '.bonus-account-list [aria-label="Review Alpha"]',
    )!;
    expect(alpha.closest("article")!.classList).toContain(
      "shared-account-card",
    );
    expect(alpha.disabled).toBe(true);
    await act(async () => alpha.click());
    expect(document.querySelector(".bonus-review-editor")).toBeNull();
    expect(writes()).toHaveLength(0);
  });
  it("the ⋯ item says Infractions and opens the panel", async () => {
    await mount();
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          'button[aria-label="Actions for Alpha"]',
        )!
        .click(),
    );
    const items = [
      ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
    ].map((item) => item.textContent);
    expect(items).toContain("Infractions");
    expect(items).not.toContain("Review");
    await act(async () =>
      [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
        .find((item) => item.textContent === "Infractions")!
        .click(),
    );
    expect(
      document.querySelector(".bonus-review-editor")?.textContent,
    ).toContain("Infractions for Alpha");
  });
  it("shows each set flag and the staff reason as a chip", async () => {
    await mount({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ", {
          bonus_review: {
            flags: ["lingering", "missed_sync"],
            override_reason: "Played",
          },
        }),
      ],
    });
    const chips = [
      ...host.querySelectorAll(".bonus-account-list .roster-ui-chip"),
    ].map((chip) => chip.textContent);
    expect(chips).toEqual(["Lingering", "Missed sync", "Staff reason"]);
  });
  it("saves the exact payload with the revision and says what changed", async () => {
    await mount();
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '.bonus-account-list [aria-label="Review Alpha"]',
        )!
        .click(),
    );
    const panel = document.querySelector(".bonus-review-editor")!;
    await act(async () =>
      [
        ...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'),
      ][1].click(),
    );
    await act(async () => button("Save infractions", panel).click());
    expect(writes()).toEqual([
      [
        "/seasons/1/bonus-raffle/account-review",
        "PATCH",
        {
          tag: "#P1",
          flags: ["lingering"],
          clear_flags: [],
          override_reason: "",
          revision: 1,
        },
      ],
    ]);
    expect(host.textContent).toContain(
      "Infractions saved · Lazy One eligibility updated.",
    );
  });
  it.each([false, undefined])(
    "keeps saved marks visible and disables saving when membership knowledge is %s",
    async (known) => {
      await mount({
        ...base,
        accounts: [
          account("#P1", "Alpha", "#2YQ", {
            fwa_member: false,
            fwa_membership_known: known,
            bonus_review: {
              flags: ["missed_sync", "lingering"],
              override_reason: "Saved reason",
            },
          }),
        ],
      });
      await act(async () =>
        host
          .querySelector<HTMLButtonElement>(
            '.bonus-account-list [aria-label="Review Alpha"]',
          )!
          .click(),
      );
      const panel = document.querySelector(".bonus-review-editor")!;
      const marks = [
        ...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'),
      ];
      expect(marks).toHaveLength(3);
      expect(marks.slice(0, 2).every((mark) => mark.checked)).toBe(true);
      expect(
        panel.querySelector<HTMLFieldSetElement>("fieldset")!.disabled,
      ).toBe(true);
      expect(button("Save infractions", panel).disabled).toBe(true);
      expect(panel.textContent).toContain(
        "FWA return membership could not be checked.",
      );
      expect(button("Try again", panel)).toBeTruthy();
      const readsBefore = api.mock.calls.filter(
        (call) => call[0] === "/seasons/1/bonus-raffle",
      ).length;
      await act(async () => button("Try again", panel).click());
      expect(
        api.mock.calls.filter((call) => call[0] === "/seasons/1/bonus-raffle"),
      ).toHaveLength(readsBefore + 1);
      expect(writes()).toEqual([]);
    },
  );
  it("retries unknown membership and saves a nonmember's visible edit without hidden marks", async () => {
    const saved = {
      flags: ["missed_sync", "lingering"],
      override_reason: "Saved reason",
    };
    await mount({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ", {
          fwa_member: false,
          fwa_membership_known: false,
          bonus_review: saved,
        }),
      ],
    });
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '.bonus-account-list [aria-label="Review Alpha"]',
        )!
        .click(),
    );
    let panel = document.querySelector(".bonus-review-editor")!;
    const previous = api.getMockImplementation()!;
    api.mockImplementation((route: string, ...args: unknown[]) =>
      route === "/seasons/1/bonus-raffle"
        ? Promise.resolve({
            ...base,
            accounts: [
              account("#P1", "Alpha", "#2YQ", {
                fwa_member: false,
                fwa_membership_known: true,
                bonus_review: saved,
              }),
            ],
          })
        : previous(route, ...args),
    );
    await act(async () => button("Try again", panel).click());
    panel = document.querySelector(".bonus-review-editor")!;
    const marks = [
      ...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'),
    ];
    expect(marks).toHaveLength(1);
    expect(button("Save infractions", panel).disabled).toBe(true);
    await act(async () => marks[0].click());
    await act(async () => button("Save infractions", panel).click());
    expect(writes()[0][2]).toEqual({
      tag: "#P1",
      flags: ["left_family"],
      clear_flags: [],
      override_reason: "Saved reason",
      revision: 1,
    });
  });
  it("sends clear intent only for the saved flag staff explicitly switched off", async () => {
    await mount({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ", {
          bonus_review: {
            flags: ["missed_sync", "lingering"],
            override_reason: "",
          },
        }),
      ],
    });
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '.bonus-account-list [aria-label="Review Alpha"]',
        )!
        .click(),
    );
    const panel = document.querySelector(".bonus-review-editor")!;
    await act(async () =>
      panel.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click(),
    );
    await act(async () => button("Save infractions", panel).click());
    expect(writes()[0][2]).toEqual({
      tag: "#P1",
      flags: ["lingering"],
      clear_flags: ["missed_sync"],
      override_reason: "",
      revision: 1,
    });
  });
  it("retains an explicit mark-clear draft after membership verification returns 503", async () => {
    await mount({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ", {
          bonus_review: {
            flags: ["missed_sync", "lingering"],
            override_reason: "Saved reason",
          },
        }),
      ],
    });
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '.bonus-account-list [aria-label="Review Alpha"]',
        )!
        .click(),
    );
    const panel = document.querySelector(".bonus-review-editor")!;
    await act(async () =>
      panel.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click(),
    );
    api.mockRejectedValueOnce(
      new ApiError(
        "FWA return membership could not be checked. Try again.",
        503,
      ),
    );
    await act(async () => button("Save infractions", panel).click());
    expect(document.querySelector(".bonus-review-editor")).toBe(panel);
    expect(panel.textContent).toContain(
      "FWA return membership could not be checked. Try again.",
    );
    expect(
      panel.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked,
    ).toBe(false);
    expect(panel.querySelector<HTMLTextAreaElement>("textarea")!.value).toBe(
      "Saved reason",
    );
    expect(writes()).toHaveLength(1);
    expect(writes()[0][2]).toEqual({
      tag: "#P1",
      flags: ["lingering"],
      clear_flags: ["missed_sync"],
      override_reason: "Saved reason",
      revision: 1,
    });
    expect(button("Save infractions", panel).disabled).toBe(false);
  });
  it("after the draw is saved the panel opens read only", async () => {
    await mount(
      { ...base, draws: [savedDraw()] },
      "pool=lazy&clan=%238QQ&step=results",
    );
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>(
          '.bonus-account-list [aria-label="Review Charlie"]',
        )!
        .click(),
    );
    const panel = document.querySelector(".bonus-review-editor")!;
    expect(panel.textContent).toContain("Draw saved · read only");
    expect(button("Save infractions", panel)).toBeUndefined();
    expect(panel.querySelector("fieldset")!.disabled).toBe(true);
    expect(writes()).toHaveLength(0);
  });
});

describe("Bonus hosting clan dropdown", () => {
  it("lists each clan with its state from the status read", async () => {
    await mount();
    expect(optionTexts()).toEqual([
      "Lazy One · 5 of 8 meet · Draft",
      // A saved draw replaces the meet count.
      "Lazy Two · Draw saved",
    ]);
    expect(clanSelect().options[0].textContent).toBe("All clans");
    expect(isSelected(0)).toBe(true);
    // The option text carries the state; no second line repeats it.
    expect(host.querySelector(".bonus-clan-line")).toBeNull();
    expect(host.textContent).not.toContain("Find a clan");
    expect(host.querySelector(".bonus-clan-card")).toBeNull();
    expect(
      host.querySelector(
        '[role="menuitem"], .bonus-controls .roster-menu-trigger',
      ),
    ).toBeNull();
  });
  it("select with the unsaved-change guard and never write", async () => {
    await mount();
    await pickIndex(0);
    expect(document.querySelector(".confirm-dialog")).toBeNull();
    expect(urlState).not.toHaveBeenCalled();
    await typeCount("4");
    await pickIndex(1);
    expect(document.querySelector(".confirm-dialog")).not.toBeNull();
    await act(async () =>
      button("Cancel", document.querySelector(".confirm-dialog")!).click(),
    );
    expect(isSelected(0)).toBe(true);
    expect(
      host.querySelector<HTMLInputElement>(".bonus-inline-count input")!.value,
    ).toBe("4");
    await pickIndex(1);
    await act(async () =>
      button(
        "Discard bonus edits",
        document.querySelector(".confirm-dialog")!,
      ).click(),
    );
    expect(isSelected(1)).toBe(true);
    // The marker is pushed; the page data then names the step in place.
    expect(urlState.mock.calls[0]).toEqual([
      "pool=lazy&clan=%238QQ&open=steps",
      true,
    ]);
    expect(urlState).toHaveBeenLastCalledWith(
      "pool=lazy&clan=%238QQ&step=rules",
      false,
    );
    expect(openPanel()).toBe("rules");
    expect(writes()).toHaveLength(0);
  });
  it("restores the clan from the URL", async () => {
    await mount(base, "pool=lazy&clan=%238QQ&step=draw");
    expect(isSelected(1)).toBe(true);
  });
  it("without a status read, a card pushes the steps marker and the page data replaces it with the step", async () => {
    const data = { ...base, draws: [savedDraw()] };
    // The status read never answers, as on a first open that is still waiting.
    api
      .mockReset()
      .mockImplementation((route: string) =>
        route.endsWith("/bonus-status")
          ? new Promise(() => {})
          : Promise.resolve(data),
      );
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () =>
      root.render(
        <BonusWorkspace
          seasonId="1"
          seasons={[
            { id: 1, label: "November", status: "draft", signup_open: true },
          ]}
          onSeasonChange={() => {}}
          urlState="pool=lazy"
          onUrlState={urlState}
          onResults={results}
        />,
      ),
    );
    await pickIndex(1);
    expect(urlState.mock.calls[0]).toEqual([
      expect.stringContaining("open=steps"),
      true,
    ]);
    expect(urlState.mock.calls.at(-1)).toEqual([
      "pool=lazy&clan=%238QQ&step=approve",
      false,
    ]);
    expect(openPanel()).toBe("approve");
    expect(
      urlState.mock.calls.filter(([query]) => /open=/.test(query)),
    ).toHaveLength(1);
  });
  it("with the status read loaded, a card pushes the steps marker and the page data picks the step", async () => {
    // Status says Results is partial; the page counts a saved reason as checked.
    const lazyStatus = {
      ...status,
      pools: {
        ...status.pools,
        lazy: [
          { ...status.pools.lazy[0], results_state: "partial" },
          status.pools.lazy[1],
        ],
      },
    };
    const data = {
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ"),
        account("#P2", "Bravo", "#2YQ", {
          attacks: null,
          stars: null,
          source_complete: false,
          bonus_review: {
            flags: [],
            override_reason: "Played, Clash was down",
          },
        }),
        account("#P3", "Charlie", "#8QQ"),
      ],
    };
    api
      .mockReset()
      .mockImplementation((route: string) =>
        Promise.resolve(route.endsWith("/bonus-status") ? lazyStatus : data),
      );
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () =>
      root.render(
        <BonusWorkspace
          seasonId="1"
          seasons={[
            { id: 1, label: "November", status: "draft", signup_open: true },
          ]}
          onSeasonChange={() => {}}
          urlState="pool=lazy&clan=%238QQ&step=draw"
          onUrlState={urlState}
          onResults={results}
        />,
      ),
    );
    await pickIndex(0);
    expect(urlState.mock.calls[0]).toEqual([
      expect.stringContaining("open=steps"),
      true,
    ]);
    expect(urlState.mock.calls[0][0]).not.toContain("step=");
    expect(urlState.mock.calls.at(-1)).toEqual([
      "pool=lazy&clan=%232YQ&step=rules",
      false,
    ]);
    expect(openPanel()).toBe("rules");
  });
  it("an address with the steps marker is replaced by the step and never keeps the marker", async () => {
    await mount(
      { ...base, draws: [savedDraw()] },
      "pool=lazy&clan=%238QQ&open=steps",
    );
    expect(urlState).toHaveBeenCalledTimes(1);
    expect(urlState).toHaveBeenLastCalledWith(
      "pool=lazy&clan=%238QQ&step=approve",
      false,
    );
    expect(openPanel()).toBe("approve");
  });
  it("an old address without the marker or a step still opens and writes nothing to the history", async () => {
    await mount(base, "pool=lazy&clan=%232YQ");
    expect(isSelected(0)).toBe(true);
    expect(urlState).not.toHaveBeenCalled();
  });
});

describe("Step blockers", () => {
  const ready: BonusReviewGuard = {
    canManage: true,
    archived: false,
    policyDirty: false,
    reviewDirty: false,
    candidateOpen: false,
    countReady: true,
    needsMinimum: false,
    resultsMissing: false,
    uncheckedCount: 0,
    canReviewUnchecked: true,
    cycleMissing: false,
    hostInactive: false,
  };
  const everyLine = (guard: BonusReviewGuard) =>
    Object.values(bonusStepBlockers(guard)).flat();
  it("has one line for every disabled condition and none when ready", () => {
    expect(everyLine(ready)).toEqual([]);
    const lines: Record<string, string> = {};
    const blocking: Record<string, boolean> = {};
    for (const key of Object.keys(ready).filter(
      (item) => item !== "canReviewUnchecked",
    ) as (keyof BonusReviewGuard)[]) {
      const value =
        key === "canManage" || key === "countReady"
          ? false
          : key === "uncheckedCount"
            ? 3
            : true;
      const all = everyLine({ ...ready, [key]: value });
      // The same condition may guard Rules and Draw; it is one blocker.
      const unique = new Map<string, BonusBlockerLine>(
        all.map((line) => [line.id, line]),
      );
      expect(unique.size, key).toBe(1);
      lines[key] = all[0].text;
      blocking[key] = reviewBlocked(all);
    }
    // Only today's disabled conditions block; the others inform.
    expect(blocking).toEqual({
      canManage: true,
      archived: true,
      policyDirty: true,
      reviewDirty: true,
      candidateOpen: true,
      countReady: true,
      needsMinimum: true,
      resultsMissing: false,
      uncheckedCount: false,
      cycleMissing: false,
      hostInactive: false,
    });
    expect(lines).toEqual({
      canManage: "Bonus access needed",
      archived: "Archived season · read only",
      policyDirty: "Save the minimum",
      reviewDirty: "Save the open review",
      candidateOpen: "Save the open review",
      countReady: "Enter the bonus count",
      needsMinimum: "Set the Main minimum",
      resultsMissing: "Results not captured",
      uncheckedCount: "3 not checked · Review",
      cycleMissing: "CWL month not set",
      hostInactive: "Hosting clan is not an active Lazy clan this season",
    });
  });
  it("puts each blocker on the step that fixes it", () => {
    const steps = (patch: Partial<BonusReviewGuard>) =>
      Object.fromEntries(
        Object.entries(bonusStepBlockers({ ...ready, ...patch }))
          .filter(([, items]) => items.length)
          .map(([step, items]) => [step, items.map((item) => item.id)]),
      );
    expect(steps({ countReady: false })).toEqual({ rules: ["count"] });
    expect(steps({ uncheckedCount: 2 })).toEqual({ results: ["partial"] });
    expect(steps({ uncheckedCount: 2, resultsMissing: true })).toEqual({
      results: ["results"],
    });
    expect(steps({ policyDirty: true, needsMinimum: true })).toEqual({
      rules: ["minimum-dirty"],
      draw: ["minimum-dirty"],
    });
    expect(steps({ archived: true })).toEqual({
      rules: ["archived"],
      draw: ["archived"],
      approve: ["archived"],
      announce: ["archived"],
    });
  });
  it("shows the count blocker once, beside the count, and clears it with a typed count", async () => {
    await mount();
    expect(openPanel()).toBe("rules");
    expect(blockerText()).toEqual(["Enter the bonus count"]);
    const stats = host.querySelector(".bonus-stats")!;
    expect(stats.querySelector(".bonus-inline-count")).not.toBeNull();
    // The count blocker follows the count box; the bar says the same.
    expect(
      stats.compareDocumentPosition(host.querySelector(".bonus-blockers")!) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      host.querySelector(".bonus-step.is-blocked .bonus-step-reason")
        ?.textContent,
    ).toBe("Enter the bonus count");
    expect(
      (host.textContent || "").split("Enter the bonus count").length - 1,
    ).toBe(2);
    await typeCount("51");
    expect(blockerText()).toEqual(["Enter the bonus count"]);
    // A typed count counts: the bar and the panel agree at once.
    await typeCount("5");
    expect(blockerText()).toEqual([]);
    expect(host.querySelector(".bonus-step.is-blocked")).toBeNull();
    expect(stepLink("rules").textContent).toContain("Done");
    expect(writes()).toHaveLength(0);
    expect(previews()).toHaveLength(0);
  });
  it("shows Results and open-review blockers once, each with its fix", async () => {
    await mount({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ", {
          attacks: null,
          source_complete: false,
        }),
        account("#P2", "Bravo", "#2YQ", {
          attacks: null,
          source_complete: false,
        }),
      ],
    });
    expect(openPanel()).toBe("results");
    expect(blockerText()).toEqual(["Results not captured · Check Clash now"]);
    expect(
      (host.textContent || "").split("Results not captured").length - 1,
    ).toBe(2);
    await act(async () => stepLink("rules").click());
    // Odds come from the FWA Rep list: no Discord line.
    expect(blockerText()).toEqual(["Enter the bonus count"]);
    await typeCount("5");
    expect(blockerText()).toEqual([]);
    expect(writes()).toHaveLength(0);
    await act(async () => button("Add player by tag").click());
    expect(blockerText()).toContain("Save the open review");
  });
  it("shows Set the Main minimum on Main and previews a typed minimum", async () => {
    await mount(
      {
        ...base,
        policies: { main: null, lazy: null },
        accounts: [account("#P9", "Main player", "#2YQ", { pool: "main" })],
        allowances: { "#2YQ": allowance },
      },
      "pool=main&clan=%232YQ",
    );
    expect(openPanel()).toBe("rules");
    expect(blockerText()).toEqual(["Set the Main minimum"]);
    // The player list shows before any draw, with no chips and no Review.
    const list = host.querySelector(".bonus-account-list")!;
    expect(list.textContent).toContain("Main player");
    expect(list.querySelector(".roster-ui-status")).toBeNull();
    expect(list.querySelector(".account-card-open")).toBeNull();
    expect(host.querySelector(".bonus-preview-note")).toBeNull();
    const input = host.querySelector<HTMLInputElement>(
      'input[name="minimum-attacks"]',
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, "3");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(host.querySelector(".bonus-preview-note")?.textContent).toBe(
      "Preview · not saved",
    );
    expect(list.querySelector(".roster-ui-status")?.textContent).toBe(
      "Meets rule",
    );
    expect(blockerText()).toEqual(["Save the minimum"]);
    expect(writes()).toHaveLength(0);
    await act(async () => button("Save minimum").click());
    expect(writes()).toEqual([
      [
        "/seasons/1/bonus-raffle/policy",
        "PATCH",
        { pool: "main", minimum: 3, revision: 1 },
      ],
    ]);
  });
  it("shows the inline count field only when the league was not captured", async () => {
    await mount({ ...base, allowances: { "#2YQ": allowance } });
    expect(host.querySelector(".bonus-inline-count")).toBeNull();
    expect(blockerText()).toEqual([]);
    // Results and Rules are done, so the page opens the Draw step.
    expect(openPanel()).toBe("draw");
  });
});

describe("Bonus steps", () => {
  const withAllowance = { ...base, allowances: { "#2YQ": allowance } };
  const stepLabels = () =>
    [...host.querySelectorAll(".bonus-step-done")].map((item) =>
      item.textContent?.replace(/\s+/g, " ").trim(),
    );
  it("opens the first step that is not done and shows done steps as one line", async () => {
    await mount();
    expect(panels()).toHaveLength(1);
    expect(openPanel()).toBe("rules");
    expect(stepLabels()).toEqual(["✓ Results · 2 players, 1 meet ruleChange"]);
  });
  it("restores the open step from the URL, including old step names", async () => {
    await mount(base, "pool=lazy&clan=%232YQ&step=results");
    expect(openPanel()).toBe("results");
    await act(async () => root.unmount());
    host.remove();
    await mount(base, "pool=lazy&clan=%232YQ&step=eligibility");
    expect(openPanel()).toBe("rules");
    expect(host.querySelector('[aria-current="step"]')?.textContent).toContain(
      "Rules & count",
    );
  });
  it("opens a done step again with Change and keeps it in the URL", async () => {
    await mount(base, "pool=lazy&clan=%238QQ");
    api.mockClear();
    expect(openPanel()).toBe("rules");
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>('[aria-label="Change Results"]')!
        .click(),
    );
    expect(openPanel()).toBe("results");
    expect(urlState).toHaveBeenLastCalledWith(
      "pool=lazy&clan=%238QQ&step=results",
      true,
    );
    expect(writes()).toHaveLength(0);
  });
  it("hides Draw, Approve and Announce actions until the earlier steps are done", async () => {
    await mount(base, "pool=lazy&clan=%232YQ&step=draw");
    expect(openPanel()).toBe("draw");
    expect(host.textContent).toContain("Finish Rules & count first.");
    expect(button("Draw and save winners")).toBeUndefined();
    expect(button("Save all winners")).toBeUndefined();
    expect(previews()).toHaveLength(0);
    for (const [id, text, action] of [
      ["approve", "Finish Rules & count first.", "Approve winners"],
      ["announce", "Finish Rules & count first.", "Send announcement"],
    ] as const) {
      await act(async () => stepLink(id).click());
      expect(openPanel()).toBe(id);
      expect(host.textContent).toContain(text);
      expect(button(action)).toBeUndefined();
    }
    expect(writes()).toHaveLength(0);
  });
  it("loads the draw preview once when Draw opens, with no Review eligibility button", async () => {
    await mount(withAllowance, "pool=lazy&clan=%232YQ&step=draw");
    expect(previews()).toHaveLength(1);
    expect(previews()[0]).toEqual([
      "/seasons/1/bonus-raffle/preview",
      "POST",
      { pool: "lazy", clan_tag: "#2YQ", slots: null },
    ]);
    expect(host.textContent).not.toContain("Review eligibility");
    expect(button("Draw and save winners")).toBeUndefined();
    // One eligible account fills the 5 open slots, so the button says so.
    expect(button("Save all winners")).toBeDefined();
    expect(host.textContent).toContain("1 eligible");
    expect(writes()).toHaveLength(0);
  });
  it("clears the preview when the count changes and loads it again for the new count", async () => {
    await mount(withAllowance, "pool=lazy&clan=%232YQ&step=draw");
    expect(previews()).toHaveLength(1);
    await act(async () => stepLink("rules").click());
    await act(async () =>
      host
        .querySelector<HTMLInputElement>('input[name="manual-count"]')!
        .click(),
    );
    expect(host.querySelector(".bonus-preview")).toBeNull();
    const field = host.querySelector<HTMLInputElement>(
      '.bonus-count-field input[name="bonus-count"]',
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(field, "4");
      field.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => stepLink("draw").click());
    expect(previews()).toHaveLength(2);
    expect(previews()[1][2]).toEqual({
      pool: "lazy",
      clan_tag: "#2YQ",
      slots: 4,
    });
    expect(writes()).toHaveLength(0);
  });
  it("saves winners only from the button, then moves to Approve", async () => {
    await mount(withAllowance, "pool=lazy&clan=%232YQ&step=draw");
    const saved = savedDraw({ clan_tag: "#2YQ" });
    api.mockImplementation((route: string, method?: string) =>
      Promise.resolve(
        route.endsWith("/bonus-status")
          ? status
          : method === "POST" && route.endsWith("/draw")
            ? { ...withAllowance, draws: [{ ...saved, clan_tag: "#2YQ" }] }
            : previewData,
      ),
    );
    await act(async () => button("Save all winners").click());
    expect(writes()).toHaveLength(1);
    expect(writes()[0][0]).toBe("/seasons/1/bonus-raffle/draw");
    expect(openPanel()).toBe("approve");
    // The replaced entry always carries the step, so Forward restores the steps view.
    expect(urlState).toHaveBeenLastCalledWith(
      "pool=lazy&clan=%232YQ&step=approve",
      false,
    );
    expect(button("Approve winners")).toBeDefined();
  });
  it("shows Approve, Cancel this draw and the Announce step for a saved draw", async () => {
    await mount({ ...base, draws: [savedDraw()] }, "pool=lazy&clan=%238QQ");
    expect(openPanel()).toBe("approve");
    expect(button("Approve winners")).toBeDefined();
    expect(host.textContent).toContain("Cancel this draw");
    expect(stepLabels().join("|")).toContain("Draw · 1 winner saved");
    expect(stepLabels().join("|")).not.toContain("1 winners");
    await act(async () => stepLink("announce").click());
    expect(host.textContent).toContain("Finish Approve first.");
    expect(writes()).toHaveLength(0);
    await act(async () => root.unmount());
    host.remove();
    await mount(
      { ...base, draws: [savedDraw({ approved_at: "2026-11-11T11:00:00Z" })] },
      "pool=lazy&clan=%238QQ",
    );
    expect(openPanel()).toBe("announce");
    expect(host.textContent).toContain("Give the medals in Clash.");
    expect(button("Send announcement")).toBeDefined();
  });
  it("counts Not checked players: a partial list is red, a staff reason makes Results done", async () => {
    const half = (patch = {}) => ({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ"),
        account("#P2", "Bravo", "#2YQ", {
          attacks: null,
          stars: null,
          source_complete: false,
          ...patch,
        }),
      ],
    });
    await mount(half());
    expect(openPanel()).toBe("results");
    expect(blockerText()).toEqual(["1 not checked · Review"]);
    expect(
      host.querySelector(".bonus-step.is-blocked .bonus-step-reason")
        ?.textContent,
    ).toBe("1 not checked · Review");
    expect(host.querySelector(".bonus-blockers li")!.classList).toContain(
      "is-alert",
    );
    // Review opens the first player who needs it.
    await act(async () =>
      button("Review", host.querySelector(".bonus-blockers")!).click(),
    );
    expect(
      document.querySelector(".bonus-review-editor")?.textContent,
    ).toContain("Bravo");
    await act(async () => root.unmount());
    host.remove();
    await mount(
      half({
        bonus_review: { flags: [], override_reason: "Played, Clash was down" },
      }),
    );
    expect(
      host.querySelector('.bonus-step[data-step="results"].is-blocked'),
    ).toBeNull();
    expect(openPanel()).toBe("rules");
    expect(stepLink("results").textContent).toContain("Done");
  });
  it("keeps removed names out of the page", async () => {
    await mount(
      { ...base, allowances: { "#2YQ": allowance } },
      "pool=lazy&clan=%232YQ&step=rules",
    );
    expect(openPanel()).toBe("rules");
    const text = host.textContent || "";
    for (const removed of [
      "Meets rules now",
      "Qualifying",
      "Verified eligible",
      "Refresh attacks from Clash",
      "Refresh list",
      "Candidate review",
      "Review eligibility",
    ])
      expect(text, removed).not.toContain(removed);
    expect(text).toContain("meet rule");
    expect(
      host.querySelector(".bonus-candidates-heading h3")?.textContent,
    ).toBe("Players");
  });
  it("labels the phone step toggle and search placeholders", async () => {
    await mount();
    const toggle = host.querySelector(".bonus-step-compact")!;
    expect(
      document.getElementById(toggle.getAttribute("aria-controls")!),
    ).not.toBeNull();
    expect(
      host.querySelector<HTMLInputElement>('input[name="account-search"]')!
        .placeholder,
    ).toBe("Name or #TAG…");
    expect(host.querySelector(".bonus-account-search")?.textContent).toContain(
      "Find a player",
    );
    expect(host.querySelector(".bonus-field-hint")?.textContent).toBe(
      "Number in Clash · 1–50",
    );
  });
});

describe("clan notice", () => {
  it("shows a clan-wide reason once and keeps rows to player reasons", async () => {
    await mount({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ", { exclusion: INACTIVE }),
        account("#P2", "Bravo", "#2YQ", {
          attacks: 3,
          stars: 7,
          exclusion: INACTIVE,
        }),
      ],
    });
    const text = host.textContent || "";
    expect(
      text.split("Hosting clan is not an active Lazy clan this season"),
    ).toHaveLength(2);
    expect(text).not.toContain(INACTIVE);
    const rows = [...host.querySelectorAll(".bonus-account-list li")];
    expect(
      rows.map((row) => row.querySelector(".roster-ui-status")?.textContent),
    ).toEqual(["Meets rule", "Below rule"]);
  });
  it("rows show short player reasons next to the chip", async () => {
    await mount();
    const bravo = [...host.querySelectorAll(".bonus-account-list li")].find(
      (row) => row.textContent?.includes("Bravo"),
    )!;
    expect(bravo.querySelector(".roster-ui-status")?.textContent).toBe(
      "Below rule",
    );
    expect(bravo.querySelector(".bonus-account-reason")?.textContent).toBe(
      "Missed sync",
    );
  });
});

it("the step bar opens Results in the page with the pool and clan", async () => {
  await mount();
  const link = host.querySelector<HTMLAnchorElement>(".bonus-step-list a")!;
  expect(link.getAttribute("href")).toBe(
    "/cwl/results?season=1&pool=lazy&clan=%232YQ&step=results",
  );
  await act(async () => link.click());
  // Results is step 1 of this page; the other page is not opened.
  expect(results).not.toHaveBeenCalled();
  expect(urlState).toHaveBeenLastCalledWith(
    "pool=lazy&clan=%232YQ&step=results",
    true,
  );
  expect(openPanel()).toBe("results");
});

describe("phone layout", () => {
  const trigger = () =>
    host.querySelector<HTMLButtonElement>(
      ".bonus-context .roster-action-trigger",
    )!;
  // Label → disabled for each item of the open ⋯ menu, then closes it.
  const menuItems = async () => {
    await act(async () => trigger().click());
    const items = Object.fromEntries(
      [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].map(
        (item) => [
          item.textContent?.trim(),
          item.getAttribute("aria-disabled") === "true",
        ],
      ),
    );
    await act(async () => trigger().click());
    return {
      ...items,
      Refresh: host.querySelector<HTMLButtonElement>(
        '.cwl-page-header [aria-label="Refresh"]',
      )!.disabled,
    };
  };
  const select = async (label: string) => {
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
    await act(async () => trigger().click());
    const item = [
      ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
    ].find((node) => node.textContent?.trim() === label)!;
    await act(async () => {
      item.dispatchEvent(
        new MouseEvent("mousedown", { bubbles: true, button: 0 }),
      );
      item.dispatchEvent(
        new MouseEvent("mouseup", { bubbles: true, button: 0 }),
      );
      item.click();
    });
  };
  const type = async (input: HTMLInputElement, value: string) =>
    act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  const never = () => new Promise(() => {});
  const reads = () =>
    api.mock.calls.filter((call) => call[0] === "/seasons/1/bonus-raffle")
      .length;
  it("the header owns read Refresh while the month menu keeps Check Clash now", async () => {
    await mount();
    expect(host.querySelector(".bonus-context p")?.textContent).toBe(
      "November 2026 · Clash not checked yet",
    );
    expect(host.querySelector(".bonus-controls")).toBeNull();
    expect(button("Check Clash now", host)).toBeUndefined();
    expect(await menuItems()).toEqual({
      Refresh: false,
      "Check Clash now": false,
      Settings: false,
    });
    expect(writes()).toHaveLength(0);
  });
  // Each of the nine existing conditions; Refresh itself waits only on work.
  it.each([
    [
      "no bonus access",
      async () => {
        permission.value = false;
        await mount();
      },
    ],
    ["archived season", () => mount({ ...base, season_status: "archived" })],
    ["no CWL month", () => mount({ ...base, cycle: null })],
    [
      "open candidate editor",
      async () => {
        await mount();
        await act(async () => button("Add player by tag").click());
      },
    ],
    [
      "player lookup running",
      async () => {
        await mount();
        await act(async () => button("Add player by tag").click());
        await type(
          host.querySelector<HTMLInputElement>('input[name="player-tag"]')!,
          "#P9",
        );
        api.mockImplementation(never);
        await act(async () => button("Find player").click());
      },
    ],
    [
      "request running",
      async () => {
        await mount();
        api.mockImplementation(never);
        await select("Check Clash now");
      },
    ],
    [
      "unsaved Main minimum",
      async () => {
        await mount(
          {
            ...base,
            accounts: [account("#P9", "Main player", "#2YQ", { pool: "main" })],
          },
          "pool=main&clan=%232YQ",
        );
        await type(
          host.querySelector<HTMLInputElement>(
            'input[name="minimum-attacks"]',
          )!,
          "4",
        );
      },
    ],
    [
      "unsaved account review",
      async () => {
        Element.prototype.scrollIntoView ||= () => {};
        await mount();
        await act(async () =>
          host
            .querySelector<HTMLButtonElement>('[aria-label="Review Alpha"]')!
            .click(),
        );
        await act(async () =>
          document
            .querySelector<HTMLInputElement>(
              '.bonus-review-editor input[type="checkbox"]',
            )!
            .click(),
        );
      },
    ],
  ] as const)("%s disables Check Clash now", async (name, setup) => {
    await setup();
    expect(await menuItems()).toEqual({
      Refresh: name === "player lookup running" || name === "request running",
      "Check Clash now": true,
      Settings: name === "player lookup running" || name === "request running",
    });
  });
  it("a player lookup still running after the editor closes disables Check Clash now", async () => {
    await mount();
    await act(async () => button("Add player by tag").click());
    await type(
      host.querySelector<HTMLInputElement>('input[name="player-tag"]')!,
      "#P9",
    );
    api.mockImplementation(never);
    await act(async () => button("Find player").click());
    // The toggle closes the editor; the lookup keeps running.
    await act(async () => button("Add player by tag").click());
    expect(host.querySelector(".bonus-add-candidate")).toBeNull();
    expect(await menuItems()).toEqual({
      Refresh: true,
      "Check Clash now": true,
      Settings: true,
    });
  });
  it("Check Clash now posts the existing check", async () => {
    await mount();
    await select("Check Clash now");
    expect(writes()).toEqual([
      ["/seasons/1/bonus-raffle/refresh-results", "POST", {}],
    ]);
  });
  it("Refresh rereads once, behind the unsaved-change guard", async () => {
    await mount();
    const before = reads();
    await select("Refresh");
    expect(reads()).toBe(before + 1);
    await typeCount("4");
    await select("Refresh");
    const dialog = document.querySelector(".confirm-dialog")!;
    expect(dialog).not.toBeNull();
    await act(async () => button("Cancel", dialog).click());
    expect(reads()).toBe(before + 1);
    expect(
      host.querySelector<HTMLInputElement>(".bonus-inline-count input")!.value,
    ).toBe("4");
    await select("Refresh");
    await act(async () =>
      button(
        "Discard bonus edits",
        document.querySelector(".confirm-dialog")!,
      ).click(),
    );
    expect(reads()).toBe(before + 2);
    expect(writes()).toHaveLength(0);
  });
  it("orders Rules & count: notice, stats, count line, rules, source, players, add", async () => {
    await mount({
      ...base,
      accounts: [
        account("#P1", "Alpha", "#2YQ", {
          representative_status: "listed",
        }),
      ],
    });
    const flow = host.querySelector(".bonus-step-panel")!;
    expect(flow.getAttribute("data-step-panel")).toBe("rules");
    const summary = (text: string) =>
      [...host.querySelectorAll("summary")].find(
        (item) => item.textContent === text,
      )!;
    // FWA Rep odds need no Discord check, so the count line is the only line.
    expect(flow.querySelectorAll(".bonus-blockers")).toHaveLength(1);
    const sequence = [
      flow.querySelector(".bonus-stats")!,
      flow.querySelector(".bonus-blockers")!,
      flow.querySelector(".bonus-rules-line")!,
      flow.querySelector(".bonus-candidates-heading h3")!,
      flow.querySelector(".bonus-account-list")!,
      button("Add player by tag", flow),
      summary("Bonus count and source"),
    ];
    expect(sequence.every(Boolean)).toBe(true);
    for (let index = 1; index < sequence.length; index += 1)
      expect(
        sequence[index - 1].compareDocumentPosition(sequence[index]) &
          Node.DOCUMENT_POSITION_FOLLOWING,
        String(index),
      ).toBeTruthy();
    expect(host.textContent).not.toContain("Discord roles unavailable");
    expect(flow.querySelector(".bonus-rules-line")?.textContent).toContain(
      "4+ attacks, or 3 attacks and 8+ stars",
    );
    // Draw odds moved to the Settings sheet; no disclosure is left on the page.
    expect(summary("FWA Rep odds settings")).toBeUndefined();
    expect(summary("Capture settings")).toBeUndefined();
    expect(summary("Saved bonus history")).toBeUndefined();
  });
});

describe("Results & bonuses page: clan steps half", () => {
  const poolTab = (label: string) =>
    [...host.querySelectorAll<HTMLButtonElement>(".cwl-pool-tabs button")].find(
      (tab) => tab.textContent?.trim() === label,
    )!;
  const renderBonusOnly = async (state: string, data: object = base) => {
    api
      .mockReset()
      .mockImplementation((route: string) =>
        Promise.resolve(
          route.endsWith("/bonus-status")
            ? status
            : route === "/announcement-roles"
              ? { roles: [] }
              : data,
        ),
      );
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () =>
      root.render(
        <BonusWorkspace
          seasonId="1"
          seasons={[
            { id: 1, label: "November", status: "draft", signup_open: true },
          ]}
          onSeasonChange={() => {}}
          urlState={state}
          onUrlState={urlState}
        />,
      ),
    );
  };
  it("shows the dropdown only when no clan is selected", async () => {
    await mount(base, "pool=lazy");
    expect(openPanel()).toBeUndefined();
    expect(host.querySelector(".bonus-step-bar")).toBeNull();
    expect(host.querySelector(".bonus-account-list")).toBeNull();
    expect(optionTexts()).toEqual([
      "Lazy One · 5 of 8 meet · Draft",
      "Lazy Two · Draw saved",
    ]);
    expect(clanSelect().value).toBe("all");
    expect(host.querySelector(".bonus-clan-line")?.textContent).toBe(
      "Select a clan to open its bonus steps.",
    );
  });
  it("names the page Results & bonuses and leaves no settings or history disclosure", async () => {
    await mount();
    expect(host.querySelector("h1")?.textContent).toBe("Results & bonuses");
    expect(host.querySelector("details summary")?.textContent).not.toMatch(
      /FWA Rep odds|Saved bonus history|Capture settings/,
    );
    const text = host.textContent || "";
    for (const removed of [
      "FWA Rep odds settings",
      "Saved bonus history",
      "Saved results history",
      "Capture settings",
    ])
      expect(text).not.toContain(removed);
    expect(
      [...host.querySelectorAll("details")].filter((node) =>
        /history|odds|capture/i.test(node.textContent || ""),
      ),
    ).toHaveLength(0);
  });
  it("All clans goes to the player list through the unsaved-change guard", async () => {
    await mount();
    await typeCount("4");
    await pickClan("all");
    expect(results).not.toHaveBeenCalled();
    await act(async () =>
      button("Cancel", document.querySelector(".confirm-dialog")!).click(),
    );
    expect(results).not.toHaveBeenCalled();
    expect(
      host.querySelector<HTMLInputElement>(".bonus-inline-count input")!.value,
    ).toBe("4");
    await pickClan("all");
    await act(async () =>
      button(
        "Discard bonus edits",
        document.querySelector(".confirm-dialog")!,
      ).click(),
    );
    expect(results).toHaveBeenCalledExactlyOnceWith("pool=lazy");
    expect(writes()).toHaveLength(0);
  });
  it("without Results access All clans clears the clan and shows the dropdown only", async () => {
    await renderBonusOnly("pool=lazy&clan=%232YQ&step=rules");
    expect(openPanel()).toBe("rules");
    await pickClan("all");
    expect(urlState).toHaveBeenLastCalledWith("pool=lazy", true);
    expect(openPanel()).toBeUndefined();
    expect(host.querySelector(".bonus-step-bar")).toBeNull();
    expect(cards()).toHaveLength(2);
    expect(writes()).toHaveLength(0);
  });
  it("changing the pool asks first when the page has an unsaved count", async () => {
    await mount();
    await typeCount("4");
    await act(async () => poolTab("Main").click());
    const dialog = document.querySelector(".confirm-dialog")!;
    expect(dialog).not.toBeNull();
    await act(async () => button("Cancel", dialog).click());
    expect(poolTab("Lazy").getAttribute("aria-pressed")).toBe("true");
    expect(urlState).not.toHaveBeenCalled();
    expect(writes()).toHaveLength(0);
  });
  it("changing the step keeps the typed count in place", async () => {
    await mount();
    await typeCount("4");
    await act(async () => stepLink("results").click());
    expect(openPanel()).toBe("results");
    await act(async () => stepLink("rules").click());
    expect(
      host.querySelector<HTMLInputElement>(".bonus-inline-count input")!.value,
    ).toBe("4");
    expect(writes()).toHaveLength(0);
  });
  it("CWL month not set: the Results blocker opens Settings, with no write", async () => {
    await mount({ ...base, cycle: null }, "pool=lazy&clan=%232YQ&step=results");
    const open = host.querySelector<HTMLButtonElement>(
      ".bonus-blockers .bonus-inline-action",
    )!;
    expect(open.textContent).toBe("Open Settings");
    await act(async () => open.click());
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(document.querySelector("dialog.results-settings")).not.toBeNull();
    expect(
      [...document.querySelectorAll(".results-settings-title")].map(
        (node) => node.textContent,
      ),
    ).toEqual(["CWL capture", "Sit-out after a win", "FWA Rep accounts"]);
    expect(writes()).toHaveLength(0);
  });
  it("without Results access the month blocker is plain text and Settings holds the odds only", async () => {
    await renderBonusOnly("pool=lazy&clan=%232YQ&step=results", {
      ...base,
      cycle: null,
    });
    expect(
      host.querySelector(".bonus-blockers .bonus-inline-action"),
    ).toBeNull();
  });
});

describe("Results & bonuses page: rework round", () => {
  const seasons = [
    { id: 1, label: "November", status: "draft", signup_open: true },
  ];
  const view = (state: string, withResults: boolean) => (
    <BonusWorkspace
      seasonId="1"
      seasons={seasons}
      onSeasonChange={() => {}}
      urlState={state}
      onUrlState={urlState}
      onResults={withResults ? results : undefined}
    />
  );
  const render = async (
    state: string,
    impl: (route: string, method?: string) => Promise<object>,
    withResults = false,
  ) => {
    api.mockReset().mockImplementation(impl);
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () => root.render(view(state, withResults)));
  };
  const reply =
    (data: object, preview: () => Promise<object> = async () => previewData) =>
    (route: string) =>
      route.endsWith("/bonus-status")
        ? Promise.resolve(status)
        : route.endsWith("/preview")
          ? preview()
          : route === "/announcement-channels"
            ? Promise.resolve({ channels: [] })
            : Promise.resolve(data);
  const count = (text: string, part: string) => text.split(part).length - 1;

  it("Back to an address with no clan clears the clan and shows the dropdown only", async () => {
    await render("pool=lazy&clan=%232YQ&step=rules", reply(base));
    expect(openPanel()).toBe("rules");
    await act(async () => root.render(view("pool=lazy", false)));
    expect(openPanel()).toBeUndefined();
    expect(host.querySelector(".bonus-step-bar")).toBeNull();
    expect(host.querySelector(".bonus-account-list")).toBeNull();
    expect(cards()).toHaveLength(2);
    expect(clanSelect().value).toBe("all");
    expect(writes()).toHaveLength(0);
  });
  it("drops a preview that arrives after the clan changed", async () => {
    let release!: (value: object) => void;
    const held = new Promise<object>((resolve) => (release = resolve));
    const charlie = {
      ...previewData,
      clan_tag: "#8QQ",
      clan_name: "Lazy Two",
      eligible: [account("#P3", "Charlie", "#8QQ")],
    };
    let calls = 0;
    await render(
      "pool=lazy&clan=%232YQ&step=draw",
      reply(
        {
          ...base,
          allowances: { "#2YQ": allowance, "#8QQ": allowance },
        },
        // The first preview is still loading when the clan changes.
        () => (++calls === 1 ? held : Promise.resolve(charlie)),
      ),
    );
    expect(previews()).toHaveLength(1);
    // Back to another clan's Draw step while the first preview is loading.
    await act(async () =>
      root.render(view("pool=lazy&clan=%238QQ&step=draw", false)),
    );
    await act(async () => release(previewData));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    // Only the clan on screen has a preview; the late one for Lazy One is dropped.
    expect(
      previews().map((call) => (call[2] as { clan_tag: string }).clan_tag),
    ).toEqual(["#2YQ", "#8QQ"]);
    expect(host.textContent).not.toContain("Alpha");
    expect(host.textContent).toContain("Charlie");
    expect(host.querySelector(".working-status")).toBeNull();
    expect(writes()).toHaveLength(0);
  });
  it("shows Archived season and CWL month not set once each", async () => {
    await render(
      "pool=lazy&clan=%232YQ&step=rules",
      reply({ ...base, season_status: "archived" }),
    );
    expect(count(host.textContent || "", "Archived season")).toBe(1);
    await act(async () => root.unmount());
    host.remove();
    await render(
      "pool=lazy&clan=%232YQ&step=results",
      reply({ ...base, cycle: null }),
    );
    expect(count(host.textContent || "", "CWL month not set")).toBe(1);
    expect(host.querySelector(".bonus-context p")?.textContent).toBe(
      "Clash not checked yet",
    );
  });
  it("says once that the medals are given in Clash", async () => {
    await render(
      "pool=lazy&clan=%238QQ&step=announce",
      reply({
        ...base,
        draws: [savedDraw({ approved_at: "2026-11-11T11:00:00Z" })],
      }),
    );
    const text = host.textContent || "";
    expect(count(text, "Give the medals in Clash.")).toBe(1);
    expect(text).toContain("The announcement does not award them.");
    expect(count(text, "does not award")).toBe(1);
    expect(text).not.toContain("Staff must award");
  });
  it("without Results access the page keeps Saved bonus history, read only when opened", async () => {
    await render("pool=lazy&clan=%232YQ&step=rules", reply(base));
    const summary = host.querySelector(".bonus-history summary")!;
    expect(summary.textContent).toContain("Saved bonus history");
    const reads = () =>
      api.mock.calls.filter((call) => call[0] === "/seasons/1/bonus-raffle");
    expect(reads()).toHaveLength(1);
    await act(async () => {
      const details = host.querySelector<HTMLDetailsElement>(".bonus-history")!;
      details.open = true;
      details.dispatchEvent(new Event("toggle", { bubbles: true }));
    });
    expect(reads()).toHaveLength(2);
    expect(writes()).toHaveLength(0);
  });
  it("with Results access the history stays in Exports only", async () => {
    await render("pool=lazy&clan=%232YQ&step=rules", reply(base), true);
    expect(host.querySelector(".bonus-history")).toBeNull();
    expect(host.textContent).not.toContain("Saved bonus history");
  });
});

it.each([2, 3, 0])(
  "wires the selected hosting clan's %i-month setting into Rules & count",
  async (months) => {
    await mount(
      {
        ...base,
        sit_out_settings: [
          { tag: "#2YQ", name: "Lazy One", months },
          { tag: "#8QQ", name: "Lazy Two", months: 6 },
        ],
      },
      "pool=lazy&clan=%232YQ&step=rules",
    );
    expect(host.textContent).toContain(
      months === 0
        ? "No sit-out after a win"
        : `No bonus in the previous ${months} CWL months`,
    );
    expect(host.textContent).not.toContain("previous 6 CWL months");
  },
);

describe("418B approval and recovery", () => {
  const savedPool = (pool: "main" | "lazy") => {
    const winner = account("#P3", "Charlie", "#8QQ", { pool });
    const draw = savedDraw({
      pool,
      snapshot: {
        ...savedDraw().snapshot,
        pool,
        eligible: [winner],
        winners: [winner],
      },
    });
    return { ...base, accounts: [winner], draws: [draw] };
  };
  const approvalCalls = () =>
    writes().filter((call) => String(call[0]).endsWith("/approve"));
  const activeDialog = () =>
    document.querySelector<HTMLDialogElement>(".confirm-dialog[open]");
  const typeField = async (
    field: HTMLInputElement | HTMLTextAreaElement,
    value: string,
  ) => {
    expect(field).not.toBeNull();
    await act(async () => {
      const prototype =
        field instanceof HTMLTextAreaElement
          ? HTMLTextAreaElement.prototype
          : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, "value")!.set!.call(
        field,
        value,
      );
      field.dispatchEvent(new Event("input", { bubbles: true }));
    });
  };
  const approveIfConfirmed = async () => {
    await act(async () => button("Approve winners").click());
    const dialog = activeDialog();
    if (dialog)
      await act(async () => button("Approve winners", dialog).click());
  };

  for (const pool of ["main", "lazy"] as const) {
    for (const dismissal of ["Cancel", "Escape", "Back"] as const) {
      it(`${pool} approval requires confirmation and ${dismissal} sends nothing`, async () => {
        await mount(savedPool(pool), `pool=${pool}&clan=%238QQ&step=approve`);
        api.mockClear();
        await act(async () => button("Approve winners").click());
        expect(approvalCalls()).toHaveLength(0);
        const dialog = activeDialog();
        expect(dialog).not.toBeNull();
        expect(dialog!.textContent).toContain(
          "Approve 1 winner for Lazy Two? You cannot cancel this draw after approval.",
        );
        if (dismissal === "Cancel") {
          await act(async () => button("Cancel", dialog!).click());
        } else if (dismissal === "Escape") {
          // Native Escape dispatches the dialog's cancel event.
          await act(async () =>
            dialog!.dispatchEvent(new Event("cancel", { cancelable: true })),
          );
        } else {
          // Back to the pool address removes the selected clan without remounting.
          await act(async () =>
            root.render(
              <BonusWorkspace
                seasonId="1"
                seasons={[
                  {
                    id: 1,
                    label: "November",
                    status: "draft",
                    signup_open: true,
                  },
                ]}
                onSeasonChange={() => {}}
                urlState={`pool=${pool}`}
                onUrlState={urlState}
                onResults={results}
              />,
            ),
          );
        }
        expect(activeDialog()).toBeNull();
        expect(writes()).toHaveLength(0);
      });
    }
    it(`${pool} duplicate confirmation sends one approval request`, async () => {
      await mount(savedPool(pool), `pool=${pool}&clan=%238QQ&step=approve`);
      api.mockImplementation(() => new Promise(() => {}));
      api.mockClear();
      await act(async () => button("Approve winners").click());
      expect(approvalCalls()).toHaveLength(0);
      const dialog = activeDialog();
      expect(dialog).not.toBeNull();
      const confirm = button("Approve winners", dialog!);
      await act(async () => {
        confirm.click();
        confirm.click();
      });
      expect(approvalCalls()).toEqual([
        ["/seasons/1/bonus-raffle/7/approve", "POST", {}],
      ]);
    });
  }

  it("a saved Main exclusion releases the last incomplete account from Results", async () => {
    const excluded = account("#P1", "Alpha", "#2YQ", {
      pool: "main",
      attacks: null,
      stars: null,
      source_complete: false,
      main_exclusion: {
        reason: "Unavailable for the full season",
        updated_by: "staff",
        updated_at: "2027-01-02T00:00:00Z",
      },
    });
    await mount(
      {
        ...base,
        main_rules_version: 5,
        main_settings: [],
        accounts: [excluded],
        allowances: { "#2YQ": allowance },
      },
      "pool=main&clan=%232YQ",
    );
    expect(blockerText().join(" ")).not.toMatch(
      /not checked|Results not captured/,
    );
    expect(stepLink("results").textContent).toContain("Done");
    expect(openPanel()).toBe("draw");
    expect(writes()).toHaveLength(0);
  });

  for (const action of ["draw", "approve", "cancel"] as const) {
    it(`a ${action} conflict is beside its action with Load latest and no retry`, async () => {
      const data =
        action === "draw"
          ? { ...base, allowances: { "#2YQ": allowance } }
          : savedPool("lazy");
      const clan = action === "draw" ? "%232YQ" : "%238QQ";
      await mount(
        data,
        `pool=lazy&clan=${clan}&step=${action === "draw" ? "draw" : "approve"}`,
      );
      let reads = 0;
      api.mockImplementation((route: string, method?: string) => {
        if (method === "POST" && route.endsWith(`/${action}`))
          return Promise.reject(new ApiError("Saved results changed", 409));
        if (route.endsWith("/bonus-status")) return Promise.resolve(status);
        if (route.endsWith("/preview")) return Promise.resolve(previewData);
        if (route === "/seasons/1/bonus-raffle") reads += 1;
        return Promise.resolve({ ...data, revision: 2 });
      });
      api.mockClear();
      if (action === "cancel") {
        await typeField(
          host.querySelector<HTMLTextAreaElement>(
            'textarea[name="cancel-reason"]',
          )!,
          "Keep this typed cancellation reason",
        );
        await act(async () => button("Confirm cancellation").click());
      } else if (action === "approve") {
        await approveIfConfirmed();
      } else {
        await act(async () => button("Save all winners").click());
      }
      const panel = panels()[0];
      expect(panel.querySelector('[role="alert"]')?.textContent).toContain(
        "Saved results changed",
      );
      const actionWrites = writes().filter((call) =>
        String(call[0]).endsWith(`/${action}`),
      );
      expect(actionWrites).toHaveLength(1);
      const latest = button("Load latest", panel);
      expect(latest).toBeDefined();
      await act(async () => latest.click());
      expect(reads).toBe(1);
      expect(
        writes().filter((call) => String(call[0]).endsWith(`/${action}`)),
      ).toHaveLength(1);
      if (action === "cancel")
        expect(
          host.querySelector<HTMLTextAreaElement>(
            'textarea[name="cancel-reason"]',
          )!.value,
        ).toBe("Keep this typed cancellation reason");
    });
  }

  it("Load latest preserves a typed Main minimum after a policy conflict", async () => {
    const data = {
      ...base,
      accounts: [account("#P9", "Main player", "#2YQ", { pool: "main" })],
      allowances: { "#2YQ": allowance },
    };
    await mount(data, "pool=main&clan=%232YQ&step=rules");
    api.mockImplementation((route: string, method?: string) => {
      if (method === "PATCH" && route.endsWith("/policy"))
        return Promise.reject(new ApiError("Main minimum changed", 409));
      if (route.endsWith("/bonus-status")) return Promise.resolve(status);
      return Promise.resolve({
        ...data,
        revision: 2,
        policies: { main: 5, lazy: null },
      });
    });
    await typeField(
      host.querySelector<HTMLInputElement>('input[name="minimum-attacks"]')!,
      "4",
    );
    await act(async () => button("Save minimum").click());
    expect(writes()).toHaveLength(1);
    expect(button("Load latest")).toBeDefined();
    await act(async () => button("Load latest").click());
    expect(
      host.querySelector<HTMLInputElement>('input[name="minimum-attacks"]')!
        .value,
    ).toBe("4");
    expect(writes()).toHaveLength(1);
  });

  it("Load latest preserves candidate reason and player tag after an addition conflict", async () => {
    await mount(base, "pool=lazy&clan=%232YQ&step=rules");
    api.mockImplementation((route: string, method?: string) => {
      if (route.includes("/staff-signups/player?"))
        return Promise.resolve({
          account: { tag: "#P9", name: "Delta", town_hall: 16 },
        });
      if (method === "POST" && route.endsWith("/manual-candidates"))
        return Promise.reject(new ApiError("Candidate list changed", 409));
      if (route.endsWith("/bonus-status")) return Promise.resolve(status);
      return Promise.resolve({ ...base, revision: 2 });
    });
    await act(async () => button("Add player by tag").click());
    await typeField(
      host.querySelector<HTMLInputElement>('input[name="player-tag"]')!,
      "#P9",
    );
    await typeField(
      host.querySelector<HTMLTextAreaElement>(
        'textarea[name="candidate-reason"]',
      )!,
      "Keep this candidate explanation",
    );
    await act(async () => button("Find player").click());
    await act(async () => button("Add candidate").click());
    expect(writes()).toHaveLength(1);
    const addition =
      host
        .querySelector('textarea[name="candidate-reason"]')!
        .closest(".bonus-add-candidate") ||
      host.querySelector('textarea[name="candidate-reason"]')!.parentElement!
        .parentElement!;
    expect(addition.querySelector('[role="alert"]')?.textContent).toContain(
      "Candidate list changed",
    );
    expect(host.querySelectorAll('[role="alert"]')).toHaveLength(1);
    expect(button("Load latest", addition)).toBeDefined();
    await act(async () => button("Load latest", addition).click());
    expect(
      host.querySelector<HTMLTextAreaElement>(
        'textarea[name="candidate-reason"]',
      )!.value,
    ).toBe("Keep this candidate explanation");
    expect(
      host.querySelector<HTMLInputElement>('input[name="player-tag"]')!.value,
    ).toBe("#P9");
    expect(writes()).toHaveLength(1);
  });

  for (const action of ["draw", "approve", "cancel"] as const) {
    for (const completed of [false, true]) {
      it(`status-0 ${action} reads state once without resend when completion is ${completed}`, async () => {
        const data =
          action === "draw"
            ? { ...base, allowances: { "#2YQ": allowance } }
            : savedPool("lazy");
        const clan = action === "draw" ? "%232YQ" : "%238QQ";
        await mount(
          data,
          `pool=lazy&clan=${clan}&step=${action === "draw" ? "draw" : "approve"}`,
        );
        const saved = savedDraw({
          clan_tag: "#2YQ",
          snapshot: { ...savedDraw().snapshot, clan_tag: "#2YQ" },
        });
        const readback = !completed
          ? data
          : {
              ...data,
              draws:
                action === "draw"
                  ? [saved]
                  : data.draws.map((draw) => ({
                      ...draw,
                      ...(action === "approve"
                        ? { approved_at: "2027-01-02T00:00:00Z" }
                        : { cancelled_at: "2027-01-02T00:00:00Z" }),
                    })),
            };
        let reads = 0;
        api.mockImplementation((route: string, method?: string) => {
          if (method === "POST" && route.endsWith(`/${action}`))
            return Promise.reject(new ApiError("Connection lost", 0));
          if (route.endsWith("/bonus-status")) return Promise.resolve(status);
          if (route.endsWith("/preview")) return Promise.resolve(previewData);
          if (route === "/seasons/1/bonus-raffle") reads += 1;
          return Promise.resolve(readback);
        });
        api.mockClear();
        if (action === "cancel") {
          await typeField(
            host.querySelector<HTMLTextAreaElement>(
              'textarea[name="cancel-reason"]',
            )!,
            "Keep this reason",
          );
          await act(async () => button("Confirm cancellation").click());
        } else if (action === "approve") {
          await approveIfConfirmed();
        } else {
          await act(async () => button("Save all winners").click());
        }
        expect(reads).toBe(1);
        expect(
          [...host.querySelectorAll('[role="alert"]')].some((node) =>
            node.textContent?.includes("Check the result before you try again"),
          ),
        ).toBe(true);
        expect(
          writes().filter((call) => String(call[0]).endsWith(`/${action}`)),
        ).toHaveLength(1);
        await act(async () => Promise.resolve());
        expect(
          writes().filter((call) => String(call[0]).endsWith(`/${action}`)),
        ).toHaveLength(1);
      });
    }
  }

  for (const action of ["draw", "approve", "cancel"] as const) {
    for (const deniedStatus of [401, 403]) {
      it(`uncertain ${action} with a ${deniedStatus} readback clears protected data and keeps both errors visible`, async () => {
        const data =
          action === "draw"
            ? { ...base, allowances: { "#2YQ": allowance } }
            : savedPool("lazy");
        const clan = action === "draw" ? "%232YQ" : "%238QQ";
        await mount(
          data,
          `pool=lazy&clan=${clan}&step=${action === "draw" ? "draw" : "approve"}`,
        );
        api.mockImplementation((route: string, method?: string) => {
          if (method === "POST" && route.endsWith(`/${action}`))
            return Promise.reject(new ApiError("Connection lost", 0));
          if (route === "/seasons/1/bonus-raffle")
            return Promise.reject(
              new ApiError("Bonus access is no longer available", deniedStatus),
            );
          if (route.endsWith("/bonus-status")) return Promise.resolve(status);
          if (route.endsWith("/preview")) return Promise.resolve(previewData);
          return Promise.resolve(data);
        });
        api.mockClear();
        if (action === "cancel") {
          await typeField(
            host.querySelector<HTMLTextAreaElement>(
              'textarea[name="cancel-reason"]',
            )!,
            "Keep this reason",
          );
          await act(async () => button("Confirm cancellation").click());
        } else if (action === "approve") {
          await approveIfConfirmed();
        } else {
          await act(async () => button("Save all winners").click());
        }
        const alerts = [...host.querySelectorAll('[role="alert"]')].map(
          (node) => node.textContent,
        );
        expect(alerts).toEqual(
          expect.arrayContaining([
            expect.stringContaining("Check the result before you try again"),
            expect.stringContaining("Bonus access is no longer available"),
          ]),
        );
        expect(host.querySelector(".bonus-pool-toolbar")).toBeNull();
        expect(host.querySelector(".bonus-step-panels")).toBeNull();
        expect(
          api.mock.calls.filter(
            (call) => call[0] === "/seasons/1/bonus-raffle",
          ),
        ).toHaveLength(1);
        expect(
          writes().filter((call) => String(call[0]).endsWith(`/${action}`)),
        ).toHaveLength(1);
        await act(async () => Promise.resolve());
        expect(
          writes().filter((call) => String(call[0]).endsWith(`/${action}`)),
        ).toHaveLength(1);
      });
    }
  }

  for (const action of ["draw", "approve", "cancel"] as const) {
    for (const deniedStatus of [401, 403]) {
      it(`stale ${deniedStatus} readback after ${action} keeps the newly loaded season`, async () => {
        const data =
          action === "draw"
            ? { ...base, allowances: { "#2YQ": allowance } }
            : savedPool("lazy");
        const clan = action === "draw" ? "%232YQ" : "%238QQ";
        await mount(
          data,
          `pool=lazy&clan=${clan}&step=${action === "draw" ? "draw" : "approve"}`,
        );
        let rejectReadback!: (error: ApiError) => void;
        const readback = new Promise<object>((_resolve, reject) => {
          rejectReadback = reject;
        });
        const nextSeason = {
          ...base,
          cycle: "2026-12",
          clans: [{ tag: "#8QQ", name: "December Two", slots: null }],
          lazy_hosts: [{ tag: "#8QQ", name: "December Two", slots: null }],
          accounts: [
            account("#P3", "December player", "#8QQ", {
              assigned_clan_name: "December Two",
            }),
          ],
        };
        api.mockImplementation((route: string, method?: string) => {
          if (method === "POST" && route.endsWith(`/${action}`))
            return Promise.reject(new ApiError("Connection lost", 0));
          if (route === "/seasons/1/bonus-raffle") return readback;
          if (route.endsWith("/bonus-status"))
            return Promise.resolve({
              ...status,
              season_id: 2,
              cycle: "2026-12",
            });
          if (route.endsWith("/preview")) return Promise.resolve(previewData);
          return Promise.resolve(nextSeason);
        });
        api.mockClear();
        if (action === "cancel") {
          await typeField(
            host.querySelector<HTMLTextAreaElement>(
              'textarea[name="cancel-reason"]',
            )!,
            "Keep this reason",
          );
          await act(async () => button("Confirm cancellation").click());
        } else if (action === "approve") {
          await approveIfConfirmed();
        } else {
          await act(async () => button("Save all winners").click());
        }
        expect(
          api.mock.calls.filter(
            (call) => call[0] === "/seasons/1/bonus-raffle",
          ),
        ).toHaveLength(1);
        await act(async () =>
          root.render(
            <BonusWorkspace
              seasonId="2"
              seasons={[
                {
                  id: 1,
                  label: "November",
                  status: "draft",
                  signup_open: true,
                },
                {
                  id: 2,
                  label: "December",
                  status: "draft",
                  signup_open: true,
                },
              ]}
              onSeasonChange={() => {}}
              urlState="pool=lazy"
              onUrlState={urlState}
              onResults={results}
            />,
          ),
        );
        expect(host.textContent).toContain("December Two");
        await act(async () => {
          rejectReadback(new ApiError("Previous season denied", deniedStatus));
        });
        expect(host.textContent).toContain("December Two");
        expect(host.textContent).not.toContain("Previous season denied");
        expect(
          writes().filter((call) => String(call[0]).endsWith(`/${action}`)),
        ).toHaveLength(1);
      });
    }
  }

  it("an unclear approval failure reads saved state and never resends", async () => {
    const data = savedPool("lazy");
    await mount(data, "pool=lazy&clan=%238QQ&step=approve");
    let rereads = 0;
    api.mockImplementation((route: string, method?: string) => {
      if (method === "POST" && route.endsWith("/approve"))
        return Promise.reject(new TypeError("Network request failed"));
      if (route.endsWith("/bonus-status")) return Promise.resolve(status);
      if (route === "/seasons/1/bonus-raffle") rereads += 1;
      return Promise.resolve({
        ...data,
        draws: data.draws.map((draw) => ({
          ...draw,
          approved_at: "2027-01-02T00:00:00Z",
        })),
      });
    });
    api.mockClear();
    await approveIfConfirmed();
    expect(host.textContent).toContain("Check the result before you try again");
    expect(rereads).toBe(1);
    expect(approvalCalls()).toHaveLength(1);
    expect(button("Approve winners")).toBeUndefined();
    await act(async () => Promise.resolve());
    expect(approvalCalls()).toHaveLength(1);
  });
  const alerts = () =>
    [...document.querySelectorAll('[role="alert"]')].map((n) => n.textContent);
  const fail = (
    data: object,
    suffix: string,
    error: ApiError,
    recovered: object = data,
  ) => {
    let failed = false;
    return api.mockImplementation((route: string, method?: string) => {
      if (method && method !== "GET" && route.endsWith(suffix)) {
        failed = true;
        return Promise.reject(error);
      }
      if (route.endsWith("/bonus-status")) return Promise.resolve(status);
      if (route.endsWith("/preview")) return Promise.resolve(previewData);
      if (route === "/announcement-channels")
        return Promise.resolve({
          channels: [{ id: "123456789012345678", name: "chat", type: 0 }],
        });
      if (route === "/announcement-roles")
        return Promise.resolve({ roles: [] });
      return Promise.resolve(failed ? recovered : data);
    });
  };
  for (const [name, err] of [
    ["409", new ApiError("Channel changed", 409)],
    ["500", new ApiError("Server failed", 500)],
    ["0", new ApiError("Network", 0)],
  ] as const)
    it("check clash failure is visible " + name, async () => {
      await mount(savedPool("lazy"), "pool=lazy&clan=%238QQ&step=approve");
      fail(savedPool("lazy"), "/refresh-results", err);
      api.mockClear();
      const b = [
        ...document.querySelectorAll<HTMLButtonElement>("button"),
      ].find((x) => /Check Clash now/.test(x.textContent || ""));
      if (!b) {
        const menu = [
          ...document.querySelectorAll<HTMLButtonElement>("button"),
        ].filter((x) => x.getAttribute("aria-haspopup"));
        for (const m of menu) {
          await act(async () => m.click());
          const c = [
            ...document.querySelectorAll<HTMLElement>("button,[role=menuitem]"),
          ].find((x) => /Check Clash now/.test(x.textContent || ""));
          if (c) {
            await act(async () => c.click());
            break;
          }
        }
      } else await act(async () => b.click());
      expect(writes()).toHaveLength(1);
      expect(alerts()).toHaveLength(1);
      expect(alerts()[0]).toContain(
        name === "0" ? "Check the result before you try again" : err.message,
      );
      if (name === "0") {
        expect(
          api.mock.calls.filter(
            (call) => call[0] === "/seasons/1/bonus-raffle",
          ),
        ).toHaveLength(1);
        await act(async () => Promise.resolve());
        expect(writes()).toHaveLength(1);
      }
      if (name === "409") {
        await act(async () => button("Load latest").click());
        expect(writes()).toHaveLength(1);
      }
    });
  for (const [name, err] of [
    ["409", new ApiError("Player changed", 409)],
    ["500", new ApiError("Server failed", 500)],
    ["0", new ApiError("Network", 0)],
  ] as const) {
    it(
      "infractions failure is visible in the open editor " + name,
      async () => {
        await mount(base, "pool=lazy&clan=%232YQ&step=rules");
        await act(async () =>
          host
            .querySelector<HTMLButtonElement>(
              '.bonus-account-list [aria-label="Review Alpha"]',
            )!
            .click(),
        );
        const editor = () => document.querySelector(".bonus-review-editor")!;
        const box = editor().querySelector<HTMLInputElement>(
          'input[type="checkbox"]',
        )!;
        await act(async () => box.click());
        fail(base, "/account-review", err);
        const save = [
          ...editor().querySelectorAll<HTMLButtonElement>("button"),
        ].find((x) => /save/i.test(x.textContent || ""))!;
        await act(async () => save.click());
        expect(writes()).toHaveLength(1);
        expect(editor().querySelectorAll('[role="alert"]')).toHaveLength(1);
        expect(alerts()).toHaveLength(1);
        if (name === "409") {
          await act(async () => button("Load latest", editor()).click());
          expect(
            editor().querySelector<HTMLInputElement>('input[type="checkbox"]')!
              .checked,
          ).toBe(true);
          expect(writes()).toHaveLength(1);
        }
      },
    );
  }

  for (const st of ["results", "rules"])
    it("exclusion failure is visible in the editor on " + st, async () => {
      const acc = account("#P1", "Alpha", "#2YQ", {
        pool: "main",
        attacks: null,
        stars: null,
        source_complete: false,
      });
      const d = {
        ...base,
        main_rules_version: 5,
        main_settings: [],
        accounts: [acc],
        allowances: { "#2YQ": allowance },
      };
      await mount(d, "pool=main&clan=%232YQ&step=" + st);
      const open = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
        (x) =>
          /^Review Alpha/.test(x.getAttribute("aria-label") || "") ||
          /Review not checked|Review \d|Review players/.test(
            x.textContent || "",
          ),
      );
      expect(open).toBeDefined();
      await act(async () => open!.click());
      const ta = document.querySelector<HTMLTextAreaElement>(
        "dialog[open] textarea, .bonus-review-editor textarea, [role=dialog] textarea",
      )!;
      await typeField(ta, "Typed staff reason");
      const box = ta.closest("dialog, [role=dialog], section, form")!;
      fail(d, "/main-exclusion", new ApiError("Results changed", 409));
      const save = [...box.querySelectorAll<HTMLButtonElement>("button")].find(
        (x) => /save|exclude/i.test(x.textContent || "") && !x.disabled,
      )!;
      await act(async () => save.click());
      expect(writes()).toHaveLength(1);
      expect(alerts()).toHaveLength(1);
      expect(box.querySelector('[role="alert"]')?.textContent).toContain(
        "Results changed",
      );
      await act(async () => button("Load latest", box).click());
      expect(ta.value).toBe("Typed staff reason");
      expect(writes()).toHaveLength(1);
    });

  for (const [name, err] of [
    ["409", new ApiError("Channel changed", 409)],
    ["500", new ApiError("Server failed", 500)],
    ["0", new ApiError("Network", 0)],
  ] as const)
    it("MAINSEND " + name, async () => {
      const d = {
        ...savedPool("main"),
        main_rules_version: 5,
        main_settings: [
          {
            tag: "#8QQ",
            name: "Lazy Two",
            channel_id: "123456789012345678",
            months: 2,
          },
        ],
      };
      (d.draws[0].snapshot as Record<string, unknown>).rules_version = 5;
      d.draws[0].approved_at = "2026-11-12T00:00:00Z" as never;
      await mount(base, "pool=main&clan=%238QQ&step=announce");
      await act(async () => root.unmount());
      host.remove();
      fail(d, "/send", err, {
        ...d,
        draws: d.draws.map((draw) => ({
          ...draw,
          delivery: {
            status: "sent",
            channel_id: "123456789012345678",
            pages: [{ page: 0, status: "sent" }],
          },
        })),
      });
      host = document.createElement("div");
      document.body.append(host);
      root = createRoot(host);
      await act(async () =>
        root.render(
          <BonusWorkspace
            seasonId="1"
            seasons={[
              { id: 1, label: "November", status: "draft", signup_open: true },
            ]}
            onSeasonChange={() => {}}
            urlState="pool=main&clan=%238QQ&step=announce"
            onUrlState={urlState}
            onResults={results}
          />,
        ),
      );
      await act(async () => {
        await new Promise((r) => setTimeout(r, 30));
      });
      const cb = host.querySelector<HTMLInputElement>(".bonus-check input")!;
      api.mockClear();
      await act(async () => cb.click());
      const send = [
        ...host.querySelectorAll<HTMLButtonElement>(
          ".bonus-announcement button",
        ),
      ].find((x) => /^Send/.test(x.textContent?.trim() || ""))!;
      await act(async () => send.click());
      const dlg = activeDialog();
      if (dlg)
        await act(async () =>
          [...dlg.querySelectorAll("button")].at(-1)!.click(),
        );
      expect(writes()).toHaveLength(1);
      expect(alerts()).toHaveLength(1);
      expect(alerts()[0]).toContain(
        name === "0" ? "Check the result before you try again" : err.message,
      );
      if (name === "0") {
        expect(host.textContent).toContain("Announcement sent");
        expect(button("Send announcement")).toBeUndefined();
        expect(
          api.mock.calls.filter(
            (call) => call[0] === "/seasons/1/bonus-raffle",
          ),
        ).toHaveLength(1);
        await act(async () => Promise.resolve());
        expect(writes()).toHaveLength(1);
      }
      if (name === "409") {
        await act(async () => button("Load latest").click());
        expect(writes()).toHaveLength(1);
      }
    });
  for (const pool of ["lazy", "main"] as const) {
    it(`closing a failed ${pool === "lazy" ? "Infractions" : "Main exclusion"} editor clears its error before another player opens`, async () => {
      const data =
        pool === "lazy"
          ? base
          : {
              ...base,
              main_rules_version: 5,
              main_settings: [],
              accounts: [
                account("#P1", "Alpha", "#2YQ", {
                  pool: "main",
                  attacks: null,
                  stars: null,
                  source_complete: false,
                }),
                account("#P2", "Bravo", "#2YQ", {
                  pool: "main",
                  attacks: null,
                  stars: null,
                  source_complete: false,
                }),
              ],
              allowances: { "#2YQ": allowance },
            };
      await mount(data, `pool=${pool}&clan=%232YQ&step=rules`);
      const editor = () => document.querySelector(".bonus-review-editor")!;
      const open = async (name: string) =>
        act(async () =>
          host
            .querySelector<HTMLButtonElement>(`[aria-label="Review ${name}"]`)!
            .click(),
        );
      await open("Alpha");
      if (pool === "lazy") {
        await act(async () =>
          editor()
            .querySelector<HTMLInputElement>('input[type="checkbox"]')!
            .click(),
        );
      } else {
        await typeField(
          editor().querySelector<HTMLTextAreaElement>("textarea")!,
          "Alpha exclusion",
        );
      }
      fail(
        data,
        pool === "lazy" ? "/account-review" : "/main-exclusion",
        new ApiError("Alpha changed", 409),
      );
      const save = [
        ...editor().querySelectorAll<HTMLButtonElement>("button"),
      ].find((node) =>
        /Save|Exclude from bonuses/.test(node.textContent || ""),
      )!;
      await act(async () => save.click());
      expect(editor().textContent).toContain("Alpha changed");
      await act(async () => button("Close", editor()).click());
      const dialog = activeDialog();
      if (dialog)
        await act(async () =>
          [...dialog.querySelectorAll("button")].at(-1)!.click(),
        );
      expect(document.querySelector(".bonus-review-editor")).toBeNull();
      await open("Bravo");
      expect(editor().textContent).toContain("Bravo");
      expect(editor().textContent).not.toContain("Alpha changed");
      expect(button("Load latest", editor())).toBeUndefined();
      expect(writes()).toHaveLength(1);
    });
  }

  it("Cancel and reopen clears a failed Add player action error", async () => {
    await mount(base, "pool=lazy&clan=%232YQ&step=rules");
    api.mockImplementation((route: string, method?: string) => {
      if (route.includes("/staff-signups/player?"))
        return Promise.resolve({
          account: { tag: "#P9", name: "Delta", town_hall: 16 },
        });
      if (method === "POST" && route.endsWith("/manual-candidates"))
        return Promise.reject(new ApiError("Delta refused", 409));
      return Promise.resolve(route.endsWith("/bonus-status") ? status : base);
    });
    await act(async () => button("Add player by tag").click());
    await typeField(
      host.querySelector<HTMLInputElement>('input[name="player-tag"]')!,
      "#P9",
    );
    await typeField(
      host.querySelector<HTMLTextAreaElement>(
        'textarea[name="candidate-reason"]',
      )!,
      "Reason text",
    );
    await act(async () => button("Find player").click());
    await act(async () => button("Add candidate").click());
    expect(host.querySelector(".bonus-add-candidate")!.textContent).toContain(
      "Delta refused",
    );
    await act(async () => button("Cancel").click());
    const dialog = activeDialog();
    if (dialog)
      await act(async () =>
        [...dialog.querySelectorAll("button")].at(-1)!.click(),
      );
    await act(async () => button("Add player by tag").click());
    expect(
      host.querySelector(".bonus-add-candidate")!.textContent,
    ).not.toContain("Delta refused");
    expect(button("Load latest")).toBeUndefined();
    expect(writes()).toHaveLength(1);
  });
});
