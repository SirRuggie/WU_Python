import type { DeclarationMarkControl } from "./DeclarationMemberMarks";
import { useState } from "react";
import { Button } from "./rosterUi/primitives";
import {
  declarationMentions,
  type declarationGroups,
} from "./declarationGroups";
import DeclarationPlayerCard from "./DeclarationPlayerCard";
import DeclarationExtras from "./DeclarationExtras";
import type { DeclarationExtraClan } from "./declarationExtras";
import type { LocationRecords } from "./comparisonLocation";
import { comparisonAge } from "./comparisonLocation";
import type { StaffDetailsRequest } from "./staffDetailsRequest";
export default function DeclarationClan({
  markControl,
  group,
  open,
  onToggle,
  records,
  now,
  request,
  search,
  extra,
  extraLoading = false,
  extraError = "",
  locationStatus,
  suppressUnavailableLabel = false,
}: {
  markControl?: DeclarationMarkControl;
  group: ReturnType<typeof declarationGroups>[number];
  open: boolean;
  onToggle: () => void;
  records: LocationRecords;
  now: number;
  request: Omit<StaffDetailsRequest, "tag">;
  search: string;
  extra?: DeclarationExtraClan;
  extraLoading?: boolean;
  extraError?: string;
  locationStatus?: "checking" | "unavailable";
  suppressUnavailableLabel?: boolean;
}) {
  const [copied, setCopied] = useState("");
  const [fallback, setFallback] = useState<string | null>(null);
  const mentions = declarationMentions(group.late);
  const { ready, arrivedCount, needed, refreshToConfirm } = group.readiness;
  const panelId = `declaration-${group.key.replace(/[^a-zA-Z0-9]/g, "-")}`;
  async function copy() {
    setCopied("");
    setFallback(null);
    try {
      await navigator.clipboard.writeText(mentions.text);
      setCopied(`Copied ${mentions.count} mentions`);
    } catch {
      setFallback(mentions.text);
    }
  }
  return (
    <section
      data-declaration-clan={group.key}
      className={`declaration-clan ${group.started ? "is-started" : !group.tag ? "is-unassigned" : locationStatus ? "is-checking" : ready ? "is-ready" : "is-not-ready"}`}
    >
      <h2>
        <button
          type="button"
          className="declaration-clan-toggle"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={onToggle}
        >
          <span>
            <span aria-hidden="true">{open ? "▾" : "›"}</span> {group.name}
          </span>
          {(group.started ||
            !(
              suppressUnavailableLabel && locationStatus === "unavailable"
            )) && (
            <>
              <span>
                {group.started
                  ? group.cwlState?.state === "ENDED"
                    ? "CWL ended"
                    : "CWL started"
                  : !group.tag
                    ? `${group.accounts.length} unplaced`
                    : locationStatus
                      ? locationStatus === "checking"
                        ? "Checking locations…"
                        : "Locations unavailable"
                      : `${ready ? "Ready" : "Not ready"} · ${arrivedCount}/${group.capacity ?? "—"} in clan`}
              </span>
            </>
          )}
          {group.started ? (
            <small>
              {group.cwlState?.observed_at
                ? `updated ${comparisonAge(group.cwlState.observed_at, now)}`
                : ""}
            </small>
          ) : (
            group.tag &&
            !locationStatus && (
              <small>
                {group.capacity === null
                  ? "Clan size not set"
                  : ready || needed === 0
                    ? `${group.capacity}v${group.capacity}`
                    : `needs ${needed} for ${group.capacity}v${group.capacity}`}
                {refreshToConfirm ? " · Refresh to confirm" : ""}
              </small>
            )
          )}
        </button>
      </h2>
      {group.tag && group.pool === "lazy" && (
        <DeclarationExtras
          markControl={markControl}
          row={extra}
          loading={extraLoading}
          error={extraError}
          now={now}
        />
      )}
      {group.tag && group.capacity === null && (
        <a
          className="declaration-settings"
          href={`/cwl/roster?season=${request.seasonId}`}
          onClick={() => {
            try {
              sessionStorage.setItem(
                `wu-roster-${request.seasonId}-mode`,
                JSON.stringify("rules"),
              );
            } catch {
              /* Optional view preference. */
            }
          }}
        >
          Hosting clans ›
        </a>
      )}
      {open && (
        <div id={panelId} className="declaration-clan-content">
          {group.tag && (
            <div className="declaration-copy">
              <Button onClick={() => void copy()} disabled={!mentions.count}>
                Copy mentions
              </Button>
              {!!mentions.unlinked.length && (
                <small>Cannot mention: {mentions.unlinked.join(", ")}</small>
              )}
              <span role="status">{copied}</span>
              {fallback !== null && (
                <label>
                  Copy these mentions
                  <textarea
                    readOnly
                    value={fallback}
                    onFocus={(e) => e.currentTarget.select()}
                  />
                </label>
              )}
            </div>
          )}
          {group.accounts.map((account) => (
            <DeclarationPlayerCard
              key={account.tag}
              account={account}
              clanName={group.name}
              record={records[account.tag]}
              now={now}
              request={{ ...request, order: group.accounts.map((a) => a.tag) }}
              highlighted={
                !!search &&
                [account.player_name, account.tag, group.name].some((s) =>
                  s.toLowerCase().includes(search),
                )
              }
            />
          ))}
        </div>
      )}
    </section>
  );
}
