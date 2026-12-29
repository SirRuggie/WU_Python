import { expect, it } from "vitest";
import {
  capacityWarnings,
  underCapacityWarnings,
  publicationWarnings,
  finalizeStatus,
  publicationDate,
} from "./publicationStatus";
import type { PublicationDraft } from "./publication";
const draft = {
  published: null,
  last_publication: null,
  next_version: 1,
  draft_changed: false,
  preview: { accounts: [], clans: [] },
} as unknown as PublicationDraft;
it("distinguishes never published, current, changed and hidden with the shared short date", () => {
  const published = {
    version: 4,
    published_at: "2026-10-27T21:10:00Z",
  } as NonNullable<PublicationDraft["published"]>;
  expect(finalizeStatus(draft)).toBe(
    "Draft · members cannot see placements yet",
  );
  expect(finalizeStatus({ ...draft, published })).toBe(
    `Members see roster version 4 · Published ${publicationDate(published.published_at)}`,
  );
  expect(
    finalizeStatus({ ...draft, published, draft_changed: true }),
  ).toContain("Members still see roster version 4");
  expect(
    finalizeStatus({
      ...draft,
      last_publication: { ...published, withdrawn_at: "later" },
    }),
  ).toBe(
    `Hidden from members · last published version 4 on ${publicationDate(published.published_at)}`,
  );
});
it("counts over-full clans and excess players across both pools, not all their players", () => {
  const preview = {
    accounts: ["A", "A", "A", "B", "B", "C", null].map((assigned_clan_tag) => ({
      assigned_clan_tag,
    })),
    clans: [
      { tag: "A", effective_capacity: 1 },
      { tag: "B", effective_capacity: 1 },
      { tag: "C", effective_capacity: 1 },
    ],
  } as PublicationDraft["preview"];
  expect(capacityWarnings({ ...draft, preview })).toEqual({
    clans: 2,
    players: 3,
    notSetUp: [],
  });
});

it("counts filler seats for under-size clans and excludes empty or unset clans", () => {
  const preview = {
    accounts: [
      { assigned_clan_tag: "A" },
      { assigned_clan_tag: "A", roster_filler: true },
      { assigned_clan_tag: "B" },
      { assigned_clan_tag: "C" },
    ],
    clans: [
      { tag: "A", pool: "lazy", capacity: 3, effective_capacity: 3 },
      { tag: "B", pool: "main", capacity: 2, effective_capacity: 2 },
      { tag: "C", pool: "main", capacity: null, effective_capacity: 50 },
      { tag: "D", pool: "main", capacity: 15, effective_capacity: 15 },
    ],
  } as PublicationDraft["preview"];
  expect(underCapacityWarnings({ ...draft, preview })).toEqual({
    clans: 2,
    places: 2,
    pool: "lazy",
  });
  expect(
    publicationWarnings(
      { ...draft, preview: { ...preview, unassigned_count: 0 } },
      false,
    ).at(-1)?.text,
  ).toBe("2 clans under clan size · 2 open places");
});

it("shares the ordered applicable publish warnings, including unknown signup state", () => {
  const preview = {
    accounts: [
      { assigned_clan_tag: null, effective_weight: null },
      { assigned_clan_tag: "A", effective_weight: 1 },
      { assigned_clan_tag: "A", effective_weight: 1 },
      { assigned_clan_tag: "B", effective_weight: 1 },
    ],
    clans: [
      { tag: "A", pool: "main", capacity: 1, effective_capacity: 1 },
      { tag: "B", pool: "lazy", capacity: 2, effective_capacity: 2 },
    ],
    unassigned_count: 1,
  } as PublicationDraft["preview"];
  expect(
    publicationWarnings({ ...draft, preview }, true).map((w) => w.text),
  ).toEqual([
    "Signups are still open",
    "1 account unplaced",
    "1 missing weight",
    "1 clan over clan size · +1",
    "1 clan under clan size · 1 open place",
  ]);
  expect(publicationWarnings({ ...draft, preview }, null)[0].text).toBe(
    "Signup state unavailable",
  );
  expect(
    publicationWarnings(
      {
        ...draft,
        preview: {
          accounts: [],
          clans: [],
          unassigned_count: 0,
          assigned_count: 0,
        },
      },
      false,
    ),
  ).toEqual([]);
});

it.each([
  "signup",
  "unassigned",
  "missing_weight",
  "over_capacity",
  "under_capacity",
])("shows only the applicable %s publish warning", (id) => {
  const account = {
    tag: "#P",
    pool: "main",
    assigned_clan_tag: "A",
    effective_weight: 1,
  };
  const accounts =
    id === "over_capacity"
      ? [account, { ...account, tag: "#Q" }]
      : [
          {
            ...account,
            assigned_clan_tag: id === "unassigned" ? null : "A",
            effective_weight: id === "missing_weight" ? null : 1,
          },
        ];
  const preview = {
    accounts,
    clans: [
      {
        tag: "A",
        pool: "main",
        capacity: id === "under_capacity" ? 2 : 1,
        effective_capacity: id === "under_capacity" ? 2 : 1,
      },
    ],
    assigned_count: id === "unassigned" ? 0 : accounts.length,
    unassigned_count: id === "unassigned" ? 1 : 0,
  } as PublicationDraft["preview"];
  expect(
    publicationWarnings({ ...draft, preview }, id === "signup").map(
      (w) => w.id,
    ),
  ).toEqual([id]);
});

it.each([true, null])(
  "keeps signup warnings before setup and roster warnings (%s)",
  (signupOpen) => {
    const preview = {
      clans: [
        {
          tag: "#UNSET",
          name: "Funnies",
          pool: "main",
          capacity: null,
          effective_capacity: 50,
        },
      ],
      accounts: [
        { tag: "#P", assigned_clan_tag: "#UNSET", effective_weight: null },
      ],
      unassigned_count: 1,
      assigned_count: 0,
    } as PublicationDraft["preview"];
    const warnings = publicationWarnings({ ...draft, preview }, signupOpen);
    expect(warnings.map((warning) => warning.id)).toEqual([
      "signup",
      "not_set_up",
      "unassigned",
      "missing_weight",
    ]);
    expect(warnings[1].text).toBe("Funnies is not set up");
  },
);

it("ignores an empty unset clan even when its summary count is stale", () => {
  const preview = {
    accounts: [],
    clans: [
      {
        tag: "#EMPTY",
        name: "Empty",
        pool: "main",
        capacity: null,
        effective_capacity: 50,
        archived: false,
        assigned_count: 51,
        min_weight: null,
        max_weight: null,
      },
    ],
    assigned_count: 0,
    unassigned_count: 0,
  } as PublicationDraft["preview"];
  const data = { ...draft, preview };
  expect(capacityWarnings(data).notSetUp).toEqual([]);
  expect(publicationWarnings(data, false)).toEqual([]);
});
