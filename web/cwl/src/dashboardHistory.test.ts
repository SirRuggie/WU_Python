import { describe, expect, it, vi } from "vitest";
import {
  DashboardHistory,
  dashboardTarget,
  dashboardPath,
} from "./dashboardHistory";
import { loginPath } from "./memberLinks";
import { parseActivityFilters } from "./strikeActivityFilters";
function fixture() {
  const entries = [{ state: null as unknown, url: "/" }];
  let cursor = 0;
  const movements: number[] = [];
  const port = {
    get state() {
      return entries[cursor].state;
    },
    replaceState(state: unknown, _unused: string, url?: string | URL | null) {
      entries[cursor] = { state, url: String(url || entries[cursor].url) };
    },
    pushState(state: unknown, _unused: string, url?: string | URL | null) {
      entries.splice(++cursor);
      entries.push({ state, url: String(url) });
    },
    go(delta: number) {
      movements.push(delta);
      cursor += delta;
    },
  };
  const controller = new DashboardHistory(port);
  return {
    controller,
    port,
    entries,
    movements,
    travel(delta: number) {
      cursor += delta;
      return port.state;
    },
    current: () => entries[cursor],
  };
}
describe("dashboard browser history", () => {
  it("accepts internal staff routes and seasons while retaining the OAuth member allowlist", () => {
    expect(dashboardTarget("?view=clan-management&season=12")).toEqual({
      view: "clan-management",
      season: "12",
    });
    expect(dashboardTarget("?view=https://evil.test&season=bad")).toEqual({
      view: "home",
      season: "",
    });
    expect(dashboardTarget("?view=signups&season=12")).toEqual({
      view: "signup",
      season: "12",
    });
    expect(loginPath("?view=access&season=12", false)).toBe(
      "/api/cwl/auth/discord?view=access",
    );
  });
  it("ignores same-index overlay history entries without invoking the dirty-route guard", () => {
    const f = fixture();
    f.controller.write({ view: "roster", season: "12" }, true);
    const allow = () => {
      throw Error("A same-route overlay must not prompt");
    };
    expect(
      f.controller.pop({ wuDashboardIndex: 1, wuActionPanel: "assign" }, allow),
    ).toBe(false);
    expect(f.current().url).toContain("roster");
  });
  it("records visits, updates season in place, and accepts Back and Forward", () => {
    const f = fixture();
    f.controller.write({ view: "tickets", season: "12" }, true);
    f.controller.write({ view: "reminders", season: "12" }, true);
    f.controller.write({ view: "reminders", season: "13" }, false);
    expect(f.entries).toHaveLength(3);
    expect(f.controller.pop(f.travel(-1), () => true)).toBe(true);
    expect(f.current().url).toContain("tickets");
    expect(f.controller.pop(f.travel(1), () => true)).toBe(true);
    expect(f.current().url).toContain("season=13");
  });
  it("cancels multi-entry Back without losing the current draft or forward stack", () => {
    const f = fixture();
    f.controller.write({ view: "tickets", season: "" }, true);
    f.controller.write({ view: "reminders", season: "12" }, true);
    expect(f.controller.pop(f.travel(-2), () => false)).toBe(false);
    expect(f.movements).toEqual([2]);
    expect(f.controller.pending).toBe(true);
    f.controller.write({ view: "home", season: "" }, true);
    expect(f.entries).toHaveLength(3);
    expect(
      f.controller.pop(f.port.state, () => {
        throw Error("Must not prompt twice");
      }),
    ).toBe(false);
    expect(f.controller.pending).toBe(false);
    expect(f.current().url).toContain("reminders");
  });
  it("handles a queued second Back while restoring a canceled visit", () => {
    const f = fixture();
    f.controller.write({ view: "tickets", season: "" }, true);
    f.controller.write({ view: "reminders", season: "12" }, true);
    f.controller.pop(f.travel(-1), () => false);
    expect(
      f.controller.pop(f.travel(-2), () => {
        throw Error("Must not prompt during restoration");
      }),
    ).toBe(false);
    expect(f.current().url).toContain("reminders");
    f.controller.pop(f.port.state, () => true);
    expect(f.controller.pending).toBe(false);
  });
  it("cancels Forward and allows subsequent Back after cancellation", () => {
    const f = fixture();
    f.controller.write({ view: "tickets", season: "" }, true);
    f.controller.pop(f.travel(-1), () => true);
    expect(f.controller.pop(f.travel(1), () => false)).toBe(false);
    expect(f.movements).toEqual([-1]);
    f.controller.pop(f.port.state, () => true);
    expect(f.controller.pop(f.travel(1), () => true)).toBe(true);
    expect(f.controller.pop(f.travel(-1), () => true)).toBe(true);
  });
});

it("preserves announcement steps while rejecting arbitrary step values", () => {
  expect(dashboardTarget("?view=publication&season=12&step=announce")).toEqual({
    view: "publication",
    season: "12",
    step: "announce",
  });
  expect(dashboardTarget("?view=publication&step=unsafe")).toEqual({
    view: "publication",
    season: "",
  });
  const history = fixture();
  history.controller.write(
    { view: "publication", season: "12", step: "announce" },
    true,
  );
  expect(history.current().url).toBe("/cwl/publish?step=announce&season=12");
});

it("uses clean member paths and only retains seasons on CWL staff pages", () => {
  for (const [view, path] of [
    ["signup", "/signup"],
    ["assignments", "/assignments"],
    ["todo", "/tasks"],
    ["home", "/"],
    ["events", "/events"],
    ["wars", "/wars"],
    ["search", "/search"],
    ["bases", "/bases"],
  ] as const) {
    expect(dashboardPath({ view, season: "1" })).toBe(path);
    expect(dashboardTarget("", path).view).toBe(view);
  }
  expect(dashboardPath({ view: "clan-management", season: "1" })).toBe(
    "/clans",
  );
  expect(dashboardPath({ view: "roster", season: "2" })).toBe(
    "/cwl/roster?season=2",
  );
});

it("uses a clean clan weight path and preserves old entry links", () => {
  expect(dashboardPath({ view: "weight-trial", season: "1" })).toBe(
    "/clan-weights",
  );
  for (const path of [
    "/clan-weights",
    "/weight",
    "/weights",
    "/weight-trial",
  ]) {
    expect(dashboardTarget("", path).view).toBe("weight-trial");
  }
  expect(dashboardTarget("?view=weight-trial&season=1").view).toBe(
    "weight-trial",
  );
});

it("gives saved signups a distinct history entry and restores the tab on Back/Forward", () => {
  const f = fixture();
  f.controller.write({ view: "signup", season: "99" }, true);
  f.controller.write(
    { view: "signup", season: "99", signupPanel: "saved" },
    true,
  );
  expect(f.current().url).toBe("/my-signups");
  expect(dashboardTarget("", f.current().url)).toEqual({
    view: "signup",
    season: "",
    signupPanel: "saved",
  });
  expect(f.controller.pop(f.travel(-1), () => true)).toBe(true);
  expect(f.current().url).toBe("/signup");
  expect(dashboardTarget("", f.current().url).signupPanel).toBeUndefined();
  expect(f.controller.pop(f.travel(1), () => true)).toBe(true);
  expect(f.current().url).toBe("/my-signups");
});
it("normalizes member trailing slashes without overriding path with a conflicting view", () => {
  for (const [path, view] of [
    ["/signup/", "signup"],
    ["/assignments/", "assignments"],
    ["/tasks/", "todo"],
    ["/wars/", "wars"],
    ["/events/", "events"],
    ["/search/", "search"],
  ] as const) {
    expect(dashboardTarget("?view=roster", path).view).toBe(view);
    expect(dashboardPath(dashboardTarget("?season=999", path))).toBe(
      path.slice(0, -1),
    );
  }
});

it("round trips every staff CWL destination, including legacy links and OAuth returns", async () => {
  const { cwlPaths } = await import("./staffLinks");
  for (const [view, path] of Object.entries(cwlPaths)) {
    const legacy = dashboardTarget(`?view=${view}&season=12`);
    const expected = dashboardPath(legacy);
    // Two older addresses open pages that moved: Build roster and Results & bonuses.
    const canonical =
      view === "manage-signups"
        ? "roster"
        : view === "bonuses"
          ? "participation"
          : view;
    expect(
      expected.startsWith(
        view === "manage-signups"
          ? "/cwl/roster"
          : view === "bonuses"
            ? "/cwl/results"
            : path,
      ),
    ).toBe(true);
    for (const suffix of ["", "/"]) {
      const target = dashboardTarget("?view=access&season=12", path + suffix);
      expect(target.view).toBe(canonical);
      expect(dashboardPath(target)).toBe(expected);
      expect(loginPath("?view=access&season=12", false, path + suffix)).toBe(
        `/api/cwl/auth/discord?view=${canonical}&season=12`,
      );
    }
  }
  expect(
    dashboardTarget("?view=publication&step=announce", "/cwl/roster").step,
  ).toBeUndefined();
  expect(
    dashboardPath(dashboardTarget("?step=announce&season=12", "/cwl/publish")),
  ).toBe("/cwl/publish?step=announce&season=12");
  expect(loginPath("?season=bad&step=unsafe", false, "/cwl/publish")).toBe(
    "/api/cwl/auth/discord?view=publication",
  );
  expect(loginPath("?view=roster", false, "/tasks")).toBe(
    "/api/cwl/auth/discord?view=todo",
  );
});

it("restores bounded activity context only for its own destination", async () => {
  const { activityContext } = await import("./dashboardHistory");
  const state = {
    wuActivity: { view: "todo", filter: "#ABC123", kind: "cwl" },
  };
  expect(activityContext(state, "todo")).toEqual({
    activityFilter: "#ABC123",
    activityKind: "cwl",
  });
  expect(activityContext(state, "wars")).toEqual({});
  expect(activityContext(state, "signup")).toEqual({});
  expect(
    activityContext(
      { wuActivity: { view: "todo", filter: "<script>", kind: "evil" } },
      "todo",
    ),
  ).toEqual({ activityFilter: "" });
  expect(
    dashboardPath({
      view: "todo",
      season: "",
      activityFilter: "#ABC123",
      activityKind: "cwl",
    }),
  ).toBe("/tasks?filter=%23ABC123");
});

it("keeps each task handoff with its history entry through Back and Forward", async () => {
  const { activityContext } = await import("./dashboardHistory");
  const f = fixture();
  f.controller.write({ view: "wars", season: "", activityKind: "cwl" }, true);
  f.controller.write(
    { view: "todo", season: "", activityKind: "cwl", activityFilter: "#ABC" },
    true,
  );
  f.controller.write({ view: "home", season: "" }, true);
  expect(f.controller.pop(f.travel(-1), () => true)).toBe(true);
  expect(activityContext(f.current().state, "todo")).toEqual({
    activityFilter: "#ABC",
    activityKind: "cwl",
  });
  expect(f.controller.pop(f.travel(-1), () => true)).toBe(true);
  expect(activityContext(f.current().state, "wars")).toEqual({
    activityFilter: "",
    activityKind: "cwl",
  });
  expect(f.controller.pop(f.travel(1), () => true)).toBe(true);
  expect(activityContext(f.current().state, "todo").activityFilter).toBe(
    "#ABC",
  );
});

it.each([false, true])(
  "tour Back restores its own entry without replacing a prior entry (legacy=%s)",
  (legacy) => {
    const f = fixture();
    f.controller.write({ view: "signup", season: "" }, true);
    if (legacy) f.entries[0].state = null;
    const prior = { ...f.entries[0] };
    const state = f.travel(-1);
    f.controller.restoreTourEntry(state);
    expect(f.controller.pending).toBe(true);
    expect(f.movements).toEqual([1]);
    expect(f.controller.pop(f.port.state, () => true)).toBe(false);
    expect(f.controller.pending).toBe(false);
    f.controller.write({ view: "signup", season: "" }, false);
    expect(f.entries[0]).toEqual(prior);
    expect(f.entries).toHaveLength(2);
    expect(f.current().url).toBe("/signup");
  },
);

it("round-trips only a valid replacement clan and never carries it into other destinations", () => {
  const route = dashboardTarget("?clan=%23Q2Y", "/clans/replacements");
  expect(route).toEqual({
    view: "replacements",
    season: "",
    replacementClan: "#Q2Y",
  });
  expect(dashboardPath(route)).toBe("/replacements?clan=%23Q2Y");
  expect(
    dashboardTarget("?clan=https://evil.test", "/clans/replacements")
      .replacementClan,
  ).toBeUndefined();
  expect(dashboardPath({ ...route, view: "strikes" })).toBe("/strikes");
  expect(
    dashboardTarget("?clan=%23Q2Y", "/clans/strikes").replacementClan,
  ).toBeUndefined();
});

it("keeps encoded clan/player weight targets across path roundtrips", () => {
  const route = {
    view: "weight-trial" as const,
    season: "",
    weightPlayer: "#P2Y",
    weightClan: "#R2Y",
  };
  const path = dashboardPath(route);
  expect(path).toBe("/clan-weights?player=%23P2Y&clan=%23R2Y");
  expect(
    dashboardTarget(path.slice(path.indexOf("?")), "/clan-weights"),
  ).toEqual(route);
  expect(
    dashboardTarget("?player=https://evil.example&clan=bad", "/clan-weights")
      .weightPlayer,
  ).toBeUndefined();
});

it("round-trips replacement clan and player targets without losing the flow origin", () => {
  const target = dashboardTarget(
    "?clan=%23R2Y&tag=%23P2Y&from=strikes",
    "/clans/replacements",
  );
  expect(target).toMatchObject({
    replacementClan: "#R2Y",
    replacementTag: "#P2Y",
    flowFrom: "strikes",
  });
  expect(
    dashboardTarget(
      new URL(dashboardPath(target), "https://test.invalid").search,
      "/clans/replacements",
    ),
  ).toEqual(target);
  expect(
    dashboardTarget("?tag=%23P2Y&from=replacements", "/clans/strikes"),
  ).toMatchObject({ strikeTag: "#P2Y", flowFrom: "replacements" });
  expect(
    dashboardTarget("?tag=not-a-tag&from=home", "/clans/replacements")
      .replacementTag,
  ).toBeUndefined();
});

it("round-trips family clan routes without stealing Strikes or Replacements", () => {
  for (const path of [
    "/clans/%23P0LYQ/logs",
    "/clans/history",
    "/clans/%23P0LYQ",
    "/clans/%23P0LYQ/war-reminders",
    "/clans/%23P0LYQ/roles",
  ]) {
    const route = dashboardTarget("", path);
    expect(route.view).toBe("clan-management");
    expect(dashboardPath(route)).toBe(path);
  }
  expect(dashboardTarget("", "/clans/strikes").view).toBe("strikes");
  expect(dashboardTarget("", "/clans/replacements").view).toBe("replacements");
  expect(dashboardTarget("", "/clans/%ZZ").view).toBe("home");
  expect(dashboardTarget("", "/clans/%23P0LYQ/not-a-section").view).toBe(
    "home",
  );
});

it("preserves the activity tab and every threshold through route and login state", () => {
  const query =
    "?activity_view=all&wars=5&quiet=14&raids=2&priority=high&min_weight=100000&max_weight=150000&direction=asc&sort=weight&no_activity=1";
  const route = dashboardTarget(query, "/strikes");
  expect(route.view).toBe("strikes");
  const restored = new URL(dashboardPath(route), "https://fixture");
  for (const [key, value] of new URLSearchParams(query))
    expect(restored.searchParams.get(key)).toBe(value);
  const login = new URL(loginPath(query, false, "/strikes"), "https://fixture");
  expect(login.searchParams.get("view")).toBe("strikes");
  for (const [key, value] of new URLSearchParams(query))
    expect(login.searchParams.get(key)).toBe(value);
});

describe("moderation member timeline route", () => {
  const id = "123456789012345678";
  it("parses the member URL into the moderation view", () => {
    expect(dashboardTarget("", `/server/moderation/member/${id}`)).toEqual(
      expect.objectContaining({ view: "moderation", moderationMember: id }),
    );
    expect(
      dashboardTarget("", `/server/moderation/member/${id}/`).moderationMember,
    ).toBe(id);
  });

  it("ignores malformed member ids and the plain moderation URL", () => {
    expect(
      dashboardTarget("", "/server/moderation/member/123").moderationMember,
    ).toBeUndefined();
    expect(
      dashboardTarget("", "/server/moderation/member/abc12345678901234").view,
    ).toBe("home");
    const plain = dashboardTarget("", "/server/moderation");
    expect(plain.view).toBe("moderation");
    expect(plain.moderationMember).toBeUndefined();
  });

  it("round-trips through dashboardPath", () => {
    const path = dashboardPath({
      view: "moderation",
      season: "",
      moderationMember: id,
    });
    expect(path).toBe(`/server/moderation/member/${id}`);
    expect(dashboardTarget("", path).moderationMember).toBe(id);
    expect(dashboardPath({ view: "moderation", season: "" })).toBe(
      "/server/moderation",
    );
  });
});

describe("Find slots links", () => {
  const link =
    "?slot_weight=143000&slot_weight=173000&slot_clan=%23PQQ&slot_clan=%23PRR&slot_member=100000000000000001";
  it("keeps every repeated slot value through the route and back to the path", () => {
    const route = dashboardTarget(
      `?view=replacements&${link.slice(1)}`,
      "/strikes",
    );
    expect(route.view).toBe("strikes");
    expect(
      new URLSearchParams(route.strikeState).getAll("slot_weight"),
    ).toEqual(["143000", "173000"]);
    const path = dashboardPath(route);
    const params = new URLSearchParams(path.split("?")[1]);
    expect(params.getAll("slot_weight")).toEqual(["143000", "173000"]);
    expect(params.getAll("slot_clan")).toEqual(["#PQQ", "#PRR"]);
    expect(params.get("slot_member")).toBe("100000000000000001");
  });
  it.each([
    ["?view=replacements", []],
    ["?view=replacements&slot_clan=%23PQQ", [["slot_clan", "#PQQ"]]],
    [
      "?view=replacements&slot_member=100000000000000001",
      [["slot_member", "100000000000000001"]],
    ],
  ])("a Discord link %s opens the Replacements tab", (search, extra) => {
    const route = dashboardTarget(search, "/strikes");
    expect(route.view).toBe("strikes");
    const params = new URLSearchParams(route.strikeState);
    expect(params.get("activity_view")).toBe("replacements");
    for (const [key, value] of extra) expect(params.get(key)).toBe(value);
    const filters = parseActivityFilters(`?${route.strikeState}`);
    expect(filters.view).toBe("replacements");
    expect(filters.slotWeights).toEqual([]);
    const back = new URLSearchParams(dashboardPath(route).split("?")[1]);
    expect(back.get("activity_view")).toBe("replacements");
  });
  it("keeps repeated slot values through sign-in", () => {
    const path = loginPath(
      `?view=replacements&${link.slice(1)}`,
      false,
      "/strikes",
    );
    const params = new URLSearchParams(path.split("?")[1]);
    expect(params.getAll("slot_weight")).toEqual(["143000", "173000"]);
    expect(params.get("clans")).toBe("#PQQ,#PRR");
  });
  it("preserves legacy Town Hall through sign-in and gives canonical filters precedence", () => {
    const legacy = new URLSearchParams(
      loginPath("?slot_th=13&slot_clan=%23PQQ", false, "/strikes").split(
        "?",
      )[1],
    );
    expect(legacy.get("th")).toBe("13");
    expect(legacy.get("clans")).toBe("#PQQ");
    expect(legacy.has("slot_th")).toBe(false);
    expect(legacy.has("slot_clan")).toBe(false);
    const mixed = new URLSearchParams(
      loginPath(
        "?th=&clans=&slot_th=13&slot_clan=%23PQQ",
        false,
        "/strikes",
      ).split("?")[1],
    );
    expect(mixed.has("th")).toBe(false);
    expect(mixed.has("clans")).toBe(false);
  });
});

it("round trips Town Hall record paths and safe old weight aliases", () => {
  for (const suffix of ["", "/settings", "/add", "/1", "/19", "/99"]) {
    const path = `/manage/town-halls${suffix}`;
    const target = dashboardTarget("?view=access", path);
    expect(target.view).toBe("fwa-settings");
    expect(target.townHallPath).toBe(path);
    expect(dashboardPath(target)).toBe(path);
  }
  for (const old of ["/fwa_weight/19", "/manage/operations/fwa_weight/19"]) {
    expect(dashboardPath(dashboardTarget("", old))).toBe(
      "/manage/town-halls/19",
    );
  }
  expect(
    dashboardTarget("", "/manage/town-halls/01").townHallPath,
  ).toBeUndefined();
  expect(
    dashboardPath({
      view: "fwa-settings",
      season: "",
      townHallPath: "https://evil.test",
    }),
  ).toBe("/server/fwa");
});

it("round trips a validated Tickets reader URL without leaking it to other pages", () => {
  const route = dashboardTarget(
    "?type=staff&status=closed&ticket=ticket_123",
    "/tickets",
  );
  expect(route.ticket).toBe("ticket_123");
  expect(dashboardPath(route)).toBe(
    "/tickets?status=closed&type=staff&ticket=ticket_123",
  );
  expect(
    dashboardTarget("?ticket=../../secret", "/tickets").ticket,
  ).toBeUndefined();
  expect(
    dashboardTarget("?ticket=ticket_123", "/roster").ticket,
  ).toBeUndefined();
});
it("round trips the Lazy war reminders page without a season query", () => {
  expect(dashboardTarget("", "/cwl/reminders/lazy-war").view).toBe(
    "lazy-war-reminders",
  );
  expect(dashboardPath({ view: "lazy-war-reminders", season: "" })).toBe(
    "/cwl/reminders/lazy-war",
  );
});

it("canonicalizes old log URLs with their filters using replacement", () => {
  for (const [path, type] of [
    ["/clans/reminders", "war-reminders"],
    ["/clans/war-feed", "war-feed"],
    ["/clans/th-upgrades", "th-upgrades"],
  ]) {
    const route = dashboardTarget(
      "?reminder-status=enabled&q=Golden&category=FWA",
      path,
    );
    expect(route.familyClan).toMatchObject({
      tab: "logs",
      list: { type, status: "enabled", query: "Golden", category: "FWA" },
    });
    expect(dashboardPath(route)).toBe(
      "/clans/logs?type=" + type + "&status=enabled&q=Golden&category=FWA",
    );
    const port = {
      state: { wuDashboardIndex: 2 },
      replaceState: vi.fn(),
      pushState: vi.fn(),
      go: vi.fn(),
    };
    const history = new DashboardHistory(port);
    history.write(route, false);
    expect(port.pushState).not.toHaveBeenCalled();
    expect(port.replaceState).toHaveBeenLastCalledWith(
      expect.anything(),
      "",
      dashboardPath(route),
    );
  }
});
it("preserves a safe editor origin and drops an external origin", () => {
  const from = "/clans/logs?type=war-feed&status=enabled&q=Golden&scroll=432";
  const route = dashboardTarget(
    "?from=" + encodeURIComponent(from),
    "/clans/%23P0LYQ/war-feed",
  );
  expect(route.familyClan?.from).toBe(from);
  expect(dashboardPath(route)).toBe(
    "/clans/%23P0LYQ/war-feed?from=" + encodeURIComponent(from),
  );
  const external = dashboardTarget(
    "?from=" + encodeURIComponent("https://evil.example/clans/logs"),
    "/clans/%23P0LYQ/war-feed",
  );
  expect(external.familyClan?.from).toBeUndefined();
  expect(dashboardPath(external)).toBe("/clans/%23P0LYQ/war-feed");
});
