import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Pool, type Season } from "../api";
import { useDashboardPermission } from "../DashboardPermissions";
import type { Clan } from "../clanManagement/types";
import type { OverviewData } from "../clanManagement/reminderOverview";
import type { LazyReminderData } from "../lazyWarReminders";
import { readLazyReminderSettings } from "../warReminders/lazyReminderSettings";
import {
  hasHostingLazySchedule,
  hostingReminderSeason,
} from "./hostingReminderModel";

type Data = {
  overview: OverviewData | null;
  familyClans: Clan[] | null;
  lazy: LazyReminderData | null;
};
const empty: Data = { overview: null, familyClans: null, lazy: null };
export function useHostingReminderData({
  active,
  rosterReady,
  season,
  memberMonth,
  pool,
}: {
  active: boolean;
  rosterReady: boolean;
  season: Season | null;
  memberMonth: string | null;
  pool: Pool;
}) {
  const seasonId = season?.id;
  const lazyRead = useRef<{
    seasonId: typeof seasonId;
    promise: Promise<LazyReminderData>;
  } | null>(null);
  const readLazy = useCallback(
    (forNotice = false) => {
      const activeRead = lazyRead.current;
      if (forNotice && activeRead && activeRead.seasonId === seasonId)
        return activeRead.promise;
      const promise: Promise<LazyReminderData> = readLazyReminderSettings()
        .then((data) => {
          if (!hasHostingLazySchedule(data))
            throw new Error("Reminder status unavailable");
          return data;
        })
        .finally(() => {
          if (lazyRead.current?.promise === promise) lazyRead.current = null;
        });
      lazyRead.current = { seasonId, promise };
      return promise;
    },
    [seasonId],
  );
  const readLazyForNotice = useCallback(() => readLazy(true), [readLazy]);
  const canReadClans = useDashboardPermission("clans");
  const canReadLazy = useDashboardPermission("cwl_reminders");
  const visibility = hostingReminderSeason(season, memberMonth);
  const allowed =
    active &&
    rosterReady &&
    visibility !== "hidden" &&
    visibility !== "unknown" &&
    (pool === "main" ? canReadClans : canReadLazy);
  const key = `${season?.id}|${season?.cwl_month}|${memberMonth}|${pool}|${canReadClans}|${canReadLazy}|${allowed}`;
  const currentKey = useRef(key);
  currentKey.current = key;
  const generation = useRef(0);
  const [state, setState] = useState<{
    key: string;
    data: Data;
    loading: boolean;
    error: string;
  }>({ key, data: empty, loading: false, error: "" });
  const refresh = useCallback(async () => {
    if (!allowed) return;
    const turn = ++generation.current;
    setState((previous) =>
      previous.key === key && previous.data !== empty
        ? previous
        : { key, data: empty, loading: true, error: "" },
    );
    try {
      const readClanData = <T>(path: string) =>
        canReadClans
          ? api<T>(path).catch((error: unknown) => {
              if (pool === "main") throw error;
              return null;
            })
          : null;
      const [overview, family, lazy] = await Promise.all([
        readClanData<OverviewData>("/manage/war-reminders/overview"),
        readClanData<{ clans: Clan[] }>("/manage/clans"),
        pool === "lazy" ? readLazy() : null,
      ]);
      if (generation.current !== turn || currentKey.current !== key) return;
      if (lazy?.season_error) throw new Error("Reminder status unavailable");
      setState({
        key,
        data: { overview, familyClans: family?.clans ?? null, lazy },
        loading: false,
        error: "",
      });
    } catch {
      if (generation.current === turn && currentKey.current === key)
        setState({
          key,
          data: empty,
          loading: false,
          error: "Reminder status unavailable",
        });
    }
  }, [allowed, key, canReadClans, pool, readLazy]);
  useEffect(() => {
    if (allowed) void refresh();
    return () => {
      ++generation.current;
    };
  }, [allowed, refresh]);
  const visible =
    allowed && state.key === key
      ? state
      : { data: empty, loading: allowed, error: "" };
  const resolvedVisibility = visible.data.lazy
    ? hostingReminderSeason(season, visible.data.lazy.season?.cycle ?? null)
    : visibility;
  const invalidLazyMonth =
    resolvedVisibility === "unknown" && visible.data.lazy !== null;
  return {
    ...(invalidLazyMonth ? empty : visible.data),
    loading: visible.loading,
    error: invalidLazyMonth ? "Reminder status unavailable" : visible.error,
    refresh,
    retry: refresh,
    canReadClans,
    canReadLazy,
    readLazyForNotice:
      canReadLazy && seasonId !== undefined ? readLazyForNotice : null,
    visibility: resolvedVisibility,
  };
}
