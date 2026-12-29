import { NUMBER_LOCALE } from "./format";

const totalWeightFormat = new Intl.NumberFormat(NUMBER_LOCALE, {
  maximumFractionDigits: 1,
});
export function formattedRosterWeight(weight: number): string {
  return `${totalWeightFormat.format(weight / 1000)}k`;
}
export function totalRosterWeight(weight: number | null): string {
  return weight === null ? "Total —" : `Total ${formattedRosterWeight(weight)}`;
}

const averageWeightFormat = new Intl.NumberFormat(NUMBER_LOCALE, {
  maximumFractionDigits: 0,
});

/** Divide the unrounded known-weight sum; missing weights never count as zero. */
export function averageRosterWeight(
  totalWeight: number | null,
  knownWeightCount: number,
): string | null {
  if (
    totalWeight === null ||
    !Number.isFinite(totalWeight) ||
    !Number.isFinite(knownWeightCount) ||
    knownWeightCount <= 0
  )
    return null;
  return `Avg ${averageWeightFormat.format(totalWeight / knownWeightCount / 1000)}k`;
}
