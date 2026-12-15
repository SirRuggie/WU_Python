import MemberCwlEndedCard from "./MemberCwlEndedCard";
import { formatDateTime, formatNumber } from "./format";
import { cwlEnded, memberSignupsOpen } from "./memberSeason";
import { useEffect, useState } from "react";
import { ChevronRight, TriangleAlert } from "lucide-react";
import type { Season } from "./api";
import "./MemberSignupStatus.css";
import { countLabel } from "./countLabel";

type Signed = {
  tag: string;
  player_name?: string;
  pool: string;
  assigned_clan_tag?: string | null;
};
type Linked = { tag: string; name: string };
export function relativeMinutes(at: number, now: number) {
  const minutes = Math.max(1, Math.ceil((at - now) / 60000));
  if (minutes >= 1440) {
    const days = Math.round(minutes / 1440);
    return `in ${countLabel(days, "day")}`;
  }
  if (minutes >= 60) return `in ${Math.ceil(minutes / 60)} h`;
  return `in ${minutes} min`;
}
function formatMemberDate(at: number) {
  return formatDateTime(new Date(at), {
    format: {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    },
  });
}
function signupCloseLine(season: Season | undefined, now: number) {
  const at = Date.parse(season?.signup_deadline || "");
  return Number.isFinite(at)
    ? `Signups close ${formatMemberDate(at)}${at > now ? ` · ${relativeMinutes(at, now)}` : ""}`
    : null;
}
export function memberDateLines(
  season: Season | undefined,
  published: boolean,
  now: number,
): string[] {
  if (
    cwlEnded(season) ||
    !season?.signup_deadline ||
    !season.placements_by ||
    published
  )
    return [];
  const deadline = Date.parse(season.signup_deadline),
    placement = Date.parse(season.placements_by);
  if (!Number.isFinite(deadline) || !Number.isFinite(placement)) return [];
  if (placement < now) return ["Clans are not ready yet. Try again later."];
  if (memberSignupsOpen(season))
    return [
      signupCloseLine(season, now)!,
      `You will see your clan by ${formatMemberDate(placement)}.`,
    ];
  return [
    `Signups closed · you will see your clan by ${formatMemberDate(placement)} · ${relativeMinutes(placement, now)}`,
  ];
}
export function signupHeading(signed: number, total: number | null) {
  if (total === null)
    return `✓ You are signed up · ${countLabel(signed, "account")}`;
  return signed === total
    ? `✓ You are signed up · all ${countLabel(total, "account")}`
    : `✓ You are signed up · ${formatNumber(signed)} of ${countLabel(total, "account")}`;
}
export default function MemberSignupStatus({
  signups,
  accounts,
  season,
  published = false,
  onChange,
  onRemaining,
  onRefresh,
  savedView = false,
  publicationUnavailable = false,
  publicationLoading = false,
  accountsLoading = false,
  accountsUnavailable = false,
  onAssignments,
}: {
  signups: Signed[];
  accounts: Linked[] | null;
  season?: Season;
  published?: boolean;
  onChange?: () => void;
  onRemaining: () => void;
  onRefresh?: () => void;
  savedView?: boolean;
  publicationUnavailable?: boolean;
  publicationLoading?: boolean;
  accountsLoading?: boolean;
  accountsUnavailable?: boolean;
  onAssignments?: () => void;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(timer);
  }, []);
  const remaining =
    accounts?.filter((a) => !signups.some((s) => s.tag === a.tag)) || [];
  const total = accounts
    ? new Set([...accounts, ...signups].map((a) => a.tag)).size
    : null;
  const ended = cwlEnded(season);
  const open = memberSignupsOpen(season);
  const waiting = signups.filter((s) => !s.assigned_clan_tag);
  const partial =
    published &&
    waiting.length > 0 &&
    waiting.length < signups.length &&
    !savedView;
  const dateLines = publicationLoading
    ? []
    : memberDateLines(season, published, now).map((line) =>
        savedView
          ? line.replace(/^Signups closed · you will/, "You will")
          : line,
      );
  const signupDeadlineLine = signupCloseLine(season, now);
  const checkingAccounts =
    accountsLoading || (savedView && accounts === null && !accountsUnavailable);
  if (ended)
    return (
      <MemberCwlEndedCard season={season!}>
        {publicationUnavailable && (
          <p role="alert">Clan assignments could not be checked.</p>
        )}
        {signups.length > 0 && !savedView && (
          <ul>
            {signups.map((signup) => (
              <li key={signup.tag}>
                {signup.player_name || signup.tag} ·{" "}
                {signup.pool === "main" ? "Main CWL" : "Lazy CWL"}
              </li>
            ))}
          </ul>
        )}
        {onRefresh && (
          <button className="member-signup-refresh" onClick={onRefresh}>
            Refresh
          </button>
        )}
      </MemberCwlEndedCard>
    );
  return (
    <div
      className={`member-signup-summary${savedView ? " saved-view-summary" : ""}`}
    >
      <section
        className={
          publicationLoading
            ? "member-signup-empty"
            : signups.length
              ? "member-signup-success"
              : "member-signup-empty"
        }
      >
        <h2>
          {publicationLoading
            ? "Your saved signups"
            : signups.length
              ? partial
                ? "✓ You are signed up · Waiting for a clan"
                : signupHeading(signups.length, total)
              : "You have not signed up any accounts yet."}
        </h2>
        {signups.length > 0 && (
          <p>
            {publicationLoading ? (
              "Checking clan assignments…"
            ) : publicationUnavailable ? (
              <>
                Clan assignments could not be checked.{" "}
                <a
                  className="target-44"
                  href="/assignments"
                  onClick={(event) => {
                    if (onAssignments) {
                      event.preventDefault();
                      onAssignments();
                    }
                  }}
                >
                  My clan assignments ›
                </a>
              </>
            ) : published ? (
              <>
                <a
                  className="target-44"
                  href="/assignments"
                  onClick={(event) => {
                    if (onAssignments) {
                      event.preventDefault();
                      onAssignments();
                    }
                  }}
                >
                  My clan assignments ›
                </a>
                {waiting.length > 0 &&
                  (waiting.length === signups.length
                    ? " Your accounts are waiting for a clan."
                    : " Some accounts are waiting for a clan.")}
              </>
            ) : (
              "Your signup is saved. Your clan appears here after staff finish the roster."
            )}
          </p>
        )}
        {signups.length > 0 && !savedView && (
          <ul>
            {(partial ? waiting : signups).map((s) => (
              <li key={s.tag}>
                {s.player_name || s.tag} ·{" "}
                {s.pool === "main" ? "Main CWL" : "Lazy CWL"}
              </li>
            ))}
          </ul>
        )}
        {dateLines.map((line) => (
          <p className="member-signup-date" key={line}>
            {line}
          </p>
        ))}
        {open && signups.length > 0 && !savedView && onChange && (
          <button onClick={onChange}>
            Change signups
            <ChevronRight size={16} aria-hidden="true" />
          </button>
        )}
        {!signups.length &&
          (open ? (
            <button onClick={onRemaining}>
              Sign up for CWL
              <ChevronRight size={16} aria-hidden="true" />
            </button>
          ) : (
            <p>Signups are closed. Ask staff for help.</p>
          ))}
        {onRefresh && (
          <button className="member-signup-refresh" onClick={onRefresh}>
            Refresh
          </button>
        )}
      </section>
      {open && signups.length > 0 && (savedView || remaining.length > 0) && (
        <section
          className={`member-signup-remaining${savedView && (checkingAccounts || accountsUnavailable || !remaining.length) ? " account-summary-neutral" : ""}`}
          aria-busy={checkingAccounts || undefined}
        >
          <h2>
            {checkingAccounts ? (
              "Linked accounts"
            ) : accountsUnavailable ? (
              "Linked accounts are unavailable"
            ) : !remaining.length ? (
              "All linked accounts are signed up"
            ) : (
              <>
                <TriangleAlert aria-hidden="true" size={22} />
                {countLabel(remaining.length, "account")} not signed up yet
              </>
            )}
          </h2>
          {signupDeadlineLine &&
            !publicationLoading &&
            !dateLines.some((line) => line.startsWith("Signups close ")) && (
              <p className="member-signup-date">{signupDeadlineLine}</p>
            )}
          {!checkingAccounts && !accountsUnavailable && remaining.length > 0 ? (
            <button onClick={onRemaining}>
              Sign up {countLabel(remaining.length, "more account")} ›
            </button>
          ) : (
            <p
              className="account-summary-state"
              role={checkingAccounts ? "status" : undefined}
            >
              {checkingAccounts
                ? "Checking linked accounts…"
                : accountsUnavailable
                  ? "Refresh saved signups to check account links."
                  : "No other linked accounts need a signup."}
            </p>
          )}
        </section>
      )}
    </div>
  );
}
