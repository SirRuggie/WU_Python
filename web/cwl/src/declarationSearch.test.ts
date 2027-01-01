import { expect, it } from "vitest";
import {
  clanMatchesSearch,
  playerMatchesSearch,
  declarationSearchCount,
} from "./declarationSearch";
it("matches names and tags while an empty player query shows all rows", () => {
  expect(playerMatchesSearch("Aurora", "#ABC", "")).toBe(true);
  expect(playerMatchesSearch("Aurora", "#ABC", "aur")).toBe(true);
  expect(playerMatchesSearch("Aurora", "#ABC", "#abc")).toBe(true);
  expect(clanMatchesSearch("Lazy Warriors", "#XYZ", "war")).toBe(true);
  expect(clanMatchesSearch("Lazy Warriors", "#XYZ", "")).toBe(false);
});
it("finds absent, unplaced, filler, low TH and unpublished accounts without changing totals", () => {
  const group = {
    name: "Unplaced",
    tag: "",
    departedExtraTags: [],
    accounts: [
      { tag: "#A", player_name: "Absent", didnt_join: true },
      { tag: "#B", player_name: "Unplaced player" },
    ],
  } as any;
  const extra = {
    tag: "#X",
    name: "Lazy",
    status: "current",
    count: 1,
    extras: [
      {
        tag: "#C",
        name: "Extra",
        town_hall: 18,
        context: "Not on roster",
        assigned_clan_tag: null,
      },
    ],
    fillers: [
      {
        tag: "#D",
        name: "Filler",
        town_hall: 18,
        context: "Filler",
        assigned_clan_tag: null,
      },
    ],
    low_th: [
      {
        tag: "#E",
        name: "Low TH",
        town_hall: 9,
        context: "Low TH",
        assigned_clan_tag: null,
      },
    ],
    unpublished: [
      {
        tag: "#F",
        name: "Unpublished",
        town_hall: 18,
        context: "Moved",
        assigned_clan_tag: null,
        not_published_yet: true,
      },
    ],
    unpublished_count: 1,
  } as any;
  for (const query of [
    "absent",
    "unplaced player",
    "extra",
    "filler",
    "low th",
    "unpublished",
  ])
    expect(declarationSearchCount(group, extra, query)).toBe(1);
  expect(declarationSearchCount(group, extra, "nobody")).toBe(0);
  expect(group.accounts).toHaveLength(2);
});
