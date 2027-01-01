import CardEventLink from "../cardEvent/CardEventLink";
import CardEventSettings from "../cardEvent/CardEventSettings";
import HelpButton from "../HelpButton";
import RefreshControl from "../RefreshControl";
import CwlPageHeader from "../CwlPageHeader";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import { useState } from "react";
import DashboardIcon from "../DashboardIcon";
import { clanDeepLink } from "../publication";
import { formatNumber } from "../format";
import { gameCalendar, countdown, localTime } from "./calendar";
import { useClock } from "./useClock";
import { useClanActivity } from "./useClanActivity";
import ClanActivityStatus from "./ClanActivityStatus";
import "./activity.css";

export default function EventsWorkspace({
  canEdit,
  isOwner = false,
  onCards = () => {},
  onWars,
}: {
  canEdit: boolean;
  isOwner?: boolean;
  onCards?: () => void;
  onWars: () => void;
}) {
  const now = useClock();
  const [utc, setUtc] = useState(false);
  const [chosenScope, setScope] = useState<"mine" | "family">("mine");
  const scope = canEdit ? chosenScope : "mine";
  const { data, error, busy, refresh, paused, onPauseChange } = useClanActivity(
    "raid",
    scope,
  );
  const zone = utc ? "UTC" : undefined;
  const zoneName = utc
    ? "UTC"
    : Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (
    <section className="clan-activity-workspace events-workspace page-wide">
      <CwlPageHeader
        help={
          <HelpButton title="About Events">
            <p>
              <strong>Schedule</strong> Review current and upcoming clan events.
            </p>
            <p>
              <strong>Times</strong> Use your selected time zone for event
              times.
            </p>
            <p>
              <strong>Raid activity</strong> Review available progress for the
              current raid weekend.
            </p>
          </HelpButton>
        }
        title={<h1>Events</h1>}
        description={
          <>What’s live and what’s next. Times shown in {zoneName}.</>
        }
      >
        <RefreshControl
          updatedAt={data?.checked_at || null}
          busy={busy}
          onRefresh={refresh}
          intervalSeconds={60}
          paused={paused}
          onPauseChange={onPauseChange}
          showRefresh={!error}
        />
        <label className="activity-timezone">
          <input
            type="checkbox"
            checked={utc}
            onChange={(event) => setUtc(event.target.checked)}
          />
          Show UTC
        </label>
      </CwlPageHeader>
      <CardEventLink onOpen={onCards} />
      {isOwner && <CardEventSettings />}
      <div className="activity-card-grid">
        {gameCalendar(now).map((event) => {
          const live = now >= event.start && now < event.end;
          const signup = event.id === "cwl";
          const target = live ? event.end : event.start;
          return (
            <article
              className={`activity-card calendar-card calendar-${event.id}`}
              key={event.id}
            >
              <header>
                <div className="calendar-title">
                  <span className="calendar-event-icon">
                    <DashboardIcon name={event.icon} />
                  </span>
                  <h2>{event.title}</h2>
                </div>
                <span className={`activity-state ${live ? "state-inWar" : ""}`}>
                  {live ? (signup ? "Signup open" : "Live") : "Upcoming"}
                </span>
              </header>
              <p className="calendar-countdown">
                <span>
                  {live
                    ? signup
                      ? "Signup closes"
                      : "Ends"
                    : signup
                      ? "Signup opens"
                      : "Starts"}{" "}
                  in
                </span>
                <strong>{countdown(target, now)}</strong>
              </p>
              <p className="calendar-description">{event.description}</p>
              {live && (
                <progress
                  value={Math.min(
                    1,
                    Math.max(
                      0,
                      (now - event.start) / (event.end - event.start),
                    ),
                  )}
                  max={1}
                  aria-label={`${event.title} time elapsed`}
                />
              )}
              <div className="activity-dates">
                <div>
                  <small>{signup ? "Signup opens" : "Starts"}</small>
                  <time dateTime={new Date(event.start).toISOString()}>
                    {localTime(event.start, zone)}
                  </time>
                </div>
                <div>
                  <small>{event.endLabel || "Ends"}</small>
                  <time dateTime={new Date(event.end).toISOString()}>
                    {localTime(event.end, zone)}
                  </time>
                </div>
              </div>
              {signup && (
                <button className="calendar-link" onClick={onWars}>
                  View clan battle schedules{" "}
                  <ArrowRight size={16} aria-hidden="true" />
                </button>
              )}
            </article>
          );
        })}
      </div>
      <details className="calendar-sources">
        <summary>About these dates</summary>
        <p>
          These are the usual game times. Special events and maintenance can
          change them. If the in-game timer is different, use the in-game timer.
          The CWL dates above show only the signup time. They do not show when
          each clan’s battles end.
        </p>
        <p>
          Schedule reviewed October 21, 2026.{" "}
          <a
            href="https://www.clash.ninja/guides/when-are-the-next-ingame-events"
            target="_blank"
            rel="noopener noreferrer"
          >
            Clash Ninja schedule reference{" "}
            <ArrowUpRight size={16} aria-hidden="true" />
          </a>{" "}
          ·{" "}
          <a
            href="https://supercell.com/en/games/clashofclans/blog/"
            target="_blank"
            rel="noopener noreferrer"
          >
            Official event announcements{" "}
            <ArrowUpRight size={16} aria-hidden="true" />
          </a>
        </p>
      </details>
      <section className="clan-event-status" aria-labelledby="clan-raids-title">
        <CwlPageHeader
          help={
            <HelpButton title="About Events">
              <p>
                <strong>Schedule</strong> Review current and upcoming clan
                events.
              </p>
              <p>
                <strong>Times</strong> Use your selected time zone for event
                times.
              </p>
              <p>
                <strong>Raid activity</strong> Review available progress for the
                current raid weekend.
              </p>
            </HelpButton>
          }
          title={<h2 id="clan-raids-title">Clan raid activity</h2>}
          description={
            <>
              Whole-clan progress from the game API. A scheduled weekend does
              not mean a clan has started raiding.
            </>
          }
        >
          {canEdit && (
            <label>
              Clans
              <select
                value={scope}
                onChange={(event) =>
                  setScope(event.target.value as "mine" | "family")
                }
              >
                <option value="mine">My accounts’ clans</option>
                <option value="family">Family clans</option>
              </select>
            </label>
          )}
        </CwlPageHeader>
        <ClanActivityStatus
          error={error}
          busy={busy}
          checkedAt={data?.checked_at}
          warnings={data?.warnings || []}
          refresh={refresh}
        />
        {data && !data.clans.length && (
          <p>
            No clans to show. Link an account in a clan to see its raid
            activity.
          </p>
        )}
        <div className="activity-card-grid">
          {data?.clans.map((clan) => {
            const raid = clan.raid || { state: "error" };
            const expired = raid.ends_at != null && raid.ends_at * 1000 <= now;
            return (
              <article className="activity-card" key={clan.tag}>
                <header>
                  <div>
                    <h3>{clan.name}</h3>
                    <small>{clan.tag}</small>
                  </div>
                  <span className="activity-state">
                    {raid.state === "active"
                      ? expired
                        ? "Awaiting update"
                        : "Raiding"
                      : raid.state === "not_started"
                        ? "Not started"
                        : raid.state === "none"
                          ? "Between weekends"
                          : "Unavailable"}
                  </span>
                </header>
                {raid.state === "active" ? (
                  <>
                    <dl className="raid-totals">
                      <div>
                        <dt>Attacks</dt>
                        <dd>{raid.attacks ?? "—"}</dd>
                      </div>
                      <div>
                        <dt>Districts cleared</dt>
                        <dd>{raid.districts ?? "—"}</dd>
                      </div>
                      <div>
                        <dt>Capital Gold</dt>
                        <dd>
                          {raid.loot == null ? "—" : formatNumber(raid.loot)}
                        </dd>
                      </div>
                    </dl>
                    <div className="activity-dates">
                      <div>
                        <small>Started</small>
                        <span>
                          {raid.starts_at
                            ? localTime(raid.starts_at * 1000, zone)
                            : "Unavailable"}
                        </span>
                      </div>
                      <div>
                        <small>Ends</small>
                        <span>
                          {raid.ends_at
                            ? localTime(raid.ends_at * 1000, zone)
                            : "Unavailable"}
                        </span>
                      </div>
                    </div>
                  </>
                ) : (
                  <p>
                    {raid.state === "not_started"
                      ? "No active raid was returned for this clan yet."
                      : raid.state === "none"
                        ? "The next standard raid window is shown above."
                        : "Could not check this clan’s raid activity. This does not mean it has not started."}
                  </p>
                )}
                <footer>
                  <a
                    href={clanDeepLink(clan.tag)}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Open clan <ArrowUpRight size={16} aria-hidden="true" />
                  </a>
                </footer>
              </article>
            );
          })}
        </div>
      </section>
    </section>
  );
}
