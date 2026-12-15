import { Button } from "../rosterUi/primitives";
import { useEffect, useRef, useState } from "react";
import { api, type HomeSnapshot, type Season } from "../api";
import { monthSeasons, seasonMonthLabel } from "../seasonLabels";
import LoadError from "../LoadError";
import HomeSnapshotStatus from "./HomeSnapshotStatus";
import "./HomeRosterCard.css";

export type HomeRosterPlayer = {
  player_tag: string;
  name: string;
  town_hall: number | null;
  role: string;
  source: "clan" | "war";
  source_label: string;
  current_clan_tag: string | null;
  current_clan_name: string | null;
  link_status: "linked" | "unlinked" | "disputed" | "unavailable";
  discord_name: string | null;
  discord_mention: string | null;
};
export type HomeRoster = {
  snapshot: HomeSnapshot | null;
  clan_tag: string;
  clan_name: string;
  players: HomeRosterPlayer[];
  checked_at: string;
};

export function homeRosterSeason(
  seasons: readonly Season[],
  currentSeasonId: number | null,
) {
  const current = seasons.find((season) => season.id === currentSeasonId);
  if (current?.home_snapshot) return current;
  const latest = monthSeasons(seasons)[0];
  return latest?.home_snapshot ? latest : undefined;
}

export function homeRosterPingList(roster: HomeRoster) {
  const mentions = [
    ...new Set(
      roster.players
        .filter((player) => player.link_status === "linked")
        .map((player) => player.discord_mention)
        .filter(
          (mention): mention is string =>
            !!mention && /^<@[1-9][0-9]{0,19}>$/.test(mention),
        ),
    ),
  ];
  const clanName = roster.clan_name
    .replace(/\s+/g, " ")
    .replace(/@/g, "@\u200b")
    .trim();
  return mentions.length
    ? `Come back home to ${clanName} after CWL\n${mentions.join(" ")}`
    : "";
}

function linkLabel(player: HomeRosterPlayer) {
  if (player.link_status === "unavailable") return "Links unavailable";
  if (player.link_status === "disputed") return "Linked to two Discord users";
  if (player.link_status === "unlinked") return "Not linked";
  return player.discord_name || "Linked member";
}

export default function HomeRosterCard({
  clanTag,
  seasons,
  currentSeasonId,
  active,
}: {
  clanTag: string;
  seasons: readonly Season[];
  currentSeasonId: number | null;
  active: boolean;
}) {
  const season = homeRosterSeason(seasons, currentSeasonId);
  const [loaded, setLoaded] = useState<{
    identity: string;
    roster: HomeRoster;
  } | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [retry, setRetry] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");
  const generation = useRef(0);
  const identity = `${season?.id ?? ""}:${clanTag}`;
  const latestIdentity = useRef(identity);
  latestIdentity.current = identity;
  const roster = loaded?.identity === identity ? loaded.roster : null;

  useEffect(() => {
    const turn = ++generation.current;
    setLoaded(null);
    setError("");
    setCopyStatus("");
    setExpanded(false);
    setLoading(false);
    if (!active || !season) return;
    setLoading(true);
    void api<HomeRoster>(
      `/seasons/${season.id}/home-roster?clan=${encodeURIComponent(clanTag)}`,
    )
      .then((result) => {
        if (turn !== generation.current) return;
        if (result.clan_tag !== clanTag)
          throw new Error("Home roster response did not match this clan.");
        setLoaded({ identity, roster: result });
      })
      .catch((reason: unknown) => {
        if (turn === generation.current)
          setError(
            reason instanceof Error
              ? reason.message
              : "Home roster could not load.",
          );
      })
      .finally(() => {
        if (turn === generation.current) setLoading(false);
      });
    return () => {
      ++generation.current;
    };
  }, [active, season?.id, season?.home_snapshot?.status, clanTag, retry]);

  if (!active || !season) return null;
  if (roster && !roster.snapshot) return null;
  const pingList = roster ? homeRosterPingList(roster) : "";
  const players = roster?.players || [];
  async function copy() {
    if (!roster || !pingList || latestIdentity.current !== identity) return;
    const copiedIdentity = identity;
    setCopyStatus("");
    try {
      await navigator.clipboard.writeText(pingList);
      if (latestIdentity.current === copiedIdentity)
        setCopyStatus("Ping list copied");
    } catch {
      if (latestIdentity.current === copiedIdentity)
        setCopyStatus("Could not copy the ping list. Try again.");
    }
  }
  return (
    <section className="home-roster" aria-label="Come home">
      <div className="home-roster-heading">
        <div>
          <h3>Come home</h3>
          <p className="muted">{seasonMonthLabel(season)}</p>
        </div>
        {!!pingList && (
          <Button type="button" onClick={() => void copy()}>
            Copy ping list
          </Button>
        )}
      </div>
      <HomeSnapshotStatus snapshot={roster?.snapshot || season.home_snapshot} />
      <LoadError
        message={error}
        onRetry={() => setRetry((value) => value + 1)}
        busy={loading}
      />
      {loading && (
        <p role="status" className="muted">
          Loading home roster…
        </p>
      )}
      {roster?.snapshot?.status === "pending" && (
        <p className="muted">Home snapshot pending</p>
      )}
      {roster?.snapshot?.status === "saved" && !players.length && (
        <p>Everyone in this snapshot is home.</p>
      )}
      {!!players.length && (
        <>
          <ul className="home-roster-players">
            {(expanded ? players : players.slice(0, 5)).map((player) => (
              <li key={player.player_tag}>
                <div className="home-roster-player">
                  <strong>{player.name}</strong>
                  <span>
                    {player.player_tag} · TH {player.town_hall ?? "—"}
                  </span>
                </div>
                <div className="home-roster-context">
                  <span>
                    {player.current_clan_name || "Not in a family clan"}
                  </span>
                  <span className="muted">{player.source_label}</span>
                  <span className="muted">{linkLabel(player)}</span>
                </div>
              </li>
            ))}
          </ul>
          {players.length > 5 && (
            <Button
              type="button"
              aria-expanded={expanded}
              onClick={() => setExpanded((value) => !value)}
            >
              {expanded ? "Show less" : `Show all (${players.length})`}
            </Button>
          )}
        </>
      )}
      {copyStatus && <p role="status">{copyStatus}</p>}
    </section>
  );
}
