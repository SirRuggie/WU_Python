import { expect, it } from "vitest";
import {
  activitySorts,
  activitySortLabels,
  activityViewCounts,
  activityViewPreset,
  activityFilterQuery,
  parseActivityFilters,
  visibleActivityAccounts,
  appliedActivityFilters,
  clearActivityFilters,
  copyActivityList,
  activityRuleText,
  memberName,
  memberAccountsState,
  findReplacementState,
} from "./strikeActivityFilters";
import type { ActivityAccount } from "./strikeActivityView";
const row = (patch: Partial<ActivityAccount> = {}): ActivityAccount => ({
  player_tag: "#PYY",
  player_name: "Ada",
  active_strikes: 3,
  total_strikes: 3,
  marked_for_replacement: false,
  status: "active",
  quiet_days: 20,
  last_seen_at: "2026-10-01T00:00:00Z",
  observed_wars: 14,
  no_attack_wars: 5,
  attacked_wars: 4,
  missed_attacks: 20,
  observed_attacks: 28,
  skipped_raid_weekends: 2,
  observed_raid_weekends: 2,
  attacked_raid_weekends: 0,
  tracking_started_at: "2026-09-01T00:00:00Z",
  town_hall: 18,
  weight: 160000,
  current_clan_tag: "#P2Y",
  current_clan_name: "Amber",
  priority: "high",
  last_attacked_war_end: "2026-10-10T00:00:00Z",
  ...patch,
});
it.each(["not_attacking", "inactive", "replacements", "all"])(
  "defaults %s to current members while explicit all still includes recent leavers",
  (view) => {
    const current = row({ player_name: "Alpha", marked_for_replacement: true });
    const left = row({
      player_tag: "#PQQ",
      player_name: "Bravo",
      marked_for_replacement: true,
      left_clan: true,
      last_clan_tag: "#P2Y",
    });
    const saved = `activity_view=${view}&slot_weight=179000&slot_clan=%23P2Y`;
    const filters = parseActivityFilters(saved);
    expect(filters.left).toBe("current");
    expect(visibleActivityAccounts([current, left], filters)).toEqual([
      current,
    ]);
    const all = parseActivityFilters(saved + "&left=all");
    expect(all.left).toBe("all");
    expect(visibleActivityAccounts([current, left], all)).toEqual([
      current,
      left,
    ]);
    expect(new URLSearchParams(activityFilterQuery(all)).get("left")).toBe(
      "all",
    );
    expect(new URLSearchParams(activityFilterQuery(filters)).has("left")).toBe(
      false,
    );
    expect(parseActivityFilters(activityFilterQuery(filters))).toEqual(filters);
    expect(
      appliedActivityFilters(filters).some((chip) => chip.key === "left"),
    ).toBe(false);
    expect(
      appliedActivityFilters(all).find((chip) => chip.key === "left")?.clear,
    ).toEqual({ left: "current" });
  },
);
it.each([
  ["left", "left"],
  ["1", "left"],
  ["current", "current"],
  ["all", "all"],
  ["unknown", "current"],
])("preserves the Membership URL contract left=%s", (input, expected) => {
  const filters = parseActivityFilters(`?activity_view=all&left=${input}`);
  expect(filters.left).toBe(expected);
  expect(parseActivityFilters(activityFilterQuery(filters)).left).toBe(
    expected,
  );
});
it("Clear restores current membership and clears Clan/TH while retaining Find slots query and grouping", () => {
  const filters = parseActivityFilters(
    "?activity_view=replacements&clans=%23P2Y&th=18&left=all&group=clan&slot_weight=179000&slot_expanded=w179000:12",
  );
  const cleared = clearActivityFilters(filters);
  expect(cleared.left).toBe("current");
  expect(cleared.clans).toEqual([]);
  expect(cleared.townHalls).toEqual([]);
  expect(cleared.group).toBe("clan");
  expect(cleared.slotWeights).toEqual(filters.slotWeights);
  expect(cleared.slotExpanded).toEqual(filters.slotExpanded);
});
it("opens Not attacking with an explicit known-war filter and preserves replacements aliases", () => {
  const f = parseActivityFilters();
  expect(f.view).toBe("not_attacking");
  expect(f.noAttackMin).toBe(3);
  expect(f.sort).toBe("wars");
  expect(parseActivityFilters("", true).view).toBe("replacements");
  expect(parseActivityFilters("?marked=1").marked).toBe(true);
  expect(parseActivityFilters("?view=all").noAttackMin).toBe(0);
});
it("unknown and contradictory war samples never count as missed wars", () => {
  const rows = [
    row(),
    row({ player_tag: "#PQQ", observed_wars: undefined, no_attack_wars: 14 }),
    row({ player_tag: "#PYQ", observed_wars: 0, no_attack_wars: 14 }),
    row({ player_tag: "#PYP", observed_wars: 2, no_attack_wars: 14 }),
    row({ player_tag: "#PYR", activity_unavailable: true }),
  ];
  expect(
    visibleActivityAccounts(rows, parseActivityFilters()).map(
      (r) => r.player_tag,
    ),
  ).toEqual(["#PYY"]);
  expect(activityViewCounts(rows).not_attacking).toBe(1);
});
it("keeps Clan type in the URL and combines it with selected clan, excluding unknown types", () => {
  const filters = {
    ...parseActivityFilters("?activity_view=all&clans=%23P2Y"),
    clanType: "fwa" as const,
  };
  const fwa = row({
    player_tag: "#PYY",
    current_clan_tag: "#P2Y",
    is_fwa: true,
  });
  const main = row({
    player_tag: "#PQQ",
    current_clan_tag: "#P2Y",
    is_fwa: false,
  });
  const unknown = row({
    player_tag: "#PYQ",
    current_clan_tag: "#P2Y",
    is_fwa: null,
  });
  const otherClan = row({
    player_tag: "#PYR",
    current_clan_tag: "#Q2Y",
    is_fwa: true,
  });
  const query = activityFilterQuery(filters);
  expect(new URLSearchParams(query).get("clan_type")).toBe("fwa");
  expect(parseActivityFilters(query)).toEqual(filters);
  expect(
    visibleActivityAccounts([fwa, main, unknown, otherClan], filters),
  ).toEqual([fwa]);
  expect(
    appliedActivityFilters(filters).find((chip) => chip.key === "clan_type"),
  ).toMatchObject({
    label: "Clan type: FWA",
    clear: { clanType: "all" },
  });
  expect(clearActivityFilters(filters).clanType).toBe("all");
  expect(
    parseActivityFilters("?activity_view=all&clan_type=main").clanType,
  ).toBe("main");
});
it("round-trips every visible filter, direction and pagination, ignoring removed API status", () => {
  const f = {
    ...parseActivityFilters("?view=all"),
    query: "Name & Tag",
    clans: ["#P2Y", "#Q2Y"],
    marked: true,
    includeLow: true,
    noAttackMin: 10 as const,
    quietMin: 30 as const,
    raidMin: 2 as const,
    strikeMode: "new_this_week" as const,
    priorities: ["high", "none"] as const,
    townHalls: [16, 18],
    minWeight: 150000,
    maxWeight: 170000,
    left: "all" as const,
    noActivity: true,
    sort: "last_attack" as const,
    direction: "asc" as const,
    page: 3,
  };
  const normalized = { ...f, priorities: [...f.priorities] };
  expect(parseActivityFilters(activityFilterQuery(normalized))).toEqual(
    normalized,
  );
  expect(parseActivityFilters("?view=all&status=risk")).toEqual(
    parseActivityFilters("?view=all"),
  );
});
it.each(activitySorts)(
  "sort %s has a matching label, works both directions and leaves unknown last",
  (sort) => {
    const a = row({
        player_name: "A",
        player_tag: "#PYY",
        no_attack_wars: 3,
        quiet_days: 5,
        active_strikes: 1,
        weight: 150000,
        town_hall: 16,
        missed_attacks: 2,
        skipped_raid_weekends: 0,
        attacked_raid_weekends: 2,
        priority: "normal",
        current_clan_name: "A",
        last_attacked_war_end: "2026-10-01T00:00:00Z",
      }),
      b = row({ player_name: "B", player_tag: "#PQQ" });
    expect(activitySortLabels[sort]).toBeTruthy();
    const asc = visibleActivityAccounts([b, a], {
      ...parseActivityFilters("?view=all"),
      sort,
      direction: "asc",
    });
    const desc = visibleActivityAccounts([a, b], {
      ...parseActivityFilters("?view=all"),
      sort,
      direction: "desc",
    });
    expect(asc[0].player_tag).toBe("#PYY");
    expect(desc[0].player_tag).toBe("#PQQ");
    if (!["name", "clan", "priority", "strikes"].includes(sort)) {
      const unknown = row({
        player_tag: "#PRR",
        observed_wars: undefined,
        last_seen_at: null,
        quiet_days: null,
        weight: null,
        town_hall: null,
        last_attacked_war_end: null,
        observed_raid_weekends: undefined,
      });
      expect(
        visibleActivityAccounts([unknown, a], {
          ...parseActivityFilters("?view=all"),
          sort,
          direction: "asc",
        }).at(-1)?.player_tag,
      ).toBe("#PRR");
    }
  },
);
it("combines every filter and lists each predicate that can change bulk membership", () => {
  const f = {
    ...parseActivityFilters("?view=all"),
    query: "Ada",
    clans: ["#P2Y"],
    marked: true,
    includeLow: true,
    noAttackMin: 5 as const,
    quietMin: 14 as const,
    raidMin: 2 as const,
    strikeMode: "3" as const,
    priorities: ["high" as const],
    townHalls: [18],
    minWeight: 159000,
    maxWeight: 161000,
    left: "left" as const,
  };
  const matching = row({
    marked_for_replacement: true,
    left_clan: true,
    last_clan_tag: "#P2Y",
  });
  expect(
    visibleActivityAccounts(
      [matching, row({ player_tag: "#PQQ", marked_for_replacement: false })],
      f,
    ),
  ).toEqual([matching]);
  const chips = appliedActivityFilters(f, [{ tag: "#P2Y", name: "Amber" }]);
  expect(chips.map((c) => c.key).sort()).toEqual(
    [
      "query",
      "clans",
      "marked",
      "wars",
      "quiet",
      "raids",
      "strikes",
      "priority",
      "th",
      "weight",
      "left",
    ].sort(),
  );
  expect(chips.find((c) => c.key === "marked")?.label).toContain("eligible");
  expect(clearActivityFilters(f).view).toBe("all");
  expect(
    visibleActivityAccounts([matching, row()], clearActivityFilters(f)),
  ).toHaveLength(1);
});
it("view shortcuts expose their predicates and clear incompatible tab state", () => {
  let f = activityViewPreset(parseActivityFilters("?view=all"), "inactive");
  expect(f.quietMin).toBe(14);
  expect(appliedActivityFilters(f).some((c) => c.key === "quiet")).toBe(true);
  f = activityViewPreset(f, "not_attacking");
  expect(f.quietMin).toBe(0);
  expect(f.noAttackMin).toBe(3);
  expect(parseActivityFilters("?view=not_attacking&wars=0").view).toBe(
    "not_attacking",
  );
});
it("replacement eligibility and include-low rules stay unchanged", () => {
  const rows = [
    row({ marked_for_replacement: true }),
    row({
      player_tag: "#PQQ",
      active_strikes: 2,
      replacement_eligible_low: true,
    }),
    row({
      player_tag: "#PRR",
      active_strikes: 2,
      replacement_eligible_low: false,
    }),
  ];
  const f = parseActivityFilters("", true);
  expect(visibleActivityAccounts(rows, f)).toHaveLength(1);
  expect(
    visibleActivityAccounts(rows, { ...f, includeLow: true }),
  ).toHaveLength(2);
});
it("All14 requires fourteen known wars and inactivity never invents missing dates", () => {
  expect(
    visibleActivityAccounts(
      [
        row({ no_attack_wars: 14 }),
        row({ player_tag: "#PQQ", observed_wars: 5, no_attack_wars: 5 }),
      ],
      parseActivityFilters("?view=all&wars=14"),
    ),
  ).toHaveLength(1);
  expect(
    visibleActivityAccounts(
      [row({ quiet_days: 66, last_seen_at: null })],
      parseActivityFilters("?view=inactive"),
    ),
  ).toHaveLength(0);
});
it("copies all matching rows on one line each and neutralizes external mentions", () => {
  const rows = Array.from({ length: 65 }, (_, i) =>
    row({
      player_name: i ? "Name " + i : "@everyone\n<@123>",
      player_tag: "#P" + i,
    }),
  );
  const copy = copyActivityList(rows);
  expect(copy.split("\n")).toHaveLength(65);
  expect(copy).toContain("@\u200beveryone <@\u200b123> #P0");
  expect(copy.split("\n").at(-1)).toBe("Name 64 #P64");
});

it("sort labels describe exactly the selected numeric or text value", () => {
  expect(activitySorts.map((key) => activitySortLabels[key])).toEqual([
    "Wars without attacking",
    "Quiet days",
    "Last attack (war end)",
    "Strikes",
    "Weight",
    "Town hall",
    "Missed attacks",
    "Skipped raids",
    "Priority",
    "Name",
    "Clan",
  ]);
});

it("unobserved or contradictory raid samples never satisfy a missed-weekend filter", () => {
  const filters = {
    ...parseActivityFilters("?activity_view=all"),
    raidMin: 1 as const,
  };
  expect(
    visibleActivityAccounts(
      [
        row({ observed_raid_weekends: undefined }),
        row({ observed_raid_weekends: 0 }),
        row({ attacked_raid_weekends: 2 }),
      ],
      filters,
    ),
  ).toEqual([]);
  expect(visibleActivityAccounts([row()], filters)).toHaveLength(1);
});
it("keeps the selected tab while clearing additional filters and restores legacy marked=0", () => {
  const f = parseActivityFilters(
    "?activity_view=not_attacking&q=Someone&clans=%23PYY",
  );
  const clear = clearActivityFilters(f);
  expect(clear.view).toBe("not_attacking");
  expect(clear.noAttackMin).toBe(3);
  expect(clear.query).toBe("");
  expect(clear.clans).toEqual([]);
  expect(parseActivityFilters("?marked=0").view).toBe("all");
});
it("extra chain filters narrow All and the Not attacking tab", () => {
  const rows = [
    row({ no_attack_wars: 3 }),
    row({ no_attack_wars: 5 }),
    row({ no_attack_wars: 10 }),
  ];
  for (const view of ["all", "not_attacking"]) {
    const f = parseActivityFilters(`?activity_view=${view}&wars=5`);
    expect(
      visibleActivityAccounts(rows, f)
        .map((r) => r.no_attack_wars)
        .sort((a, b) => a! - b!),
    ).toEqual([5, 10]);
  }
});
it("reads member, grouping and Find slots parameters, bounded and repeated", () => {
  const f = parseActivityFilters(
    "?slot_weight=143000&slot_weight=173000&slot_weight=1&slot_weight=2&slot_weight=3&slot_weight=4&slot_clan=%23PYY&slot_clan=bad&slot_member=100000000000000001&member=100000000000000002&group=discord",
  );
  expect(f.view).toBe("replacements");
  expect(f.slotWeights).toEqual([143000, 173000, 1, 2, 3]);
  expect(f.clans).toEqual(["#PYY"]);
  expect(f.slotMember).toBe("100000000000000001");
  expect(f.member).toBe("100000000000000002");
  expect(f.group).toBe("discord");
  const query = new URLSearchParams(activityFilterQuery(f));
  expect(query.getAll("slot_weight")).toEqual([
    "143000",
    "173000",
    "1",
    "2",
    "3",
  ]);
  expect(query.getAll("clans")).toEqual(["#PYY"]);
  expect(parseActivityFilters(`?${query}`)).toEqual(f);
  const bad = parseActivityFilters("?member=abc&group=evil&slot_member=1");
  expect([bad.member, bad.group, bad.slotMember]).toEqual(["", "none", ""]);
  // Clearing filters keeps the last Find slots search.
  expect(clearActivityFilters(f).slotWeights).toEqual(f.slotWeights);
  expect(clearActivityFilters(f).member).toBe("");
});
it.each([
  "?view=replacements",
  "?view=replacements&slot_clan=%23PQQ",
  "?view=replacements&slot_member=100000000000000001",
  "?slot_clan=%23PQQ",
])("%s opens Replacements without any weights", (search) => {
  const f = parseActivityFilters(search);
  expect(f.view).toBe("replacements");
  expect(f.slotWeights).toEqual([]);
});
it("a selected member shows every account of that member, ignoring the tab rule only", () => {
  const rows = [
    row({ discord_id: "100000000000000002", no_attack_wars: 0 }),
    row({
      player_tag: "#PZZ",
      discord_id: "100000000000000003",
      no_attack_wars: 0,
    }),
  ];
  const f = parseActivityFilters(
    "?activity_view=not_attacking&member=100000000000000002",
  );
  expect(visibleActivityAccounts(rows, f)).toHaveLength(1);
  expect(visibleActivityAccounts(rows, { ...f, member: "" })).toHaveLength(0);
  expect(
    visibleActivityAccounts(rows, { ...f, strikeMode: "over_limit" }),
  ).toHaveLength(0);
  expect(
    appliedActivityFilters(f, [], "slayer").map((chip) => chip.label),
  ).toEqual(["Member: @slayer"]);
  expect(activityRuleText(f, "slayer")).toBe("All accounts of @slayer");
  expect(
    memberName({
      discord_id: "100000000000000002",
      discord_name: "100000000000000002",
    }),
  ).toBeNull();
});
it("All accounts of a member opens the All tab filtered to that member", () => {
  const state = memberAccountsState("100000000000000002");
  const params = new URLSearchParams(state);
  expect(params.get("activity_view")).toBe("all");
  expect(params.get("member")).toBe("100000000000000002");
  const f = parseActivityFilters(state);
  expect([f.view, f.member]).toEqual(["all", "100000000000000002"]);
});
it("Find a fill for this slot opens Replacements with the slot weight and clan", () => {
  const state = findReplacementState("#PQQ", 143400.4);
  const params = new URLSearchParams(state);
  expect(params.get("activity_view")).toBe("replacements");
  expect(params.getAll("slot_weight")).toEqual(["143400"]);
  expect(params.getAll("clans")).toEqual(["#PQQ"]);
  const f = parseActivityFilters(state);
  expect([f.view, f.slotWeights, f.clans]).toEqual([
    "replacements",
    [143400],
    ["#PQQ"],
  ]);
  // A slot without a weight still carries its clan.
  for (const weight of [null, undefined, 0]) {
    const bare = new URLSearchParams(findReplacementState("#PQQ", weight));
    expect(bare.has("slot_weight")).toBe(false);
    expect(bare.getAll("clans")).toEqual(["#PQQ"]);
  }
});
it("toolbar search matches the Discord username and folds fancy letters", () => {
  const rows = [
    row({
      player_tag: "#PAA",
      player_name: "One",
      discord_id: "100000000000000001",
      discord_name: "Ace",
      discord_username: "dragonslayer_77",
    }),
    row({ player_tag: "#PBB", player_name: "Two", discord_name: "Other" }),
  ];
  const f = parseActivityFilters("?activity_view=all");
  const tags = (query: string) =>
    visibleActivityAccounts(rows, { ...f, query }).map((r) => r.player_tag);
  expect(tags("slayer_77")).toEqual(["#PAA"]);
  expect(tags("𝔇𝔯𝔞𝔤𝔬𝔫")).toEqual(["#PAA"]);
  expect(tags("nobody")).toEqual([]);
});
it.each<[string, number[], string[]]>([
  ["?slot_th=13&slot_clan=%23PQQ", [13], ["#PQQ"]],
  ["?th=17,18&slot_th=13&clans=%23PYY&slot_clan=%23PQQ", [17, 18], ["#PYY"]],
  ["?th=&clans=&slot_th=13&slot_clan=%23PQQ", [], []],
  ["?th=invalid&clans=invalid&slot_th=13&slot_clan=%23PQQ", [], []],
])(
  "canonical filter keys take deterministic precedence for %s",
  (query, halls, clans) => {
    const value = parseActivityFilters(query as string);
    expect(value.townHalls).toEqual(halls);
    expect(value.clans).toEqual(clans);
    const canonical = new URLSearchParams(activityFilterQuery(value));
    expect(canonical.has("slot_th")).toBe(false);
    expect(canonical.has("slot_clan")).toBe(false);
    expect(parseActivityFilters(canonical.toString())).toEqual(value);
  },
);
it("Left history keeps clan selection inactive and restores it on returning to current membership", () => {
  const filters = parseActivityFilters(
    "?activity_view=all&left=left&clans=%23PQQ",
  );
  expect(filters.clans).toEqual(["#PQQ"]);
  const leaver = row({
    left_clan: true,
    last_clan_tag: "#PYY",
    current_clan_tag: null,
  });
  expect(visibleActivityAccounts([leaver], filters)).toEqual([leaver]);
  expect(
    visibleActivityAccounts([row()], { ...filters, left: "current" }),
  ).toEqual([]);
});
