import FilterChips from "../FilterChips";
export const AWAITING_CLAN_TYPE = "Awaiting";
const preferred = ["Tactical", "Flexible Fun", "FWA", "CWL"];
export const clanCategory = (value: string) =>
  value.toLowerCase() === "farming" ? "FWA" : value;

export default function ClanCategories({
  clans,
  value,
  onChange,
}: {
  clans: { type: string }[];
  value: string;
  onChange: (value: string) => void;
}) {
  const awaitingCount = clans.filter(
    (clan) => clan.type === AWAITING_CLAN_TYPE,
  ).length;
  const categories = [
    ...new Set([
      ...preferred,
      ...clans
        .map((clan) => clanCategory(clan.type))
        .filter((type) => type && type !== AWAITING_CLAN_TYPE),
    ]),
  ];
  return (
    <FilterChips
      className="clan-category-filters filter-chips--flow"
      label="Clan categories"
      options={[
        "",
        ...categories,
        ...(awaitingCount ? [AWAITING_CLAN_TYPE] : []),
      ].map((category) => {
        return {
          value: category,
          label: <>{category || "All clans"}</>,
          count: category
            ? clans.filter((clan) => clanCategory(clan.type) === category)
                .length
            : clans.length - awaitingCount,
        };
      })}
      value={value}
      onChange={(category) => {
        onChange(category);
      }}
      variant="pill"
      role="group"
      revealSelection
    />
  );
}
