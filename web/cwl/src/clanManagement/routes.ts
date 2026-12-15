export const clanSections = [
  "Details",
  "Roles",
  "Channels",
  "Artwork",
  "War reminders",
  "War feed",
  "Strike notices",
  "Logs",
  "TH upgrades",
] as const;
export const clanTabs = ["Setup", "Discord", "Alerts", "Logs"] as const;
export type ClanTab = (typeof clanTabs)[number];
export type ClanSection = (typeof clanSections)[number] | ClanTab;
export const clanTabSections: Record<
  ClanTab,
  readonly (typeof clanSections)[number][]
> = {
  Setup: ["Details", "Artwork"],
  Discord: ["Roles", "Channels"],
  Alerts: ["War reminders", "War feed", "Strike notices", "TH upgrades"],
  Logs: ["Logs"],
};
export function clanTab(section: ClanSection): ClanTab {
  if (clanTabs.includes(section as ClanTab)) return section as ClanTab;
  return (
    clanTabs.find((tab) =>
      clanTabSections[tab].includes(section as (typeof clanSections)[number]),
    ) || "Setup"
  );
}
export function clanSectionSlug(section: ClanSection): string {
  return section.toLowerCase().replaceAll(" ", "-");
}
export type ClanRoute = {
  tab: "clans" | "overview" | "feed" | "upgrades" | "history" | "logs";
  tag?: string;
  section?: ClanSection;
  list?: ClanLogsListState;
  directory?: ClanDirectoryState;
  from?: string;
};
const slugs = [
  "details",
  "roles",
  "channels",
  "artwork",
  "war-reminders",
  "war-feed",
  "strike-notices",
  "logs",
  "th-upgrades",
];
export function clanRoute(path: string): ClanRoute | undefined {
  const parts = path.replace(/\/$/, "").split("/").slice(1);
  if (parts[0] !== "clans") return;
  if (parts.length === 1) return { tab: "clans" };
  if (
    parts.length === 2 &&
    ["reminders", "war-feed", "th-upgrades", "history", "logs"].includes(
      parts[1],
    )
  )
    return {
      tab:
        parts[1] === "reminders"
          ? "overview"
          : parts[1] === "war-feed"
            ? "feed"
            : parts[1] === "th-upgrades"
              ? "upgrades"
              : parts[1] === "logs"
                ? "logs"
                : "history",
    };
  let tag: string;
  try {
    tag = decodeURIComponent(parts[1]).toUpperCase();
  } catch {
    return;
  }
  if (!/^#[A-Z0-9]{3,15}$/.test(tag) || parts.length > 3) return;
  const tab = clanTabs.find((value) => clanSectionSlug(value) === parts[2]);
  const index = parts[2] ? slugs.indexOf(parts[2]) : -1;
  if (parts[2] && !tab && index < 0) return;
  return {
    tab: "clans",
    tag,
    section: tab || (index >= 0 ? clanSections[index] : "Setup"),
  };
}
export function clanPath(route: ClanRoute): string {
  if (["overview", "feed", "upgrades", "logs"].includes(route.tab))
    return clanLogsPath(route.list || parseClanLogsState("", route.tab));

  if (route.tab === "history") return "/clans/history";
  if (!route.tag || !/^#[A-Z0-9]{3,15}$/.test(route.tag))
    return clanDirectoryPath(route.directory || { query: "", category: "" });
  const section = route.section || "Setup";
  const path =
    "/clans/" +
    encodeURIComponent(route.tag) +
    (section === "Setup" || section === "Details"
      ? ""
      : "/" + clanSectionSlug(section));
  const origin = validClanOrigin(route.from);
  return origin ? path + "?from=" + encodeURIComponent(origin) : path;
}
export const clanLogTypes = [
  "war-reminders",
  "war-feed",
  "strike-notices",
  "fwa-war-plans",
  "th-upgrades",
] as const;
export type ClanLogType = (typeof clanLogTypes)[number];
export type ClanLogsListState = {
  type: string;
  status: "all" | "enabled" | "off" | "not_set_up" | "attention";
  query: string;
  category: string;
};
export function parseClanLogsState(
  search: string,
  tab = "logs",
): ClanLogsListState {
  const params = new URLSearchParams(search);
  const legacyType =
    tab === "feed"
      ? "war-feed"
      : tab === "upgrades"
        ? "th-upgrades"
        : "war-reminders";
  const requested = params.get("type") || legacyType;
  const status = params.get("status") || params.get("reminder-status") || "all";
  return {
    type: clanLogTypes.includes(requested as ClanLogType)
      ? requested
      : legacyType,
    status: ["all", "enabled", "off", "not_set_up", "attention"].includes(
      status,
    )
      ? (status as ClanLogsListState["status"])
      : "all",
    query: (params.get("q") || "").slice(0, 200),
    category: (params.get("category") || "").slice(0, 80),
  };
}
export function clanLogsPath(state: ClanLogsListState): string {
  const safe = parseClanLogsState(
    new URLSearchParams({
      type: state.type,
      status: state.status,
      q: state.query,
      category: state.category,
    }).toString(),
  );
  const params = new URLSearchParams({ type: safe.type });
  if (safe.status !== "all") params.set("status", safe.status);
  if (safe.query) params.set("q", safe.query);
  if (safe.category) params.set("category", safe.category);
  return "/clans/logs?" + params;
}
export function validClanLogsOrigin(value?: string | null): string | undefined {
  if (
    !value ||
    !value.startsWith("/clans/logs") ||
    /[\\\u0000-\u001f]/.test(value)
  )
    return;
  try {
    decodeURIComponent(value);
    const url = new URL(value, "https://dashboard.invalid");
    if (
      url.origin !== "https://dashboard.invalid" ||
      url.pathname !== "/clans/logs" ||
      url.hash
    )
      return;
    const canonical = new URL(
      clanLogsPath(parseClanLogsState(url.search)),
      url.origin,
    );
    const scroll = url.searchParams.get("scroll");
    if (scroll && /^\d{1,7}$/.test(scroll))
      canonical.searchParams.set("scroll", scroll);
    return canonical.pathname + canonical.search;
  } catch {
    return;
  }
}
export function clanLogsOriginScroll(origin?: string): number {
  const safe = validClanLogsOrigin(origin);
  return safe
    ? Number(
        new URL(safe, "https://dashboard.invalid").searchParams.get("scroll") ||
          0,
      )
    : 0;
}
export function clanLogsOriginLabel(origin?: string): string {
  const type = parseClanLogsState(
    new URL(
      validClanLogsOrigin(origin) || "/clans/logs",
      "https://dashboard.invalid",
    ).search,
  ).type;
  return (
    {
      "war-reminders": "War reminders",
      "war-feed": "War feed",
      "strike-notices": "Strike notices",
      "fwa-war-plans": "FWA war plans",
      "th-upgrades": "TH upgrades",
    }[type] || "Clan logs"
  );
}

export type ClanDirectoryState = { query: string; category: string };
export function parseClanDirectoryState(search: string): ClanDirectoryState {
  const params = new URLSearchParams(search);
  return {
    query: (params.get("q") || "").slice(0, 200),
    category: (params.get("category") || "").slice(0, 80),
  };
}
export function clanDirectoryPath(state: ClanDirectoryState): string {
  const params = new URLSearchParams();
  if (state.query) params.set("q", state.query.slice(0, 200));
  if (state.category) params.set("category", state.category.slice(0, 80));
  return "/clans" + (params.size ? "?" + params : "");
}
export function validClanOrigin(value?: string | null): string | undefined {
  const logs = validClanLogsOrigin(value);
  if (logs) return logs;
  if (!value || /[\\\u0000-\u001f]/.test(value)) return;
  try {
    decodeURIComponent(value);
    const url = new URL(value, "https://dashboard.invalid");
    if (
      url.origin !== "https://dashboard.invalid" ||
      url.pathname !== "/clans" ||
      url.hash
    )
      return;
    const canonical = new URL(
      clanDirectoryPath(parseClanDirectoryState(url.search)),
      url.origin,
    );
    const scroll = url.searchParams.get("scroll");
    if (scroll && /^\d{1,7}$/.test(scroll))
      canonical.searchParams.set("scroll", scroll);
    return canonical.pathname + canonical.search;
  } catch {
    return;
  }
}
export function clanOriginScroll(origin?: string): number {
  const safe = validClanOrigin(origin);
  return safe
    ? Number(
        new URL(safe, "https://dashboard.invalid").searchParams.get("scroll") ||
          0,
      )
    : 0;
}
