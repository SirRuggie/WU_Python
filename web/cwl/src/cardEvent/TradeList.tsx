import { useState } from "react";
import DiscordContact from "../DiscordContact";
import { relativeTime } from "../commandTime";
import { Button, StatusPill } from "../rosterUi/primitives";
import type { Card, Collection, Match } from "./types";

export function cardNames(ids: string[], cards: Map<string, Card>) {
  return ids.map((id) => cards.get(id)?.name || "Unknown card").join(", ");
}
export function updatedLabel(value: Collection["updated_at"]) {
  if (!value) return "Not entered yet";
  const date = new Date(typeof value === "number" ? value * 1000 : value);
  return Number.isFinite(date.getTime())
    ? `Updated ${relativeTime(date.toISOString())}`
    : "Update time unavailable";
}
export function MemberLine({
  row,
  onOpen,
}: {
  row: Collection;
  onOpen?: () => void;
}) {
  return (
    <header>
      <div>
        {onOpen ? (
          <Button onClick={onOpen}>{row.player_name || "Member"}</Button>
        ) : (
          <h3>{row.player_name || "Member"}</h3>
        )}
        <p>{row.clan_name || "Clan unavailable"}</p>
        <small>{updatedLabel(row.updated_at)}</small>
      </div>
      <DiscordContact userId={row.discord_id} compact />
    </header>
  );
}
function CardNames({
  label,
  ids,
  cards,
}: {
  label: string;
  ids: string[];
  cards: Map<string, Card>;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <p>
      <strong>{label}</strong>{" "}
      {cardNames(expanded ? ids : ids.slice(0, 3), cards)}
      {ids.length > 3 && !expanded && (
        <>
          {" "}
          <Button className="card-event-more" onClick={() => setExpanded(true)}>
            +{ids.length - 3} more
          </Button>
        </>
      )}
    </p>
  );
}
export default function TradeList({
  title,
  rows,
  cards,
}: {
  title: string;
  rows: Match[];
  cards: Map<string, Card>;
}) {
  return (
    <section className="card-event-trades">
      <h2>{title}</h2>
      {!rows.length ? (
        <p>No matches in this list yet.</p>
      ) : (
        <ul className="card-event-members">
          {rows.map((row) => (
            <li className="card" key={row.tag}>
              <MemberLine row={row} />
              <div className="card-event-match-tags">
                {row.two_way && (
                  <StatusPill tone="success">Two-way trade</StatusPill>
                )}
                {row.same_clan && <StatusPill>Same clan</StatusPill>}
              </div>
              {!!row.wanted.length && (
                <CardNames
                  label="Cards you need"
                  ids={row.wanted}
                  cards={cards}
                />
              )}
              {!!row.offered.length && (
                <CardNames
                  label="Your spares they need"
                  ids={row.offered}
                  cards={cards}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
