import type {
  ManagementDocument,
  ManagementField,
} from "../../src/serverManagement";
export function returnClanDocument(mode = "running"): ManagementDocument {
  const main = mode.startsWith("main");
  const state =
    mode === "not_saved"
      ? "not_saved"
      : mode.includes("expired")
        ? "expired"
        : mode === "paused"
          ? "paused"
          : mode === "idle"
            ? "idle"
            : main
              ? "manual"
              : "scheduled";
  const section = main ? "MAIN" : "FWA";
  const endpoint = `/manage/return-reminders/${section}/%23AAA`;
  const count = mode === "one" ? 1 : mode === "55" ? 55 : 26;
  const fields: ManagementField[] = [
    {
      key: "clan_tag",
      label: "Clan tag",
      value: "#AAA",
      type: "text",
      readonly: true,
    },
    {
      key: "section",
      label: "Home clan type",
      value: section,
      type: "text",
      readonly: true,
    },
    {
      key: "destination",
      label: "Return channel",
      value: "123",
      type: "channel",
      readonly: true,
      options: [
        { value: "123", label: main ? "main-come-home" : "fwa-come-home" },
      ],
    },
  ];
  if (state !== "not_saved")
    fields.push(
      { key: "player_tag", label: "Add player tag", value: "", type: "text" },
      {
        key: "player_tags",
        label: "Saved players to remove",
        value: [],
        type: "multiselect",
        options: Array.from({ length: count }, (_, index) => {
          const value = `#2Q2${String(index + 1).padStart(3, "0")}`;
          return {
            value,
            label: `${index === 1 ? "محارب العائلة" : `Player ${index + 1}`} · ${value}`,
          };
        }),
      },
      {
        key: "every_minutes",
        label: "Reminder interval",
        value: 60,
        type: "select",
        options: [30, 60, 120].map((value) => ({
          value: String(value),
          label: String(value),
        })),
      },
    );
  const ids =
    state === "not_saved"
      ? ["save"]
      : [
          "away",
          "add",
          "remove",
          "send",
          "replace",
          "clear",
          ...(!main ? ["start", "pause", "resume"] : []),
        ];
  return {
    id: section + "#AAA",
    label: mode === "long" ? "WWWWWWWWWWWWWWW" : "Lazy Dragons",
    description: "Manage the home-clan return list.",
    group: "War",
    endpoint,
    revision: "fixture-321",
    action_only: true,
    return_expiry_window_available: true,
    readonly: mode === "readonly",
    fields,
    return_status: {
      state,
      label:
        mode === "scheduled"
          ? "Scheduled to start"
          : state === "scheduled"
            ? "Running"
            : state === "manual"
              ? "Manual sends"
              : state,
      players: state === "not_saved" ? 0 : count,
      starts_at: "2026-12-03T12:00:00Z",
      expires_at: "2026-12-09T12:00:00Z",
      last_sent_at: "2026-12-03T13:00:00Z",
      every_minutes: main ? null : 60,
    },
    actions: ids.map((id) => ({
      id,
      label: id,
      endpoint: endpoint + "/actions/" + id,
      confirm: `${id} this saved list?`,
    })),
  };
}
