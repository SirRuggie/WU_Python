import type { DeclarationExtraClan } from "./declarationExtras";
import type { declarationGroups } from "./declarationGroups";
import { declarationExtraRows } from "./DeclarationExtras";

export function playerMatchesSearch(name: string, tag: string, needle: string) {
  return (
    !needle || [name, tag].some((value) => value.toLowerCase().includes(needle))
  );
}

export function clanMatchesSearch(name: string, tag: string, needle: string) {
  return !!needle && playerMatchesSearch(name, tag, needle);
}

export function declarationSearchCount(
  group: ReturnType<typeof declarationGroups>[number],
  extra: DeclarationExtraClan | undefined,
  needle: string,
) {
  if (!needle) return 0;
  const members = declarationExtraRows(extra, group.departedExtraTags);
  const tags = new Set([
    ...group.accounts
      .filter((a) => playerMatchesSearch(a.player_name, a.tag, needle))
      .map((a) => a.tag),
    ...[...members.fillers, ...members.other]
      .filter((a) => playerMatchesSearch(a.name, a.tag, needle))
      .map((a) => a.tag),
  ]);
  return clanMatchesSearch(group.name, group.tag, needle)
    ? Math.max(
        1,
        group.accounts.length + members.fillers.length + members.other.length,
      )
    : tags.size;
}
