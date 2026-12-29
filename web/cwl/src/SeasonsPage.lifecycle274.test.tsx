// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { DashboardPermissions } from "./DashboardPermissions";
import SeasonsPage from "./SeasonsPage";
import type { Season } from "./api";
const { api, readiness } = vi.hoisted(() => ({
  api: vi.fn(),
  readiness: vi.fn(),
}));
vi.mock("./api", async (load) => ({ ...(await load<object>()), api }));
vi.mock("./seasonLifecycle", async (load) => ({
  ...(await load<object>()),
  loadLifecycleReadiness: readiness,
}));
vi.mock("./CwlPoolRoles", () => ({ default: () => null }));
const nov: Season = {
  id: 1,
  label: "2026-11",
  status: "draft",
  signup_open: false,
};
const dec: Season = {
  id: 2,
  label: "December 2026",
  status: "draft",
  signup_open: false,
};
async function mount({
  id = 2,
  open = false,
  published = false,
  blockers = [] as string[],
  warnings = [] as string[],
  allowed = true,
  deadline = null as string | null,
  readFails = false,
  bonusFails = false,
  extraSeasons = [] as Season[],
} = {}) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  api.mockClear();
  readiness.mockImplementation(async (_id, onPublication) => {
    if (bonusFails) throw new Error("bonus unavailable");
    onPublication?.(readFails ? "unavailable" : published);
    if (readFails) throw new Error("offline");
    return { published, blockers, warnings };
  });
  const seasons = [
    nov,
    { ...dec, signup_open: open, signup_deadline: deadline },
    ...extraSeasons,
  ];
  api.mockImplementation(async (path: string) =>
    path === "/seasons"
      ? { seasons, member_season: { season_id: id, revision: 4 } }
      : {
          signup_gate: {
            status: "held",
            season_id: 2,
            run_at: "2026-11-30T06:00:00Z",
          },
        },
  );
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider
        value={{ owner: allowed, permissions: [] }}
      >
        <SeasonsPage
          seasonId="1"
          seasons={seasons}
          memberSeason={{ season_id: id, revision: 4 }}
          onRefresh={async () => {}}
          onSeasonChange={() => {}}
          onClans={() => {}}
          onBusy={() => {}}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  return {
    host,
    cleanup: async () => {
      await act(async () => root.unmount());
      host.remove();
    },
  };
}
const button = (text: string, scope: ParentNode = document) =>
  Array.from(scope.querySelectorAll("button")).find(
    (b) => b.textContent === text,
  )!;
it.each([false, true])(
  "member card ignores manually selected November; next signup action (%s)",
  async (open) => {
    const { host, cleanup } = await mount({ open });
    try {
      expect(host.querySelector(".card h2")?.textContent).toBe("December 2026");
      expect(host.textContent).not.toContain("Season selector");
      expect(
        button(open ? "Close signups" : "Open signups", host),
      ).toBeTruthy();
      expect(button("Lock November 2026", host)).toBeUndefined();
      expect(host.textContent).toContain("November 2026 · Not locked");
      if (!open)
        expect(host.textContent).toContain("will wait. Signups are closed.");
    } finally {
      await cleanup();
    }
  },
);
it("NULL fallback shows and opens newest season through existing confirmation", async () => {
  const { host, cleanup } = await mount({ id: null as unknown as number });
  try {
    expect(host.querySelector(".season-facts")?.textContent).toContain(
      "MembersHidden",
    );
    await act(async () => button("Show and open signups", host).click());
    expect(document.querySelector("dialog")?.textContent).toContain(
      "Show it to members and open signups?",
    );
    expect(api.mock.calls.every((c) => !c[1])).toBe(true);
  } finally {
    await cleanup();
  }
});
it("missing member ID fails closed instead of guessing selected/newest", async () => {
  const { host, cleanup } = await mount({ id: 99 });
  try {
    expect(host.textContent).toContain("Member season unavailable");
    expect(button("Open signups", host)).toBeUndefined();
  } finally {
    await cleanup();
  }
});
it.each([false, true])(
  "Start label explains rollover and gold requires publication (%s)",
  async (published) => {
    const { host, cleanup } = await mount({ published });
    try {
      expect(button("Create January 2027", host)).toBeUndefined();
      const start = button("Start January 2027", host);
      expect(start).toBeTruthy();
      expect(start.className.includes("primary")).toBe(published);
      expect(host.textContent).toContain(
        "After you start, members see January 2027. December 2026 stays saved.",
      );
    } finally {
      await cleanup();
    }
  },
);
it("Start dialog warns on unrecorded bonuses but keeps Start enabled", async () => {
  const { host, cleanup } = await mount({
    published: true,
    warnings: ["Fixture clan: bonuses"],
  });
  try {
    await act(async () => button("Start January 2027", host).click());
    const dialog = document.querySelector("dialog")!;
    expect(dialog.textContent).toContain("Bonuses not recorded");
    expect(dialog.textContent).toContain("Fixture clan: bonuses");
    expect(dialog.textContent).not.toContain("Finish these first");
    expect(button("Start January 2027", dialog).disabled).toBe(false);
  } finally {
    await cleanup();
  }
});
it("Start dialog blocks missing results with Finish these first", async () => {
  const { host, cleanup } = await mount({
    published: true,
    blockers: ["Fixture clan: results"],
  });
  try {
    await act(async () => button("Start January 2027", host).click());
    const dialog = document.querySelector("dialog")!;
    expect(dialog.textContent).toContain("Finish these first");
    expect(button("Start January 2027", dialog).disabled).toBe(true);
  } finally {
    await cleanup();
  }
});
it("restricted staff cannot mutate lifecycle", async () => {
  const { host, cleanup } = await mount({ allowed: false });
  try {
    expect(button("Open signups", host)).toBeUndefined();
    expect(button("Start January 2027", host)).toBeUndefined();
  } finally {
    await cleanup();
  }
});

it.each([false, true])(
  "retains old Start context through lock failure, refresh and remount; explicit retry only locks old month (%s)",
  async (openNow) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    sessionStorage.clear();
    readiness.mockResolvedValue({
      published: true,
      blockers: [],
      warnings: [],
    });
    let snapshot = {
      seasons: [nov, dec],
      member_season: { season_id: 1, revision: 4 },
    };
    let failLock = true;
    const selected = vi.fn();
    api
      .mockReset()
      .mockImplementation(
        async (
          path: string,
          method?: string,
          _body?: Record<string, unknown>,
        ) => {
          if (!method)
            return path === "/seasons" ? structuredClone(snapshot) : {};
          if (path === "/member-season")
            snapshot.member_season = { season_id: 2, revision: 5 };
          if (path === "/seasons/2")
            snapshot.seasons = snapshot.seasons.map((row) =>
              row.id === 2 ? { ...row, signup_open: true } : row,
            );
          if (path === "/seasons/1") {
            if (failLock) throw new Error("Lock failed");
            snapshot.seasons = snapshot.seasons.map((row) =>
              row.id === 1 ? { ...row, status: "archived" } : row,
            );
          }
          return {};
        },
      );
    function Fixture() {
      const [value, setValue] = useState(structuredClone(snapshot));
      return (
        <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
          <SeasonsPage
            actorId="staff-fixture"
            seasonId="1"
            seasons={value.seasons}
            memberSeason={value.member_season}
            onSeasonChange={selected}
            onRefresh={async () => setValue(structuredClone(snapshot))}
            onBusy={() => {}}
          />
        </DashboardPermissions.Provider>
      );
    }
    const host = document.createElement("div");
    document.body.append(host);
    let root = createRoot(host);
    const writes = () =>
      api.mock.calls
        .filter((call) => call[1])
        .map((call) => `${call[1]} ${call[0]}`);
    try {
      await act(async () => root.render(<Fixture />));
      await act(async () => button("Start December 2026", host).click());
      if (openNow)
        await act(async () =>
          document
            .querySelector<HTMLInputElement>("dialog input[type=checkbox]")!
            .click(),
        );
      const confirm = button(
        "Start December 2026",
        document.querySelector("dialog")!,
      );
      await act(async () => {
        confirm.click();
        confirm.click();
      });
      expect(host.textContent).toContain("Done:");
      expect(host.textContent).toContain("Not done: lock the previous month.");
      expect(button("Start January 2027", host).disabled).toBe(true);
      expect(button("Retry Start December 2026", host)).toBeTruthy();
      expect(selected).not.toHaveBeenCalled();
      const before = writes();
      await act(async () => root.unmount());
      root = createRoot(host);
      await act(async () => root.render(<Fixture />));
      expect(writes()).toEqual(before);
      failLock = false;
      await act(async () => button("Retry Start December 2026", host).click());
      expect(
        document.querySelector<HTMLInputElement>("dialog input[type=checkbox]")
          ?.checked,
      ).toBe(openNow);
      await act(async () =>
        button(
          "Retry Start December 2026",
          document.querySelector("dialog")!,
        ).click(),
      );
      expect(writes()).toEqual([
        "PUT /member-season",
        ...(openNow ? ["PATCH /seasons/2"] : []),
        "PATCH /seasons/1",
        "PATCH /seasons/1",
      ]);
      expect(host.querySelector('[aria-label="Unfinished Start"]')).toBeNull();
      expect(button("Start January 2027", host).disabled).toBe(false);
      // After Start, staff pages follow the new member month.
      expect(selected).toHaveBeenLastCalledWith("2");
    } finally {
      await act(async () => root.unmount());
      host.remove();
      sessionStorage.clear();
    }
  },
);

it("NULL hidden already-open month offers Show to members via show-only fix", async () => {
  const { host, cleanup } = await mount({
    id: null as unknown as number,
    open: true,
  });
  try {
    await act(async () => button("Show to members", host).click());
    expect(button("Close signups", host)).toBeUndefined();
    expect(document.querySelector("dialog")?.textContent).toContain(
      "Show it to members?",
    );
    expect(
      button("Show to members", document.querySelector("dialog")!),
    ).toBeTruthy();
  } finally {
    await cleanup();
  }
});

it("keeps one secondary Close signups action after publication while Start remains gold", async () => {
  const { host, cleanup } = await mount({ open: true, published: true });
  try {
    const close = button("Close signups", host);
    expect(close).toBeDefined();
    expect(close.classList.contains("is-primary")).toBe(false);
    expect(
      button("Start January 2027", host).classList.contains("is-primary"),
    ).toBe(true);
    expect(
      [...host.querySelectorAll("button")].filter(
        (b) => b.textContent === "Close signups",
      ),
    ).toHaveLength(1);
  } finally {
    await cleanup();
  }
});

it("shows a passed deadline in the season card with one Close signups action", async () => {
  const { host, cleanup } = await mount({
    open: true,
    published: true,
    deadline: "2020-01-01T12:00:00Z",
  });
  try {
    expect(host.querySelector(".card")?.textContent).toContain(
      "Signup deadline passed",
    );
    expect(
      [...host.querySelectorAll("button")].filter(
        (b) => b.textContent === "Close signups",
      ),
    ).toHaveLength(1);
  } finally {
    await cleanup();
  }
});
it("shows publication unavailable when the status read fails", async () => {
  const { host, cleanup } = await mount({ readFails: true });
  try {
    expect(host.querySelector(".season-facts")?.textContent).toContain(
      "RosterUnavailable",
    );
  } finally {
    await cleanup();
  }
});

it.each([false, true])(
  "hidden open season keeps Show and one Close when deadline or published (%s)",
  async (published) => {
    const { host, cleanup } = await mount({
      id: null as unknown as number,
      open: true,
      published,
      deadline: published ? null : "2020-01-01T12:00:00Z",
    });
    try {
      expect(button("Show to members", host)).toBeDefined();
      expect(
        [...host.querySelectorAll("button")].filter(
          (b) => b.textContent === "Close signups",
        ),
      ).toHaveLength(1);
    } finally {
      await cleanup();
    }
  },
);
it("bonus failure leaves pending publication Checking until its own read completes", async () => {
  const { host, cleanup } = await mount({ bonusFails: true });
  try {
    expect(host.querySelector(".season-facts")?.textContent).toContain(
      "RosterChecking…",
    );
    expect(button("Open signups", host)).toBeUndefined();
    await act(async () => readiness.mock.calls.at(-1)![1](true));
    expect(host.querySelector(".season-facts")?.textContent).toContain(
      "RosterPublished",
    );
  } finally {
    await cleanup();
  }
});
it.each([2, null])(
  "does not offer an opening action after an unavailable publication read (%s)",
  async (id) => {
    const { host, cleanup } = await mount({
      id: id as number,
      readFails: true,
    });
    try {
      expect(button("Open signups", host)).toBeUndefined();
      expect(button("Show and open signups", host)).toBeUndefined();
    } finally {
      await cleanup();
    }
  },
);

it("hidden open season closes through a confirmation that preserves its hidden visibility", async () => {
  const { host, cleanup } = await mount({
    id: null as unknown as number,
    open: true,
    published: true,
  });
  api.mockClear();
  try {
    await act(async () => button("Close signups", host).click());
    const dialog = document.querySelector("dialog")!;
    expect(dialog.textContent).toContain(
      "The season stays hidden from members.",
    );
    expect(dialog.textContent).not.toContain(
      "The season stays visible to members.",
    );
    await act(async () => button("Close signups", dialog).click());
    const writes = api.mock.calls.filter(
      ([, method]) => method === "PATCH" || method === "PUT",
    );
    expect(writes).toEqual([
      [
        "/seasons/2",
        "PATCH",
        { signup_open: false, expected_signup_open: true },
      ],
    ]);
  } finally {
    await cleanup();
  }
});

it("returns Cancel focus to the Close opener after the season check disables it", async () => {
  const { host, cleanup } = await mount({ open: true, published: true });
  try {
    const opener = button("Close signups", host);
    opener.focus();
    let resolve!: (value: unknown) => void;
    api.mockImplementation(
      async () =>
        new Promise((yes) => {
          resolve = yes;
        }),
    );
    await act(async () => opener.click());
    expect(opener.disabled).toBe(true);
    opener.blur();
    await act(async () =>
      resolve({
        seasons: [{ ...dec, signup_open: true }],
        member_season: { season_id: 2, revision: 4 },
      }),
    );
    await act(async () =>
      button("Cancel", document.querySelector("dialog")!).click(),
    );
    await act(async () => new Promise((yes) => setTimeout(yes, 30)));
    expect(document.activeElement).toBe(opener);
  } finally {
    await cleanup();
  }
});

it.each(
  [false, true].flatMap((published) =>
    [false, true].map((shown) => ({ published, shown })),
  ),
)(
  "closed signup action respects shown/published flags %#",
  async ({ published, shown }) => {
    const { host, cleanup } = await mount({
      id: shown ? 2 : (null as unknown as number),
      published,
    });
    try {
      expect(!!button("Open signups", host)).toBe(shown && !published);
      expect(!!button("Show and open signups", host)).toBe(!shown);
    } finally {
      await cleanup();
    }
  },
);
it.each(
  [false, true].flatMap((published) =>
    [false, true].flatMap((shown) =>
      [false, true].map((due) => ({ published, shown, due })),
    ),
  ),
)(
  "keeps the intended gold signup priority %#",
  async ({ published, shown, due }) => {
    const { host, cleanup } = await mount({
      id: shown ? 2 : (null as unknown as number),
      published,
      open: true,
      deadline: due ? "2020-01-01T12:00:00Z" : null,
    });
    try {
      const show = button("Show to members", host),
        close = button("Close signups", host);
      if (show) expect(show.classList.contains("is-primary")).toBe(!due);
      if (close)
        expect(close.classList.contains("is-primary")).toBe(
          due || (shown && !published),
        );
    } finally {
      await cleanup();
    }
  },
);
it("keeps one closed notice after Seasons refresh changes its open flag", async () => {
  api.mockClear();
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  let open = true;
  readiness.mockImplementation(async (_id, callback) => {
    callback?.(true);
    return { published: true, blockers: [], warnings: [] };
  });
  api.mockImplementation(async (path: string, method?: string) => {
    if (method === "PATCH") open = false;
    return path === "/seasons"
      ? {
          seasons: [{ ...dec, signup_open: open }],
          member_season: { season_id: 2, revision: 4 },
        }
      : {};
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  function Fixture() {
    const [flag, setFlag] = useState(true);
    return (
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <SeasonsPage
          seasonId="2"
          seasons={[{ ...dec, signup_open: flag }]}
          memberSeason={{ season_id: 2, revision: 4 }}
          onRefresh={async () => setFlag(open)}
          onSeasonChange={() => {}}
          onBusy={() => {}}
        />
      </DashboardPermissions.Provider>
    );
  }
  try {
    await act(async () => root.render(<Fixture />));
    await act(async () => button("Close signups", host).click());
    await act(async () =>
      button("Close signups", document.querySelector("dialog")!).click(),
    );
    expect(
      [...host.querySelectorAll('[role="status"]')].filter(
        (node) => node.textContent === "Signups closed.",
      ),
    ).toHaveLength(1);
    open = true;
    await act(async () =>
      host
        .querySelector<HTMLButtonElement>('button[aria-label="Refresh"]')!
        .click(),
    );
    expect(host.textContent).not.toContain("Signups closed.");
    expect(button("Close signups", host)).toBeDefined();
    expect(
      api.mock.calls.filter(([, method]) => method === "PATCH"),
    ).toHaveLength(1);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

it.each([0, 1, 5, 6, 20])(
  "396D start lists keep %s clan lines separate and disclose only after five",
  async (count) => {
    const blockers = Array.from(
      { length: count },
      (_, i) => `Lazy .${i + 1} · results`,
    );
    const warnings = Array.from(
      { length: count },
      (_, i) => `Main .${i + 1} · bonuses`,
    );
    const { host, cleanup } = await mount({
      published: true,
      blockers,
      warnings,
    });
    try {
      await act(async () => button("Start January 2027", host).click());
      const dialog = document.querySelector("dialog")!;
      const lists = [...dialog.querySelectorAll(".season-start-readiness")];
      expect(lists).toHaveLength(count ? 2 : 0);
      for (const [index, list] of lists.entries()) {
        expect(list.firstElementChild?.tagName).toBe("H3");
        const lines = index ? warnings : blockers;
        expect(
          [...list.querySelectorAll("li")].map((row) => row.textContent),
        ).toEqual(lines.slice(0, 5));
        expect(list.querySelector("button") !== null).toBe(count > 5);
        if (count > 5) {
          const toggle = button(`Show all (${count})`, list);
          await act(async () => toggle.click());
          expect(
            [...list.querySelectorAll("li")].map((row) => row.textContent),
          ).toEqual(lines);
          await act(async () => button("Show fewer", list).click());
          expect(list.querySelectorAll("li")).toHaveLength(5);
        }
      }
      expect(button("Start January 2027", dialog).disabled).toBe(count > 0);
      expect(api.mock.calls.some(([, method]) => method)).toBe(false);
    } finally {
      await cleanup();
    }
  },
);

it("396D slow start read shows only neutral checking and a failed read blocks", async () => {
  const { host, cleanup } = await mount({ published: true });
  let reject!: (error: Error) => void;
  readiness.mockImplementation(
    () =>
      new Promise((_, fail) => {
        reject = fail;
      }),
  );
  try {
    await act(async () => button("Start January 2027", host).click());
    const dialog = document.querySelector("dialog")!;
    expect(dialog.textContent).toContain("Checking results and bonuses…");
    expect(dialog.textContent).not.toContain("Finish these first");
    expect(dialog.querySelector('[role="alert"]')).toBeNull();
    expect(button("Start January 2027", dialog).disabled).toBe(true);
    await act(async () => reject(new Error("unavailable")));
    expect(dialog.querySelector('[role="alert"]')?.textContent).toBe(
      "Season status unavailable. Refresh before retrying.",
    );
    expect(button("Start January 2027", dialog).disabled).toBe(true);
    expect(api.mock.calls.some(([, method]) => method)).toBe(false);
  } finally {
    await cleanup();
  }
});

it.each([false, true])(
  "396D hidden published season has one gold action, deadline passed=%s",
  async (passed) => {
    const { host, cleanup } = await mount({
      id: null as unknown as number,
      open: true,
      published: true,
      deadline: passed ? "2020-01-01T12:00:00Z" : null,
    });
    try {
      const actions = host.querySelector(".season-signup-actions")!;
      const show = button("Show to members", actions),
        close = button("Close signups", actions);
      expect(show.classList.contains("is-primary")).toBe(!passed);
      expect(close.classList.contains("is-primary")).toBe(passed);
      expect(actions.querySelectorAll(".is-primary")).toHaveLength(1);
    } finally {
      await cleanup();
    }
  },
);

it("396D older seasons have their own card and the custom example follows the newest month", async () => {
  const { host, cleanup } = await mount({
    extraSeasons: [{ ...dec, id: 3, label: "2027-02" }],
  });
  try {
    expect(
      host
        .querySelector('[aria-label="Older seasons"]')
        ?.classList.contains("card"),
    ).toBe(true);
    expect(host.querySelector("summary")?.textContent).toBe(
      "Create a different month",
    );
    expect(
      host.querySelector("input[placeholder]")?.getAttribute("placeholder"),
    ).toBe("March 2027");
  } finally {
    await cleanup();
  }
});
