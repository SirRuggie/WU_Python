import type { ReactNode } from "react";
import type { Season } from "./api";
import { seasonMonthLabel } from "./seasonLabels";
import "./MemberCwlEndedCard.css";

export default function MemberCwlEndedCard({
  season,
  children,
}: {
  season: Season;
  children?: ReactNode;
}) {
  return (
    <section className="card member-cwl-ended">
      <h2>{seasonMonthLabel(season).replace(/\s+\d{4}$/, "")} CWL ended</h2>
      <p>Next signups open during Clan Games.</p>
      {children}
    </section>
  );
}
