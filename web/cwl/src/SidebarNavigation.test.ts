import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import DashboardIcon from "./DashboardIcon";
import SidebarNavigation, {
  dashboardViews,
  type DashboardView,
  navigationLabel,
  navigationSection,
  visibleNavigationSections,
} from "./SidebarNavigation";

const memberIds = ["my-dashboard", "activity", "my-cwl"];
const itemsFor = (permissions: string[], canEdit = true, isOwner = false) =>
  visibleNavigationSections(canEdit, isOwner, permissions).flatMap(
    (section) => section.items,
  );
const markup = (
  view: Parameters<typeof SidebarNavigation>[0]["view"],
  permissions: string[] = [],
  isOwner = false,
) =>
  renderToStaticMarkup(
    createElement(SidebarNavigation, {
      userId: "nav-fixture",
      view,
      canEdit: permissions.length > 0 || isOwner,
      isOwner,
      permissions,
      onNavigate: () => {},
    }),
  );

it("includes Base bank for members and hides staff tools without grants", () => {
  const sections = visibleNavigationSections(false, false);
  expect(sections.map((section) => section.id)).toEqual(memberIds);
  expect(
    sections.flatMap((section) => section.items.map((item) => item.view)),
  ).toEqual([
    "home",
    "search",
    "todo",
    "wars",
    "bases",
    "events",
    "signup",
    "signup",
    "assignments",
  ]);
  expect(markup("home")).not.toContain("Staff tools");
});

it("gives roster-only staff one flat CWL group and a direct overview", () => {
  const sections = visibleNavigationSections(true, false, ["cwl_roster"]);
  expect(sections.map((section) => section.id)).toEqual([
    ...memberIds,
    "staff-overview",
    "cwl",
  ]);
  expect(
    sections
      .find((section) => section.id === "cwl")
      ?.items.map((item) => item.label),
  ).toEqual(["Build roster", "Declaration check"]);
  const html = markup("roster", ["cwl_roster"]);
  expect(html).toContain("Staff tools</h2>");
  expect(html).toContain('aria-controls="navigation-cwl"');
  expect(html).toContain('aria-expanded="true"');
  expect(html).not.toContain("navigation-staff-tools");
  expect(html).not.toContain("cwl-results");
});

it("orders all owner destinations in top-level direct links and flat groups", () => {
  const sections = visibleNavigationSections(true, true);
  expect(sections.map((section) => section.id)).toEqual([
    ...memberIds,
    "staff-overview",
    "cwl",
    "clans",
    "members-moderation",
    "tickets",
    "bot",
    "admin",
  ]);
  expect(
    sections
      .find((section) => section.id === "cwl")
      ?.items.map((item) => item.label),
  ).toEqual([
    "Seasons",
    "Build roster",
    "Finalize roster",
    "Announcements",
    "Declaration check",
    "Signup reminders",
    "Return reminders",
    "Lazy war reminders",
    "Results & bonuses",
    "Exports & history",
  ]);
  expect(
    sections
      .find((section) => section.id === "clans")
      ?.items.map((item) => item.label),
  ).toEqual([
    "Family clans",
    "Clan weights",
    "Strikes & replacements",
    "FWA tools",
  ]);
  expect(
    sections
      .find((section) => section.id === "members-moderation")
      ?.items.map((item) => item.label),
  ).toEqual(["Members", "Moderation"]);
  expect(
    sections
      .find((section) => section.id === "tickets")
      ?.items.map((item) => item.label),
  ).toEqual(["Tickets", "Ticket settings"]);
  expect(
    sections
      .find((section) => section.id === "bot")
      ?.items.map((item) => item.label),
  ).toEqual(["Command triggers", "Image gallery", "World clocks"]);
  expect(
    sections
      .find((section) => section.id === "admin")
      ?.items.map((item) => item.label),
  ).toEqual(["Staff access", "Band monitor", "Dashboard issues"]);
  const destinations = sections.flatMap((section) =>
    section.items.map(
      (item) => `${item.view}:${item.step || item.signupPanel || ""}`,
    ),
  );
  expect(destinations).toHaveLength(34);
  expect(new Set(destinations).size).toBe(destinations.length);
  const html = markup("home", [], true);
  expect(html.indexOf("Staff overview")).toBeLessThan(
    html.indexOf("navigation-cwl"),
  );
  expect(html.indexOf("navigation-clans")).toBeLessThan(
    html.indexOf("navigation-members-moderation"),
  );
  expect(html).not.toContain("navigation-staff-tools");
  expect(html).not.toContain("cwl-results");
});

it("preserves each permission list and hides empty groups or unauthorized direct links", () => {
  const cases: Array<[string, string[]]> = [
    ["clans", ["clan-management"]],
    ["clan_weights", ["weight-trial"]],
    ["strikes", ["strikes"]],
    ["strikes_add", ["strikes"]],
    ["strikes_remove", ["strikes"]],
    ["member_roles", ["members-settings", "moderation"]],
    ["recruitment", ["applications-settings"]],
    ["tickets", ["tickets", "applications-settings"]],
    ["fwa", ["fwa-settings"]],
    ["text_commands", ["text-commands", "image-gallery"]],
    ["server_tools", ["world-clocks", "connections-settings"]],
  ];
  for (const [scope, expected] of cases) {
    const staffViews = visibleNavigationSections(false, false, [scope])
      .filter(
        (section) =>
          !memberIds.includes(section.id) && section.id !== "staff-overview",
      )
      .flatMap((section) => section.items.map((item) => item.view));
    expect(staffViews).toEqual(expected);
  }
  expect(itemsFor(["cwl_roster"]).map((item) => item.view)).not.toContain(
    "publication",
  );
  expect(itemsFor(["cwl_publish"]).map((item) => item.view)).not.toContain(
    "roster",
  );
  // One page for both halves: either grant shows it, and nothing else does.
  expect(itemsFor(["cwl_send"]).map((item) => item.view)).toContain(
    "participation",
  );
  expect(itemsFor(["cwl_bonuses"]).map((item) => item.view)).toContain(
    "participation",
  );
  expect(itemsFor(["cwl_roster"]).map((item) => item.view)).not.toContain(
    "participation",
  );
  expect(itemsFor(["server_tools"]).map((item) => item.view)).not.toContain(
    "moderation",
  );
  expect(
    itemsFor(["cwl_roster"], false).map((item) => item.view),
  ).not.toContain("roster");
  expect(itemsFor(["cwl_roster"]).map((item) => item.view)).not.toContain(
    "access",
  );
});

it("uses the approved labels for menu and page naming", () => {
  expect(navigationLabel("declaration")).toBe("Declaration check");
  expect(navigationLabel("image-gallery")).toBe("Image gallery");
  expect(navigationLabel("tickets")).toBe("Tickets");
  expect(navigationLabel("applications-settings")).toBe("Ticket settings");
  expect(navigationLabel("publication", "announce")).toBe("Announcements");
  expect(navigationSection("applications-settings")).toBe("Tickets");
  expect(navigationSection("weight-trial")).toBe("Clans");
  expect(navigationSection("moderation")).toBe("Members & moderation");
  expect(navigationSection("bases")).toBe("Activity");
  expect(navigationSection("connections-settings")).toBe("Admin");
  expect(navigationLabel("connections-settings")).toBe("Band monitor");
});

it("gives every view the top-bar title it had before the label map", () => {
  const titles: Record<DashboardView, string> = {
    "weight-trial": "Clan weights",
    search: "Search",
    bases: "Base bank",
    wars: "Wars",
    events: "Events",
    "card-event": "Clash of Cards",
    declaration: "Declaration check",
    "image-gallery": "Image gallery",
    "world-clocks": "World clocks",
    tickets: "Tickets",
    "staff-overview": "Staff overview",
    "clan-management": "Family clans",
    strikes: "Strikes & replacements",
    replacements: "Strikes & replacements",
    "members-settings": "Members",
    "member-timezones": "Members",
    "member-activity": "Moderation",
    moderation: "Moderation",
    "applications-settings": "Ticket settings",
    "fwa-settings": "FWA tools",
    "connections-settings": "Band monitor",
    "cwl-returns": "Return reminders",
    "lazy-war-reminders": "Lazy war reminders",
    "text-commands": "Command triggers",
    manage: "Server management",
    reminders: "Signup reminders",
    todo: "Tasks",
    home: "Home",
    exports: "Exports & history",
    signup: "Sign up",
    assignments: "My clan assignments",
    roster: "Build roster",
    publication: "Finalize roster",
    participation: "Results & bonuses",
    staff: "Seasons",
    access: "Staff access",
    issues: "Dashboard issues",
  };
  expect(Object.keys(titles).sort()).toEqual([...dashboardViews].sort());
  for (const view of dashboardViews)
    expect(navigationLabel(view), view).toBe(titles[view]);
  expect(navigationLabel("signup", "review", "saved")).toBe("My signups");
  expect(navigationLabel("publication", "announce")).toBe("Announcements");
});

it("renders semantic icons with a shared bell for reminder pages", () => {
  const sections = visibleNavigationSections(true, true);
  const icons = sections.flatMap((section) => [
    ...(!section.direct ? [section.icon] : []),
    ...section.items.map((item) => item.icon),
  ]);
  const rendered = icons.map((name) =>
    renderToStaticMarkup(createElement(DashboardIcon, { name })),
  );
  expect(icons.filter((name) => name === "bell")).toHaveLength(2);
  expect(new Set(icons).size).toBe(icons.length - 1);
  expect(new Set(rendered).size).toBe(rendered.length - 1);
  expect(icons).toContain("war");
  expect(icons).toContain("fwa");
  expect(icons).not.toContain("tools");
});

it("uses the staff label for the overview and the group for moderation", () => {
  expect(navigationSection("staff-overview")).toBe("Staff tools");
  expect(navigationSection("moderation")).toBe("Members & moderation");
  expect(navigationSection("member-activity")).toBe("Members & moderation");
});
it("places Lazy reminders after return reminders under the reminder grant", () => {
  const rows = itemsFor(["cwl_reminders"]);
  const ids = rows.map((row) => row.view);
  expect(ids.indexOf("lazy-war-reminders")).toBe(
    ids.indexOf("cwl-returns") + 1,
  );
  expect(
    itemsFor(["cwl_roster"]).some((row) => row.view === "lazy-war-reminders"),
  ).toBe(false);
});
