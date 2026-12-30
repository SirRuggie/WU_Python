import { countLabel } from "./countLabel";
import { comparisonAge, sameLocationClan } from "./comparisonLocation";
import { MapPin } from "lucide-react";

type Location = {
  current_clan_tag?: string | null;
  current_clan_name?: string | null;
  current_clan_checked_at?: string | null;
};
export function playerClanStatus(
  assignedTag: string | null,
  assignedName: string,
  location: Location,
  now: number,
  checking = false,
) {
  const currentClanKnown = Number.isFinite(
    Date.parse(location.current_clan_checked_at || ""),
  );
  const sameClan =
    !!assignedTag && sameLocationClan(location, assignedTag, assignedName);
  const inClan = !!(currentClanKnown && sameClan);
  const name = assignedTag ? assignedName : "Unplaced";
  const current =
    location.current_clan_name ||
    location.current_clan_tag ||
    (assignedTag ? "No clan" : "in no clan");
  const age = comparisonAge(location.current_clan_checked_at || undefined, now);
  const minutes = Math.max(
    0,
    Math.floor(
      (now - Date.parse(location.current_clan_checked_at || "")) / 60000,
    ),
  );
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  const spokenAge =
    minutes === 0
      ? "just now"
      : [
          hours ? countLabel(hours, "hour") : "",
          remainder ? countLabel(remainder, "minute") : "",
        ]
          .filter(Boolean)
          .join(" ") + " ago";
  const suffix = !currentClanKnown
    ? `${checking ? "Checking…" : "location not checked yet"}`
    : inClan
      ? `In clan · ${age}`
      : `Now in ${current === "in no clan" ? "no clan" : current} · ${age}`;
  const description =
    `Assigned clan: ${name}.` +
    (!currentClanKnown
      ? checking
        ? " Checking location."
        : " Location not checked yet."
      : ` ${inClan ? "In clan" : `Now in ${current === "in no clan" || current === "No clan" ? "no clan" : current}`}, checked ${spokenAge}.`);
  return {
    currentClanKnown,
    checking,
    inClan,
    name,
    current,
    age,
    spokenAge,
    suffix,
    description,
    assigned: !!assignedTag,
  };
}
export default function PlayerClanStatus({
  status,
  className = "",
  id,
  showAssigned = true,
  currentOnly = false,
  neutral = false,
}: {
  status: ReturnType<typeof playerClanStatus>;
  className?: string;
  id?: string;
  showAssigned?: boolean;
  currentOnly?: boolean;
  neutral?: boolean;
}) {
  const currentName =
    neutral && ["No clan", "in no clan"].includes(status.current)
      ? "no clan"
      : status.current;
  const unknown = status.checking ? "Checking…" : "location not checked yet";
  const description = neutral
    ? status.currentClanKnown
      ? `Current clan: ${currentName}. Location checked ${status.spokenAge}.`
      : unknown
    : status.description;
  return (
    <span id={id} className={`player-clan-status ${className}`}>
      <span
        className={`roster-player-placement${status.inClan ? " is-in-clan" : status.assigned && status.currentClanKnown ? " is-elsewhere" : ""}${!status.assigned ? " is-unassigned" : ""}${status.checking && !status.currentClanKnown ? " is-checking" : ""}`}
        title={neutral ? description : `${status.name} ${status.suffix}`}
        aria-hidden="true"
      >
        {showAssigned && (
          <strong translate={status.assigned ? "no" : undefined}>
            {status.name}
          </strong>
        )}
        {status.inClan && !currentOnly && (
          <span className="player-in-clan-pill">In clan</span>
        )}
        <span className="roster-player-current" title={status.suffix}>
          {!status.currentClanKnown ? (
            neutral ? (
              <>
                <MapPin
                  className="player-location-pin"
                  size={14}
                  aria-hidden="true"
                />
                <span className="player-current-clan is-location-unknown">
                  {unknown}
                </span>
              </>
            ) : (
              `${showAssigned ? " · " : ""}${unknown}`
            )
          ) : status.inClan && !currentOnly ? (
            `· ${status.age}`
          ) : (
            <>
              <MapPin
                className="player-location-pin"
                size={14}
                aria-hidden="true"
              />{" "}
              <span
                translate={
                  ["No clan", "in no clan"].includes(status.current)
                    ? undefined
                    : "no"
                }
                className={
                  status.assigned && !status.inClan
                    ? "player-current-clan is-elsewhere"
                    : "player-current-clan"
                }
              >
                {currentName}
              </span>{" "}
              <span className="player-location-age">· {status.age}</span>
            </>
          )}
        </span>
      </span>
      <span className="sr-only" role="note" aria-label={description} />
    </span>
  );
}
