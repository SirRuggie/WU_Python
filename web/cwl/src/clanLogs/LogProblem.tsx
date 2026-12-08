import { AlertTriangle } from "lucide-react";
import type { LogProblem as Problem } from "./logTypes";

export default function LogProblem({
  problem,
  hideFix = false,
}: {
  problem: Problem | null;
  hideFix?: boolean;
}) {
  if (!problem) return null;
  return (
    <div className="clan-log-problem">
      <span className="roster-ui-status is-warning">
        <AlertTriangle size={14} aria-hidden="true" />
        {problem.label}
      </span>
      {!hideFix && <span>{problem.fix}</span>}
    </div>
  );
}
