import AccountCard from "./AccountCard";
import type { FillerMarkQueue } from "./fillerMarkQueue";
import DiscordIdentity from "./DiscordIdentity";
import DiscordContact from "./DiscordContact";
import type { DeclarationExtraClan } from "./declarationExtras";
import RosterFillerCheckbox, {
  type FillerSaveResult,
} from "./RosterFillerCheckbox";
export type DeclarationMarkControl = {
  queue?: FillerMarkQueue;
  seasonId: string;
  revision: number;
  onChanged: (result?: FillerSaveResult) => void | Promise<void>;
  disabled?: boolean;
};
type Member = NonNullable<DeclarationExtraClan["extras"]>[number];
export default function DeclarationMemberMarks({
  rows,
  control,
  search = "",
}: {
  rows: Member[];
  control?: DeclarationMarkControl;
  search?: string;
}) {
  const groups = new Map<string, { userId?: string; accounts: Member[] }>();
  for (const row of rows.filter(
    (member) =>
      !search ||
      [member.name, member.tag].some((value) =>
        value.toLowerCase().includes(search),
      ),
  )) {
    const userId =
      row.discord_id && /^[0-9]{15,22}$/.test(row.discord_id)
        ? row.discord_id
        : undefined;
    const key = userId ? `member:${userId}` : `account:${row.tag}`;
    const group = groups.get(key) || { userId, accounts: [] };
    if (!group.accounts.some((account) => account.tag === row.tag))
      group.accounts.push(row);
    groups.set(key, group);
  }
  return (
    <ul className="declaration-member-list">
      {[...groups.entries()].map(([key, group]) => {
        const profile = group.accounts.find(
          (account) => account.discord_profile?.id === group.userId,
        )?.discord_profile;
        return (
          <li key={key} className="declaration-member-group">
            {group.userId && (
              <DiscordIdentity
                userId={group.userId}
                resolvedMember={profile || null}
                variant="compact"
                username={false}
                contact={false}
              />
            )}
            <ul className="declaration-member-accounts">
              {group.accounts.map((member, index) => (
                <li
                  key={member.tag}
                  data-declaration-account={member.tag}
                  className={`declaration-member-account${search && [member.name, member.tag].some((value) => value.toLowerCase().includes(search)) ? " is-match" : ""}${member.not_published_yet === true ? " is-unpublished" : ""}`}
                >
                  <AccountCard
                    className="declaration-member-card"
                    select={
                      control && (
                        <RosterFillerCheckbox
                          {...control}
                          tag={member.tag}
                          name={member.name}
                          value={!!member.roster_filler}
                          markRevision={member.roster_filler_revision || 0}
                        />
                      )
                    }
                    thLevel={member.town_hall}
                    name={member.name}
                    action={
                      index === 0 &&
                      group.userId && (
                        <DiscordContact
                          userId={group.userId}
                          compact
                          className="declaration-member-dm"
                          label={
                            <>
                              <span aria-hidden="true">DM ↗</span>
                              <span className="sr-only">
                                Message {member.name} on Discord
                              </span>
                            </>
                          }
                        />
                      )
                    }
                    meta={[<code key="tag">{member.tag}</code>]}
                    status={{
                      tone: "neutral",
                      content:
                        member.not_published_yet === true
                          ? "Moved here · not published yet"
                          : member.context,
                    }}
                  />
                </li>
              ))}
            </ul>
          </li>
        );
      })}
    </ul>
  );
}
