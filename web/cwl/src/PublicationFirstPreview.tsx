import { ChevronRight } from "lucide-react";
import type { PublicationDraft } from "./publication";
import type { RosterAccount } from "./roster";
import { countLabel } from "./countLabel";

export function firstPublicationGroups(draft: PublicationDraft) {
  const groups = new Map<
    string,
    {
      tag: string;
      name: string;
      pool: "main" | "lazy";
      accounts: RosterAccount[];
    }
  >();
  for (const clan of draft.preview.clans) {
    if (clan.pool)
      groups.set(clan.tag, {
        tag: clan.tag,
        name: clan.name,
        pool: clan.pool,
        accounts: [],
      });
  }
  const unplaced: RosterAccount[] = [];
  for (const account of draft.preview.accounts) {
    if (!account.assigned_clan_tag) {
      unplaced.push(account);
      continue;
    }
    const tag = account.assigned_clan_tag;
    let group = groups.get(tag);
    if (!group) {
      const clan = draft.preview.clans.find((clan) => clan.tag === tag);
      group = {
        tag,
        name: clan?.name || tag,
        pool: account.pool === "lazy" ? "lazy" : "main",
        accounts: [],
      };
      groups.set(tag, group);
    }
    group.accounts.push(account);
  }
  return { groups: [...groups.values()], unplaced };
}

function Players({ accounts }: { accounts: RosterAccount[] }) {
  return accounts.length ? (
    <ul>
      {accounts.map((account) => (
        <li key={account.tag}>
          <strong>{account.player_name}</strong> <span>{account.tag}</span>
        </li>
      ))}
    </ul>
  ) : (
    <p>No accounts.</p>
  );
}
export default function PublicationFirstPreview({
  draft,
}: {
  draft: PublicationDraft;
}) {
  const { groups, unplaced } = firstPublicationGroups(draft);
  return (
    <div className="publication-first-preview">
      <p>
        {countLabel(draft.preview.accounts.length, "account")} in this draft.
      </p>
      {(["main", "lazy"] as const).map((pool) => (
        <section
          key={pool}
          aria-label={`${pool === "main" ? "Main" : "Lazy"} draft clans`}
        >
          <h3>{pool === "main" ? "Main" : "Lazy"}</h3>
          {groups
            .filter((group) => group.pool === pool)
            .map((group) => (
              <details
                key={group.tag}
                data-account-count={group.accounts.length}
              >
                <summary>
                  <ChevronRight
                    className="publication-first-chevron"
                    size={16}
                    aria-hidden="true"
                  />
                  <span>
                    {group.name} ·{" "}
                    {countLabel(group.accounts.length, "account")}
                  </span>
                </summary>
                <Players accounts={group.accounts} />
              </details>
            ))}
          {!groups.some((group) => group.pool === pool) && <p>No clans.</p>}
        </section>
      ))}
      <details data-account-count={unplaced.length}>
        <summary>
          <ChevronRight
            className="publication-first-chevron"
            size={16}
            aria-hidden="true"
          />
          <span>Unplaced · {countLabel(unplaced.length, "account")}</span>
        </summary>
        <Players accounts={unplaced} />
      </details>
    </div>
  );
}
