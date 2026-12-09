import { activityFilterKeys } from "./strikeActivityFilters";
import {
  clanRoute,
  clanPath,
  parseClanLogsState,
  validClanOrigin,
  parseClanDirectoryState,
  type ClanRoute,
} from "./clanManagement/routes";
import { memberPaths, savedSignupTarget } from "./memberLinks";
import { dashboardViews, type DashboardView } from "./SidebarNavigation";
import { cwlPaths } from "./staffLinks";
import { managementPaths, townHallManagementPath } from "./managementLinks";
import { parseResultsState, resultsStateQuery } from "./resultsUrlState";
import { pageParamQuery, parsePageParam } from "./pageUrlState";
const staffPaths: Record<string, string> = {
  ...cwlPaths,
  ...managementPaths,
  "weight-trial": "/clan-weights",
};
const weightAliases = ["/weight", "/weights", "/weight-trial"];
export type DashboardRoute = {
  familyClan?: ClanRoute;
  townHallPath?: string;
  replacementClan?: string;
  replacementTag?: string;
  strikeTag?: string;
  strikeState?: string;
  flowFrom?: "strikes" | "replacements";
  view: DashboardView;
  season: string;
  weightPlayer?: string;
  weightClan?: string;
  moderationMember?: string;
  signupPanel?: "register" | "saved";
  step?: "review" | "announce";
  activityFilter?: string;
  activityKind?: "war" | "cwl";
  /** Results & bonuses: pool, clan, outcome, sort and step keys. */
  resultsState?: string;
  /** Page tab and filter keys (tab, status, type); see pageUrlState.ts. */
  pageState?: string;
  ticket?: string;
};
const resultsViews = ["participation"];
export function dashboardTarget(
  search: string,
  pathname = "/",
): DashboardRoute {
  pathname = pathname === "/" ? "/" : pathname.replace(/\/$/, "");
  pathname =
    (
      {
        "/clans/strikes": "/strikes",
        "/clans/replacements": "/replacements",
      } as Record<string, string>
    )[pathname] || pathname;
  const familyPath = clanRoute(pathname);
  const family =
    familyPath &&
    pathname.replace(/\/$/, "") === "/clans" &&
    new URLSearchParams(search).has("tab")
      ? {
          ...familyPath,
          tab: parsePageParam(
            "clan-management",
            "tab",
            search,
          ) as ClanRoute["tab"],
        }
      : familyPath;
  if (family) {
    if (["logs", "overview", "feed", "upgrades"].includes(family.tab)) {
      family.list = parseClanLogsState(search, family.tab);
      family.tab = "logs";
    } else if (family.tag) {
      family.from = validClanOrigin(new URLSearchParams(search).get("from"));
    } else if (family.tab === "clans") {
      family.directory = parseClanDirectoryState(search);
    }
  }
  const townHallPath = townHallManagementPath(pathname);
  const params = new URLSearchParams(search);
  const saved = savedSignupTarget(search, pathname);
  const moderationMember = /^\/server\/moderation\/member\/(\d{17,20})$/.exec(
    pathname,
  )?.[1];
  const pathView = Object.entries({ ...memberPaths, ...staffPaths }).find(
    ([, path]) => path !== "/" && path === pathname,
  )?.[0];
  const requested =
    (townHallPath ? "fwa-settings" : undefined) ||
    (family ? "clan-management" : undefined) ||
    (saved ? "signup" : undefined) ||
    (moderationMember ? "moderation" : undefined) ||
    (weightAliases.includes(pathname) ? "weight-trial" : pathView) ||
    (params.get("view") === "signups" ? "signup" : params.get("view"));
  const value =
    pathname === "/server/member-activity" || requested === "member-activity"
      ? "moderation"
      : requested === "member-timezones"
        ? "members-settings"
        : requested === "manage-signups"
          ? "roster"
          : requested === "bonuses"
            ? "participation"
            : requested;
  const view: DashboardView = dashboardViews.includes(value as DashboardView)
    ? (value as DashboardView)
    : "home";
  return {
    ...(townHallPath ? { townHallPath } : {}),
    ...(family && (pathname !== "/clans" || family.tab !== "clans")
      ? { familyClan: family }
      : {}),
    ...(value === "weight-trial"
      ? {
          weightPlayer: /^#[A-Z0-9]{1,20}$/i.test(params.get("player") || "")
            ? params.get("player")!
            : undefined,
          weightClan: /^#[A-Z0-9]{1,20}$/i.test(params.get("clan") || "")
            ? params.get("clan")!
            : undefined,
        }
      : {}),
    ...(["strikes", "replacements"].includes(value || "") &&
    (activityFilterKeys.some((key) => params.has(key)) ||
      (value === "strikes" && params.get("view") === "replacements"))
      ? {
          strikeState: new URLSearchParams([
            // Discord links say view=replacements; the roster reads activity_view.
            ...(value === "strikes" &&
            params.get("view") === "replacements" &&
            !params.has("activity_view")
              ? [["activity_view", "replacements"]]
              : []),
            ...activityFilterKeys.flatMap((key) =>
              params.getAll(key).map((value) => [key, value]),
            ),
          ]).toString(),
        }
      : {}),
    ...(value === "moderation" && moderationMember ? { moderationMember } : {}),
    ...(saved ? { signupPanel: "saved" as const } : {}),
    view,
    ...(view === "todo" && /^#[A-Z0-9]{1,20}$/i.test(params.get("filter") || "")
      ? { activityFilter: params.get("filter")! }
      : {}),
    ...(value === "publication" &&
    ["review", "announce"].includes(params.get("step") || "")
      ? { step: params.get("step") as "review" | "announce" }
      : {}),
    ...(resultsViews.includes(value || "") &&
    resultsStateQuery(parseResultsState(search))
      ? { resultsState: resultsStateQuery(parseResultsState(search)) }
      : {}),
    ...(pageParamQuery(view, search)
      ? { pageState: pageParamQuery(view, search) }
      : {}),
    ...(view === "tickets" &&
    /^ticket_[0-9]{1,22}$/.test(params.get("ticket") || "")
      ? { ticket: params.get("ticket")! }
      : {}),
    ...(value === "replacements" &&
    /^#[0289PYLQGRJCUV]{3,15}$/.test(params.get("clan") || "")
      ? { replacementClan: params.get("clan")! }
      : {}),
    ...(["replacements", "strikes"].includes(value || "") &&
    /^#[0289PYLQGRJCUV]{3,15}$/.test(params.get("tag") || "")
      ? {
          [value === "replacements" ? "replacementTag" : "strikeTag"]:
            params.get("tag")!,
        }
      : {}),
    ...((value === "replacements" && params.get("from") === "strikes") ||
    (value === "strikes" && params.get("from") === "replacements")
      ? { flowFrom: params.get("from") as "strikes" | "replacements" }
      : {}),
    season: /^\d{1,18}$/.test(params.get("season") || "")
      ? params.get("season")!
      : "",
  };
}
export const seasonViews = new Set([
  "reminders",
  "exports",
  "declaration",
  "publication",
  "participation",
  "roster",
  "staff",
]);
export function dashboardPath(route: DashboardRoute) {
  if (route.view === "fwa-settings" && route.townHallPath) {
    const path = townHallManagementPath(route.townHallPath);
    if (path) return path;
  }
  if (route.view === "clan-management" && route.familyClan) {
    const path = clanPath(route.familyClan);
    return path;
  }
  if (route.view === "signup" && route.signupPanel === "saved")
    return "/my-signups";
  if (
    route.view === "moderation" &&
    /^\d{17,20}$/.test(route.moderationMember || "")
  )
    return `/server/moderation/member/${route.moderationMember}`;
  if (memberPaths[route.view]) {
    const query = new URLSearchParams(
      pageParamQuery(route.view, route.pageState || ""),
    );
    if (
      route.view === "todo" &&
      /^#[A-Z0-9]{1,20}$/i.test(route.activityFilter || "")
    )
      query.set("filter", route.activityFilter!);
    return `${memberPaths[route.view]}${query.size ? `?${query}` : ""}`;
  }
  const path =
    route.view === "member-timezones"
      ? managementPaths["members-settings"]
      : staffPaths[route.view];
  const params = new URLSearchParams(path ? {} : { view: route.view });
  if (
    route.view === "replacements" &&
    /^#[0289PYLQGRJCUV]{3,15}$/.test(route.replacementClan || "")
  )
    params.set("clan", route.replacementClan!);
  const player =
    route.view === "replacements"
      ? route.replacementTag
      : route.view === "strikes"
        ? route.strikeTag
        : undefined;
  if (/^#[0289PYLQGRJCUV]{3,15}$/.test(player || ""))
    params.set("tag", player!);
  if (
    (route.view === "replacements" && route.flowFrom === "strikes") ||
    (route.view === "strikes" && route.flowFrom === "replacements")
  )
    params.set("from", route.flowFrom);
  if (route.view === "weight-trial") {
    if (route.weightPlayer) params.set("player", route.weightPlayer);
    if (route.weightClan) params.set("clan", route.weightClan);
  }
  if (route.view === "publication" && route.step)
    params.set("step", route.step);
  if (["strikes", "replacements"].includes(route.view) && route.strikeState) {
    const filters = new URLSearchParams(route.strikeState);
    for (const key of activityFilterKeys)
      for (const value of filters.getAll(key)) params.append(key, value);
  }
  if (
    route.pageState &&
    !(resultsViews.includes(route.view) && route.resultsState) &&
    !(route.view === "moderation" && route.moderationMember)
  )
    new URLSearchParams(pageParamQuery(route.view, route.pageState)).forEach(
      (value, key) => params.set(key, value),
    );
  if (
    route.view === "tickets" &&
    /^ticket_[0-9]{1,22}$/.test(route.ticket || "")
  )
    params.set("ticket", route.ticket!);
  if (route.season && seasonViews.has(route.view))
    params.set("season", route.season);
  if (resultsViews.includes(route.view) && route.resultsState)
    new URLSearchParams(
      resultsStateQuery(parseResultsState(route.resultsState)),
    ).forEach((value, key) => params.set(key, value));
  return `${path || "/"}${params.size ? `?${params}` : ""}`;
}
type HistoryPort = Pick<History, "state" | "pushState" | "replaceState" | "go">;
// Index entries so canceling Back/Forward returns to the original entry without
// adding duplicate visits or destroying the forward stack.
export class DashboardHistory {
  private index: number;
  private restoring = false;
  constructor(private history: HistoryPort) {
    this.index = Number.isInteger(history.state?.wuDashboardIndex)
      ? history.state.wuDashboardIndex
      : 0;
    history.replaceState(
      { ...history.state, wuDashboardIndex: this.index },
      "",
    );
  }
  get pending() {
    return this.restoring;
  }
  write(route: DashboardRoute, push: boolean) {
    if (this.restoring) return;
    if (push) this.index++;
    const current =
      typeof window === "undefined"
        ? null
        : dashboardTarget(window.location.search, window.location.pathname);
    const sameView = !push && current?.view === route.view;
    const samePage = sameView && current?.season === route.season;
    const url = new URL(dashboardPath(route), "https://dashboard.invalid");
    const account = samePage
      ? new URLSearchParams(window.location.search).get("account")
      : null;
    if (account) url.searchParams.set("account", account);
    // Tickets owns its local reader entry; auth/session refreshes must not
    // canonicalize an explicit deep link back into the list.
    if (
      sameView &&
      route.view === "tickets" &&
      route.ticket === undefined &&
      current?.ticket
    )
      url.searchParams.set("ticket", current.ticket);
    // Page tabs and filters belong to the view, so a season change keeps them.
    if (sameView && !route.pageState && !route.familyClan)
      new URLSearchParams(
        pageParamQuery(route.view, window.location.search),
      ).forEach((value, key) => url.searchParams.set(key, value));
    const state = samePage ? { ...this.history.state } : {};
    if (route.view === "clan-management") {
      if (this.history.state?.wuClanLogs)
        state.wuClanLogs = this.history.state.wuClanLogs;
      if (this.history.state?.wuClanDirectory)
        state.wuClanDirectory = this.history.state.wuClanDirectory;
    }
    this.history[push ? "pushState" : "replaceState"](
      {
        ...state,
        wuDashboardIndex: this.index,
        wuActivity: {
          view: route.view,
          filter: route.activityFilter || "",
          kind: route.activityKind,
        },
      },
      "",
      url.pathname + url.search,
    );
  }
  restoreTourEntry(state: unknown) {
    const target = (state as { wuDashboardIndex?: number } | null)
      ?.wuDashboardIndex;
    if (target === this.index) return;
    this.restoring = true;
    // A legacy same-document entry may have no index. Back still needs to
    // return forward once before the tour restores its saved URL.
    this.history.go(Number.isInteger(target) ? this.index - target! : 1);
  }
  pop(state: unknown, allow: () => boolean): boolean {
    const target = (state as { wuDashboardIndex?: number } | null)
      ?.wuDashboardIndex;
    if (this.restoring) {
      // Another Back/Forward click may already be queued while returning.
      if (Number.isInteger(target) && target !== this.index)
        this.history.go(this.index - target!);
      else this.restoring = false;
      return false;
    }
    if (!Number.isInteger(target)) return false;
    // Same-index entries are local overlays (for example an action panel), not a dashboard route visit.
    if (target === this.index) return false;
    if (!allow()) {
      if (this.index !== target) {
        this.restoring = true;
        this.history.go(this.index - target!);
      }
      return false;
    }
    this.index = target!;
    return true;
  }
}

export function activityContext(
  state: unknown,
  view: DashboardView,
): Pick<DashboardRoute, "activityFilter" | "activityKind"> {
  if (view !== "todo" && view !== "wars") return {};
  const value = (
    state as {
      wuActivity?: { view?: unknown; filter?: unknown; kind?: unknown };
    } | null
  )?.wuActivity;
  if (!value || value.view !== view) return {};
  return {
    activityFilter:
      typeof value.filter === "string" &&
      /^#[A-Z0-9]{1,20}$/i.test(value.filter)
        ? value.filter
        : "",
    ...(value.kind === "war" || value.kind === "cwl"
      ? { activityKind: value.kind }
      : {}),
  };
}
