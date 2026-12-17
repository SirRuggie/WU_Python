import { formatNumber } from "./format";
import { countLabel, countNoun } from "./countLabel";
import { relativeTime } from "./commandTime";
import type { ActivityAccount } from "./strikeActivityView";
import { Fragment, useEffect, useState, type ReactNode } from "react";
import AccountCard from "./AccountCard";
import { compactWeight } from "./replacementView";
import { groupKey, type ActivityGroupKey } from "./strikeActivityGroups";
import {
  memberName,
  hasNoActivity,
  quietDays,
  knownWars,
  warsWithoutAttacking,
  count,
  knownRaidMisses,
  type ActivitySort,
  type ActivityFilters,
} from "./strikeActivityFilters";
const warRatio = (row: ActivityAccount) => {
  const chain = warsWithoutAttacking(row);
  if (chain !== null && chain >= 1)
    return chain === 1
      ? "Missed last war"
      : `Missed last ${formatNumber(chain)} wars`;
  if (row.war_chain_unavailable) return null;
  const total = knownWars(row),
    attacked = count(row.attacked_wars);
  return total !== null && attacked !== null && attacked <= total
    ? `${attacked} of ${total} wars`
    : null;
};
const raidRatio = (row: ActivityAccount) =>
  knownRaidMisses(row) !== null
    ? `${row.attacked_raid_weekends} of ${row.observed_raid_weekends}`
    : null;
const seeded = (row: ActivityAccount) =>
  /clashking|clashperk/i.test(row.last_seen_source || "");
const priority = (row: ActivityAccount) =>
  row.priority === "replace_first" ? (
    <strong className="strike-priority-chopping">Chopping Block</strong>
  ) : row.priority === "high" ? (
    <span className="strike-priority-high">High</span>
  ) : null;
export function compactActivitySummary(row: ActivityAccount) {
  const quiet = quietDays(row),
    wars = warRatio(row),
    raids = raidRatio(row);
  return [
    quiet !== null
      ? `Quiet ${seeded(row) ? "~" : ""}${quiet}d`
      : hasNoActivity(row)
        ? "No activity yet"
        : null,
    wars,
    raids ? `${raids} raids` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}
const columns: { label: string; sort?: ActivitySort }[] = [
  { label: "Player", sort: "name" },
  { label: "TH", sort: "th" },
  { label: "Clan", sort: "clan" },
  { label: "Member" },
  { label: "Weight", sort: "weight" },
  { label: "Strikes", sort: "strikes" },
  { label: "Quiet", sort: "quiet" },
  { label: "Wars", sort: "wars" },
  { label: "Raids", sort: "raids" },
  { label: "Priority", sort: "priority" },
];
export default function StrikeActivityRows({
  rows,
  selecting,
  selected,
  busy,
  filters,
  onSort,
  onSelected,
  onChoose,
  renderGroup,
}: {
  rows: ActivityAccount[];
  selecting: boolean;
  selected: string[];
  busy: boolean;
  filters: ActivityFilters;
  onSort: (sort: ActivitySort) => void;
  onSelected: (tags: string[]) => void;
  onChoose: (row: ActivityAccount) => void;
  /** Heading for each run of rows in the same group; rows arrive grouped. */
  renderGroup?: (head: ActivityGroupKey, rows: ActivityAccount[]) => ReactNode;
}) {
  const segments: { head: ActivityGroupKey | null; rows: ActivityAccount[] }[] =
    [];
  for (const row of rows) {
    const head = renderGroup ? groupKey(row, filters.group) : null;
    const last = segments[segments.length - 1];
    if (last && last.head?.key === head?.key) last.rows.push(row);
    else segments.push({ head, rows: [row] });
  }
  const [media] = useState(() =>
    typeof window.matchMedia === "function"
      ? window.matchMedia("(max-width: 899px)")
      : null,
  );
  const [cards, setCards] = useState(media?.matches ?? false);
  useEffect(() => {
    if (!media) return;
    const changed = () => setCards(media.matches);
    changed();
    media.addEventListener?.("change", changed);
    return () => media.removeEventListener?.("change", changed);
  }, [media]);
  const checkbox = (row: ActivityAccount) => (
    <label>
      <input
        type="checkbox"
        aria-label={`Select ${row.player_name}`}
        checked={selected.includes(row.player_tag)}
        disabled={
          busy ||
          row.left_clan ||
          !row.current_clan_tag ||
          (!selected.includes(row.player_tag) && selected.length >= 50)
        }
        onChange={(event) =>
          onSelected(
            event.target.checked
              ? [...selected, row.player_tag]
              : selected.filter((tag) => tag !== row.player_tag),
          )
        }
      />
    </label>
  );
  if (cards)
    return (
      <div className="strike-activity-cards">
        {segments.map(({ head, rows: members }) => (
          <Fragment key={head?.key ?? "all"}>
            {head && renderGroup?.(head, members)}
            {members.map((row) => (
              <AccountCard
                key={row.player_tag}
                className="strike-activity-card"
                select={selecting ? checkbox(row) : undefined}
                thLevel={row.town_hall}
                name={
                  <>
                    <button
                      className="strike-activity-row"
                      disabled={busy}
                      data-strike-player={row.player_tag}
                      title={`${row.player_name} ${row.player_tag}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        onChoose(row);
                      }}
                    >
                      <strong>{row.player_name}</strong>
                    </button>
                    {priority(row)}
                  </>
                }
                action={
                  <span className="strike-activity-count">
                    {countLabel(row.active_strikes, "strike")}
                  </span>
                }
                detail={
                  <span
                    className="strike-activity-card-reason"
                    title={
                      seeded(row)
                        ? `~ Last seen: first value taken from ${row.last_seen_source === "clashperk_seed" ? "ClashPerk" : "ClashKing"}`
                        : undefined
                    }
                  >
                    {compactActivitySummary(row)}
                  </span>
                }
                meta={[
                  `TH${row.town_hall || "—"}`,
                  `${(row.left_clan ? row.last_clan_name : row.current_clan_name) || "No clan"}${row.left_clan ? ` · Left clan${row.departed_at ? ` · ${relativeTime(row.departed_at)}` : ""}` : ""}`,
                  row.weight ? compactWeight(row.weight) : "—",
                  memberName(row) ? `@${memberName(row)}` : null,
                ]}
              />
            ))}
          </Fragment>
        ))}
      </div>
    );
  return (
    <div className="strike-activity-table-scroll">
      <table className="strike-activity-table">
        <caption className="sr-only">Matching family accounts</caption>
        <thead>
          <tr>
            {selecting && <th scope="col">Select</th>}
            {columns.map((column) => (
              <th
                key={column.label}
                className={`strike-activity-heading-${column.sort ?? "member"}`}
                scope="col"
                aria-sort={
                  column.sort && filters.sort === column.sort
                    ? filters.direction === "asc"
                      ? "ascending"
                      : "descending"
                    : "none"
                }
              >
                {column.sort ? (
                  <button
                    disabled={busy}
                    onClick={() => onSort(column.sort!)}
                    aria-label={`Sort by ${column.label}`}
                  >
                    {column.label}
                    {filters.sort === column.sort
                      ? filters.direction === "asc"
                        ? " ↑"
                        : " ↓"
                      : ""}
                  </button>
                ) : (
                  <span className="strike-activity-heading-text">
                    {column.label}
                  </span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {segments.map(({ head, rows: members }) => (
            <Fragment key={head?.key ?? "all"}>
              {head && (
                <tr className="strike-activity-group-row">
                  <td colSpan={columns.length + (selecting ? 1 : 0)}>
                    {renderGroup?.(head, members)}
                  </td>
                </tr>
              )}
              {members.map((row) => (
                <tr
                  key={row.player_tag}
                  className="strike-activity-entry"
                  onClick={() => {
                    if (!busy) onChoose(row);
                  }}
                >
                  {selecting && (
                    <td
                      className="strike-activity-selection"
                      onClick={(event) => event.stopPropagation()}
                    >
                      {checkbox(row)}
                    </td>
                  )}
                  <td className="strike-activity-account">
                    <button
                      className="strike-activity-row"
                      disabled={busy}
                      data-strike-player={row.player_tag}
                      title={`${row.player_name} ${row.player_tag}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        onChoose(row);
                      }}
                    >
                      <strong>{row.player_name}</strong>
                      <span className="strike-mobile-priority">
                        {priority(row)}
                      </span>
                    </button>
                  </td>
                  <td className="strike-activity-th">
                    TH{row.town_hall || "—"}
                  </td>
                  <td
                    className="strike-activity-clan"
                    title={
                      (row.left_clan
                        ? row.last_clan_name
                        : row.current_clan_name) || "No clan"
                    }
                  >
                    {(row.left_clan
                      ? row.last_clan_name
                      : row.current_clan_name) || "No clan"}
                    {row.left_clan
                      ? ` · Left clan${row.departed_at ? ` · ${relativeTime(row.departed_at)}` : ""}`
                      : ""}
                  </td>
                  <td
                    className="strike-activity-member"
                    title={memberName(row) ? `@${memberName(row)}` : undefined}
                  >
                    {memberName(row) ? `@${memberName(row)}` : ""}
                  </td>
                  <td className="strike-activity-weight">
                    {row.weight ? compactWeight(row.weight) : "—"}
                  </td>
                  <td className="strike-activity-count">
                    {formatNumber(row.active_strikes)}{" "}
                    <span className="strike-activity-mobile-label">
                      {countNoun(row.active_strikes, "strike")}
                    </span>
                  </td>
                  <td
                    className="strike-activity-quiet"
                    title={
                      seeded(row)
                        ? `Last seen: first value taken from ${row.last_seen_source === "clashperk_seed" ? "ClashPerk" : "ClashKing"}`
                        : "Last observed activity"
                    }
                  >
                    {quietDays(row) !== null
                      ? `${seeded(row) ? "~" : ""}${quietDays(row)}d`
                      : hasNoActivity(row)
                        ? "No activity yet"
                        : "—"}
                  </td>
                  <td className="strike-activity-wars">
                    {warRatio(row) || "—"}
                  </td>
                  <td className="strike-activity-raids">
                    {raidRatio(row) || "—"}
                  </td>
                  <td className="strike-activity-priority">{priority(row)}</td>
                  <td
                    aria-label="Activity summary"
                    className="strike-activity-one-summary"
                    title={
                      seeded(row)
                        ? `~ Last seen: first value taken from ${row.last_seen_source === "clashperk_seed" ? "ClashPerk" : "ClashKing"}`
                        : undefined
                    }
                  >
                    {compactActivitySummary(row)}
                  </td>
                </tr>
              ))}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}
