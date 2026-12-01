import { expect, it } from "vitest";
import { mergeRosterMetadata, type RosterSnapshot } from "./roster";

it("updates leader placement hints on the same saved revision and clears pending without mutating placement", () => {
  const current: RosterSnapshot = {
    revision: 8,
    accounts: [
      {
        tag: "#A",
        user_id: "fixture-owner",
        player_name: "Fixture leader",
        town_hall: 16,
        prefer_crystal_1_or_lower: false,
        source_weight: null,
        source_status: "missing",
        source_name: null,
        source_checked_at: null,
        source_modified_at: null,
        manual_weight: null,
        pool: "main",
        assigned_clan_tag: null,
        effective_weight: null,
        kept: false,
        auto_placement_reason: "leader_check_pending",
        auto_placement_note: "Checking clan leadership…",
      },
    ],
    clans: [],
    undo: null,
    metadata_updating: true,
  };
  const incoming = {
    ...current,
    metadata_updating: false,
    accounts: [
      {
        ...current.accounts[0],
        assigned_clan_tag: "#UNTRUSTED",
        kept: true,
        effective_weight: 99,
        auto_placement_reason: "ready",
        auto_placement_note:
          "Ready for auto-placement. Preview and apply to assign.",
      },
    ],
  };
  const result = mergeRosterMetadata(current, incoming);
  expect(result.accounts[0]).toEqual({
    ...current.accounts[0],
    auto_placement_reason: "ready",
    auto_placement_note:
      "Ready for auto-placement. Preview and apply to assign.",
  });
  expect(result.metadata_updating).toBe(false);
  expect(result.revision).toBe(8);
  const stale = mergeRosterMetadata(current, { ...incoming, revision: 7 });
  expect(stale.accounts).toBe(current.accounts);
  expect(stale.accounts[0].auto_placement_reason).toBe("leader_check_pending");
});
