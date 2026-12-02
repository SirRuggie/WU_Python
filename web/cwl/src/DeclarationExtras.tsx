import DeclarationMemberMarks, {
  type DeclarationMarkControl,
} from "./DeclarationMemberMarks";
import { comparisonAge } from "./comparisonLocation";
import { declarationFillers } from "./declarationGroups";
import type { DeclarationExtraClan } from "./declarationExtras";
import "./DeclarationExtras.css";

export function declarationExtraRows(
  row?: DeclarationExtraClan,
  excludeTags: readonly string[] = [],
) {
  const unpublished = row?.unpublished || [];
  const valid =
    row?.status === "current" &&
    typeof row.count === "number" &&
    Array.isArray(row.extras) &&
    row.count === row.extras.length &&
    Array.isArray(unpublished) &&
    row.unpublished_count !== null &&
    (row.unpublished_count ?? unpublished.length) === unpublished.length &&
    unpublished.every((member) => member.not_published_yet === true);
  const included = (member: { tag: string }) =>
    !excludeTags.includes(member.tag);
  const unique = (members: NonNullable<DeclarationExtraClan["extras"]>) => [
    ...new Map(
      members.filter(included).map((member) => [member.tag, member]),
    ).values(),
  ];
  const fillers = valid ? unique(declarationFillers(row)) : [];
  const fillerTags = new Set(fillers.map((member) => member.tag));
  const notOnRoster = valid
    ? unique(row.extras || []).filter((member) => !fillerTags.has(member.tag))
    : [];
  const notPublished = valid ? unique(unpublished) : [];
  const other = unique(
    [...notOnRoster, ...notPublished].filter(
      (member) => !fillerTags.has(member.tag),
    ),
  );
  return {
    valid,
    fillers,
    other,
    notOnRosterCount: notOnRoster.length,
    unpublishedCount: notPublished.length,
  };
}

export default function DeclarationExtras({
  row,
  markControl,
  loading,
  error,
  now,
  section = "all",
  excludeTags = [],
  search = "",
}: {
  row?: DeclarationExtraClan;
  markControl?: DeclarationMarkControl;
  loading: boolean;
  error: string;
  now: number;
  section?: "all" | "fillers" | "other";
  excludeTags?: string[];
  search?: string;
}) {
  const members = declarationExtraRows(row, excludeTags);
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
  const visibleRows = rows.filter(
    (member) => !excludeTags.includes(member.tag),
  );
  if (!visibleRows.length) return null;
  return (
    <DeclarationMemberMarks
      rows={visibleRows}
      control={markControl}
      search={search}
    />
  );
}
