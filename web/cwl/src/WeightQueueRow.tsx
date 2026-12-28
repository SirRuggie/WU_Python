import PlayerClanStatus, { playerClanStatus } from "./PlayerClanStatus";
import { usesClanWeights } from "./clanWeightPolicy";
import type { Ref } from "react";
import TownHallIcon from "./TownHallIcon";
import CompactWeightField from "./CompactWeightField";
import type { ManualWeightDraft } from "./manualWeight";
import type { RosterAccount, RosterClan } from "./roster";

export default function WeightQueueRow({
  account,
  clans,
  now,
  metadataUpdating,
  value,
  onChange,
  disabled,
  busy,
  onEdit,
  onSave,
  inputRef,
  error,
}: {
  account: RosterAccount;
  clans: RosterClan[];
  now: number;
  metadataUpdating: boolean;
  value: ManualWeightDraft;
  onChange: (value: ManualWeightDraft) => void;
  disabled: boolean;
  busy: boolean;
  onEdit: (tag: string) => void;
  onSave: () => void;
  inputRef: Ref<HTMLInputElement>;
  error?: string;
}) {
  const clanTag =
    account.current_fwa_clan_tag ||
    account.weight_lineup_clan_tag ||
    account.clan_weight_clan_tag;
  const clanName =
    clans.find((clan) => clan.tag === clanTag)?.name ||
    (clanTag === account.current_clan_tag ? account.current_clan_name : null) ||
    (clanTag === account.clan_weight_clan_tag
      ? account.clan_weight_clan_name
      : null) ||
    clanTag;
  return (
    <form
      className="weight-queue-row"
      onSubmit={(event) => {
        event.preventDefault();
        onSave();
      }}
    >
      <div className="weight-queue-identity">
        <div className="weight-queue-name">
          <TownHallIcon level={account.town_hall} />
          <button
            type="button"
            disabled={busy}
            onClick={() => onEdit(account.tag)}
            title={account.player_name}
          >
            {account.player_name}
          </button>
        </div>
        <div className="weight-queue-meta">
          TH {account.town_hall ?? "—"} · {account.tag} ·{" "}
          {account.pool === "lazy" ? "Lazy" : "Main"}
          {account.source_status === "unavailable"
            ? " · FWA source unavailable"
            : ""}
        </div>
        <PlayerClanStatus
          className="weight-queue-location"
          status={playerClanStatus(null, "", account, now, metadataUpdating)}
          showAssigned={false}
          currentOnly
          neutral
        />
        {usesClanWeights(account) && (
          <div className="weight-queue-managed">
            {clanName
              ? `Saves to ${clanName} in Clan weights`
              : "Saves to Clan weights"}
          </div>
        )}
      </div>
      <CompactWeightField
        value={value}
        onChange={onChange}
        disabled={disabled}
        inputRef={inputRef}
        name={account.player_name}
        error={error}
        showUnitToggle={false}
      />
    </form>
  );
}
