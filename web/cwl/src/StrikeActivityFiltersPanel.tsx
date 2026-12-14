import { numericInputProps } from "./inputProps";
import { useEffect, useMemo, useState } from "react";
import ActionPanel from "./ActionPanel";
import StrikeSharedFilters from "./StrikeSharedFilters";
import StrikeMemberSelect, { strikeMemberOptions } from "./StrikeMemberSelect";
import type { ActivityAccount } from "./strikeActivityView";
import {
  clearActivityFilters,
  type ActivityFilters,
} from "./strikeActivityFilters";

/** Instant filters share the roster panel's focus, Escape and Back behavior. */
export default function StrikeActivityFiltersPanel({
  filters,
  accounts,
  clans,
  trigger,
  onClose,
  onChange,
  onWeightChange,
  restorationVersion,
  announcement,
  resultText,
}: {
  filters: ActivityFilters;
  accounts: ActivityAccount[];
  clans: { tag: string; name: string; is_fwa?: boolean }[];
  trigger: HTMLElement;
  onClose: () => void;
  onChange: (next: Partial<ActivityFilters>) => void;
  onWeightChange: (
    next: Pick<ActivityFilters, "minWeight" | "maxWeight">,
  ) => void;
  restorationVersion: number;
  announcement: string;
  resultText: string;
}) {
  const draft = filters;
  const [minText, setMinText] = useState(String(filters.minWeight ?? ""));
  const [maxText, setMaxText] = useState(String(filters.maxWeight ?? ""));
  useEffect(
    () => setMinText(String(filters.minWeight ?? "")),
    [filters.minWeight, restorationVersion],
  );
  useEffect(
    () => setMaxText(String(filters.maxWeight ?? "")),
    [filters.maxWeight, restorationVersion],
  );
  const historyOnly = draft.left === "left";
  const members = useMemo(() => strikeMemberOptions(accounts), [accounts]);
  const patch = (next: Partial<ActivityFilters>) => onChange(next);
  const weightValue = (text: string) =>
    text.trim() === "" ? null : Number(text);
  const minWeight = weightValue(minText),
    maxWeight = weightValue(maxText);
  const invalidWeight =
    [minWeight, maxWeight].some(
      (value) =>
        value !== null &&
        (!Number.isFinite(value) || value < 0 || value > 10000000),
    ) ||
    (minWeight !== null && maxWeight !== null && minWeight > maxWeight);
  function weightsChanged(min: string, max: string) {
    setMinText(min);
    setMaxText(max);
    const values = { minWeight: weightValue(min), maxWeight: weightValue(max) };
    // Invalid edits also cancel any pending valid debounce in the parent.
    onWeightChange(values);
  }
  const priorities = [
    ["replace_first", "Chopping block"],
    ["high", "High"],
    ["normal", "Normal"],
    ["none", "None"],
  ] as const;
  const numberChoice = (label: string, key: "raidMin", values: number[]) => (
    <label>
      {label}
      <select
        value={draft[key]}
        onChange={(event) =>
          patch({
            [key]: Number(event.target.value) as ActivityFilters["raidMin"],
          })
        }
      >
        {values.map((value) => (
          <option key={value} value={value}>
            {value ? `${value}+` : "Any"}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <ActionPanel
      title="Filter accounts"
      className="strike-instant-filters"
      trigger={trigger}
      onClose={onClose}
      onHistoryClose={() => {
        onChange({});
        onClose();
      }}
      expandOnSearchFocus
      footer={
        <>
          <span className="strike-filter-count">
            {resultText.replace(
              /^Showing (\d+) of \d+$/,
              "$1 matching accounts",
            )}
          </span>
          <span
            className="sr-only"
            role="status"
            aria-live="polite"
            aria-atomic="true"
          >
            {announcement.replace(
              /^Showing (\d+) of \d+$/,
              "$1 matching accounts",
            )}
          </span>
          <button
            onClick={() => {
              setMinText("");
              setMaxText("");
              onChange(clearActivityFilters(draft));
            }}
          >
            Clear filters
          </button>
          <button className="primary" onClick={onClose}>
            Done
          </button>
        </>
      }
    >
      {invalidWeight && (
        <p role="alert" id="strike-filter-weight-error">
          Use weights from 0 to 10000000, with minimum no greater than maximum.
        </p>
      )}
      <div className="strike-activity-more">
        <fieldset className="strike-filter-scope">
          <legend>Accounts</legend>
          <label>
            Membership
            <select
              aria-label="Membership"
              value={draft.left}
              onChange={(event) =>
                patch({
                  left: event.target.value as ActivityFilters["left"],
                })
              }
            >
              <option value="all">Current and recent leavers</option>
              <option value="current">Current members</option>
              <option value="left">Left</option>
            </select>
          </label>
          <StrikeSharedFilters
            accounts={accounts}
            clans={clans}
            selectedClans={draft.clans}
            townHalls={draft.townHalls}
            clansDisabled={historyOnly}
            onChange={patch}
          />
          <label>
            Clan type
            <select
              aria-label="Clan type"
              value={draft.clanType}
              onChange={(event) =>
                patch({
                  clanType: event.target.value as ActivityFilters["clanType"],
                })
              }
            >
              <option value="all">All</option>
              <option value="main">Main</option>
              <option value="fwa">FWA</option>
            </select>
          </label>
        </fieldset>
        <fieldset className="strike-filter-priority">
          <legend>Priority</legend>
          <div>
            {priorities.map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={draft.priorities.includes(value)}
                onClick={() =>
                  patch({
                    priorities: draft.priorities.includes(value)
                      ? draft.priorities.filter((item) => item !== value)
                      : [...draft.priorities, value],
                  })
                }
              >
                {label}{" "}
                <small>
                  {
                    accounts.filter((row) => (row.priority || "none") === value)
                      .length
                  }
                </small>
              </button>
            ))}
          </div>
        </fieldset>
        <label>
          Strikes
          <select
            value={draft.strikeMode}
            onChange={(event) =>
              patch({
                strikeMode: event.target.value as ActivityFilters["strikeMode"],
              })
            }
          >
            <option value="any">Any</option>
            <option value="1">1+ strikes</option>
            <option value="3">3+ strikes</option>
            <option value="over_limit">Over limit</option>
            <option value="new_this_week">New this week</option>
          </select>
        </label>
        {numberChoice("Raid weekends without attacking", "raidMin", [0, 1, 2])}
        <StrikeMemberSelect
          options={members}
          value={draft.member}
          onChange={(member) => patch({ member })}
        />
        <div className="strike-filter-weights">
          <label>
            Minimum weight
            <input
              {...numericInputProps}
              type="text"
              value={minText}
              aria-invalid={invalidWeight || undefined}
              aria-describedby={
                invalidWeight ? "strike-filter-weight-error" : undefined
              }
              onChange={(event) => weightsChanged(event.target.value, maxText)}
            />
          </label>
          <label>
            Maximum weight
            <input
              {...numericInputProps}
              type="text"
              value={maxText}
              aria-invalid={invalidWeight || undefined}
              aria-describedby={
                invalidWeight ? "strike-filter-weight-error" : undefined
              }
              onChange={(event) => weightsChanged(minText, event.target.value)}
            />
          </label>
        </div>
        <label>
          <input
            type="checkbox"
            checked={draft.includeLow}
            onChange={(event) => patch({ includeLow: event.target.checked })}
          />
          Include eligible 1–2 strikes
        </label>
        <label>
          <input
            type="checkbox"
            checked={draft.noActivity}
            onChange={(event) => patch({ noActivity: event.target.checked })}
          />
          No activity yet
        </label>
      </div>
    </ActionPanel>
  );
}
