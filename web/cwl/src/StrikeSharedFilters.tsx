import FilterChips from "./FilterChips";
import type { ActivityAccount } from "./strikeActivityView";

/** Registry levels, loaded accounts and saved selections remain available. */
export default function StrikeSharedFilters({
  accounts,
  townHalls,
  levels = [],
  disabled = false,
  onChange,
}: {
  accounts: ActivityAccount[];
  townHalls: number[];
  levels?: number[];
  disabled?: boolean;
  onChange: (next: { townHalls: number[] }) => void;
}) {
  const hallOptions = [
    ...new Set([
      ...levels,
      ...accounts
        .map((row) => row.town_hall)
        .filter((hall): hall is number => !!hall),
      ...townHalls,
    ]),
  ].sort((a, b) => b - a);
  return (
    <div className="strike-town-hall-filter">
      <span>Town Hall</span>
      <FilterChips
        label="Town Hall"
        role="group"
        value={null}
        selectedValues={townHalls}
        className="strike-town-hall-chips"
        disabled={disabled}
        options={hallOptions.map((hall) => ({
          value: hall,
          label: `TH${hall}`,
          count: accounts.filter((row) => row.town_hall === hall).length,
        }))}
        onChange={(hall) =>
          onChange({
            townHalls: townHalls.includes(hall)
              ? townHalls.filter((value) => value !== hall)
              : [...townHalls, hall],
          })
        }
      />
    </div>
  );
}
