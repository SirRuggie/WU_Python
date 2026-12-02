import type { StaffDetailsRequest } from "./staffDetailsRequest";
import type { RosterAccount } from "./roster";
import type { ComparisonLocation } from "./comparisonLocation";
import PlayerClanStatus, { playerClanStatus } from "./PlayerClanStatus";
import { LockKeyhole } from "lucide-react";
import TownHallIcon from "./TownHallIcon";
import StaffPlayerButton from "./StaffPlayerButton";
import DiscordContact from "./DiscordContact";
import "./PlayerCard.css";
import AccountCard from "./AccountCard";
import RosterFillerCheckbox from "./RosterFillerCheckbox";
export default function DeclarationPlayerCard({
  account,
  clanName,
  record,
  now,
  request,
  highlighted,
}: {
  account: RosterAccount;
  clanName: string;
  record?: ComparisonLocation;
  now: number;
  request: Omit<StaffDetailsRequest, "tag">;
  highlighted?: boolean;
}) {
  const status = playerClanStatus(
    account.assigned_clan_tag,
    clanName,
    record || {},
    now,
    true,
  );
  return (
    <AccountCard
      variant="structural"
      className={`player-card player-card-compact declaration-player compare-account-${status.inClan ? "arrived" : "missing"}${highlighted ? " is-match" : ""}`}
      top={{
        element: "div",
        className: "declaration-player-top",
        name: (
          <StaffPlayerButton {...request} tag={account.tag}>
            <span className="player-card-inline-th" aria-hidden="true">
              <TownHallIcon level={account.town_hall} />
            </span>
            <span
              className="player-card-name-text"
              dir="auto"
              title={account.player_name}
            >
              {account.player_name}
            </span>
          </StaffPlayerButton>
        ),
        aside: !status.inClan && (
          <DiscordContact
            userId={account.user_id}
            compact
            className="declaration-dm"
            label={
              <>
                <span aria-hidden="true">DM ↗</span>
                <span className="sr-only">
                  Message {account.player_name} on Discord
                </span>
              </>
            }
          />
        ),
      }}
      rows={
        <>
          <span className="player-card-meta">
            <span translate="no">{account.tag}</span>
            {account.roster_filler && <small> · Filler</small>}
            {account.kept && (
              <LockKeyhole size={13} aria-label="Locked placement" />
            )}
          </span>
          {account.didnt_join ? (
            <span>Didn't join</span>
          ) : (
            <PlayerClanStatus status={status} showAssigned={false} />
          )}
          {request.absenceQueue && (account.didnt_join || !status.inClan) && (
            <RosterFillerCheckbox
              label="Didn't join"
              queue={request.absenceQueue}
              seasonId={request.seasonId}
              tag={account.tag}
              name={account.player_name}
              value={!!account.didnt_join}
              markRevision={account.didnt_join_revision || 0}
              revision={request.publishedSnapshot?.roster.revision || 0}
              disabled={request.fillerQueue?.working}
              onChanged={() => {}}
            />
          )}
          {!!record?.current_clan_tag && record.outside_family && (
            <span className="compare-tag is-danger">Outside family</span>
          )}
        </>
      }
    />
  );
}
