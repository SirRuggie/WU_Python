import type { Season } from "./api";
import { exportMonthLabel } from "./exportPreview";
import { announcementMonth } from "./announcementMonth";

type SeasonLabel = Pick<Season, "label" | "cwl_month">;

const validMonth = (value: string | null | undefined) =>
  value && /^\d{4}-(0[1-9]|1[0-2])$/.test(value) ? value : "";
export const seasonCycle = (season: SeasonLabel) =>
  validMonth(season.cwl_month) || validMonth(season.label);
export const seasonMonthLabel = (season: SeasonLabel) =>
  exportMonthLabel(seasonCycle(season) || season.label);
/** Short visible month; the full month remains the season control's name. */
export const seasonShortLabel = (season: SeasonLabel) =>
  seasonMonthLabel(season).replace(
    /^([A-Za-z]{3})[A-Za-z]*(\s+\d{4})$/,
    "$1$2",
  );
export function monthSeasons<T extends SeasonLabel & { id: number }>(
  seasons: readonly T[],
): T[] {
  return [...seasons].sort(
    (a, b) => seasonMonth(b).localeCompare(seasonMonth(a)) || b.id - a.id,
  );
}

export function defaultStaffSeason(
  seasons: readonly (SeasonLabel & Pick<Season, "id" | "history_only">)[],
): string {
  const ordered = monthSeasons(seasons);
  const season = ordered.find(
    (row) => row.history_only !== true && row.history_only !== 1,
  );
  return String(season?.id ?? "");
}

/** Month of a season: its cycle, else a "<Month name> YYYY" label. */
export const seasonMonth = (season: SeasonLabel) =>
  seasonCycle(season) || announcementMonth(season.label);

const cycleOf = (year: number, month: number) =>
  `${year + Math.floor(month / 12)}-${String((month % 12) + 1).padStart(2, "0")}`;

/** Month after the newest season; the month after the current UTC month if none has a month. */
export function nextMonthCycle(
  seasons: readonly SeasonLabel[],
  now: Date = new Date(),
): string {
  const newest = seasons.map(seasonMonth).reduce((a, b) => (b > a ? b : a), "");
  const [year, month] = newest
    ? newest.split("-").map(Number)
    : [now.getUTCFullYear(), now.getUTCMonth() + 1];
  return cycleOf(year, month);
}
