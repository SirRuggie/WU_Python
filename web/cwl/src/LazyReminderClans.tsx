import EmptyState from "./EmptyState";
import LoadError from "./LoadError";
import DashboardLink from "./DashboardLink";
import HistoryTime from "./clanManagement/HistoryTime";
import type { LazyReminderData } from "./lazyWarReminders";

export default function LazyReminderClans({
  data,
  loading,
  listError,
  locked,
  onRetry,
  onOpenClan,
}: {
  data: LazyReminderData | null;
  loading: boolean;
  listError: string;
  locked: boolean;
  onRetry: () => void;
  onOpenClan?: (tag: string) => void;
}) {
  const clans = data
    ? [...data.clans].sort(
        (a, b) =>
          Number(b.health === "attention") - Number(a.health === "attention"),
      )
    : [];
  return (
    <section className="reminder-overview" aria-label="Lazy clans">
      <h2>Lazy clans{data?.season ? ` · ${data.season.label}` : ""}</h2>
      <LoadError
        message={listError}
        note={data?.clans.length ? "Showing the last loaded list." : undefined}
        retryContext="Lazy clans"
        disabled={locked}
        onRetry={onRetry}
      />
      {loading && !data && <p role="status">Loading Lazy clans…</p>}
      {data && !data.clans.length && !listError && (
        <EmptyState
          title="No Lazy clans this season"
          line="Lazy clans show here once they are in this season's roster."
        />
      )}
      <ul className="overview-list">
        {clans.map((clan) => (
          <li
            key={clan.tag}
            data-lazy-clan={clan.tag}
            className={`overview-row lazy-reminder-row${clan.health === "attention" ? " is-problem" : ""}${clan.own_reminders || clan.health === "off" ? " is-off" : ""}`}
          >
            <div className="overview-row-text">
              <div className="overview-row-name">
                <strong>{clan.name}</strong>
              </div>
              {clan.own_reminders ? (
                <p className="overview-row-line">Uses its own war reminders</p>
              ) : clan.health === "attention" ? (
                <p className="overview-row-issue overview-row-error">
                  Needs attention · {clan.detail}
                </p>
              ) : clan.health === "maintenance" ||
                /maintenance/i.test(clan.detail) ? (
                <p className="notice reminder-maintenance">{clan.detail}</p>
              ) : (
                <p className="overview-row-line">{clan.detail}</p>
              )}
              {clan.latest && (
                <div className="overview-row-line">
                  {clan.latest.status === "sent"
                    ? "Last reminder sent "
                    : `${clan.latest.status === "uncertain" || clan.latest.status === "sending" ? "Delivery unconfirmed" : "Last delivery " + clan.latest.status} · `}
                  <HistoryTime at={clan.latest.at} />
                </div>
              )}
            </div>
            <div className="lazy-reminder-links">
              {clan.own_reminders && (
                <DashboardLink
                  href={`/clans/${encodeURIComponent(clan.tag)}/war-reminders`}
                  aria-label={`Open War reminders for ${clan.name}`}
                  onNavigate={() => {
                    if (onOpenClan) onOpenClan(clan.tag);
                    else
                      window.location.assign(
                        `/clans/${encodeURIComponent(clan.tag)}/war-reminders`,
                      );
                  }}
                >
                  Open War reminders
                </DashboardLink>
              )}
              {clan.latest?.url && (
                <a href={clan.latest.url} target="_blank" rel="noreferrer">
                  Open in Discord
                </a>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
