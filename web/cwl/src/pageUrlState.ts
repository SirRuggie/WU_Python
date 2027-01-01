import type { DashboardView } from "./SidebarNavigation";

type ParamSpec = { values: readonly string[]; fallback: string };

/**
 * Page tabs and main filters kept in the address. Defaults stay out of the URL,
 * so every link that exists today keeps its short form and its meaning.
 */
export const pageParamSpecs: Partial<
  Record<DashboardView, Record<string, ParamSpec>>
> = {
  "fwa-settings": { points: { values: ["settings", "clans"], fallback: "" } },
  "card-event": {
    tab: { values: ["mine", "trades", "everyone"], fallback: "mine" },
  },
  roster: {
    tab: {
      values: ["assign", "compare", "rules", "weights"],
      fallback: "assign",
    },
  },
  participation: { pool: { values: ["main", "lazy"], fallback: "main" } },
  "clan-management": {
    type: {
      values: ["war-reminders", "war-feed", "fwa-war-plans", "th-upgrades"],
      fallback: "war-reminders",
    },
    status: {
      values: ["all", "enabled", "off", "not_set_up", "attention"],
      fallback: "all",
    },
    "reminder-status": {
      values: ["all", "enabled", "off", "not_set_up", "attention"],
      fallback: "all",
    },
    tab: {
      values: ["clans", "overview", "feed", "upgrades", "history", "logs"],
      fallback: "clans",
    },
  },
  moderation: {
    tab: { values: ["history", "invites", "channels"], fallback: "history" },
  },
  strikes: {
    tab: { values: ["history", "leave", "settings"], fallback: "history" },
  },
  todo: {
    tab: {
      values: ["war", "cwl", "raid", "games", "private"],
      fallback: "",
    },
  },
  tickets: {
    status: {
      values: ["open", "all", "approved", "denied", "closed"],
      fallback: "open",
    },
    type: {
      values: ["all", "main", "fwa", "recruit", "account", "staff"],
      fallback: "all",
    },
  },
};

/** One value; an unknown or missing value gives the fallback. */
export function parsePageParam(
  view: DashboardView,
  key: string,
  search: string,
): string {
  const spec = pageParamSpecs[view]?.[key];
  if (!spec) return "";
  const params = new URLSearchParams(search);
  const value =
    params.get(key) ||
    (view === "tickets" && key === "type" ? params.get("kind") : "") ||
    "";
  return spec.values.includes(value) ? value : spec.fallback;
}

/** Query string with only the known, non-default params of this page. */
export function pageParamQuery(view: DashboardView, search: string): string {
  const params = new URLSearchParams();
  for (const [key, spec] of Object.entries(pageParamSpecs[view] || {})) {
    const value = parsePageParam(view, key, search);
    if (value && value !== spec.fallback) params.set(key, value);
  }
  if (view === "clan-management") {
    const input = new URLSearchParams(search);
    for (const key of ["q", "category"]) {
      const value = input.get(key);
      if (value) params.set(key, value.slice(0, key === "q" ? 200 : 80));
    }
  }
  return params.toString();
}

/** Replaces the current entry's param so Back keeps leaving the page, not the tab. */
export function replacePageParam(
  view: DashboardView,
  key: string,
  value: string,
) {
  const spec = pageParamSpecs[view]?.[key];
  if (!spec || typeof window === "undefined") return;
  const url = new URL(window.location.href);
  if (view === "tickets" && key === "type") url.searchParams.delete("kind");
  if (value && value !== spec.fallback && spec.values.includes(value))
    url.searchParams.set(key, value);
  else url.searchParams.delete(key);
  window.history.replaceState(
    window.history.state,
    "",
    url.pathname + url.search + url.hash,
  );
}
