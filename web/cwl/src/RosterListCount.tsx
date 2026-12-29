/** Matching and selection stay explicit to assistive technology at every width. */
export default function RosterListCount({
  matching,
  selected,
}: {
  matching: number;
  selected: number;
}) {
  return (
    <>
      <span
        className="roster-list-count-wide"
        aria-hidden="true"
      >{`${matching} matching${selected > 0 ? ` · ${selected} selected` : ""}`}</span>
      <span className="roster-list-count-phone" aria-hidden="true">
        {selected > 0 ? `${selected} selected` : `${matching} matching`}
      </span>
      <span className="sr-only">{`${matching} matching${selected > 0 ? `, ${selected} selected` : ""}`}</span>
    </>
  );
}
