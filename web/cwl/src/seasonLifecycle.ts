import { api, type Season } from "./api";
import { loadBonusStatus, bonusStepStates } from "./bonusStatus";
import type { PublicationDraft } from "./publication";
import { seasonMonth } from "./seasonLabels";

/** A missing referenced season is unavailable; only explicit NULL may fall back. */
export function lifecycleSeason(seasons: Season[], id: number | null) {
  if (id !== null) return seasons.find((season) => season.id === id);
  return [...seasons]
    .filter(
      (season) =>
        !season.history_only &&
        season.status !== "archived" &&
        seasonMonth(season),
    )
    .sort(
      (a, b) => seasonMonth(b).localeCompare(seasonMonth(a)) || b.id - a.id,
    )[0];
}
/** Results block Start. Unrecorded bonuses only warn: a shared Lazy post or an
 * in-game Main award leaves no per-clan delivery (2026-12-22 decision). */
export type LifecycleReadiness = {
  published: boolean;
  blockers: string[];
  warnings: string[];
};
/** Existing publication and bonus readers only; missing/error is never completion. */
export async function loadLifecycleReadiness(
  id: number,
  onPublication?: (published: boolean | "unavailable") => void,
): Promise<LifecycleReadiness> {
  const [publication, bonus] = await Promise.all([
    api<PublicationDraft>(`/seasons/${id}/publication?images=0`)
      .then((publication) => {
        if (!publication || !Array.isArray(publication.preview?.accounts))
          throw new Error("Publication unavailable");
        onPublication?.(
          typeof publication.published?.version === "number" &&
            publication.published.version > 0,
        );
        return publication;
      })
      .catch((error: unknown) => {
        onPublication?.("unavailable");
        throw error;
      }),
    loadBonusStatus(String(id)),
  ]);
  if (
    !publication ||
    !Array.isArray(publication.preview?.accounts) ||
    bonus.season_id !== id
  )
    throw new Error(
      "Season status unavailable. Refresh before starting next month.",
    );
  const pools = new Set(publication.preview.accounts.map((row) => row.pool));
  const published =
    typeof publication.published?.version === "number" &&
    publication.published.version > 0;
  const blockers: string[] = [];
  const warnings: string[] = [];
  for (const pool of pools) {
    const clans = bonus.pools[pool];
    if (!Array.isArray(clans) || !clans.length) {
      blockers.push(
        `${pool === "main" ? "Main" : "Lazy"} results and bonuses unavailable`,
      );
      continue;
    }
    for (const clan of clans) {
      const steps = bonusStepStates(clan, pool, bonus.main_minimum);
      if (steps.find((step) => step.id === "results")?.state !== "done")
        blockers.push(`${clan.name}: results`);
      if (steps.find((step) => step.id === "announce")?.state !== "done")
        warnings.push(`${clan.name}: bonuses`);
    }
  }
  return { published, blockers, warnings };
}

/** Each fact describes its own saved flag, without reconstructing history. */
export function lifecycleFacts(
  season: Season,
  shown: boolean,
  published: boolean | "checking" | "unavailable",
) {
  return [
    { term: "Members", value: shown ? "Shown" : "Hidden" },
    { term: "Signups", value: season.signup_open ? "Open" : "Closed" },
    {
      term: "Roster",
      value:
        published === "checking"
          ? "Checking…"
          : published === "unavailable"
            ? "Unavailable"
            : published
              ? "Published"
              : "Not published",
    },
    {
      term: "Season",
      value: season.status === "archived" ? "Locked" : "Not locked",
    },
  ];
}
