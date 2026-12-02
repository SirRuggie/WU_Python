import type { DeclarationExtraClan } from "./declarationExtras";
import { comparisonLocation, type LocationRecords } from "./comparisonLocation";
import { summarizeArrivalReadiness } from "./arrivalReadiness";
import type { DeclarationData } from "./declarationData";
import type { RosterSnapshot } from "./roster";
import { discordContact } from "./DiscordContact";
export function validDeclarationExtraMembers(
  value: unknown,
): value is DeclarationExtraClan {
  if (!value || typeof value !== "object") return false;
  const extra = value as DeclarationExtraClan;
  const validMember = (value: unknown) => {
    if (!value || typeof value !== "object") return false;
    const member = value as Record<string, unknown>;
    return (
      typeof member.tag === "string" &&
      member.tag.length > 0 &&
      typeof member.name === "string" &&
      typeof member.context === "string" &&
      (member.town_hall === null ||
        (typeof member.town_hall === "number" &&
          Number.isFinite(member.town_hall))) &&
      (member.assigned_clan_tag === null ||
        typeof member.assigned_clan_tag === "string")
    );
  };
  return (
    extra.status === "current" &&
    typeof extra.tag === "string" &&
    extra.tag.length > 0 &&
    typeof extra.name === "string" &&
    Array.isArray(extra.extras) &&
    typeof extra.count === "number" &&
    extra.count === extra.extras.length &&
    [extra.extras, extra.low_th, extra.fillers, extra.unpublished].every(
      (members) =>
        members == null ||
        (Array.isArray(members) && members.every(validMember)),
    ) &&
    extra.unpublished_count !== null &&
    (extra.unpublished_count === undefined ||
      extra.unpublished_count === (extra.unpublished || []).length) &&
    (extra.unpublished || []).every(
      (member) => member.not_published_yet === true,
    )
  );
}
export function declarationFillers(extra?: DeclarationExtraClan) {
  if (!validDeclarationExtraMembers(extra)) return [];
  return [
    ...new Map(
      [...(extra?.low_th || []), ...(extra?.fillers || [])].map((member) => [
        member.tag,
        member,
      ]),
    ).values(),
  ];
}
export function declarationGroups(
  data: DeclarationData,
  snapshot: RosterSnapshot,
  records: LocationRecords,
  now: number,
  extras: DeclarationExtraClan[] = [],
) {
  const validExtras = extras.filter(validDeclarationExtraMembers);
  const map = new Map<
    string,
    {
      tag: string;
      name: string;
      pool: "main" | "lazy";
      capacity: number | null;
      accounts: RosterSnapshot["accounts"];
    }
  >();
  for (const a of snapshot.accounts) {
    const tag = a.assigned_clan_tag || "";
    const source = data.arrival.accounts.find((x) => x.tag === a.tag)!;
    const key = tag || `unassigned:${source.hosting_pool}`;
    if (!map.has(key))
      map.set(key, {
        tag,
        name: source.assigned_clan_name || tag || "Unplaced",
        pool: source.hosting_pool,
        capacity:
          data.roster.clans.find((c) => c.tag === tag)?.capacity ?? null,
        accounts: [],
      });
    map.get(key)!.accounts.push(a);
  }
  for (const extra of validExtras) {
    if (
      extra.status === "current" &&
      extra.fillers?.length &&
      !map.has(extra.tag)
    )
      map.set(extra.tag, {
        tag: extra.tag,
        name: extra.name,
        pool: "lazy",
        capacity: extra.capacity,
        accounts: [],
      });
  }
  // Hosting clans remain actionable even before anyone is assigned. Preserve
  // published account and current filler metadata for groups already present.
  for (const clan of snapshot.clans) {
    if (
      !clan.archived &&
      (clan.pool === "main" || clan.pool === "lazy") &&
      !map.has(clan.tag)
    )
      map.set(clan.tag, {
        tag: clan.tag,
        name: clan.name,
        pool: clan.pool,
        capacity: clan.capacity,
        accounts: [],
      });
  }
  return [...map.values()]
    .map((g) => {
      const extra = validExtras.find(
        (c) => c.tag === g.tag && c.status === "current",
      );
      const observed = (a: { tag: string }) =>
        extra?.fillers?.some((f) => f.tag === a.tag) &&
        Date.parse(extra.checked_at || "") >=
          (Number.isFinite(
            Date.parse(records[a.tag]?.current_clan_checked_at || ""),
          )
            ? Date.parse(records[a.tag].current_clan_checked_at!)
            : -Infinity)
          ? {
              current_clan_tag: g.tag,
              current_clan_name: g.name,
              current_clan_checked_at: extra.checked_at || undefined,
            }
          : records[a.tag];
      const arrived = (a: (typeof g.accounts)[number]) =>
        comparisonLocation(observed(a), g.tag, now, g.name).state === "arrived";
      const accounts = [...g.accounts].sort(
        (a, b) =>
          Number(arrived(a)) - Number(arrived(b)) ||
          a.player_name.localeCompare(b.player_name) ||
          a.tag.localeCompare(b.tag),
      );
      const late = accounts.filter(
        (a) =>
          !a.didnt_join &&
          !!g.tag &&
          comparisonLocation(observed(a), g.tag, now, g.name).state ===
            "missing",
      );
      const presentFillers = [
        ...new Map(extra?.fillers?.map((f) => [f.tag, f])).values(),
      ].filter(
        (f) =>
          !accounts.some((a) => a.tag === f.tag) &&
          comparisonLocation(observed(f), g.tag, now, g.name).state ===
            "arrived",
      );
      const departedExtraTags = [
        ...new Set(
          [
            ...(extra?.low_th || []),
            ...(extra?.fillers || []),
            ...(extra?.extras || []),
            ...(extra?.unpublished || []),
          ]
            .filter((member) => {
              const location = records[member.tag];
              return (
                Date.parse(location?.current_clan_checked_at || "") >
                  Date.parse(extra?.checked_at || "") &&
                comparisonLocation(location, g.tag, now, g.name).state ===
                  "missing"
              );
            })
            .map((member) => member.tag),
        ),
      ];
      const displayFillers = declarationFillers(extra).filter(
        (member) => !departedExtraTags.includes(member.tag),
      );
      const readiness = summarizeArrivalReadiness(
        accounts.map((a) => ({
          ...a,
          current_clan_tag: observed(a)?.current_clan_tag ?? null,
          current_clan_name: observed(a)?.current_clan_name ?? null,
          current_clan_checked_at: observed(a)?.current_clan_checked_at,
          assigned_clan_name: g.name,
        })),
        {
          now,
          capacity: g.capacity,
          fillers: presentFillers.map((f) => ({
            tag: f.tag,
            assigned_clan_tag: g.tag,
            assigned_clan_name: g.name,
            current_clan_tag: observed(f)?.current_clan_tag ?? null,
            current_clan_name: observed(f)?.current_clan_name ?? null,
            current_clan_checked_at: observed(f)?.current_clan_checked_at,
          })),
        },
      );
      const cwl = data.arrival.cwl_clans?.find(
        (row) => row.clan_tag.toUpperCase() === g.tag.toUpperCase(),
      );
      const started =
        !!cwl && ["PREPARATION", "INWAR", "WAR", "ENDED"].includes(cwl.state);
      const checkedTimes = [...accounts, ...presentFillers]
        .map((a) => Date.parse(observed(a)?.current_clan_checked_at || ""))
        .filter(Number.isFinite);
      return {
        ...g,
        started,
        cwlState: started ? cwl : undefined,
        checkedAt: checkedTimes.length ? Math.min(...checkedTimes) : undefined,
        key: g.tag || `unassigned:${g.pool}`,
        accounts,
        arrivedTags: accounts
          .filter((a) => !a.didnt_join && arrived(a))
          .map((a) => a.tag),
        displayFillers,
        departedExtraTags,
        fillerCount: displayFillers.length,
        late,
        missingCount: accounts.filter(
          (a) =>
            !a.didnt_join &&
            !!g.tag &&
            comparisonLocation(observed(a), g.tag, now, g.name).state ===
              "missing",
        ).length,
        checkingCount: g.tag
          ? accounts.filter(
              (a) =>
                !a.didnt_join &&
                comparisonLocation(observed(a), g.tag, now, g.name).state ===
                  "checking",
            ).length
          : 0,
        readiness,
      };
    })
    .sort(
      (a, b) => Number(!a.tag) - Number(!b.tag) || a.name.localeCompare(b.name),
    );
}
export function declarationMentions(accounts: RosterSnapshot["accounts"]) {
  const ids = [
    ...new Set(
      accounts
        .filter((a) => !a.didnt_join && discordContact(a.user_id).href)
        .map((a) => a.user_id),
    ),
  ];
  return {
    text: ids.map((id) => `<@${id}>`).join(" "),
    count: ids.length,
    unlinked: accounts
      .filter((a) => !a.didnt_join && !discordContact(a.user_id).href)
      .map((a) => a.player_name),
  };
}
