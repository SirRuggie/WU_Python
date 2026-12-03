// @vitest-environment happy-dom
import { act, useLayoutEffect } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, type Season } from "../api";
import HomeRosterCard, {
  homeRosterPingList,
  homeRosterSeason,
  type HomeRoster,
} from "./HomeRosterCard";
import HomeSnapshotStatus from "./HomeSnapshotStatus";
vi.mock("../api", () => ({ api: vi.fn() }));

const season: Season = {
  id: 5,
  label: "December 2026",
  status: "draft",
  signup_open: false,
  home_snapshot: { status: "saved", saved_at: "2026-12-02T00:00:00Z" },
};
const roster: HomeRoster = {
  snapshot: season.home_snapshot!,
  clan_tag: "#P0Y",
  clan_name: "Home clan",
  checked_at: "2026-12-02T01:00:00Z",
  players: Array.from({ length: 7 }, (_, index) => ({
    player_tag: `#P0Y${index}`,
    name: index === 0 ? "Player <img src=x>" : `Player ${index}`,
    town_hall: 16,
    role: "member",
    source: "war",
    source_label: "In last war only",
    current_clan_tag: "#CCC",
    current_clan_name: "CWL clan",
    link_status:
      index === 1
        ? "disputed"
        : index === 2
          ? "unavailable"
          : index === 3
            ? "unlinked"
            : "linked",
    discord_name: `Member ${index}`,
    discord_mention: `<@${100 + index}>`,
  })),
};
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
let copy: ReturnType<typeof vi.fn>;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  copy = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: copy },
  });
  vi.mocked(api).mockReset().mockResolvedValue(roster);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
async function render(active = true, clanTag = "#P0Y", seasons = [season]) {
  await act(async () =>
    root.render(
      <HomeRosterCard
        clanTag={clanTag}
        seasons={seasons}
        currentSeasonId={5}
        active={active}
      />,
    ),
  );
}
function button(label: string) {
  return [...host.querySelectorAll("button")].find(
    (node) => node.textContent === label,
  )!;
}

it("uses only the current or newest season with a snapshot", () => {
  const next = { ...season, id: 6, label: "January 2027", home_snapshot: null };
  expect(homeRosterSeason([season, next], 5)?.id).toBe(5);
  expect(homeRosterSeason([season, next], null)).toBeUndefined();
  expect(homeRosterSeason([season], null)?.id).toBe(5);
});
it("does not read while closed or when the current/latest season has no snapshot", async () => {
  await render(false);
  expect(api).not.toHaveBeenCalled();
  await render(true, "#P0Y", [{ ...season, home_snapshot: null }]);
  expect(api).not.toHaveBeenCalled();
  expect(host.textContent).toBe("");
});
it("shows five players, expands the rest and renders external text safely", async () => {
  await render();
  expect(host.querySelectorAll(".home-roster-players li")).toHaveLength(5);
  expect(host.querySelector("img")).toBeNull();
  expect(host.textContent).toContain("Player <img src=x>");
  expect(host.textContent).toContain("Linked to two Discord users");
  expect(host.textContent).toContain("Links unavailable");
  expect(host.textContent).toContain("Not linked");
  expect(host.textContent).not.toContain("<@");
  await act(async () => button("Show all (7)").click());
  expect(host.querySelectorAll(".home-roster-players li")).toHaveLength(7);
  expect(button("Show less").getAttribute("aria-expanded")).toBe("true");
  await act(async () => button("Show less").click());
  expect(host.querySelectorAll(".home-roster-players li")).toHaveLength(5);
});
it("copies only unique verified mentions with the clan header", async () => {
  await render();
  await act(async () => button("Copy ping list").click());
  expect(copy).toHaveBeenCalledWith(
    "Come back home to Home clan after CWL\n<@100> <@104> <@105> <@106>",
  );
  expect(host.textContent).toContain("Ping list copied");
  const duplicate = {
    ...roster,
    players: [
      roster.players[0],
      roster.players[0],
      { ...roster.players[4], discord_mention: "@everyone" },
    ],
  };
  expect(homeRosterPingList(duplicate)).toBe(
    "Come back home to Home clan after CWL\n<@100>",
  );
});
it("shows copy failure and allows retry", async () => {
  copy.mockRejectedValueOnce(new Error("Denied"));
  await render();
  await act(async () => button("Copy ping list").click());
  expect(host.textContent).toContain(
    "Could not copy the ping list. Try again.",
  );
  await act(async () => button("Copy ping list").click());
  expect(host.textContent).toContain("Ping list copied");
});
it("shows an unavailable read as an error and recovers after retry", async () => {
  vi.mocked(api).mockRejectedValueOnce(
    new Error("Home roster sources unavailable."),
  );
  await render();
  expect(host.textContent).toContain("Home roster sources unavailable.");
  expect(host.textContent).not.toContain("Everyone in this snapshot is home.");
  await act(async () => button("Try again").click());
  expect(host.textContent).toContain("Player <img src=x>");
});
it("discards a stale clan response", async () => {
  let resolveOld!: (value: HomeRoster) => void;
  vi.mocked(api).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveOld = resolve;
      }),
  );
  await render();
  vi.mocked(api).mockResolvedValueOnce({
    ...roster,
    clan_tag: "#CCC",
    clan_name: "New home",
  });
  await render(true, "#CCC");
  await act(async () =>
    resolveOld({
      ...roster,
      players: [{ ...roster.players[0], name: "Old response" }],
    }),
  );
  expect(host.textContent).not.toContain("Old response");
  expect(api).toHaveBeenLastCalledWith("/seasons/5/home-roster?clan=%23CCC");
});
it("hides a missing snapshot and shows a saved empty roster", async () => {
  vi.mocked(api).mockResolvedValueOnce({
    ...roster,
    snapshot: null,
    players: [],
  });
  await render();
  expect(host.textContent).toBe("");
  vi.mocked(api).mockResolvedValueOnce({ ...roster, players: [] });
  await render(false);
  await render();
  expect(host.textContent).toContain("Everyone in this snapshot is home.");
  expect(button("Copy ping list")).toBeUndefined();
});
it("shows saved and failed snapshot status without pending filler", async () => {
  await act(async () =>
    root.render(<HomeSnapshotStatus snapshot={season.home_snapshot} />),
  );
  expect(host.textContent).toContain("Home snapshot saved");
  await act(async () =>
    root.render(
      <HomeSnapshotStatus snapshot={{ status: "failed", saved_at: null }} />,
    ),
  );
  expect(host.textContent).toBe("Home snapshot failed");
  await act(async () =>
    root.render(
      <HomeSnapshotStatus snapshot={{ status: "pending", saved_at: null }} />,
    ),
  );
  expect(host.textContent).toBe("");
});

it("neutralizes mentions and line breaks in the copied clan header", () => {
  const copy = homeRosterPingList({
    ...roster,
    clan_name: " @everyone\n@here\r\n<@123> <@!456> <@&789>\tHome\u2028clan ",
  });
  const [header, mentions] = copy.split("\n");
  expect(header).toBe(
    "Come back home to @\u200beveryone @\u200bhere <@\u200b123> <@\u200b!456> <@\u200b&789> Home clan after CWL",
  );
  expect(header).not.toMatch(/@everyone|@here|<@[!&]?[0-9]/);
  expect(copy.split("\n")).toHaveLength(2);
  expect(mentions).toBe("<@100> <@104> <@105> <@106>");
});
it("reacts to refreshed season summaries from missing through pending to saved and failed", async () => {
  await render(true, "#P0Y", [{ ...season, home_snapshot: null }]);
  expect(api).not.toHaveBeenCalled();
  const pending = { status: "pending" as const, saved_at: null };
  vi.mocked(api).mockResolvedValueOnce({
    ...roster,
    snapshot: pending,
    players: [],
  });
  await render(true, "#P0Y", [{ ...season, home_snapshot: pending }]);
  expect(host.textContent).toContain("Home snapshot pending");
  vi.mocked(api).mockResolvedValueOnce(roster);
  await render();
  expect(host.textContent).toContain("Home snapshot saved");
  expect(host.textContent).toContain("Player <img src=x>");
  const failed = { status: "failed" as const, saved_at: null };
  vi.mocked(api).mockResolvedValueOnce({
    ...roster,
    snapshot: failed,
    players: [],
  });
  await render(true, "#P0Y", [{ ...season, home_snapshot: failed }]);
  expect(host.textContent).toContain("Home snapshot failed");
  expect(host.querySelector(".home-roster-players")).toBeNull();
  expect(api).toHaveBeenCalledTimes(3);
});

it("hides a previous season's copy payload before passive effects run", async () => {
  const visibleCopies: string[] = [];
  function Probe({ seasonId }: { seasonId: number }) {
    useLayoutEffect(() => {
      visibleCopies.push(
        host.querySelector(".home-roster-players")?.textContent || "",
      );
    }, [seasonId]);
    const current = { ...season, id: seasonId };
    return (
      <HomeRosterCard
        clanTag="#P0Y"
        seasons={[current]}
        currentSeasonId={seasonId}
        active
      />
    );
  }
  await act(async () => root.render(<Probe seasonId={5} />));
  expect(host.textContent).toContain("Player <img src=x>");
  vi.mocked(api).mockImplementationOnce(() => new Promise(() => {}));
  await act(async () => root.render(<Probe seasonId={6} />));
  expect(visibleCopies).toEqual(["", ""]);
  expect(button("Copy ping list")).toBeUndefined();
  expect(host.textContent).not.toContain("Player <img src=x>");
});

it("shows the completed return-list fill time in the existing snapshot status", async () => {
  await act(async () =>
    root.render(
      <HomeSnapshotStatus
        snapshot={{
          status: "saved",
          saved_at: "2026-12-02T12:00:00Z",
          return_lists_filled_at: "2026-12-02T12:01:00Z",
        }}
      />,
    ),
  );
  expect(host.textContent).toContain("Home snapshot saved");
  expect(host.textContent).toContain("Return lists filled");
});
