import { useEffect, useRef, useState } from "react";
import { handleAuthorizationFailure } from "./api";
import { fetchReadWithRetry } from "./readRetry";
import { readArrival } from "./locationTransport";
import { createComparisonChecks } from "./comparisonChecks";
import {
  mergeComparisonLocations,
  type LocationRecords,
} from "./comparisonLocation";
import useLocationNow from "./useLocationNow";
import type { DeclarationArrival, DeclarationData } from "./declarationData";

async function read<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetchReadWithRetry(url, {
    credentials: "same-origin",
    signal,
  });
  if (!response.ok) {
    handleAuthorizationFailure(response.status);
    throw new Error("Could not read declaration");
  }
  return response.json();
}
export default function useDeclarationData(season: string) {
  const [data, setData] = useState<DeclarationData | null>(null);
  const [records, setRecords] = useState<LocationRecords>({});
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);
  const explicitRead = useRef(0);
  const [refreshResult, setRefreshResult] = useState<{
    id: number;
    status: "pending" | "success" | "failed";
  } | null>(null);
  const newest = Math.max(
    ...Object.values(records)
      .map((r) => Date.parse(r.current_clan_checked_at || ""))
      .filter(Number.isFinite),
  );
  const checkedAt = Number.isFinite(newest) ? newest : undefined;
  const [now, setNow] = useLocationNow();
  const runner = useRef<ReturnType<typeof createComparisonChecks> | null>(null);
  useEffect(() => {
    setData(null);
    setRecords({});
    let hasResults = false;
    let loaded: DeclarationData | null = null;
    setError("");
    const path = `/api/cwl/seasons/${encodeURIComponent(season)}`;
    async function readFull(
      force: boolean,
      signal: AbortSignal,
    ): Promise<DeclarationData> {
      const [arrival, roster, publication] = await Promise.all([
        readArrival(season, true, force, signal) as Promise<DeclarationArrival>,
        read<DeclarationData["roster"]>(`${path}/roster?background=1`, signal),
        read<DeclarationData["publication"]>(
          `${path}/publication?images=0`,
          signal,
        ),
      ]);
      if (signal.aborted) throw signal.reason;
      const coherent = publication.published
        ? arrival.source === "published" &&
          Number.isInteger(arrival.version) &&
          publication.published.version === arrival.version
        : arrival.source === "draft" && arrival.version === null;
      if (!coherent) throw new Error("Publication changed during read");
      let publishedAccounts: DeclarationData["publishedAccounts"];
      if (publication.published && arrival.source === "published") {
        const exported = await read<{
          rows: NonNullable<DeclarationData["publishedAccounts"]>;
          summary: { published_version: number };
        }>(`${path}/export-preview?kind=accounts&basis=published`, signal);
        if (signal.aborted) throw signal.reason;
        if (exported.summary.published_version !== arrival.version)
          throw new Error("Publication changed during read");
        publishedAccounts = exported.rows;
      }
      return { arrival, roster, publication, publishedAccounts };
    }
    const checks = createComparisonChecks(
      async (force, signal, kind) => {
        const refreshId = force ? explicitRead.current : 0;
        try {
          let next: DeclarationData;
          if (kind === "locations" && loaded) {
            const arrival = (await readArrival(
              season,
              true,
              false,
              signal,
            )) as DeclarationArrival;
            if (signal.aborted) return false;
            next =
              arrival.source === loaded.arrival.source &&
              arrival.version === loaded.arrival.version
                ? { ...loaded, arrival }
                : await readFull(false, signal);
          } else {
            next = await readFull(force, signal);
          }
          if (signal.aborted) return false;
          loaded = next;
          const { arrival } = next;
          setData(next);
          setRecords((previous) =>
            mergeComparisonLocations(previous, arrival.accounts),
          );
          setError("");
          hasResults ||= arrival.accounts.some((a) =>
            Number.isFinite(Date.parse(a.current_clan_checked_at || "")),
          );
          setNow(Date.now());
          if (refreshId)
            setRefreshResult((current) =>
              current?.id === refreshId
                ? { id: refreshId, status: "success" }
                : current,
            );
          return !!arrival.updating;
        } catch (cause) {
          if (
            refreshId &&
            (!signal.aborted || signal.reason?.name === "TimeoutError")
          )
            setRefreshResult((current) =>
              current?.id === refreshId
                ? { id: refreshId, status: "failed" }
                : current,
            );
          if (!signal.aborted || signal.reason?.name === "TimeoutError")
            setError(
              hasResults
                ? "Could not update · showing last results"
                : "Could not check locations",
            );
          throw cause;
        }
      },
      setChecking,
      -Infinity,
      () => {},
      "declaration",
    );
    runner.current = checks;
    const visibility = () =>
      checks.setActive(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", visibility);
    visibility();
    return () => {
      checks.dispose();
      runner.current = null;
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [season]);
  return {
    data,
    records,
    error,
    checking,
    checkedAt,
    now,
    refreshResult,
    refresh: () => {
      const id = ++explicitRead.current;
      setRefreshResult({ id, status: "pending" });
      runner.current?.refresh();
      return id;
    },
  };
}
