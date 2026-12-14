import { useState } from "react";
import { searchInputProps } from "./inputProps";
import RosterFilterOptions from "./RosterFilterOptions";
import type { ActivityAccount } from "./strikeActivityView";

/** The list and slot search share both option sources and controls. */
export default function StrikeSharedFilters({
  accounts,
  clans,
  selectedClans,
  townHalls,
  disabled = false,
  clansDisabled = false,
  onChange,
}: {
  accounts: ActivityAccount[];
  clans: { tag: string; name: string; is_fwa?: boolean }[];
  selectedClans: string[];
  townHalls: number[];
  disabled?: boolean;
  clansDisabled?: boolean;
  onChange: (next: { clans?: string[]; townHalls?: number[] }) => void;
}) {
  const [query, setQuery] = useState("");
  const clanOptions = [
    ...clans,
    ...selectedClans
      .filter((tag) => !clans.some((clan) => clan.tag === tag))
      .map((tag) => ({ tag, name: tag })),
  ]
    .sort((a, b) => a.name.localeCompare(b.name))
    .filter((clan) =>
      `${clan.name} ${clan.tag}`.toLowerCase().includes(query.toLowerCase()),
    );
  const hallOptions = [
    ...new Set([
      ...accounts
        .map((row) => row.town_hall)
        .filter((hall): hall is number => !!hall),
      ...townHalls,
    ]),
  ].sort((a, b) => b - a);
  return (
    <div className="strike-shared-filters">
      <details className="strike-shared-filter">
        <summary>
          Clans{" "}
          <span>
            {selectedClans.length
              ? `${selectedClans.length} selected`
              : "All clans"}
          </span>
        </summary>
        <label>
          Find a clan
          <input
            {...searchInputProps}
            type="search"
            value={query}
            disabled={disabled || clansDisabled}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a clan…"
          />
        </label>
        <RosterFilterOptions
          title="Clans"
          selected={selectedClans}
          disabled={disabled || clansDisabled}
          onChange={(clans) => onChange({ clans })}
          options={clanOptions.map((clan) => ({
            value: clan.tag,
            label: clan.name,
            count: accounts.filter(
              (row) =>
                (row.left_clan ? row.last_clan_tag : row.current_clan_tag) ===
                clan.tag,
            ).length,
          }))}
        />
        {clansDisabled && (
          <small>Clan selection is kept while viewing Left history.</small>
        )}
      </details>
      <details className="strike-shared-filter">
        <summary>
          Town Hall{" "}
          <span>
            {townHalls.length > 1
              ? `${townHalls.length} Town Halls`
              : townHalls.length
                ? `TH${townHalls[0]}`
                : "Any Town Hall"}
          </span>
        </summary>
        <RosterFilterOptions
          title="Town Hall"
          selected={townHalls.map(String)}
          disabled={disabled}
          onChange={(halls) => onChange({ townHalls: halls.map(Number) })}
          options={hallOptions.map((hall) => ({
            value: String(hall),
            label: `TH${hall}`,
            count: accounts.filter((row) => row.town_hall === hall).length,
          }))}
        />
      </details>
    </div>
  );
}
