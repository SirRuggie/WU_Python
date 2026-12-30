// @vitest-environment happy-dom
import { act, type ComponentProps } from "react";
import { api as sourceApi } from "./api";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterHeader from "./RosterHeader";
import type { RosterSnapshot } from "./roster";

vi.mock("./SignupActivity", () => ({
  default: ({
    onSummary,
  }: {
    onSummary?: (count: number, danger: boolean) => void;
  }) => (
    <button onClick={() => onSummary?.(2, true)}>Load attention fixture</button>
  ),
}));
vi.mock("./api", () => ({
  api: vi.fn(() => new Promise(() => {})),
  ApiError: class ApiError extends Error {},
}));

function rosterWithAssignments(assignedClanTags: string[]): RosterSnapshot {
  const clans = Array.from({ length: 23 }, (_, index) => {
    const number = String(index + 1).padStart(2, "0");
    return {
      tag: `#${number}`,
      name: `Clan ${number}`,
      archived: false,
      pool: "main" as const,
      capacity: null,
      effective_capacity: 0,
      min_weight: null,
      max_weight: null,
      assigned_count: 0,
    };
  });
  return {
    revision: 1,
    undo: null,
    accounts: assignedClanTags.map((assigned_clan_tag, index) => ({
      tag: `#PLAYER${index}`,
      assigned_clan_tag,
    })) as RosterSnapshot["accounts"],
    clans: [
      ...clans,
      {
        ...clans[0],
        tag: "#ARCHIVED",
        name: "Archived",
        archived: true,
      },
      {
        ...clans[0],
        tag: "#NOPOOL",
        name: "No pool",
        pool: null,
      },
      {
        ...clans[0],
        tag: "#CONFIGURED",
        name: "Configured",
        capacity: 15,
        effective_capacity: 15,
      },
    ],
  };
}

async function renderHeader(
  roster: RosterSnapshot,
  uiLocked = false,
  navigationDisabled?: boolean,
  extra: Partial<ComponentProps<typeof RosterHeader>> = {},
) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const onCapacitySettings = vi.fn();

  const render = (nextRoster: RosterSnapshot) =>
    act(async () =>
      root.render(
        <RosterHeader
          seasonId="1"
          seasons={[]}
          roster={nextRoster}
          pool="all"
          canRoster
          canSignups={false}
          canPublish={false}
          uiLocked={uiLocked}
          navigationDisabled={navigationDisabled}
          archived={false}
          onSeasonChange={() => {}}
          onRefresh={() => {}}
          onAutoPlace={() => {}}
          onAccessError={() => {}}
          onFillSignupSpot={() => false}
          onSignupDetails={() => false}
          onCapacitySettings={onCapacitySettings}
          {...extra}
        />,
      ),
    );
  await render(roster);

  return {
    host,
    render,
    onCapacitySettings,
    cleanup: () => {
      act(() => root.unmount());
      host.remove();
    },
  };
}

it("shows no capacity warning when no hosting clan has an assignment", async () => {
  const view = await renderHeader(rosterWithAssignments([]));
  expect(view.host.querySelectorAll(".roster-capacity-alert")).toHaveLength(0);
  view.cleanup();
});

it("names the one hosting clan with missing capacity and opens its settings", async () => {
  const view = await renderHeader(
    rosterWithAssignments(["#17", "#ARCHIVED", "#NOPOOL", "#CONFIGURED"]),
  );
  const alerts = view.host.querySelectorAll(".roster-capacity-alert");
  expect(alerts).toHaveLength(1);
  expect(alerts[0].textContent).toBe(
    "⚠ Clan 17 is not set upSet in Hosting clans ›",
  );
  const link = alerts[0].querySelector("button");
  await act(async () => link!.click());
  expect(view.onCapacitySettings).toHaveBeenCalledExactlyOnceWith("#17");
  view.cleanup();
});

it("shows one warning for two assigned clans among 23 empty clans and opens the first in clan order", async () => {
  const view = await renderHeader(rosterWithAssignments(["#17", "#04"]));
  const alerts = view.host.querySelectorAll(".roster-capacity-alert");
  expect(alerts).toHaveLength(1);
  expect(alerts[0].textContent).toBe(
    "⚠ 2 clans are not set upSet in Hosting clans ›",
  );
  const link = alerts[0].querySelector("button");
  await act(async () => link!.click());
  expect(view.onCapacitySettings).toHaveBeenCalledExactlyOnceWith("#04");
  view.cleanup();
});

it("keeps the capacity settings link disabled while the UI is locked", async () => {
  const view = await renderHeader(rosterWithAssignments(["#04"]), true);
  const link = view.host.querySelector(".roster-capacity-alert button");
  expect(link).toBeInstanceOf(HTMLButtonElement);
  expect((link as HTMLButtonElement).disabled).toBe(true);
  await act(async () => (link as HTMLButtonElement).click());
  expect(view.onCapacitySettings).not.toHaveBeenCalled();
  view.cleanup();
});

it("allows navigation guards to handle season and settings while other controls are locked", async () => {
  const view = await renderHeader(rosterWithAssignments(["#04"]), true, false);
  const season = view.host.querySelector(".roster-menu-trigger");
  const capacity = view.host.querySelector(".roster-capacity-alert button");
  const refresh = view.host.querySelector('button[aria-label="Refresh"]');
  expect((season as HTMLButtonElement).disabled).toBe(false);
  expect((capacity as HTMLButtonElement).disabled).toBe(false);
  expect((refresh as HTMLButtonElement).disabled).toBe(true);
  await act(async () => (capacity as HTMLButtonElement).click());
  expect(view.onCapacitySettings).toHaveBeenCalledExactlyOnceWith("#04");
  view.cleanup();
});

it("keeps publication Retry next to the visible failed-status alert without opening details", async () => {
  vi.mocked(sourceApi).mockRejectedValueOnce(new Error("Read failed"));
  const view = await renderHeader(rosterWithAssignments([]));
  try {
    const retry = [...view.host.querySelectorAll("button")].find(
      (button) => button.textContent === "Retry status",
    )!;
    expect(retry).toBeDefined();
    expect(retry.closest("details")).toBeNull();
    expect(retry.closest(".publication-awareness")?.textContent).toContain(
      "Publication status unavailable",
    );
    vi.mocked(sourceApi).mockResolvedValueOnce({
      draft_revision: 1,
      draft_changed: false,
      published: { version: 2, published_at: "2026-11-03T00:00:00Z" },
      last_publication: null,
      preview: { accounts: [], clans: [] },
    });
    await act(async () => retry.click());
    expect(
      view.host.querySelector(".publication-awareness-status")?.textContent,
    ).toContain("Published · v2");
    expect(
      view.host.querySelectorAll(".publication-awareness-status"),
    ).toHaveLength(1);
    expect(
      [...view.host.querySelectorAll("button")].some(
        (button) => button.textContent === "Retry status",
      ),
    ).toBe(false);
  } finally {
    view.cleanup();
  }
});

it("announces Archived instead of closed signups in the restored status region", async () => {
  const view = await renderHeader(rosterWithAssignments([]), false, false, {
    archived: true,
    seasons: [
      { id: 1, label: "November", status: "archived", signup_open: false },
    ],
  });
  try {
    const status = view.host.querySelector(
      '.roster-header-season-status[role="status"]',
    );
    expect(status).not.toBeNull();
    expect(status?.textContent).toContain("Archived");
    expect(status?.textContent).not.toContain("Signups closed");
  } finally {
    view.cleanup();
  }
});

it("keeps loading publication in the summary without a standalone status box", async () => {
  const view = await renderHeader(rosterWithAssignments([]));
  try {
    expect(
      view.host.querySelector(".roster-header-status")?.textContent,
    ).toContain("Checking publication…");
    expect(view.host.querySelector(".publication-awareness")).toBeNull();
    expect(
      [...view.host.querySelectorAll("button")].some(
        (button) => button.textContent === "Retry status",
      ),
    ).toBe(false);
  } finally {
    view.cleanup();
  }
});

it("counts attention issues, exposes both disclosure icons and hides an empty disclosure", async () => {
  const empty = await renderHeader(rosterWithAssignments([]));
  expect(
    (empty.host.querySelector(".roster-header-attention") as HTMLElement)
      .hidden,
  ).toBe(true);
  empty.cleanup();
  const view = await renderHeader(
    rosterWithAssignments(["#04"]),
    false,
    undefined,
    { canSignups: true },
  );
  const disclosure = view.host.querySelector(
    ".roster-header-attention",
  ) as HTMLDetailsElement;
  const summary = disclosure.querySelector(".roster-header-disclosure-toggle")!;
  expect(summary.textContent).toBe("Needs attention (1)");
  expect(summary.querySelector(".roster-header-attention-icon")).not.toBeNull();
  expect(
    summary.querySelector(".roster-header-disclosure-arrow"),
  ).not.toBeNull();
  expect(
    summary
      .closest(".roster-header-disclosures")
      ?.querySelector(".roster-header-summary"),
  ).toBeNull();
  await act(async () =>
    (
      disclosure.querySelector(
        ".roster-header-attention-content button",
      ) as HTMLButtonElement
    ).click(),
  );
  expect(summary.textContent).toBe("Needs attention (3)");
  expect(disclosure.dataset.danger).toBe("true");
  view.cleanup();
});

it("offers only real seasons when Build has seasons", async () => {
  const view = await renderHeader(rosterWithAssignments([]), false, undefined, {
    seasons: [{ id: 1, label: "2026-12", status: "draft", signup_open: true }],
  });
  await act(async () =>
    (
      view.host.querySelector(".roster-menu-trigger") as HTMLButtonElement
    ).click(),
  );
  const choices = [...document.querySelectorAll('[role="menuitem"]')].map(
    (option) => option.textContent,
  );
  expect(choices).toContain("December 2026");
  expect(choices).not.toContain("Select a season");
  view.cleanup();
});

it("distinguishes a hidden roster from signup visibility", async () => {
  vi.mocked(sourceApi).mockResolvedValueOnce({
    published: null,
    draft_changed: false,
    last_publication: {
      version: 1,
      published_at: "2026-10-15T12:00:00Z",
      withdrawn_at: "2026-10-16T12:00:00Z",
    },
  } as never);
  const view = await renderHeader(rosterWithAssignments([]));
  expect(
    view.host.querySelector(".publication-awareness-status")?.textContent,
  ).toMatch(/^Roster hidden · v1/);
  view.cleanup();
});

it("toggles independently labeled panels and returns Escape focus to the matching control", async () => {
  const view = await renderHeader(rosterWithAssignments(["#04"]));
  const attention = view.host.querySelector(
    ".roster-header-attention > button",
  ) as HTMLButtonElement;
  const attentionPanel = document.getElementById(
    attention.getAttribute("aria-controls")!,
  )!;
  expect(attentionPanel.hidden).toBe(true);
  await act(async () => attention.click());
  expect(attention.getAttribute("aria-expanded")).toBe("true");
  expect(attentionPanel.hidden).toBe(false);
  const settings = attentionPanel.querySelector("button")!;
  settings.focus();
  settings.addEventListener("keydown", (event) => event.preventDefault(), {
    once: true,
  });
  await act(async () =>
    settings.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: "Escape",
        bubbles: true,
        cancelable: true,
      }),
    ),
  );
  expect(attentionPanel.hidden).toBe(false);
  expect(document.activeElement).toBe(settings);
  await act(async () =>
    settings.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
    ),
  );
  expect(attentionPanel.hidden).toBe(true);
  expect(document.activeElement).toBe(attention);
  view.cleanup();
});

it("announces attention count changes without repeating the same count on refresh", async () => {
  vi.mocked(sourceApi).mockResolvedValue({
    published: null,
    draft_changed: false,
  });
  const view = await renderHeader(rosterWithAssignments(["#17"]));
  try {
    const status = view.host.querySelector('[role="status"].sr-only');
    expect(status?.textContent).toBe("1 roster item needs attention.");

    await view.render(rosterWithAssignments(["#17", "#04"]));
    expect(status?.textContent).toBe("1 roster item needs attention.");

    const mutations: MutationRecord[] = [];
    const observer = new MutationObserver((records) =>
      mutations.push(...records),
    );
    observer.observe(status!, {
      subtree: true,
      characterData: true,
      childList: true,
    });
    await view.render(rosterWithAssignments(["#17", "#04"]));
    expect([...mutations, ...observer.takeRecords()]).toHaveLength(0);
    observer.disconnect();
    expect(view.host.querySelector('[role="status"].sr-only')).toBe(status);

    await view.render(rosterWithAssignments([]));
    expect(status?.textContent).toBe("No roster items need attention.");
  } finally {
    view.cleanup();
  }
});

it.each(["all", "main", "lazy"] as const)(
  "396E over-size rows stay global in the %s filter and Compare opens the affected pool",
  async (pool) => {
    const roster = rosterWithAssignments([]);
    roster.clans = [
      {
        ...roster.clans[0],
        tag: "#OVER",
        name: "Over",
        pool: "lazy",
        capacity: 15,
        effective_capacity: 15,
      },
      {
        ...roster.clans[0],
        tag: "#UNSET",
        capacity: null,
        effective_capacity: 50,
      },
      {
        ...roster.clans[0],
        tag: "#UNDER",
        capacity: 30,
        effective_capacity: 30,
      },
    ];
    roster.accounts = [
      ...Array.from({ length: 17 }, (_, index) => ({
        tag: `#P${index}`,
        pool: "lazy",
        assigned_clan_tag: "#OVER",
        effective_weight: 150000,
      })),
      {
        tag: "#U",
        pool: "main",
        assigned_clan_tag: "#UNSET",
        effective_weight: 150000,
      },
    ] as RosterSnapshot["accounts"];
    const compare = vi.fn();
    const view = await renderHeader(roster, false, undefined, {
      pool,
      onComparePool: compare,
    });
    try {
      expect(
        view.host.querySelector(".roster-header-disclosure-toggle")
          ?.textContent,
      ).toBe("Needs attention (2)");
      const row = [
        ...view.host.querySelectorAll(".roster-capacity-alert"),
      ].find((node) => node.textContent?.includes("over clan size"))!;
      expect(row.textContent).toBe(
        "⚠ 1 clan over clan size · 2 playersCompare clans ›",
      );
      await act(async () =>
        row.querySelector<HTMLButtonElement>("button")!.click(),
      );
      expect(compare).toHaveBeenCalledExactlyOnceWith("lazy");
      expect(view.host.textContent).not.toContain("under clan size");
      expect(
        (view.host.querySelector(".roster-header-attention") as HTMLElement)
          .dataset.danger,
      ).toBe("false");
    } finally {
      view.cleanup();
    }
  },
);

it.each(["main", "lazy"] as const)(
  "396E Compare keeps the %s pool when both pools contain an over-size clan",
  async (pool) => {
    const roster = rosterWithAssignments([]);
    roster.clans = [
      {
        ...roster.clans[0],
        tag: "#MAIN",
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
      },
      {
        ...roster.clans[0],
        tag: "#LAZY",
        pool: "lazy",
        capacity: 15,
        effective_capacity: 15,
      },
    ];
    roster.accounts = (["main", "lazy"] as const).flatMap((assignedPool) =>
      Array.from({ length: 16 }, (_, index) => ({
        tag: `#${assignedPool}${index}`,
        pool: assignedPool,
        assigned_clan_tag: assignedPool === "main" ? "#MAIN" : "#LAZY",
      })),
    ) as RosterSnapshot["accounts"];
    const compare = vi.fn();
    const view = await renderHeader(roster, false, undefined, {
      pool,
      onComparePool: compare,
    });
    try {
      const row = [
        ...view.host.querySelectorAll(".roster-capacity-alert"),
      ].find((node) => node.textContent?.includes("over clan size"))!;
      expect(row.textContent).toContain("2 clans over clan size · 2 players");
      await act(async () =>
        row.querySelector<HTMLButtonElement>("button")!.click(),
      );
      expect(compare).toHaveBeenCalledExactlyOnceWith(pool);
    } finally {
      view.cleanup();
    }
  },
);

it("396E Auto-place follows unplaced counts and returns focus to the heading when it disappears", async () => {
  const roster = rosterWithAssignments([]);
  roster.clans = [{ ...roster.clans[0], capacity: 15, effective_capacity: 15 }];
  roster.accounts = [
    {
      tag: "#P",
      pool: "main",
      assigned_clan_tag: null,
      effective_weight: 150000,
    },
  ] as RosterSnapshot["accounts"];
  const action = vi.fn();
  const view = await renderHeader(roster, false, undefined, {
    onAutoPlace: action,
  });
  try {
    const auto = view.host.querySelector<HTMLButtonElement>(
      ".roster-header-auto",
    )!;
    expect(auto.textContent).toBe("Auto-place (1)");
    await act(async () => auto.click());
    expect(action).toHaveBeenCalledExactlyOnceWith(auto);
    await act(async () => auto.focus());
    await view.render({
      ...roster,
      accounts: [
        { ...roster.accounts[0], assigned_clan_tag: roster.clans[0].tag },
      ],
    });
    expect(view.host.querySelector(".roster-header-auto")).toBeNull();
    expect(document.activeElement).toBe(view.host.querySelector("h1"));
  } finally {
    view.cleanup();
  }
});

it("396E signup-only staff retain signup attention without roster destinations", async () => {
  const roster = rosterWithAssignments(["#04"]);
  const compare = vi.fn();
  const view = await renderHeader(roster, false, undefined, {
    canRoster: false,
    canSignups: true,
    onComparePool: compare,
  });
  try {
    expect(view.host.querySelectorAll(".roster-capacity-alert")).toHaveLength(
      0,
    );
    expect(view.host.querySelector(".roster-header-auto")).toBeNull();
    const load = [...view.host.querySelectorAll("button")].find(
      (button) => button.textContent === "Load attention fixture",
    )!;
    await act(async () => load.click());
    expect(
      view.host.querySelector(".roster-header-disclosure-toggle")?.textContent,
    ).toBe("Needs attention (2)");
    expect(
      view.host
        .querySelector(".roster-header-attention")
        ?.getAttribute("data-danger"),
    ).toBe("true");
    expect(view.onCapacitySettings).not.toHaveBeenCalled();
    expect(compare).not.toHaveBeenCalled();
  } finally {
    view.cleanup();
  }
});
