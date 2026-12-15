import ListToolbar from "../rosterUi/ListToolbar";
import { useEffect, useMemo, useState } from "react";
import { searchInputProps } from "../inputProps";
import { Plus, Search } from "lucide-react";
import ActionPanel from "../ActionPanel";
import SectionTabs from "../SectionTabs";
import FiltersTrigger from "../rosterUi/FiltersTrigger";
import { Button, Chip, Input } from "../rosterUi/primitives";
import "./FamilyClanToolbar.css";
import LoadError from "../LoadError";
import DashboardLink from "../DashboardLink";
import { AWAITING_CLAN_TYPE, clanCategory } from "./ClanCategories";
import { useClanLogs } from "../clanLogs/useClanLogs";
import { availableLogTypes, type LogRow } from "../clanLogs/logTypes";
import type { Clan } from "./types";

type Row = { tag: string; name: string; type: string; logo: string };
type Props<T extends Row> = {
  clans: T[];
  query: string;
  onQuery: (value: string) => void;
  clanType: string;
  onType: (value: string) => void;
  disabled: boolean;
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSelect: (row: T) => void;
  editorHref?: (row: T) => string;
  canViewWarPlans?: boolean;
  onVisibleClans?: (rows: T[]) => void;
  onLoaded?: () => void;
  onClear?: () => void;
  returnTag?: string | null;
  onAdd?: () => void;
};

export function filterDirectoryClans<T extends Row>(
  clans: T[],
  query: string,
  category: string,
): T[] {
  return clans.filter(
    (clan) =>
      (category
        ? clanCategory(clan.type) === category
        : clan.type !== AWAITING_CLAN_TYPE) &&
      `${clan.name} ${clan.tag} ${clan.type}`
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
}

function logCount(
  rows: LogRow[],
  types: ReturnType<typeof availableLogTypes>,
  clan: Clan,
) {
  const applicable = types.filter((type) => type.applies(clan));
  const records = applicable.map((type) =>
    rows.find((row) => row.id === type.id && row.clan.tag === clan.tag),
  );
  if (
    !records.length ||
    records.some(
      (row) =>
        !row ||
        row.enabledKnown === false ||
        row.health?.label === "Summary unavailable",
    )
  )
    return null;
  return `${records.filter((row) => row!.enabled && (!row!.needsChannel || !!row!.channelId)).length} of ${records.length} logs on`;
}

export default function ClanDirectory<T extends Row>({
  clans,
  query,
  onQuery,
  clanType,
  onType,
  disabled,
  loading,
  error,
  onRetry,
  onSelect,
  editorHref,
  canViewWarPlans = false,
  onVisibleClans,
  onLoaded,
  onClear,
  returnTag,
  onAdd,
}: Props<T>) {
  const [filterTrigger, setFilterTrigger] = useState<HTMLElement | null>(null);
  const [draftType, setDraftType] = useState("");
  const awaiting = clanType === AWAITING_CLAN_TYPE;
  const scopeClans = clans.filter((clan) =>
    awaiting
      ? clan.type === AWAITING_CLAN_TYPE
      : clan.type !== AWAITING_CLAN_TYPE,
  );
  const typeOptions = [
    ...new Set([
      "Tactical",
      "Flexible Fun",
      "FWA",
      "CWL",
      ...clans
        .map((clan) => clanCategory(clan.type))
        .filter((type) => type && type !== AWAITING_CLAN_TYPE),
    ]),
  ];
  const context = useMemo(
    () => ({ clans: clans as unknown as Clan[], canViewWarPlans }),
    [clans, canViewWarPlans],
  );
  const logs = useClanLogs(!loading && !!clans.length, context);
  const types = availableLogTypes(context);
  const filtered = useMemo(
    () => filterDirectoryClans(clans, query, clanType),
    [clans, clanType, query],
  );
  useEffect(() => {
    onVisibleClans?.(filtered);
  }, [filtered, onVisibleClans]);
  useEffect(() => {
    if (loading || logs.loading) return;
    const timer = setTimeout(() => {
      if (returnTag)
        document
          .querySelector<HTMLElement>(
            `[data-clan-tag="${CSS.escape(returnTag)}"]`,
          )
          ?.focus({ preventScroll: true });
      onLoaded?.();
    }, 0);
    return () => clearTimeout(timer);
  }, [loading, logs.loading, onLoaded, returnTag]);
  return (
    <section
      className="clan-directory-page"
      aria-label="Family clan directory"
      aria-busy={loading}
    >
      <ListToolbar
        className="family-clans-toolbar"
        search={
          <Input
            aria-label="Find a clan"
            {...searchInputProps}
            icon={Search}
            type="search"
            placeholder="Name, tag or type…"
            value={query}
            disabled={disabled}
            onChange={(event) => onQuery(event.target.value)}
          />
        }
        scope={
          <SectionTabs
            label="Clan scope"
            mode="segmented"
            items={[
              { id: "active", label: "Active" },
              {
                id: "awaiting",
                label: (
                  <>
                    Awaiting{" "}
                    <span>
                      {
                        clans.filter((clan) => clan.type === AWAITING_CLAN_TYPE)
                          .length
                      }
                    </span>
                  </>
                ),
              },
            ]}
            value={awaiting ? "awaiting" : "active"}
            onChange={(scope) =>
              onType(scope === "awaiting" ? AWAITING_CLAN_TYPE : "")
            }
            disabled={disabled}
          />
        }
        filters={
          <FiltersTrigger
            className="clan-directory-filters-trigger"
            aria-label="Filters"
            title={!awaiting && clanType ? "Filters · 1 active" : "Filters"}
            aria-description={
              !awaiting && clanType ? "1 active clan type filter" : undefined
            }
            data-filter-count={!awaiting && clanType ? 1 : undefined}
            count={!awaiting && clanType ? 1 : 0}
            open={!!filterTrigger}
            disabled={disabled || awaiting}
            aria-haspopup="dialog"
            onClick={(event) => {
              setDraftType(clanType);
              setFilterTrigger(event.currentTarget);
            }}
          />
        }
        actions={
          onAdd && (
            <Button
              variant="primary"
              icon={Plus}
              disabled={disabled}
              onClick={onAdd}
            >
              Add clan
            </Button>
          )
        }
      />
      {!awaiting && clanType && (
        <div className="family-clans-filter-chips">
          <Chip onRemove={() => onType("")} removeLabel="Clear clan type">
            {clanType}
          </Chip>
        </div>
      )}
      {filterTrigger && (
        <ActionPanel
          title="Filter clans"
          trigger={filterTrigger}
          onClose={() => setFilterTrigger(null)}
          footer={
            <>
              <Button
                variant="primary"
                onClick={() => {
                  onType(draftType);
                  setFilterTrigger(null);
                }}
              >
                Apply
              </Button>
              <Button onClick={() => setDraftType("")}>Reset</Button>
            </>
          }
        >
          <fieldset className="family-clan-type-options">
            <legend>Clan type</legend>
            {["", ...typeOptions].map((type) => (
              <label key={type}>
                <input
                  type="radio"
                  name="clan-type"
                  value={type}
                  checked={draftType === type}
                  onChange={() => setDraftType(type)}
                />
                {type || "Any active type"}{" "}
                <span>{filterDirectoryClans(clans, query, type).length}</span>
              </label>
            ))}
          </fieldset>
        </ActionPanel>
      )}
      {loading && !clans.length ? <p role="status">Loading clans…</p> : null}
      <LoadError message={error} onRetry={onRetry} />
      {error && clans.length > 0 && (
        <p className="small">Showing previously loaded clans.</p>
      )}
      {!loading && (!error || clans.length > 0) && (
        <>
          <p className="small" role="status">
            {query.trim() || (!awaiting && clanType)
              ? filtered.length + " of " + scopeClans.length
              : filtered.length}{" "}
            {awaiting ? "awaiting" : "active"}
          </p>
          <div className="clan-directory">
            {filtered.map((row) => {
              const count =
                !logs.loading && !logs.failures.length
                  ? logCount(logs.rows, types, row as unknown as Clan)
                  : null;
              const content = (
                <>
                  {row.logo && (
                    <img
                      src={row.logo}
                      alt=""
                      width={40}
                      height={40}
                      loading="lazy"
                    />
                  )}
                  <span className="clan-directory-identity">
                    <strong>{row.name}</strong>
                    <small>
                      {row.tag} · {clanCategory(row.type) || "Type not set"}
                    </small>
                    {count && <small>{count}</small>}
                  </span>
                </>
              );
              return editorHref ? (
                <DashboardLink
                  key={row.tag}
                  className="clan-directory-card"
                  data-clan-tag={row.tag}
                  href={editorHref(row)}
                  disabled={disabled}
                  onNavigate={() => onSelect(row)}
                >
                  {content}
                </DashboardLink>
              ) : (
                <Button
                  key={row.tag}
                  className="clan-directory-card"
                  data-clan-tag={row.tag}
                  disabled={disabled}
                  onClick={() => onSelect(row)}
                >
                  {content}
                </Button>
              );
            })}
          </div>
          {!filtered.length && (
            <p>
              {clans.length
                ? "No clans match these filters."
                : "No family clans yet. Add a clan by tag."}
            </p>
          )}
          {(query || (!awaiting && clanType)) && (
            <Button
              disabled={disabled}
              onClick={() => {
                if (awaiting) onQuery("");
                else if (onClear) onClear();
                else {
                  onQuery("");
                  onType("");
                }
                document
                  .querySelector<HTMLInputElement>(
                    '.family-clans-toolbar input[type="search"]',
                  )
                  ?.focus();
              }}
            >
              Clear filters
            </Button>
          )}
        </>
      )}
    </section>
  );
}
