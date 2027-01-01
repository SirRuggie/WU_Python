import {
  activityFilterKeys,
  activityFilterQuery,
  parseActivityFilters,
} from "./strikeActivityFilters";
import { managementTarget, townHallManagementPath } from "./managementLinks";
import { cwlTarget } from "./staffLinks";
export type MemberView =
  | "home"
  | "bases"
  | "search"
  | "wars"
  | "events"
  | "card-event"
  | "todo"
  | "signup"
  | "assignments";
export const memberPaths: Record<string, string> = {
  home: "/",
  signup: "/signup",
  assignments: "/assignments",
  todo: "/tasks",
  wars: "/wars",
  events: "/events",
  "card-event": "/events/cards",
  search: "/search",
  bases: "/bases",
};
export function savedSignupTarget(search: string, pathname = "/"): boolean {
  const params = new URLSearchParams(search);
  return (
    pathname.replace(/\/$/, "") === "/my-signups" ||
    (pathname === "/" && params.get("view") === "my-signups") ||
    ((pathname.replace(/\/$/, "") === "/signup" ||
      (pathname === "/" &&
        ["signup", "signups"].includes(params.get("view") || ""))) &&
      (params.get("tab") === "saved" || params.get("signupPanel") === "saved"))
  );
}
export function memberTarget(
  search: string,
  pathname = "/",
): { view: MemberView; season: string; signupPanel?: "saved" } {
  const params = new URLSearchParams(search);
  pathname = pathname === "/" ? "/" : pathname.replace(/\/$/, "");
  const saved = savedSignupTarget(search, pathname);
  const pathView = Object.entries(memberPaths).find(
    ([, path]) => path === pathname && path !== "/",
  )?.[0];
  const value =
    (saved ? "signup" : pathView) ||
    (params.get("view") === "signups" ? "signup" : params.get("view"));
  const view = (
    [
      "home",
      "search",
      "wars",
      "events",
      "card-event",
      "todo",
      "signup",
      "assignments",
      "bases",
    ].includes(value || "")
      ? value
      : "home"
  ) as MemberView;
  return {
    view,
    season: "",
    ...(saved ? { signupPanel: "saved" as const } : {}),
  };
}
export function memberPath(view: string, _season = ""): string {
  return memberPaths[view] || "/";
}
export function loginPath(
  search: string,
  retry: boolean,
  pathname = "/",
): string {
  const weightPage =
    ["/clan-weights", "/weight", "/weights", "/weight-trial"].includes(
      pathname.replace(/\/$/, ""),
    ) ||
    (pathname === "/" &&
      new URLSearchParams(search).get("view") === "weight-trial");
  const staffView = cwlTarget(search, pathname);
  const managementView = managementTarget(search, pathname);
  const target = memberTarget(search, pathname);
  const params = new URLSearchParams({
    view:
      staffView ||
      managementView ||
      (weightPage
        ? "weight-trial"
        : target.signupPanel === "saved"
          ? "my-signups"
          : target.view),
  });
  const incoming = new URLSearchParams(search);
  const townHallPath = townHallManagementPath(pathname);
  if (townHallPath)
    params.set("town_hall", townHallPath.split("/")[3] || "list");
  if (staffView && /^\d{1,18}$/.test(incoming.get("season") || ""))
    params.set("season", incoming.get("season")!);
  if (
    staffView === "publication" &&
    ["review", "announce"].includes(incoming.get("step") || "")
  )
    params.set("step", incoming.get("step")!);
  if (managementView === "members-settings") {
    const member = incoming.get("account") || incoming.get("member") || "";
    if (/^[1-9][0-9]{14,21}$/.test(member)) params.set("account", member);
  }
  if (managementView === "strikes" || managementView === "replacements") {
    const normalized = new URLSearchParams(
      activityFilterQuery(
        parseActivityFilters(search, managementView === "replacements"),
      ),
    );
    for (const key of activityFilterKeys)
      if (
        incoming.has(key) ||
        (key === "th" && incoming.has("slot_th")) ||
        (key === "clans" && incoming.has("slot_clan"))
      )
        for (const value of normalized.getAll(key)) params.append(key, value);
    for (const key of ["tag", "clan"]) {
      const value = incoming.get(key);
      if (value && /^#[0289PYLQGRJCUV]{3,15}$/.test(value))
        params.set(key, value);
    }
  }
  if (weightPage) {
    for (const key of ["player", "clan"]) {
      const value = incoming.get(key);
      if (value && /^#[A-Z0-9]{1,20}$/i.test(value)) params.set(key, value);
    }
  }
  if (
    target.view === "card-event" &&
    ["trades", "everyone"].includes(incoming.get("tab") || "")
  )
    params.set("tab", incoming.get("tab")!);
  if (target.season) params.set("season", target.season);
  if (retry) params.set("retry", "1");
  return `/api/cwl/auth/discord?${params}`;
}
