import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { RosterAccount, RosterSnapshot } from "./roster";
import RosterHeader from "./RosterHeader";

const account = (
  tag: string,
  pool: "main" | "lazy",
  assigned: string | null,
  weight: number | null,
): RosterAccount => ({
  tag,
  pool,
  assigned_clan_tag: assigned,
  effective_weight: weight,
  user_id: tag,
  player_name: tag,
  town_hall: 16,
  prefer_crystal_1_or_lower: false,
  source_weight: null,
  source_status: "missing",
  source_name: null,
  source_checked_at: null,
  source_modified_at: null,
  manual_weight: null,
  kept: false,
});

const roster: RosterSnapshot = {
  revision: 1,
  undo: null,
  clans: [],
  accounts: [
    account("#A", "main", "#CLAN", 170000),
    account("#B", "main", null, null),
    account("#C", "lazy", null, null),
  ],
};

function render(
  pool: "main" | "lazy" | "all",
  seasonId = "1",
  seasonLabel = "June",
  testRoster = roster,
  onCapacitySettings?: (tag: string) => void,
) {
  return renderToStaticMarkup(
    <RosterHeader
      onFillSignupSpot={() => false}
      onSignupDetails={() => false}
      seasonId={seasonId}
      seasons={[
        { id: 1, label: seasonLabel, status: "active", signup_open: true },
      ]}
      roster={testRoster}
      onCapacitySettings={onCapacitySettings}
      pool={pool}
      canRoster
      canSignups
      canPublish
      onFinalize={() => {}}
      uiLocked={false}
      archived={false}
      onSeasonChange={() => {}}
      onRefresh={() => {}}
      onAutoPlace={() => {}}
      onAccessError={() => {}}
    />,
  );
}

describe("roster header counts", () => {
  it("uses the status line without duplicate Draft pills", () => {
    const html = render("all");
    expect(html).toContain("Checking publication…");
    expect(html.match(/Checking publication…/g)).toHaveLength(1);
    expect(html).not.toContain('class="publication-awareness"');
    expect(html).not.toContain("roster-header-draft-pill");
  });
  it("shows one top capacity warning for an assigned hosting clan with a settings action", () => {
    const testRoster = {
      ...roster,
      accounts: [account("#A", "main", "#ONE", 170000)],
      clans: [
        {
          tag: "#ONE",
          name: "Funnies",
          pool: "main",
          capacity: null,
          archived: false,
        },
        {
          tag: "#TWO",
          name: "Ready",
          pool: "main",
          capacity: 15,
          archived: false,
        },
        {
          tag: "#THREE",
          name: "Old",
          pool: "lazy",
          capacity: null,
          archived: true,
        },
      ],
    } as RosterSnapshot;
    const html = render("all", "1", "June", testRoster, () => {});
    expect(html).toContain("Funnies is not set up");
    expect(html).toContain("Set in Hosting clans ›");
    expect(html).not.toContain("Ready is not set up");
    expect(html).not.toContain("Old is not set up");
    expect(html.indexOf("signup-activity")).toBeLessThan(
      html.indexOf("roster-capacity-alert"),
    );
  });
  it("does not duplicate the workflow Finalize action", () => {
    expect(render("all")).not.toContain("Finalize →");
  });
  it("does not repeat filter chips in a tools disclosure", () => {
    expect(render("all")).not.toContain("Roster tools");
  });
  it("keeps the season selector available before a season is selected", () => {
    expect(render("all", "")).toContain("Select a season");
  });
  it("shows a compact month while retaining the full accessible season and menu label", () => {
    const html = render("all", "1", "November 2026");
    expect(html).toContain('aria-label="Season: November 2026"');
    expect(html).not.toContain("roster-header-season-short");
    expect(html).toContain(
      'class="roster-menu-full-current">November 2026</span>',
    );
    expect(html).toContain(
      'class="roster-menu-compact-current" aria-hidden="true">Nov 2026</span>',
    );
  });
  it("keeps custom season names intact in the shared label", () => {
    const html = render("all", "1", "Championship season");
    expect(html).toContain('aria-label="Season: Championship season"');
    expect(html).toContain(
      'class="roster-menu-full-current">Championship season</span>',
    );
    expect(html).toContain(
      'class="roster-menu-compact-current" aria-hidden="true">Championship season</span>',
    );
  });
  it("scopes signed and unplaced to the chosen pool but keeps missing weight global", () => {
    expect(render("main")).toContain("2 Main signups");
    expect(render("main")).toContain("1 unplaced");
    expect(render("main")).toContain("2 no weight (all pools)");
    expect(render("lazy")).toContain("1 Lazy signups");
    expect(render("lazy")).toContain("1 unplaced");
    expect(render("lazy")).toContain("2 no weight (all pools)");
    expect(render("all")).toContain("3 signups");
    expect(render("all")).toContain("2 unplaced");
    expect(render("all")).toContain("2 no weight");
    expect(render("all")).not.toContain("(all pools)");
  });
});

it("always names global missing-weight scope even when counts match", () => {
  const samePool = {
    ...roster,
    accounts: [
      account("#A", "main", null, null),
      account("#B", "lazy", null, 100000),
    ],
  };
  expect(render("main", "1", "November 2026", samePool)).toContain(
    "1 no weight",
  );
  expect(render("main", "1", "November 2026", samePool)).toContain(
    "(all pools)",
  );
  expect(render("lazy", "1", "November 2026", samePool)).toContain(
    "1 no weight (all pools)",
  );
});

it("combines season, visible counts and status without an eyebrow or duplicate menu", () => {
  const html = render("all", "1", "November 2026");
  expect(html).not.toContain('class="eyebrow"');
  expect(html).toMatch(/class="[^"]*roster-header-title-row/);
  expect(html).not.toContain("Roster tools");
  expect(html).toContain("3 signups · 2 unplaced · 2 no weight");
  expect(html).toContain("Signups open");
  expect(html).toContain('aria-label="Refresh"');
  expect(html).not.toContain("More roster actions");
});

it("names the selected pool while keeping global missing-weight counts explicit", () => {
  expect(render("main")).toContain(
    "2 Main signups · 1 unplaced · 2 no weight (all pools)",
  );
  expect(render("lazy")).toContain(
    "1 Lazy signups · 1 unplaced · 2 no weight (all pools)",
  );
  expect(render("all")).toContain("3 signups · 2 unplaced · 2 no weight");
});

it("hides Auto-place when there are no unplaced accounts", () => {
  const assignedRoster = {
    ...roster,
    accounts: [account("#A", "main", "#OTHER", 170000)],
    clans: [
      {
        tag: "#HOST",
        name: "Host",
        pool: "main",
        capacity: 15,
        archived: false,
      },
    ],
  } as RosterSnapshot;
  expect(render("main", "1", "June", assignedRoster)).not.toContain(
    "roster-header-auto",
  );
  expect(
    render("main", "1", "June", { ...assignedRoster, accounts: [] }),
  ).not.toContain(">Auto-place</span>");
});

it("hides auto-place during unknown host eligibility without hiding saved account counts", () => {
  const known = {
    ...roster,
    clans: [
      {
        tag: "#X",
        name: "Host",
        archived: false,
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        min_weight: null,
        max_weight: null,
        assigned_count: 1,
      },
    ],
  } as RosterSnapshot;
  expect(render("all", "1", "June", known)).toContain("Auto-place (2)");
  const html = render("all", "1", "June", {
    ...known,
    clan_eligibility_unavailable: true,
  });
  expect(html).not.toContain("Auto-place (2)");
  expect(html).toContain("3 signups");
});
