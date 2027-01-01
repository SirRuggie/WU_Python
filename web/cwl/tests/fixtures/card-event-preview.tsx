import React from "react";
import { createRoot } from "react-dom/client";
import CardEventWorkspace from "../../src/cardEvent/CardEventWorkspace";
import CardEventSettings from "../../src/cardEvent/CardEventSettings";
import CardEventLink from "../../src/cardEvent/CardEventLink";
import type { CardGroup, Collection } from "../../src/cardEvent/types";
import groupsData from "./card-event-catalog.json";
import "../../src/tokens.css";
import "../../src/style.css";
const groups = groupsData as CardGroup[];
const parameters = new URLSearchParams(location.search);
const mode = parameters.get("fixture") || "mine";
const settings = {
  enabled: !["off", "settings-off", "settings-no-role"].includes(mode),
  role_id: mode === "settings-no-role" ? null : "111111111111111111",
  revision: 1,
};
const calls: string[] = [];
let own: Collection = {
  tag: "#PYY",
  player_name: "Aurora Champion",
  clan_name: "Warriors United",
  clan_tag: "#QYY",
  discord_id: "222222222222222222",
  visible: true,
  visibility_revision: 1,
  updated_at: "2027-01-01T05:00:00Z",
  groups: Object.fromEntries(
    groups.slice(0, mode === "empty" ? 0 : 3).map((group, index) => [
      group.id,
      {
        revision: 1,
        saved_at: "2027-01-01T05:00:00Z",
        missing: group.cards.slice(0, index + 2).map((card) => card.id),
        spare: group.cards.slice(-3).map((card) => card.id),
      },
    ]),
  ),
};
const members = (
  mode === "many"
    ? Array.from({ length: 55 }, (_, i) => `Member ${i + 1}`)
    : ["Blaze", "Cinder", "Delta"]
).map((name, i) => ({
  ...own,
  tag: `#QYY${i}`,
  player_name: name,
  clan_name: i ? "Morning Woods" : "Warriors United",
  discord_id: mode === "no-contact" ? null : "333333333333333333",
  wanted: groups[0].cards.slice(0, 5).map((card) => card.id),
  offered: groups[0].cards.slice(-4).map((card) => card.id),
  return_cards: [],
  two_way: i === 0,
  same_clan: i === 0,
}));
window.fetch = async (input, options) => {
  const url = new URL(String(input), location.origin);
  if (
    url.origin !== location.origin ||
    !url.pathname.startsWith("/api/cwl/event-cards/")
  )
    throw new Error("Fixture blocks external calls");
  calls.push(`${options?.method || "GET"} ${url.pathname}`);
  const body = options?.body ? JSON.parse(String(options.body)) : {};
  let result: unknown;
  if (mode === "role-failure" && url.pathname.endsWith("/access"))
    return Response.json(
      { error: "Your server role could not be checked. Try again." },
      { status: 503 },
    );
  if (mode === "failure" && url.pathname.endsWith("/me"))
    return Response.json(
      { error: "Clash of Cards is unavailable. Try again." },
      { status: 503 },
    );
  if (url.pathname.endsWith("/access"))
    result = {
      ...settings,
      can_open: settings.enabled && mode !== "no-access",
      role_name: "WU family member",
      reason: "The WU family member role is required to open Clash of Cards.",
      is_owner: true,
      settings,
      season: "2027-01",
    };
  else if (url.pathname.endsWith("/roles"))
    result = { roles: [{ id: settings.role_id, name: "WU family member" }] };
  else if (url.pathname.endsWith("/settings")) {
    Object.assign(settings, body, { revision: settings.revision + 1 });
    result = settings;
  } else if (!settings.enabled)
    return Response.json(
      { error: "Clash of Cards has ended." },
      { status: 404 },
    );
  else if (url.pathname.endsWith("/me"))
    result = {
      season: "2027-01",
      groups,
      accounts: [
        {
          tag: own.tag,
          name: own.player_name,
          clan_tag: own.clan_tag,
          clan_name: own.clan_name,
        },
      ],
      collections: [own],
    };
  else if (url.pathname.includes("/groups/")) {
    if (mode === "conflict")
      return Response.json(
        { error: "These cards changed somewhere else." },
        { status: 409 },
      );
    if (mode === "save-error")
      return Response.json(
        { error: "Could not save cards. Try again." },
        { status: 503 },
      );
    const group = url.pathname.split("/").at(-1)!;
    own = {
      ...own,
      groups: {
        ...own.groups,
        [group]: {
          missing: body.missing,
          spare: body.spare,
          revision: body.revision + 1,
          saved_at: "2027-01-01T05:10:00Z",
        },
      },
    };
    result = { collection: own };
  } else if (url.pathname.endsWith("/visibility")) {
    own = {
      ...own,
      visible: body.visible,
      visibility_revision: body.revision + 1,
    };
    result = { collection: own };
  } else if (url.pathname.endsWith("/matches"))
    result = {
      have:
        mode === "no-matches"
          ? []
          : members.slice(
              Number(url.searchParams.get("offset") || 0),
              Number(url.searchParams.get("offset") || 0) + 50,
            ),
      need: members.slice(0, 2),
      have_total: mode === "no-matches" ? 0 : members.length,
      need_total: 2,
      offset: 0,
      limit: 50,
    };
  else if (url.pathname.endsWith("/everyone"))
    result = {
      accounts: mode === "no-matches" ? [] : members,
      card_results: url.searchParams.get("search")
        ? [{ card: groups[0].cards[0], have_spare: 2, need: 1 }]
        : [],
      offset: 0,
      limit: 25,
      has_more: false,
    };
  else if (url.pathname.includes("/everyone/"))
    result = {
      collection:
        members.find(
          (row) =>
            row.tag === decodeURIComponent(url.pathname.split("/").at(-1)!),
        ) || members[0],
    };
  else throw new Error("Unknown fixture path");
  if (mode === "accounts" && url.pathname.endsWith("/me"))
    (result as { accounts: unknown[] }).accounts.push({
      tag: "#GYY",
      name: "Second account",
      clan_tag: own.clan_tag,
      clan_name: own.clan_name,
    });
  return Response.json(result);
};
Object.assign(window, { cardEventFixtureCalls: () => [...calls] });
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <main
      className="roster-ui"
      style={{ padding: 16, maxWidth: 1140, margin: "0 auto" }}
    >
      {mode.startsWith("settings") || mode === "off" || mode === "home" ? (
        <>
          <h1>Events</h1>
          {mode !== "home" && <CardEventSettings />}
          <CardEventLink
            onOpen={() => {
              location.href = "/card-event-preview.html";
            }}
          />
        </>
      ) : (
        <CardEventWorkspace
          onBack={() => {
            location.href = "/card-event-preview.html?fixture=settings";
          }}
        />
      )}
    </main>
  </React.StrictMode>,
);
