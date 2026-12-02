import DeclarationMemberMarks, {
  type DeclarationMarkControl,
} from "./DeclarationMemberMarks";
import { comparisonAge } from "./comparisonLocation";
import type { DeclarationExtraClan } from "./declarationExtras";
import "./DeclarationExtras.css";

export function declarationExtraRows(row?: DeclarationExtraClan) {
  const unpublished = row?.unpublished || [];
  const valid =
    row?.status === "current" &&
    typeof row.count === "number" &&
    Array.isArray(row.extras) &&
    row.count === row.extras.length &&
    row.unpublished_count !== null &&
    (row.unpublished_count ?? unpublished.length) === unpublished.length &&
    unpublished.every((member) => member.not_published_yet === true);
  const fillers = valid
    ? [
        ...new Map(
          [...(row.low_th || []), ...(row.fillers || [])].map((member) => [
            member.tag,
            member,
          ]),
        ).values(),
      ]
    : [];
  const fillerTags = new Set(fillers.map((member) => member.tag));
  const other = valid
    ? [
        ...new Map(
          [...(row.extras || []), ...unpublished]
            .filter((member) => !fillerTags.has(member.tag))
            .map((member) => [member.tag, member]),
        ).values(),
      ]
    : [];
  return { valid, fillers, other };
}

export default function DeclarationExtras({
  row,
  markControl,
  loading,
  error,
  now,
  section = "all",
}: {
  row?: DeclarationExtraClan;
  markControl?: DeclarationMarkControl;
  loading: boolean;
  error: string;
  now: number;
  section?: "all" | "fillers" | "other";
}) {
  const members = declarationExtraRows(row);
  if (section === "other" && (loading || error || !members.valid)) return null;
  if (loading)
    return <p className="declaration-extras-status">Checking clan members…</p>;
  if (error || !members.valid)
    return (
      <p className="declaration-extras-status">
        Could not check clan members
        {row?.checked_at
          ? ` · Last checked ${comparisonAge(row.checked_at, now)}`
          : " · Never checked"}
      </p>
    );
  const rows =
    section === "fillers"
      ? members.fillers
      : section === "other"
        ? members.other
        : [...members.fillers, ...members.other];
  if (!rows.length) return null;
  return <DeclarationMemberMarks rows={rows} control={markControl} />;
}
