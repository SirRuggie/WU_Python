import type { ManagementSection } from "./serverManagement";
export const managementAreas = {
  "lazy-war-reminders": {
    title: "Lazy war reminders",
    description: "One schedule for every Lazy CWL clan this season.",
  },
  "members-settings": {
    title: "Members",
    description: "Find people, manage roles, time zones and nicknames.",
  },
  "applications-settings": {
    title: "Ticket settings",
    description:
      "Set up ticket channels, roles, questions and messages. Review live conversations in Tickets.",
  },
  "fwa-settings": {
    title: "FWA tools",
    description: "Manage war messages, bases and clan settings.",
  },
  "connections-settings": {
    title: "Band monitor",
    description: "Check the band monitor connection and its settings.",
  },
  "cwl-returns": {
    title: "Return reminders",
    description: "Manage saved CWL clans and reminders to return home.",
  },
} as const;
export type ManagementArea = keyof typeof managementAreas;
export function isManagementArea(value: string): value is ManagementArea {
  return Object.hasOwn(managementAreas, value);
}
export function sectionArea(section: ManagementSection): ManagementArea | null {
  if (["roles", "server_roles"].includes(section.id)) return "members-settings";
  if (section.id === "band_monitor") return "connections-settings";
  if (section.id === "cwl_rosters" || section.id.startsWith("cwl-"))
    return "cwl-returns";
  if (section.id === "town_halls") return "fwa-settings";
  if (section.id.startsWith("fwa_") || section.id.startsWith("war--"))
    return "fwa-settings";
  if (
    section.id.startsWith("ticket_") ||
    /^(gauntlet|destination|question|staff|decision|publish)--/.test(section.id)
  )
    return "applications-settings";
  return null;
}
export function areaSections(
  sections: ManagementSection[],
  area: ManagementArea,
) {
  return sections
    .filter(
      (section) =>
        section.allowed !== false &&
        sectionArea(section) === area &&
        !section.destination,
    )
    .map((section) => {
      let group = section.group;
      if (area === "applications-settings")
        group =
          section.id === "ticket_testing"
            ? "Testing"
            : section.id === "ticket_settings" ||
                section.id.startsWith("destination--")
              ? "Channels & roles"
              : section.id.startsWith("question--")
                ? "Questions"
                : section.id.startsWith("staff--") ||
                    section.id.startsWith("decision--")
                  ? "Staff messages"
                  : "Messages";
      if (area === "fwa-settings")
        group = section.id.startsWith("war--") ? "War messages" : "Clan tools";
      return { ...section, group };
    });
}
