import AppliedFilters from "./rosterUi/AppliedFilters";
import ListToolbar from "./rosterUi/ListToolbar";
import ActionPanel from "./ActionPanel";
import FiltersTrigger from "./rosterUi/FiltersTrigger";
import { Button, Chip, Input } from "./rosterUi/primitives";
import { Search } from "lucide-react";
import RefreshControl, {
  type RefreshControlProps,
  useRefreshTime,
} from "./RefreshControl";
import HelpButton from "./HelpButton";
import { formatDate } from "./format";
import { identifierInputProps, searchInputProps } from "./inputProps";
import { useEffect, useState } from "react";
import { api } from "./api";
import HistoryTime from "./clanManagement/HistoryTime";
import CwlPageHeader from "./CwlPageHeader";
import "./clanManagement/FamilyClanToolbar.css";

type Event = {
  id: string;
  action: string;
  at: string | null;
  actor: string;
  source: string;
  clan: Record<string, string>;
  can_restore: boolean;
  present: boolean;
  display?: Record<string, string>;
  reminder_snapshot?: { field: string; value: string }[];
  changes?: { field: string; before: string; after: string }[];
};
type History = { events: Event[]; more: boolean };
const historyKinds: Record<string, string> = {
  all: "All changes",
  settings: "Clan settings",
  reminders: "War reminders",
  added: "Added clans",
  restored: "Restored clans",
  removed: "Removed clans",
};
const fields: Record<string, string> = {
  type: "Clan type",
  th_requirements: "Minimum Town Hall",
  leader_id: "Leader",
  leader_role_id: "Leader role",
  role_id: "Clan role",
  chat_channel_id: "Chat channel",
  announcement_id: "Announcement channel",
  rules_channel_id: "Rules channel",
  leadership_channel_id: "Leadership channel",
  thread_id: "Thread",
  profile: "Profile link",
  logo: "Logo link",
  banner: "Banner link",
  emoji: "Clan emoji",
};
function day(at: string | null) {
  return at && Number.isFinite(Date.parse(at))
    ? formatDate(new Date(at), { format: { dateStyle: "long" } })
    : "Date unavailable";
}
export default function ClanHistory({
  onRestored,
  onRefreshControl,
}: {
  onRestored: () => void;
  onRefreshControl?: (control: RefreshControlProps | null) => void;
}) {
  const [query, setQuery] = useState(""),
    [kind, setKind] = useState("all"),
    [page, setPage] = useState(0),
    [data, setData] = useState<History>({ events: [], more: false }),
    [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [review, setReview] = useState(""),
    [confirmTag, setConfirmTag] = useState(""),
    [refresh, setRefresh] = useState(0);
  const [filterTrigger, setFilterTrigger] = useState<HTMLElement | null>(null);
  const [draftKind, setDraftKind] = useState("all");
  const updatedAt = useRefreshTime(loading, !!data, error);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setReview("");
    setConfirmTag("");
    const timer = setTimeout(() => {
      api<History>(
        `/manage/clan-history?page=${page}&kind=${kind}&q=${encodeURIComponent(query)}`,
      )
        .then((result) => {
          if (active) setData(result);
        })
        .catch((e) => {
          if (active) setError(e.message);
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 200);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [query, kind, page, refresh]);
  useEffect(() => {
    onRefreshControl?.({
      updatedAt,
      busy: loading,
      disabled: busy,
      onRefresh: () => setRefresh((v) => v + 1),
      showRefresh: !error,
    });
  }, [onRefreshControl, updatedAt, loading, busy, error]);
  useEffect(() => () => onRefreshControl?.(null), [onRefreshControl]);
  async function restore(event: Event) {
    setBusy(true);
    setError("");
    try {
      const result = await api<{ message: string }>(
        `/manage/clan-history/${encodeURIComponent(event.id)}/restore`,
        "POST",
        { confirm_tag: confirmTag },
      );
      setNotice(result.message);
      setReview("");
      setRefresh((v) => v + 1);
      onRestored();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not restore clan.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section aria-label="Clan settings history" className="clan-history">
      <CwlPageHeader
        help={
          <HelpButton title="About Clan history">
            <p>
              <strong>History</strong> Review earlier saved clan settings.
            </p>
            <p>
              <strong>Details</strong> Select an entry to inspect its changes.
            </p>
            <p>
              <strong>Restore</strong> Review the confirmation before restoring
              a removed clan.
            </p>
          </HelpButton>
        }
        title={<h2>History</h2>}
        description="Review earlier clan settings or restore a removed clan."
      >
        {!onRefreshControl && (
          <RefreshControl
            updatedAt={updatedAt}
            busy={loading}
            disabled={busy}
            onRefresh={() => setRefresh((v) => v + 1)}
            showRefresh={!error}
          />
        )}
      </CwlPageHeader>
      <ListToolbar
        className="clan-history-filters"
        search={
          <Input
            aria-label="Find a clan"
            {...searchInputProps}
            icon={Search}
            type="search"
            placeholder="Clan name or tag…"
            disabled={busy}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(0);
            }}
          />
        }
        filters={
          <FiltersTrigger
            count={kind === "all" ? 0 : 1}
            open={!!filterTrigger}
            disabled={busy}
            aria-haspopup="dialog"
            onClick={(event) => {
              setDraftKind(kind);
              setFilterTrigger(event.currentTarget);
            }}
          />
        }
      />
      {kind !== "all" && (
        <AppliedFilters>
          <Chip
            onRemove={() => {
              setKind("all");
              setPage(0);
            }}
            removeLabel="Clear history filter"
          >
            {historyKinds[kind]}
          </Chip>
        </AppliedFilters>
      )}
      {filterTrigger && (
        <ActionPanel
          title="Filter clan history"
          trigger={filterTrigger}
          onClose={() => setFilterTrigger(null)}
          footer={
            <>
              <Button
                variant="primary"
                onClick={() => {
                  setKind(draftKind);
                  setPage(0);
                  setFilterTrigger(null);
                }}
              >
                Apply
              </Button>
              <Button onClick={() => setDraftKind("all")}>Reset</Button>
            </>
          }
        >
          <label>
            Show
            <select
              value={draftKind}
              onChange={(event) => setDraftKind(event.target.value)}
            >
              {Object.entries(historyKinds).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </ActionPanel>
      )}
      <p className="small">
        Confirmed changes show what changed; older entries show saved settings.
        For reminder sends, open War reminders and expand Delivery history.
      </p>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      {loading ? (
        <p role="status">Loading saved settings…</p>
      ) : data.events.length === 0 ? (
        <div className="card">
          <h3>No saved settings found</h3>
          <p>
            New clan changes will appear here. Older changes may not have a
            saved copy.
          </p>
        </div>
      ) : (
        <div className="clan-history-list">
          {data.events.map((event, index) => (
            <div key={event.id}>
              {(index === 0 ||
                day(event.at) !== day(data.events[index - 1].at)) && (
                <h3>{day(event.at)}</h3>
              )}
              <article className="card">
                <div className="clan-history-heading">
                  <div>
                    <h3>{event.clan.name}</h3>
                    <span className="small">{event.clan.tag}</span>
                  </div>
                  <span className="pill">{event.source}</span>
                </div>
                <p>
                  <strong>{event.action}</strong>
                </p>
                <div className="small">
                  By {event.actor} · <HistoryTime at={event.at} />
                </div>
                {event.changes?.map((change) => (
                  <p key={change.field}>
                    {change.field}: {change.before || "Not set"} →{" "}
                    {change.after || "Not set"}
                  </p>
                ))}
                <details>
                  <summary>
                    {event.changes?.length
                      ? "View settings before this change"
                      : "Settings before this change · View"}
                  </summary>
                  <dl className="clan-history-values">
                    {Object.entries(fields)
                      .filter(([key]) => event.clan[key])
                      .map(([key, label]) => (
                        <div key={key}>
                          <dt>{label}</dt>
                          <dd>
                            {event.display?.[key] ||
                              (key.endsWith("_id")
                                ? "Name not recorded"
                                : event.clan[key])}
                          </dd>
                        </div>
                      ))}
                    {event.reminder_snapshot?.map((setting) => (
                      <div key={`reminder-${setting.field}`}>
                        <dt>{setting.field}</dt>
                        <dd>{setting.value}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
                {event.can_restore ? (
                  <>
                    <Button
                      variant="primary"
                      disabled={busy}
                      onClick={() => {
                        setReview(event.id);
                        setConfirmTag("");
                      }}
                    >
                      Review restore
                    </Button>
                    {review === event.id && (
                      <form
                        className="clan-restore"
                        onSubmit={(e) => {
                          e.preventDefault();
                          void restore(event);
                        }}
                      >
                        <h4>Restore {event.clan.name}?</h4>
                        <p>
                          Restores this clan’s saved settings. Check that its
                          roles, channels and image links still exist.
                        </p>
                        <p className="small">
                          CWL rosters and Discord members are not changed.
                        </p>
                        <label>
                          Type {event.clan.tag} to confirm
                          <input
                            {...identifierInputProps}
                            autoComplete="off"
                            value={confirmTag}
                            disabled={busy}
                            onChange={(e) => setConfirmTag(e.target.value)}
                          />
                        </label>
                        <div className="clan-tabs">
                          <Button
                            type="submit"
                            variant="primary"
                            disabled={busy || confirmTag !== event.clan.tag}
                          >
                            {busy ? "Restoring…" : "Restore clan"}
                          </Button>
                          <Button
                            type="button"
                            disabled={busy}
                            onClick={() => setReview("")}
                          >
                            Cancel
                          </Button>
                        </div>
                      </form>
                    )}
                  </>
                ) : event.present ? (
                  <p className="small">
                    Clan is active · current settings are kept.
                  </p>
                ) : (
                  <p className="small">
                    View only · use the latest removal snapshot to restore.
                  </p>
                )}
              </article>
            </div>
          ))}
        </div>
      )}
      <nav className="clan-tabs" aria-label="Settings history pages">
        <Button
          disabled={busy || loading || page === 0}
          onClick={() => setPage((v) => v - 1)}
        >
          Previous
        </Button>
        <span>Page {page + 1}</span>
        <Button
          disabled={busy || loading || !data.more}
          onClick={() => setPage((v) => v + 1)}
        >
          Next
        </Button>
      </nav>
    </section>
  );
}
