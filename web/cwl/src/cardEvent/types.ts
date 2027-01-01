export const CARDS_API = "/event-cards";
export type Card = {
  id: string;
  name: string;
  group_id: string;
  icon_url?: string;
};
export type CardGroup = { id: string; name: string; cards: Card[] };
export type CardAccount = {
  tag: string;
  name: string;
  town_hall?: number | null;
  clan_tag: string | null;
  clan_name: string | null;
  in_family: boolean;
};
export type SavedGroup = {
  missing: string[];
  spare: string[];
  revision: number;
  saved_at: string | number | null;
};
export type Collection = {
  tag: string;
  groups: Record<string, SavedGroup>;
  visible: boolean;
  visibility_revision: number;
  updated_at: string | number | null;
  player_name?: string;
  clan_name?: string;
  clan_tag?: string | null;
  discord_id?: string | null;
};
export type CardsMe = {
  season: string;
  groups: CardGroup[];
  accounts: CardAccount[];
  accounts_incomplete?: boolean;
  collections: Collection[];
};
export type CardSettings = {
  revision: number;
  enabled: boolean;
  role_id: string | null;
};
export type CardAccess = {
  enabled: boolean;
  can_open: boolean;
  is_owner: boolean;
  reason?: string;
  settings?: CardSettings;
  season: string;
};
export type Match = Collection & {
  wanted: string[];
  offered: string[];
  return_cards?: string[];
  two_way: boolean;
  same_clan: boolean;
};
export type MatchPage = {
  have: Match[];
  need: Match[];
  have_total?: number;
  need_total?: number;
  offset: number;
  limit: number;
  has_more?: boolean;
};
export type EveryonePage = {
  accounts: Collection[];
  card_results?: { card: Card; have_spare: number; need: number }[];
  offset: number;
  limit: number;
  has_more: boolean;
};
export type CardState = "missing" | "have" | "spare";
export function cardState(
  collection: Pick<SavedGroup, "missing" | "spare">,
  id: string,
): CardState {
  return collection.missing.includes(id)
    ? "missing"
    : collection.spare.includes(id)
      ? "spare"
      : "have";
}
export function cardStateLabel(state: CardState) {
  return state === "missing" ? "Missing" : state === "spare" ? "x2+" : "Have";
}
export function nextCardState(state: CardState): CardState {
  return state === "missing" ? "have" : state === "have" ? "spare" : "missing";
}
export function changeCard(
  collection: Pick<SavedGroup, "missing" | "spare">,
  id: string,
) {
  const next = nextCardState(cardState(collection, id));
  return {
    missing:
      next === "missing"
        ? [...collection.missing, id]
        : collection.missing.filter((value) => value !== id),
    spare:
      next === "spare"
        ? [...collection.spare, id]
        : collection.spare.filter((value) => value !== id),
  };
}
export function collectionFor(data: CardsMe, tag: string): Collection {
  return (
    data.collections.find((row) => row.tag === tag) || {
      tag,
      groups: {},
      visibility_revision: 0,
      visible: true,
      updated_at: null,
    }
  );
}
export function groupCollected(group: CardGroup, collection: Collection) {
  return group.cards.filter(
    (card) => !collection.groups[group.id]?.missing.includes(card.id),
  ).length;
}

export function groupValue(
  group: CardGroup,
  collection: Collection,
): SavedGroup {
  return (
    collection.groups[group.id] || {
      missing: group.cards.map((card) => card.id),
      spare: [],
      revision: 0,
      saved_at: null,
    }
  );
}
