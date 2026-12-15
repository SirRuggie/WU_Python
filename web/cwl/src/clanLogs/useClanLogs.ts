import { AWAITING_CLAN_TYPE } from "../clanManagement/ClanCategories";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import {
  availableLogTypes,
  logTypes,
  type LogContext,
  type LogRow,
  type LogType,
} from "./logTypes";

/** Independent reads retain only their own last successful rows on an outage. */
export function useClanLogs(
  active: boolean,
  context: LogContext,
  registry: readonly LogType[] = logTypes,
) {
  const [rows, setRows] = useState<Record<string, LogRow[]>>({});
  const [failures, setFailures] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const generation = useRef(0);
  const pending = useRef(false);
  const signature = `${context.exactTag || ""}:${context.canViewWarPlans}:${context.clans.map((clan) => `${clan.tag}:${clan.name}:${clan.type}`).join("|")}`;
  const load = useCallback(async () => {
    if (pending.current || !active) return;
    pending.current = true;
    const turn = ++generation.current;
    setLoading(true);
    const types = availableLogTypes(context, registry);
    const denied = new Set<string>();
    let failed = false;
    const scope = (type: LogType) =>
      type.id === "fwa-war-plans" ? "fwa" : "clans";
    await Promise.all(
      types.map(async (type) => {
        try {
          const endpoint = context.exactTag
            ? `${type.endpoint}?clan_tag=${encodeURIComponent(context.exactTag)}`
            : type.endpoint;
          const value = await api(endpoint);
          const mapped = type
            .load(value, context)
            .filter((row) =>
              context.exactTag
                ? row.clan.tag === context.exactTag &&
                  (type.applies(row.clan) ||
                    row.clan.type === AWAITING_CLAN_TYPE)
                : type.applies(row.clan) &&
                  row.clan.type !== AWAITING_CLAN_TYPE,
            );
          if (turn !== generation.current || denied.has(scope(type))) return;
          setRows((old) => ({ ...old, [type.id]: mapped }));
          setFailures((old) => ({ ...old, [type.id]: "" }));
        } catch (error) {
          failed = true;
          if (turn !== generation.current) return;
          if (error instanceof ApiError && [401, 403].includes(error.status)) {
            denied.add(scope(type));
            setRows((old) =>
              Object.fromEntries(
                Object.entries(old).filter(
                  ([id]) => scope({ id } as LogType) !== scope(type),
                ),
              ),
            );
          }
          setFailures((old) => ({
            ...old,
            [type.id]: `${type.name} could not be loaded.`,
          }));
        }
      }),
    );
    if (turn === generation.current) {
      pending.current = false;
      if (!failed) setUpdatedAt(Date.now());
      setLoading(false);
    }
  }, [active, signature, registry]);
  useEffect(() => {
    setRows({});
    setFailures({});
    if (active) void load();
    return () => {
      ++generation.current;
      pending.current = false;
    };
  }, [load]);
  const types = availableLogTypes(context, registry);
  return {
    rows: types.flatMap((type) => rows[type.id] || []),
    failures: types.map((type) => failures[type.id]).filter(Boolean),
    loading,
    updatedAt,
    refresh: load,
  };
}
