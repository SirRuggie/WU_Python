import { expect, it } from "vitest";
import {
  cloneSettings,
  type Destination,
  type DestinationProblem,
  type SettingsDraft,
  type SettingsResponse,
} from "../moderationSettingsModel";
import { moderationProblem } from "./moderationProblem";

const channel: Destination = {
  id: "main",
  name: "member-logs",
  type: "text",
  can_post: true,
  requires_tag: false,
  can_manage_threads: true,
  available_tags: [],
};
function settings(problem?: DestinationProblem | null): SettingsResponse {
  const draft = cloneSettings({
    main: { channel_id: "main", forum_tag_id: null },
    categories: {} as SettingsDraft["categories"],
    events: {} as SettingsDraft["events"],
    ignores: { channel_ids: [], role_ids: [] },
    invite_names: {},
  });
  draft.events.join.enabled = true;
  return {
    ...draft,
    schema_version: 2,
    revision: 1,
    destination_problems: {
      events: { join: { channel_id: "main", problem: problem ?? null } },
    },
  };
}

it.each([
  ["deleted", "Channel deleted", "Select a new channel."],
  [
    "archived_thread",
    "Archived thread",
    "Unarchive it in Discord or select a new channel.",
  ],
  ["locked_post", "Post locked", "Unlock it or select another post."],
  [
    "missing_permission",
    "Missing permission",
    "Give WU Wizard Send Messages in this channel.",
  ],
] as const)(
  "uses the confirmed %s destination diagnosis",
  (problem, label, fix) => {
    const saved = settings(problem);
    expect(moderationProblem(saved, "join", [channel], true)).toEqual(
      expect.objectContaining({ label, fix }),
    );
  },
);

it("shows unset only for the current route without a destination", () => {
  const saved = settings("unset");
  saved.main.channel_id = null;
  saved.destination_problems!.events!.join!.channel_id = null;
  expect(moderationProblem(saved, "join", [], true)?.label).toBe("No channel");
  expect(
    moderationProblem(settings("unset"), "join", [channel], true),
  ).toBeNull();
});

it("keeps older and partial responses usable without inventing a cause", () => {
  const saved = settings();
  delete saved.destination_problems;
  expect(moderationProblem(saved, "join", [channel], true)).toBeNull();
  expect(moderationProblem(saved, "join", [], true)?.label).toBe(
    "Channel unavailable",
  );
  expect(moderationProblem(saved, "join", [], false)?.label).toBe(
    "Channel inventory unavailable",
  );
  saved.destination_problems = { events: {} };
  expect(moderationProblem(saved, "join", [channel], true)).toBeNull();
});

it("does not apply a saved cause to a changed draft destination or forum tag", () => {
  const saved = settings("deleted");
  const draft = cloneSettings(saved);
  draft.main.channel_id = "other";
  expect(
    moderationProblem(
      draft,
      "join",
      [{ ...channel, id: "other" }],
      true,
      saved,
    ),
  ).toBeNull();
  draft.main.channel_id = "main";
  draft.main.forum_tag_id = "new-tag";
  expect(
    moderationProblem(
      draft,
      "join",
      [
        {
          ...channel,
          type: "forum",
          available_tags: [{ id: "new-tag", name: "New", moderated: false }],
        },
      ],
      true,
      saved,
    ),
  ).toBeNull();
});

it("uses the newly resolved channel diagnostic for a draft destination", () => {
  const saved = settings("deleted");
  const draft = cloneSettings(saved);
  draft.main.channel_id = "other";
  expect(
    moderationProblem(
      draft,
      "join",
      [{ ...channel, id: "other", problem: "archived_thread" }],
      true,
      saved,
    )?.label,
  ).toBe("Archived thread");
});

it("does not diagnose disabled events or categories", () => {
  const saved = settings("deleted");
  saved.events.join.enabled = false;
  expect(moderationProblem(saved, "join", [], true)).toBeNull();
  saved.events.join.enabled = true;
  saved.categories.members.mode = "off";
  expect(moderationProblem(saved, "join", [], true)).toBeNull();
});

it("ignores an unknown cause and a diagnostic for another channel", () => {
  const saved = settings("deleted");
  saved.destination_problems!.events!.join!.channel_id = "old";
  expect(moderationProblem(saved, "join", [channel], true)).toBeNull();
  saved.destination_problems!.events!.join = {
    channel_id: "main",
    problem: "unexpected" as DestinationProblem,
  };
  expect(moderationProblem(saved, "join", [channel], true)).toBeNull();
});

it("keeps read diagnostics out of the editable payload", () => {
  const saved = settings("deleted");
  saved.unavailable = ["destinations"];
  const draft = cloneSettings(saved);
  expect(draft).not.toHaveProperty("destination_problems");
  expect(draft).not.toHaveProperty("unavailable");
});
