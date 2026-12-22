import { declarationMonth } from "./declarationMisses";

export function cwlStrikeLabel(item: {
  source?: string | null;
  reason?: string | null;
  cwl_cycle?: string | null;
  cwl_day?: number | null;
}) {
  if (item.source !== "cwl") return item.reason;
  return [
    "CWL",
    "Missed attack",
    item.cwl_cycle ? declarationMonth(item.cwl_cycle) : null,
    Number.isInteger(item.cwl_day) &&
    Number(item.cwl_day) >= 1 &&
    Number(item.cwl_day) <= 7
      ? `Day ${item.cwl_day}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");
}
