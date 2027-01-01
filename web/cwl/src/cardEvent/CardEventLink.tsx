import { ArrowRight, Layers } from "lucide-react";
import DashboardLink from "../DashboardLink";
import useCardAccess from "./useCardAccess";
import "./cards.css";

export default function CardEventLink({ onOpen }: { onOpen: () => void }) {
  const { access } = useCardAccess();
  if (!access?.enabled || !access.can_open) return null;
  return (
    <article className="card-event-link card">
      <Layers aria-hidden="true" size={28} />
      <div>
        <h2>Clash of Cards</h2>
        <p>Update your cards and find members to trade with.</p>
      </div>
      <DashboardLink
        href="/events/cards"
        onNavigate={onOpen}
        className="button primary"
      >
        Open cards <ArrowRight aria-hidden="true" size={16} />
      </DashboardLink>
    </article>
  );
}
