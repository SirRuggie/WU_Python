import { expect, it } from "vitest";
import { summarizeArrivalReadiness } from "./arrivalReadiness";
const now = Date.parse("2026-10-28T12:00:00Z");
const players = (n: number) =>
  Array.from({ length: n }, (_, i) => ({
    tag: `#${i}`,
    assigned_clan_tag: "#HOST",
    current_clan_tag: "#HOST",
    current_clan_name: "Host",
    current_clan_checked_at: new Date(now).toISOString(),
  }));
it.each([15, 30])(
  "requires capacity %i and every assigned player to arrive freshly",
  (capacity) => {
    expect(
      summarizeArrivalReadiness(players(capacity - 1), { now, capacity }).ready,
    ).toBe(false);
    const accounts = [
      ...players(capacity),
      { ...players(1)[0], tag: "#LATE", current_clan_tag: "#ELSE" },
    ];
    expect(
      summarizeArrivalReadiness(accounts, { now, capacity }),
    ).toMatchObject({
      ready: false,
      arrivedCount: capacity,
      assignedCount: capacity + 1,
      needed: 1,
    });
  },
);
it("null war size is never ready", () =>
  expect(
    summarizeArrivalReadiness(players(50), { now, capacity: null }).ready,
  ).toBe(false));
it("requires confirmation when any rostered arrival is stale despite spare capacity", () => {
  const accounts = players(16);
  accounts[0].current_clan_checked_at = new Date(now - 300001).toISOString();
  expect(
    summarizeArrivalReadiness(accounts, { now, capacity: 15 }),
  ).toMatchObject({
    ready: false,
    refreshToConfirm: true,
    freshCount: 15,
  });
  accounts[1].current_clan_checked_at = new Date(now - 300001).toISOString();
  expect(
    summarizeArrivalReadiness(accounts, { now, capacity: 15 }),
  ).toMatchObject({
    ready: false,
    refreshToConfirm: true,
    arrivedCount: 16,
    freshCount: 14,
  });
});
it("does not let two fillers conceal one missing rostered player", () => {
  const accounts = [
    ...players(14),
    { ...players(1)[0], tag: "#MISSING", current_clan_tag: "#ELSE" },
  ];
  const fillers = players(2).map((a, i) => ({ ...a, tag: `#FILLER${i}` }));
  expect(
    summarizeArrivalReadiness(accounts, { now, capacity: 15, fillers }),
  ).toMatchObject({
    ready: false,
    assignedCount: 15,
    arrivedCount: 16,
    needed: 1,
    rosteredMissingCount: 1,
    refreshToConfirm: false,
  });
});
it("uses unique present fillers for capacity after every rostered player arrives", () => {
  const accounts = players(14);
  const filler = { ...players(1)[0], tag: "#FILLER" };
  expect(
    summarizeArrivalReadiness(accounts, {
      now,
      capacity: 15,
      fillers: [filler, filler, accounts[0]],
    }),
  ).toMatchObject({
    ready: true,
    arrivedCount: 15,
    assignedCount: 14,
    needed: 0,
  });
  expect(
    summarizeArrivalReadiness(accounts, {
      now,
      capacity: 30,
      fillers: [filler],
    }),
  ).toMatchObject({ ready: false, arrivedCount: 15, needed: 15 });
});
it("a stale filler count requests confirmation only if capacity could be met", () => {
  const filler = {
    ...players(1)[0],
    tag: "#FILLER",
    current_clan_checked_at: new Date(now - 300001).toISOString(),
  };
  expect(
    summarizeArrivalReadiness(players(14), {
      now,
      capacity: 15,
      fillers: [filler],
    }),
  ).toMatchObject({
    ready: false,
    arrivedCount: 15,
    needed: 0,
    refreshToConfirm: true,
  });
});
it("ignores unassigned and unchecked accounts", () => {
  expect(
    summarizeArrivalReadiness(
      [
        ...players(14),
        { ...players(1)[0], assigned_clan_tag: null },
        { ...players(1)[0], current_clan_checked_at: undefined },
      ],
      { now, capacity: 15 },
    ).ready,
  ).toBe(false);
});
it("ignores a marked missing player while retaining capacity and excluding their filler alias", () => {
  const missing = {
    ...players(1)[0],
    tag: "#ABSENT",
    current_clan_tag: "#ELSE",
    didnt_join: true,
  };
  expect(
    summarizeArrivalReadiness([...players(15), missing], { now, capacity: 15 }),
  ).toMatchObject({ ready: true, rosteredMissingCount: 0, arrivedCount: 15 });
  expect(
    summarizeArrivalReadiness([...players(14), missing], {
      now,
      capacity: 15,
      fillers: [{ ...missing, current_clan_tag: "#HOST" }],
    }),
  ).toMatchObject({ ready: false, needed: 1, arrivedCount: 14 });
});
