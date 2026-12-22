import "./DeclarationMisses.css";
import type { DeclarationMisses as Summary } from "./declarationMisses";
import { declarationMonth, declarationMonths } from "./declarationMisses";
import { Chip } from "./rosterUi/primitives";

export default function DeclarationMisses({
  data,
  chip = false,
}: {
  data?: Summary;
  chip?: boolean;
}) {
  if (!data || data.count < 1) return null;
  return chip ? (
    <Chip tone="warning">Missed declaration ×{data.count}</Chip>
  ) : (
    <p className="declaration-misses-summary">
      <strong>Missed declaration ×{data.count}</strong>
      {" · "}
      {declarationMonths(data)}
    </p>
  );
}

export function RemovedDeclarationMisses({ data }: { data?: Summary }) {
  const removed =
    data?.items
      ?.filter((item) => item.removed_at)
      .sort((a, b) => b.cycle.localeCompare(a.cycle)) || [];
  if (!removed.length) return null;
  return (
    <details>
      <summary>Missed declaration history</summary>
      <ul>
        {removed.map((item) => (
          <li key={item.cycle}>
            {declarationMonth(item.cycle)} · Removed
            {item.remove_reason ? ` · ${item.remove_reason}` : ""}
          </li>
        ))}
      </ul>
    </details>
  );
}
