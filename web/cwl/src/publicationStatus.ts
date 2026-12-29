import { clansNeedingSetup } from "./clansNeedingSetup";
import { formatDateTime } from "./format";
import { clanCapacity } from "./rosterCapacity";
import type { PublicationDraft } from "./publication";

export function publicationDate(value: string): string {
  return formatDateTime(new Date(value), {
    format: {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    },
  });
}

export function hiddenPublicationStatus(
  last: NonNullable<PublicationDraft["last_publication"]>,
): string {
  return `Hidden from members · last published version ${last.version} on ${publicationDate(last.published_at)}`;
}

export function finalizeStatus(draft: PublicationDraft): string {
  if (draft.published) {
    return `Members ${draft.draft_changed ? "still see" : "see"} roster version ${draft.published.version} · Published ${publicationDate(draft.published.published_at)}`;
  }
  if (draft.last_publication?.withdrawn_at) {
    return hiddenPublicationStatus(draft.last_publication);
  }
  return "Draft · members cannot see placements yet";
}

export function capacityWarnings(draft: PublicationDraft) {
  const excess = draft.preview.clans.map(
    (c) =>
      clanCapacity(
        draft.preview.accounts,
        c.tag,
        c.capacity === null ? null : c.effective_capacity,
      ).regularOverflow,
  );
  return {
    notSetUp: clansNeedingSetup(
      draft.preview.accounts,
      draft.preview.clans,
    ).map(({ tag, name, pool }) => ({ tag, name, pool })),
    clans: excess.filter((count) => count > 0).length,
    players: excess.reduce((sum, count) => sum + count, 0),
  };
}

export function underCapacityWarnings(draft: PublicationDraft) {
  const clans = draft.preview.clans.flatMap((clan) => {
    if (!clan.pool || clan.capacity == null) return [];
    const size = clan.capacity;
    const count = clanCapacity(draft.preview.accounts, clan.tag, size).count;
    return size !== null && size > 0 && count > 0 && count < size
      ? [{ pool: clan.pool, places: size - count }]
      : [];
  });
  return {
    clans: clans.length,
    places: clans.reduce((sum, clan) => sum + clan.places, 0),
    pool: clans[0]?.pool,
  };
}

export function publicationWarnings(
  draft: PublicationDraft,
  signupOpen: boolean | null,
  checkingSignups = false,
) {
  const over = capacityWarnings(draft);
  const under = underCapacityWarnings(draft);
  const unplaced = draft.preview.unassigned_count;
  const missing = draft.preview.accounts.filter(
    (account) => account.effective_weight == null,
  ).length;
  return [
    ...(signupOpen === null
      ? [
          {
            id: "signup",
            text: checkingSignups
              ? "Checking signups…"
              : "Signup state unavailable",
          },
        ]
      : signupOpen
        ? [{ id: "signup", text: "Signups are still open" }]
        : []),
    ...(over.notSetUp.length
      ? [
          {
            id: "not_set_up",
            text:
              over.notSetUp.length === 1
                ? `${over.notSetUp[0].name} is not set up`
                : `${over.notSetUp.length.toLocaleString("en-US")} clans are not set up`,
          },
        ]
      : []),
    ...(unplaced
      ? [
          {
            id: "unassigned",
            text: `${unplaced.toLocaleString("en-US")} ${unplaced === 1 ? "account" : "accounts"} unplaced`,
          },
        ]
      : []),
    ...(missing
      ? [
          {
            id: "missing_weight",
            text: `${missing.toLocaleString("en-US")} missing ${missing === 1 ? "weight" : "weights"}`,
          },
        ]
      : []),
    ...(over.clans
      ? [
          {
            id: "over_capacity",
            text: `${over.clans.toLocaleString("en-US")} ${over.clans === 1 ? "clan" : "clans"} over clan size · +${over.players.toLocaleString("en-US")}`,
          },
        ]
      : []),
    ...(under.clans
      ? [
          {
            id: "under_capacity",
            text: `${under.clans.toLocaleString("en-US")} ${under.clans === 1 ? "clan" : "clans"} under clan size · ${under.places.toLocaleString("en-US")} open ${under.places === 1 ? "place" : "places"}`,
            pool: under.pool,
          },
        ]
      : []),
  ];
}
