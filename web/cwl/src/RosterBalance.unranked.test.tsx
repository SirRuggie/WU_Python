// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import RosterBalance from "./RosterBalance";
import { ApiError } from "./api";
import type { AutoPreview, RosterSnapshot } from "./roster";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  api: apiMock,
}));
vi.mock("./ActionPanel", () => ({
  default: ({
    children,
    footer,
  }: {
    children: ReactNode;
    footer: ReactNode;
  }) => (
    <section>
      {children}
      {footer}
    </section>
  ),
}));
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
const hosts: HTMLDivElement[] = [];
afterEach(() => {
  apiMock.mockReset();
  hosts.splice(0).forEach((host) => host.remove());
});

function roster(): RosterSnapshot {
  return {
    revision: 7,
    accounts: [
      { tag: "#A", player_name: "Heavy", effective_weight: 188000 },
      { tag: "#B", player_name: "Lighter", effective_weight: 181000 },
      { tag: "#C", player_name: "No weight leader", effective_weight: null },
      { tag: "#D", player_name: "Ranked", effective_weight: 150000 },
    ].map((account) => ({
      ...account,
      assigned_clan_tag: null,
      pool: "main",
      kept: false,
    })),
    clans: [
      {
        tag: "#R",
        name: "Ranked first in roster",
        min_weight: null,
        max_weight: null,
      },
      {
        tag: "#U2",
        name: "Second unranked",
        min_weight: null,
        max_weight: null,
      },
      {
        tag: "#U1",
        name: "First unranked",
        min_weight: 180000,
        max_weight: 190000,
      },
    ].map((clan) => ({
      ...clan,
      pool: "main",
      capacity: 15,
      effective_capacity: 15,
      archived: false,
    })),
    undo: null,
  } as RosterSnapshot;
}
function preview(): AutoPreview {
  return {
    revision: 7,
    league_revision: "observed-leagues",
    unranked: [
      { tag: "#U1", open: 7 },
      { tag: "#U2", open: 15 },
    ],
    placements: [
      { tag: "#D", assigned_clan_tag: "#R" },
      { tag: "#B", assigned_clan_tag: "#U1" },
      { tag: "#C", assigned_clan_tag: "#U1", leader: true },
      { tag: "#A", assigned_clan_tag: "#U1" },
    ],
    unassigned: [],
  };
}
async function render(
  automatic = true,
  pool: "main" | "lazy" | "all" = "main",
  snapshot = roster(),
) {
  const host = document.createElement("div");
  hosts.push(host);
  document.body.append(host);
  const root = createRoot(host);
  await act(async () =>
    root.render(
      <RosterBalance
        roster={snapshot}
        seasonId="1"
        tags={["#A", "#B", "#C", "#D"]}
        trigger={null}
        automatic={automatic}
        pool={pool}
        onClose={() => {}}
        onSaved={async () => {}}
        onBusy={() => {}}
      />,
    ),
  );
  const button = (label: string) =>
    [...host.querySelectorAll<HTMLButtonElement>("button")].find(
      (node) => node.textContent?.trim() === label,
    )!;
  return { host, root, button };
}

it("orders unranked cards and weighted moves for display while applying the original placements and league snapshot", async () => {
  const plan = preview();
  const original = structuredClone(plan.placements);
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication")
      ? { published: null }
      : path.endsWith("auto-preview")
        ? plan
        : { applied: 4 },
  );
  const { host, root, button } = await render();
  try {
    await act(async () => button("Preview placements").click());
    const cards = [...host.querySelectorAll(".roster-plan-totals > div")];
    expect(
      cards.map((card) => card.querySelector("strong")?.textContent),
    ).toEqual(["First unranked", "Second unranked", "Ranked first in roster"]);
    expect(cards[0].textContent).toContain(
      "7 open · no more unplaced accounts at 180k–190k",
    );
    expect(cards[1].textContent).toContain("15 open");
    expect(cards[1].textContent).not.toContain("no more accounts in");
    expect(
      host.querySelectorAll(".roster-plan-totals .roster-ui-status.is-neutral"),
    ).toHaveLength(2);
    const moves = [...host.querySelectorAll("details")].find((node) =>
      node.querySelector("summary")?.textContent?.startsWith("Moves"),
    )!;
    expect(
      [...moves.querySelectorAll("li > strong")].map(
        (node) => node.textContent,
      ),
    ).toEqual([
      "Heavy · 188k",
      "Lighter · 181k",
      "No weight leader · Town Hall unknown · no weight",
      "Ranked · 150k",
    ]);
    expect(plan.placements).toEqual(original);
    await act(async () => new Promise((resolve) => setTimeout(resolve, 1010)));
    await act(async () => button("Apply 4 moves").click());
    expect(apiMock).toHaveBeenLastCalledWith(
      "/seasons/1/roster/auto-apply",
      "POST",
      {
        revision: 7,
        pool: "main",
        placements: original,
        league_revision: "observed-leagues",
      },
    );
  } finally {
    await act(async () => root.unmount());
  }
});

it("clears a stale preview after a league 503 and keeps an explicit retry available", async () => {
  let fail = false;
  apiMock.mockImplementation(async (path: string) => {
    if (path.endsWith("/publication")) return { published: null };
    if (fail)
      throw new ApiError(
        "CWL league check unavailable for First unranked. Try again.",
        503,
      );
    return preview();
  });
  const { host, root, button } = await render();
  try {
    await act(async () => button("Preview placements").click());
    fail = true;
    await act(async () => new Promise((resolve) => setTimeout(resolve, 1010)));
    await act(async () => button("Apply 4 moves").click());
    expect(host.querySelector(".roster-plan-totals")).toBeNull();
    expect(host.querySelector('[role="alert"]')?.textContent).toContain(
      "CWL league check unavailable",
    );
    expect(button("Try again").disabled).toBe(false);
    fail = false;
    await act(async () => button("Try again").click());
    expect(host.querySelector(".roster-plan-totals")).not.toBeNull();
    expect(apiMock.mock.calls.at(-1)?.[0]).toBe(
      "/seasons/1/roster/auto-preview",
    );
  } finally {
    await act(async () => root.unmount());
  }
});

it("keeps Balance presentation order and omits the Auto-place league token", async () => {
  const plan = preview();
  plan.unranked = [];
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication")
      ? { published: null }
      : path.endsWith("auto-preview")
        ? plan
        : { applied: 4 },
  );
  const { host, root, button } = await render(false);
  try {
    const boxes = host.querySelectorAll<HTMLInputElement>(
      ".roster-plan-clan input",
    );
    await act(async () => {
      boxes[0].click();
      boxes[1].click();
    });
    await act(async () => button("Preview placements").click());
    expect(
      host.querySelector(".roster-plan-totals")?.textContent,
    ).not.toContain("Unranked");
    expect(
      [...host.querySelectorAll("details li > strong")].map(
        (node) => node.textContent,
      ),
    ).toEqual(["Ranked", "Lighter", "No weight leader", "Heavy"]);
    await act(async () => new Promise((resolve) => setTimeout(resolve, 1010)));
    await act(async () => button("Apply 4 moves").click());
    expect(apiMock.mock.calls.at(-1)?.[2]).not.toHaveProperty(
      "league_revision",
    );
  } finally {
    await act(async () => root.unmount());
  }
});

it("shows a full unranked clan without an open-place warning", async () => {
  const plan = preview();
  plan.unranked = [{ tag: "#U1", open: 0 }];
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication") ? { published: null } : plan,
  );
  const { host, root, button } = await render();
  try {
    await act(async () => button("Preview placements").click());
    const first = host.querySelector(".roster-plan-totals > div")!;
    expect(first.textContent).toContain("First unranked");
    expect(first.textContent).toContain("Unranked");
    expect(first.textContent).not.toContain("open");
  } finally {
    await act(async () => root.unmount());
  }
});

it.each([true, false])(
  "blocks rapid second taps and restarts the delay for each preview (automatic=%s)",
  async (automatic) => {
    vi.useFakeTimers();
    apiMock.mockImplementation(async (path: string) =>
      path.endsWith("/publication")
        ? { published: null }
        : path.endsWith("auto-preview")
          ? preview()
          : { applied: 4 },
    );
    const { host, root, button } = await render(automatic);
    try {
      if (!automatic) {
        const boxes = host.querySelectorAll<HTMLInputElement>(
          ".roster-plan-clan input",
        );
        await act(async () => {
          boxes[0].click();
          boxes[1].click();
        });
      }
      await act(async () => button("Preview placements").click());
      expect(document.activeElement?.textContent).toContain("4 moves");
      for (const delay of [250, 150, 300]) {
        await act(async () => vi.advanceTimersByTime(delay));
        expect(button("Apply 4 moves").disabled).toBe(true);
        await act(async () => button("Apply 4 moves").click());
      }
      expect(
        apiMock.mock.calls.filter(([path]) =>
          String(path).endsWith("auto-apply"),
        ),
      ).toHaveLength(0);
      await act(async () => button("Back to clans").click());
      await act(async () => button("Preview placements").click());
      await act(async () => vi.advanceTimersByTime(700));
      expect(button("Apply 4 moves").disabled).toBe(true);
      await act(async () => vi.advanceTimersByTime(300));
      expect(button("Apply 4 moves").disabled).toBe(false);
      await act(async () => button("Apply 4 moves").click());
      expect(
        apiMock.mock.calls.filter(([path]) =>
          String(path).endsWith("auto-apply"),
        ),
      ).toHaveLength(1);
    } finally {
      await act(async () => root.unmount());
      expect(vi.getTimerCount()).toBe(0);
      vi.useRealTimers();
    }
  },
);

it("cancels the preview delay when the panel unmounts", async () => {
  vi.useFakeTimers();
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication") ? { published: null } : preview(),
  );
  const { root, button } = await render();
  try {
    await act(async () => button("Preview placements").click());
    expect(vi.getTimerCount()).toBe(1);
    await act(async () => root.unmount());
    expect(vi.getTimerCount()).toBe(0);
    await act(async () => vi.advanceTimersByTime(2000));
    expect(
      apiMock.mock.calls.filter(([path]) =>
        String(path).endsWith("auto-apply"),
      ),
    ).toHaveLength(0);
  } finally {
    vi.useRealTimers();
  }
});

it("focuses Try again, reveals the failure, and clears it when the pool changes", async () => {
  const scroll = vi.spyOn(HTMLElement.prototype, "scrollIntoView");
  apiMock.mockImplementation(async (path: string) => {
    if (path.endsWith("/publication")) return { published: null };
    throw new ApiError(
      "CWL league check unavailable for First unranked. Try again.",
      503,
    );
  });
  const { host, root, button } = await render(true, "all");
  try {
    await act(async () => button("Main CWL").click());
    await act(async () => button("Preview placements").click());
    expect(document.activeElement).toBe(button("Try again"));
    expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
    await act(async () => button("Lazy CWL").click());
    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(button("Try again")).toBeUndefined();
  } finally {
    await act(async () => root.unmount());
    scroll.mockRestore();
  }
});

it.each([
  [true, "main", "Accounts with no weight go in last. Signups stay unchanged."],
  [
    true,
    "lazy",
    "Missing or unavailable weights are skipped. Signups stay unchanged.",
  ],
  [true, "all", "Signups stay unchanged."],
  [
    false,
    "main",
    "Missing or unavailable weights are skipped. Signups stay unchanged.",
  ],
] as const)(
  "shows weight guidance for automatic=%s pool=%s",
  async (automatic, pool, text) => {
    apiMock.mockResolvedValue({ published: null });
    const { host, root } = await render(automatic, pool);
    try {
      expect(host.textContent).toContain(text);
      if (automatic && pool === "all") {
        expect(host.textContent).not.toContain(
          "Missing or unavailable weights are skipped.",
        );
        expect(host.textContent).not.toContain(
          "Accounts with no weight go in last.",
        );
      }
    } finally {
      await act(async () => root.unmount());
    }
  },
);

it("shows retained unavailable weights in weight order before no-weight moves and counts known weights", async () => {
  const snapshot = roster();
  snapshot.accounts = [
    {
      ...snapshot.accounts[0],
      tag: "#W",
      player_name: "Retained",
      source_status: "unavailable",
      manual_weight: null,
      effective_weight: 100000,
      town_hall: 2,
    },
    {
      ...snapshot.accounts[0],
      tag: "#A",
      player_name: "Unknown TH",
      effective_weight: null,
      town_hall: null,
    },
    {
      ...snapshot.accounts[0],
      tag: "#B",
      player_name: "TH 17",
      effective_weight: null,
      town_hall: 17,
    },
    {
      ...snapshot.accounts[0],
      tag: "#C",
      player_name: "TH 18",
      effective_weight: null,
      town_hall: 18,
    },
  ];
  const plan = {
    ...preview(),
    unranked: [],
    placements: ["#A", "#B", "#C", "#W"].map((tag) => ({
      tag,
      assigned_clan_tag: "#R",
    })),
  };
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication") ? { published: null } : plan,
  );
  const { host, root, button } = await render(true, "main", snapshot);
  try {
    await act(async () => button("Preview placements").click());
    const moves = [...host.querySelectorAll("details")].find((node) =>
      node.querySelector("summary")?.textContent?.startsWith("Moves"),
    )!;
    expect(
      [...moves.querySelectorAll("li > strong")].map(
        (node) => node.textContent,
      ),
    ).toEqual([
      "Retained · 100k",
      "TH 18 · TH18 · no weight",
      "TH 17 · TH17 · no weight",
      "Unknown TH · Town Hall unknown · no weight",
    ]);
    const totals = host.querySelector(".roster-plan-totals")!;
    expect(totals.textContent).toContain("1 of 4 weighed");
    expect(totals.textContent).toContain("→ 100k");
    expect(plan.placements.map((item) => item.tag)).toEqual([
      "#A",
      "#B",
      "#C",
      "#W",
    ]);
  } finally {
    await act(async () => root.unmount());
  }
});

it("explains why Main skips a no-weight account without changing the preview", async () => {
  const plan = {
    ...preview(),
    unassigned: [{ tag: "#C", reason: "missing_weight" }],
  };
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication") ? { published: null } : plan,
  );
  const { host, root, button } = await render();
  try {
    await act(async () => button("Preview placements").click());
    expect(host.textContent).toContain(
      "No weight leader · No weight · Main clans have a weight range",
    );
    expect(plan.unassigned).toEqual([{ tag: "#C", reason: "missing_weight" }]);
    expect(
      apiMock.mock.calls.some(([path]) => String(path).endsWith("auto-apply")),
    ).toBe(false);
  } finally {
    await act(async () => root.unmount());
  }
});

it.each([true, false])(
  "shows Not set up in the %s automatic placement chooser",
  async (automatic) => {
    apiMock.mockResolvedValue({ published: null });
    const snapshot = roster();
    snapshot.clans[0].capacity = null;
    snapshot.clans[0].effective_capacity = 50;
    const { host, root } = await render(automatic, "main", snapshot);
    try {
      expect(host.textContent).toContain("Not set up");
      expect(host.textContent).not.toContain("Unconfigured");
      expect(host.textContent).not.toContain("/50");
    } finally {
      await act(async () => root.unmount());
    }
  },
);

it("labels an unset clan in the Balance result without a fallback capacity", async () => {
  const snapshot = roster();
  snapshot.clans[0].capacity = null;
  snapshot.clans[0].effective_capacity = 50;
  snapshot.accounts[3].assigned_clan_tag = "#R";
  const plan = preview();
  plan.placements[0].assigned_clan_tag = "#U1";
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication") ? { published: null } : plan,
  );
  const { host, root, button } = await render(true, "main", snapshot);
  try {
    await act(async () => button("Preview placements").click());
    const card = [...host.querySelectorAll(".roster-plan-totals > div")].find(
      (card) =>
        card.querySelector("strong")?.textContent === "Ranked first in roster",
    )!;
    expect(card).toBeDefined();
    expect(card.textContent).toContain("1 → 0 · Not set up");
    expect(card.textContent).not.toContain("/50");
    expect(
      apiMock.mock.calls.some(([path]) => String(path).endsWith("auto-apply")),
    ).toBe(false);
  } finally {
    await act(async () => root.unmount());
  }
});

it("shows the unset source clan in an actual manual Balance result", async () => {
  const snapshot = roster();
  snapshot.clans[0].capacity = null;
  snapshot.clans[0].effective_capacity = 50;
  snapshot.accounts[3].assigned_clan_tag = "#R";
  const plan = preview();
  plan.placements[0].assigned_clan_tag = "#U1";
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication") ? { published: null } : plan,
  );
  const { host, root, button } = await render(false, "main", snapshot);
  try {
    const destinations = [
      ...host.querySelectorAll<HTMLInputElement>(
        ".roster-plan-clan input:not(:disabled)",
      ),
    ];
    expect(destinations).toHaveLength(2);
    for (const destination of destinations)
      await act(async () => destination.click());
    expect(button("Preview placements").disabled).toBe(false);
    await act(async () => button("Preview placements").click());
    const requests = apiMock.mock.calls.filter(([path]) =>
      String(path).endsWith("auto-preview"),
    );
    expect(requests).toHaveLength(1);
    expect(requests[0][2]).toMatchObject({ clan_tags: ["#U2", "#U1"] });
    const card = [...host.querySelectorAll(".roster-plan-totals > div")].find(
      (card) =>
        card.querySelector("strong")?.textContent === "Ranked first in roster",
    )!;
    expect(card).toBeDefined();
    expect(card.textContent).toContain("1 → 0 · Not set up");
    expect(card.textContent).not.toContain("/50");
    expect(
      apiMock.mock.calls.some(([path]) => String(path).endsWith("auto-apply")),
    ).toBe(false);
  } finally {
    await act(async () => root.unmount());
  }
});
