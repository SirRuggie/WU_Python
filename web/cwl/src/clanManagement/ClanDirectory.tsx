import ListToolbar from "../rosterUi/ListToolbar";
import { useEffect, useMemo, useRef } from "react";
import { searchInputProps } from "../inputProps";
import LoadError from "../LoadError";
import DashboardLink from "../DashboardLink";
import ClanCategories, {
  AWAITING_CLAN_TYPE,
  clanCategory,
} from "./ClanCategories";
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
}: Props<T>) {
  const search = useRef<HTMLInputElement>(null);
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
        search={
          <div className="roster-ui roster-ui-input">
            <div className="roster-ui-input-control">
              <input
                aria-label="Find a clan"
                {...searchInputProps}
                ref={search}
                type="search"
                placeholder="Name, tag or type"
                value={query}
                disabled={disabled}
                onChange={(event) => onQuery(event.target.value)}
              />
            </div>
          </div>
        }
        scope={
          <ClanCategories clans={clans} value={clanType} onChange={onType} />
        }
      />
      {loading && !clans.length ? <p role="status">Loading clans…</p> : null}
      <LoadError message={error} onRetry={onRetry} />
      {error && clans.length > 0 && (
        <p className="small">Showing previously loaded clans.</p>
      )}
      {!loading && (!error || clans.length > 0) && (
        <>
          <p className="small" role="status">
            {filtered.length} of {clans.length} clans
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
                <button
                  key={row.tag}
                  className="clan-directory-card"
                  data-clan-tag={row.tag}
                  disabled={disabled}
                  onClick={() => onSelect(row)}
                >
                  {content}
                </button>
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
          {(query || clanType) && (
            <button
              disabled={disabled}
              onClick={() => {
                if (onClear) onClear();
                else {
                  onQuery("");
                  onType("");
                }
                search.current?.focus();
              }}
            >
              Clear filters
            </button>
          )}
        </>
      )}
    </section>
  );
}
