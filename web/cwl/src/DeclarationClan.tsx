import type { DeclarationMarkControl } from "./DeclarationMemberMarks";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, ChevronDown, ChevronRight } from "lucide-react";
import { countLabel } from "./countLabel";
import { clanDeepLink } from "./publication";
import { Button } from "./rosterUi/primitives";
import {
  declarationMentions,
  type declarationGroups,
} from "./declarationGroups";
import DeclarationPlayerCard from "./DeclarationPlayerCard";
import DeclarationExtras, { declarationExtraRows } from "./DeclarationExtras";
import type { DeclarationExtraClan } from "./declarationExtras";
import type { LocationRecords } from "./comparisonLocation";
import { comparisonAge } from "./comparisonLocation";
import type { StaffDetailsRequest } from "./staffDetailsRequest";
import { playerMatchesSearch } from "./declarationSearch";
import "./DeclarationClan.css";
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
}) {
  const section = useRef<HTMLElement>(null);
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
  const [inClanOpen, setInClanOpen] = useState(false);
  const [absenceOpen, setAbsenceOpen] = useState(false);
  const absent = group.accounts.filter((account) => account.didnt_join);
  const arrivedTags = new Set(group.arrivedTags);
  const missing = group.accounts.filter(
    (account) => !account.didnt_join && !arrivedTags.has(account.tag),
  );
  const present = group.accounts.filter(
    (account) => !account.didnt_join && arrivedTags.has(account.tag),
  );
  const extraRows = declarationExtraRows(extra, group.departedExtraTags);
  const waitingForFillers =
    !!group.tag && group.pool === "lazy" && !extraRows.valid;
  const fillerStatus = waitingForFillers
    ? extraLoading || (!extraError && !extra)
      ? "Checking fillers…"
      : "Fillers not checked"
    : "";
  const fillerTags = new Set(extraRows.fillers.map((member) => member.tag));
  const matches = (account: (typeof group.accounts)[number]) =>
    playerMatchesSearch(account.player_name, account.tag, search);
  const missingRows = missing.filter(matches);
  const absentRows = absent.filter(matches);
  const missingTags = missing.map((account) => account.tag);
  const rosteredPresent = present.filter(
    (account) => !fillerTags.has(account.tag),
  );
  const presentRows = rosteredPresent.filter(matches);
  useEffect(() => {
    if (!search) return;
    if (presentRows.length) setInClanOpen(true);
    if (absentRows.length) setAbsenceOpen(true);
  }, [search, presentRows.length, absentRows.length]);
  const status = group.started
    ? group.cwlState?.state === "ENDED"
      ? "CWL ended"
      : "CWL started"
    : !group.tag
      ? countLabel(group.accounts.length, "unplaced player")
      : fillerStatus
        ? `${group.missingCount} missing`
        : locationStatus
          ? locationStatus === "checking"
            ? "Checking…"
            : "Locations unavailable"
          : refreshToConfirm
            ? "Refresh to confirm"
            : ready
              ? "Ready"
              : needed === null
                ? "Clan size not set"
                : `Needs ${needed}`;
  useEffect(() => {
    if (!search || !open) return;
    const frame = requestAnimationFrame(() =>
      section.current
        ?.querySelector<HTMLElement>("[data-declaration-account].is-match")
        ?.scrollIntoView({ block: "nearest", behavior: "auto" }),
    );
    return () => cancelAnimationFrame(frame);
  }, [search, open, inClanOpen]);
  const summary = [
    !group.started && !fillerStatus && group.missingCount
      ? `${group.missingCount} missing`
      : "",
    !group.started ? fillerStatus : "",
    group.tag && !locationStatus && !fillerStatus
      ? `${arrivedCount}/${group.capacity ?? "—"} in clan`
      : "",
    extraRows.valid && group.fillerCount
      ? countLabel(group.fillerCount, "filler")
      : "",
    extraRows.notOnRosterCount
      ? `${extraRows.notOnRosterCount} not on roster`
      : "",
    extraRows.unpublishedCount
      ? `${extraRows.unpublishedCount} not published yet`
      : "",
    group.started
      ? group.cwlState?.observed_at
        ? `updated ${comparisonAge(group.cwlState.observed_at, now)}`
        : ""
      : group.checkedAt !== undefined && now - group.checkedAt > 5 * 60_000
        ? `checked ${comparisonAge(group.checkedAt, now)}`
        : "",
  ]
    .filter(Boolean)
    .join(" · ");
  function player(account: (typeof group.accounts)[number]) {
    return (
      <div
        key={account.tag}
        data-declaration-account={account.tag}
        className={
          search &&
          [account.player_name, account.tag, group.name].some((value) =>
            value.toLowerCase().includes(search),
          )
            ? "is-match"
            : ""
        }
      >
        <DeclarationPlayerCard
          account={account}
          clanName={group.name}
          record={records[account.tag]}
          now={now}
          request={{ ...request, order: group.accounts.map((a) => a.tag) }}
          highlighted={
            !!search &&
            [account.player_name, account.tag, group.name].some((value) =>
              value.toLowerCase().includes(search),
            )
          }
        />
      </div>
    );
  }
  return (
    <section
      ref={section}
      data-declaration-clan={group.key}
      className={`declaration-clan ${group.started ? "is-started" : !group.tag ? "is-unassigned" : fillerStatus || locationStatus || refreshToConfirm ? "is-checking" : ready ? "is-ready" : "is-not-ready"}`}
    >
      <div className="declaration-clan-heading">
        <h2>
          <button
            type="button"
            className="declaration-clan-toggle"
            aria-expanded={open}
            aria-controls={panelId}
            aria-label={[group.name, status, summary]
              .filter(Boolean)
              .join(", ")}
            onClick={onToggle}
          >
            {open ? (
              <ChevronDown aria-hidden="true" size={16} />
            ) : (
              <ChevronRight aria-hidden="true" size={16} />
            )}
            <span className="declaration-clan-name">{group.name}</span>
            <span className="declaration-clan-detail">
              <span className="declaration-clan-state">{status}</span>
              {summary && <small>{summary}</small>}
            </span>
          </button>
        </h2>
        {group.tag && (
          <a
            className="declaration-clan-open"
            href={clanDeepLink(group.tag)}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Open ${group.name} in Clash of Clans`}
            onClick={(event) => event.stopPropagation()}
          >
            Open in game <ArrowUpRight size={16} aria-hidden="true" />
          </a>
        )}
      </div>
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
              <div className="declaration-copy-actions">
                <Button onClick={() => void copy()} disabled={!mentions.count}>
                  Copy mentions
                </Button>
                <a
                  className="declaration-clan-open declaration-clan-open-mobile"
                  href={clanDeepLink(group.tag)}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`Open ${group.name} in Clash of Clans`}
                >
                  Open in game <ArrowUpRight size={16} aria-hidden="true" />
                </a>
              </div>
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
          {missingRows.map(player)}
          {group.tag && group.pool === "lazy" && (
            <DeclarationExtras
              markControl={markControl}
              row={extra}
              loading={extraLoading}
              error={extraError}
              now={now}
              section="fillers"
              excludeTags={[...missingTags, ...group.departedExtraTags]}
              search={search}
            />
          )}
          {group.tag && group.pool === "lazy" && (
            <DeclarationExtras
              markControl={markControl}
              row={extra}
              loading={extraLoading}
              error={extraError}
              now={now}
              section="other"
              excludeTags={[...missingTags, ...group.departedExtraTags]}
              search={search}
            />
          )}
          {presentRows.length > 0 && (
            <div className="declaration-in-clan">
              <button
                type="button"
                aria-expanded={inClanOpen}
                aria-controls={`${panelId}-arrived`}
                onClick={() => setInClanOpen((value) => !value)}
              >
                {inClanOpen ? (
                  <ChevronDown size={16} aria-hidden="true" />
                ) : (
                  <ChevronRight size={16} aria-hidden="true" />
                )}{" "}
                {rosteredPresent.length} in clan
              </button>
              {inClanOpen && (
                <div id={`${panelId}-arrived`}>{presentRows.map(player)}</div>
              )}
            </div>
          )}
          {absentRows.length > 0 && (
            <div className="declaration-in-clan declaration-didnt-join">
              <button
                type="button"
                aria-expanded={absenceOpen}
                aria-controls={`${panelId}-absent`}
                onClick={() => setAbsenceOpen((value) => !value)}
              >
                {absenceOpen ? (
                  <ChevronDown size={16} aria-hidden="true" />
                ) : (
                  <ChevronRight size={16} aria-hidden="true" />
                )}
                Didn't join · {absent.length}
              </button>
              {absenceOpen && (
                <div id={`${panelId}-absent`}>{absentRows.map(player)}</div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
