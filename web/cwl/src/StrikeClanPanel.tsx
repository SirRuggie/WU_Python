import { useRef, useState, type CSSProperties } from "react";
import ActionPanel from "./ActionPanel";
import RosterFilterOptions from "./RosterFilterOptions";
import { searchInputProps } from "./inputProps";
import type { ActivityAccount } from "./strikeActivityView";
import type { ActivityFilters } from "./strikeActivityFilters";

export default function StrikeClanPanel({
  clans,
  accounts,
  filters,
  trigger,
  onClose,
  onHistoryClose,
  onChange,
}: {
  clans: { tag: string; name: string; is_fwa?: boolean }[];
  accounts: ActivityAccount[];
  filters: ActivityFilters;
  trigger: HTMLElement;
  onClose: () => void;
  onHistoryClose: () => void;
  onChange: (clans: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  const searchInput = useRef<HTMLInputElement>(null);
  const options = [
    ...clans,
    ...filters.clans
      .filter((tag) => !clans.some((clan) => clan.tag === tag))
      .map((tag) => ({ tag, name: tag, is_fwa: undefined })),
  ].sort((a, b) => a.name.localeCompare(b.name));
  const visible = options.filter(
    (clan) =>
      (filters.clanType === "all" ||
        (filters.clanType === "fwa"
          ? clan.is_fwa === true
          : clan.is_fwa === false)) &&
      `${clan.name} ${clan.tag}`.toLowerCase().includes(query.toLowerCase()),
  );
  const hidden = options.filter(
    (clan) => filters.clans.includes(clan.tag) && !visible.includes(clan),
  );
  const rows = (list: typeof options) =>
    list.map((clan) => ({
      value: clan.tag,
      label: clan.name,
      count: accounts.filter(
        (row) =>
          (row.left_clan ? row.last_clan_tag : row.current_clan_tag) ===
          clan.tag,
      ).length,
    }));
  const bounds = trigger.getBoundingClientRect();
  const position = {
    "--strike-clan-left": `${Math.max(12, Math.min(bounds.left, window.innerWidth - 344))}px`,
    "--strike-clan-top": `${Math.min(bounds.bottom + 8, window.innerHeight - 220)}px`,
  } as CSSProperties;
  return (
    <ActionPanel
      title="Clans"
      className="roster-ui strike-clan-panel"
      style={position}
      trigger={trigger}
      onClose={onClose}
      onHistoryClose={onHistoryClose}
      footer={
        <>
          <button
            type="button"
            disabled={!filters.clans.length}
            onClick={() => onChange([])}
          >
            Clear
          </button>
          <button type="button" className="primary" onClick={onClose}>
            Done
          </button>
        </>
      }
    >
      <div className="strike-clan-picker">
        <label className="strike-clan-search">
          Find a clan
          <span>
            <input
              {...searchInputProps}
              ref={searchInput}
              type="search"
              maxLength={80}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Find a clan…"
            />
            {query && (
              <button
                type="button"
                aria-label="Clear clan search"
                onClick={() => {
                  setQuery("");
                  searchInput.current?.focus();
                }}
              >
                ×
              </button>
            )}
          </span>
        </label>
        {hidden.length > 0 && (
          <RosterFilterOptions
            title="Selected"
            options={rows(hidden)}
            selected={filters.clans}
            onChange={onChange}
          />
        )}
        <RosterFilterOptions
          title="Clan options"
          options={rows(visible)}
          selected={filters.clans}
          onChange={onChange}
        />
        {!visible.length && <p>No clans match</p>}
      </div>
    </ActionPanel>
  );
}
