import {
  patchDeclarationMark,
  patchDeclarationMarks,
} from "./declarationMarks";
import type { FillerSaveResult } from "./RosterFillerCheckbox";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { validDeclarationExtraMembers } from "./declarationGroups";
import type { DeclarationExtraResponse } from "./declarationExtras";

/** A page-load/Refresh read with one conflict recovery. No polling. */
export default function useDeclarationExtras(
  season: string,
  source: "draft" | "published",
  basis: number | null,
  enabled: boolean,
  waitForSaves?: (signal: AbortSignal) => Promise<void>,
) {
  const [data, setData] = useState<DeclarationExtraResponse>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [refreshNonce, setRefreshNonce] = useState(0);
  const sequence = useRef(0);
  const explicitRead = useRef(0);
  const previousScope = useRef("");
  const waitForSavesRef = useRef(waitForSaves);
  waitForSavesRef.current = waitForSaves;
  const activeRead = useRef<AbortController | null>(null);
  const [refreshResult, setRefreshResult] = useState<{
    id: number;
    status: "pending" | "success" | "failed";
  } | null>(null);
  useEffect(() => {
    const current = ++sequence.current;
    const controller = new AbortController();
    activeRead.current = controller;
    let disposed = false;
    const scope = `${season}:${source}:${basis}:${enabled}`;
    if (previousScope.current !== scope) setData(undefined);
    previousScope.current = scope;
    setError("");
    setLoading(enabled && basis !== null);
    if (!enabled || basis === null)
      return () => {
        disposed = true;
        controller.abort();
      };
    let timer: ReturnType<typeof setTimeout> | undefined;
    const path = `/seasons/${season}/declaration-extras?source=${source}&basis=${basis}`;
    async function read(force: boolean, retry = true) {
      try {
        return await Promise.race([
          api<DeclarationExtraResponse>(
            `${path}${force ? "&refresh=1" : ""}`,
            "GET",
            undefined,
            { signal: controller.signal, retry },
          ),
          new Promise<never>((_, reject) => {
            timer = setTimeout(() => {
              controller.abort();
              reject(new DOMException("Read timed out", "TimeoutError"));
            }, 45000);
          }),
        ]);
      } finally {
        clearTimeout(timer);
      }
    }
    async function check() {
      try {
        return await read(!!refreshNonce);
      } catch (cause) {
        if (
          disposed ||
          controller.signal.aborted ||
          current !== sequence.current ||
          !(cause instanceof ApiError) ||
          cause.status !== 409
        )
          throw cause;
        await waitForSavesRef.current?.(controller.signal);
        if (
          disposed ||
          controller.signal.aborted ||
          current !== sequence.current
        )
          throw new DOMException("Read canceled", "AbortError");
        return read(false, false);
      }
    }
    void check()
      .then((result) => {
        if (!disposed && current === sequence.current) {
          if (
            !result ||
            typeof result !== "object" ||
            !Array.isArray(result.clans) ||
            !result.clans.every((clan) => {
              if (
                !clan ||
                typeof clan !== "object" ||
                typeof clan.tag !== "string" ||
                !clan.tag ||
                typeof clan.name !== "string" ||
                (clan.checked_at != null && typeof clan.checked_at !== "string")
              )
                return false;
              return clan.status === "current"
                ? validDeclarationExtraMembers(clan)
                : clan.status === "unavailable";
            })
          )
            throw new Error("Malformed clan members response");
          if (result.source !== source || result.basis !== basis)
            throw new Error(
              "Roster changed. Refresh the page before checking members.",
            );
          setData(result);
          if (refreshNonce)
            setRefreshResult((current) =>
              current?.id === refreshNonce && current.status === "pending"
                ? { id: refreshNonce, status: "success" }
                : current,
            );
        }
      })
      .catch(() => {
        if (!disposed && current === sequence.current) {
          setData(undefined);
          setError("Could not check clan members");
          if (refreshNonce)
            setRefreshResult((current) =>
              current?.id === refreshNonce && current.status === "pending"
                ? { id: refreshNonce, status: "failed" }
                : current,
            );
        }
      })
      .finally(() => {
        clearTimeout(timer);
        if (!disposed && current === sequence.current) setLoading(false);
      });
    return () => {
      disposed = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [season, source, basis, enabled, refreshNonce]);
  return {
    data,
    loading,
    error,
    applyMark: (saved: FillerSaveResult) =>
      setData((current) =>
        current ? patchDeclarationMark(current, saved) : current,
      ),
    applyMarks: (saves: FillerSaveResult[]) =>
      setData((current) =>
        current ? patchDeclarationMarks(current, saves) : current,
      ),
    refreshResult,
    refresh: () => {
      activeRead.current?.abort();
      sequence.current++;
      const id = ++explicitRead.current;
      setRefreshResult({ id, status: "pending" });
      setRefreshNonce(id);
      return id;
    },
  };
}
