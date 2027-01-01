import { Check, CircleHelp, Minus, Plus } from "lucide-react";
import { useState } from "react";
import {
  cardState,
  cardStateLabel,
  type Card,
  type CardGroup,
  type SavedGroup,
} from "./types";

function CardPicture({ card }: { card: Card }) {
  const [failed, setFailed] = useState(false);
  return card.icon_url && !failed ? (
    <img
      src={card.icon_url}
      alt=""
      loading="lazy"
      width={64}
      height={64}
      onError={() => setFailed(true)}
    />
  ) : (
    <CircleHelp size={36} aria-hidden="true" />
  );
}
export default function CardGrid({
  group,
  collection,
  known,
  disabled = false,
  onChange,
}: {
  group: CardGroup;
  collection: Pick<SavedGroup, "missing" | "spare">;
  known: boolean;
  disabled?: boolean;
  onChange?: (card: Card) => void;
}) {
  return (
    <ul className="card-event-grid" aria-label={`${group.name} cards`}>
      {group.cards.map((card) => {
        const state = cardState(collection, card.id);
        const label = known ? cardStateLabel(state) : "Not entered yet";
        const contents = (
          <>
            <CardPicture card={card} />
            <strong>{card.name}</strong>
            <span>
              {known ? (
                state === "missing" ? (
                  <Minus size={14} aria-hidden="true" />
                ) : state === "spare" ? (
                  <Plus size={14} aria-hidden="true" />
                ) : (
                  <Check size={14} aria-hidden="true" />
                )
              ) : null}
              {label}
            </span>
          </>
        );
        return (
          <li
            key={card.id}
            className={`card-event-item is-${known ? state : "unknown"}`}
          >
            {onChange ? (
              <button
                type="button"
                disabled={disabled}
                aria-label={`${card.name}, ${label.toLowerCase()}`}
                onClick={() => onChange(card)}
              >
                {contents}
              </button>
            ) : (
              <div aria-label={`${card.name}: ${label}`}>{contents}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
