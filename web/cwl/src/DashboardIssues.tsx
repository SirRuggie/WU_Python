import ListToolbar from "./rosterUi/ListToolbar";
import HelpButton from "./HelpButton";
import { countLabel } from "./countLabel";
import { searchInputProps } from "./inputProps";
import EmptyState from "./EmptyState";
import RefreshControl, { useRefreshTime } from "./RefreshControl";
import { formatDate, formatDateTime, formatTime } from "./format";
import LoadError, { CopyStatus, useReferenceCopy } from "./LoadError";
import CwlPageHeader from "./CwlPageHeader";
import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import type { MemberOption } from "./MemberPicker";
import DiscordIdentity from "./DiscordIdentity";
import "./DashboardIssues.css";

export type Issue = {
  id: string;
  at: number;
  member: string | null;
  kind: string;
  status: number;
  action: string;
  method: string;
  error_type?: string | null;
};
type History = {
  items: Issue[];
  members?: Record<string, MemberOption>;
  profiles_available?: boolean;
};
export const issueLabels: Record<string, string> = {
  server_error: "Server error",
  service_unavailable: "Service unavailable",
  action_rejected: "Action rejected",
  browser_error: "Browser error",
  unhandled_promise: "Browser operation failed",
  network_error: "Connection problem",
};
export function matchesIssue(
  item: Issue,
  members: Record<string, MemberOption>,
  search: string,
  kind: string,
) {
  const profile = members[item.member || ""];
  const text = [
    item.id,
    item.member,
    profile?.display_name,
    profile?.username,
    issueLabels[item.kind],
    item.kind,
    item.error_type,
    item.action,
  ]
    .join(" ")
    .toLocaleLowerCase();
  return (
    (!kind || item.kind === kind) &&
    text.includes(search.trim().toLocaleLowerCase())
  );
}

export type IssueGroup = {
  key: string;
  items: Issue[];
  newestAt: number;
  oldestAt: number;
};

export function groupIssues(items: Issue[]): IssueGroup[] {
  const groups: IssueGroup[] = [];
  const latestByType = new Map<string, IssueGroup>();
  const newestFirst = [...items].sort((left, right) => right.at - left.at);
  for (const item of newestFirst) {
    const type = JSON.stringify([
      item.kind,
      item.status,
      item.error_type || "",
    ]);
    const previous = latestByType.get(type);
    if (previous && previous.oldestAt - item.at <= 10 * 60) {
      previous.items.push(item);
      previous.oldestAt = item.at;
    } else {
      const group = {
        key: `${type}:${item.id}`,
        items: [item],
        newestAt: item.at,
        oldestAt: item.at,
      };
      groups.push(group);
      latestByType.set(type, group);
    }
  }
  return groups;
}

export function issueTimeRange(group: IssueGroup): string {
  const first = new Date(group.oldestAt * 1000);
  const last = new Date(group.newestAt * 1000);
  if (group.oldestAt === group.newestAt) return formatDateTime(last);
  if (formatDate(first) === formatDate(last))
    return `${formatTime(first)}–${formatTime(last)}`;
  return `${formatDateTime(first)}–${formatDateTime(last)}`;
}

export default function DashboardIssues() {
  const [history, setHistory] = useState<History>({ items: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const [limit, setLimit] = useState(25);
  const { copied, copiedRef, copy } = useReferenceCopy();
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api<History>("/issues")
      .then((data) => {
        if (active) setHistory(data);
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof ApiError && [401, 403].includes(err.status))
          setHistory({ items: [] });
        setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [refresh]);
  const updatedAt = useRefreshTime(loading, true, error);
  const members = history.members || {};
  const matching = history.items.filter((item) =>
    matchesIssue(item, members, search, kind),
  );
  const groups = groupIssues(matching);
  return (
    <section className="dashboard-issues" aria-labelledby="issues-title">
      <CwlPageHeader
        help={
          <HelpButton title="About Dashboard issues">
            <p>
              <strong>Reports</strong> Review recent failures and the affected
              page.
            </p>
            <p>
              <strong>Details</strong> Select a report to inspect its available
              context.
            </p>
            <p>
              <strong>Updates</strong> Refresh to read the latest reports.
            </p>
          </HelpButton>
        }
        title={<h1 id="issues-title">Dashboard issues</h1>}
        description="See what failed and who was affected. Newest reports first."
      >
        <RefreshControl
          updatedAt={updatedAt}
          busy={loading}
          onRefresh={() => setRefresh((value) => value + 1)}
          showRefresh={!error}
        />
      </CwlPageHeader>
      <ListToolbar
        className="issues-toolbar"
        search={
          <div className="roster-ui roster-ui-input">
            <div className="roster-ui-input-control">
              <input
                aria-label="Find an issue"
                {...searchInputProps}
                type="search"
                placeholder="Name, Discord ID or reference"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setLimit(25);
                }}
              />
            </div>
          </div>
        }
        scope={
          <>
            <label>
              Issue type
              <select
                value={kind}
                onChange={(event) => {
                  setKind(event.target.value);
                  setLimit(25);
                }}
              >
                <option value="">All issues</option>
                {Object.entries(issueLabels).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </>
        }
      />
      <LoadError
        message={error}
        note={
          history.items.length > 0
            ? "Showing previously loaded reports."
            : undefined
        }
        onRetry={() => setRefresh((value) => value + 1)}
        busy={loading}
      />
      {history.profiles_available === false && (
        <p className="issues-hint" role="status">
          Discord profiles could not load. Saved user IDs are shown. Refresh to
          try again.
        </p>
      )}
      <p className="issues-count" role="status">
        {loading && !history.items.length
          ? "Loading reports…"
          : `${countLabel(matching.length, "report")} · ${countLabel(groups.length, "group")} · Last 30 days`}
      </p>
      {!loading && !error && !matching.length && (
        <EmptyState
          title={search || kind ? "No matching issues" : "No recorded issues"}
          line={
            search || kind
              ? "Try another name or issue type."
              : "There are no reports in the current history."
          }
        />
      )}
      <CopyStatus copied={copied} />
      <div className="issues-list" aria-busy={loading}>
        {groups.slice(0, limit).map((group) => (
          <details
            className="issue-group"
            key={group.key}
            open={search.trim() ? true : undefined}
          >
            <summary className="issue-group-summary">
              <span className="issue-group-heading">
                <span
                  className={`issue-dot ${group.items[0].kind === "action_rejected" ? "issue-dot-warning" : ""}`}
                  aria-hidden="true"
                />
                {issueLabels[group.items[0].kind] || "Dashboard issue"}
              </span>
              <span className="issue-group-meta">
                {countLabel(group.items.length, "report")} ·{" "}
                {issueTimeRange(group)} ·{" "}
                {countLabel(
                  new Set(
                    group.items.map((item) => item.member).filter(Boolean),
                  ).size,
                  "signed-in user",
                )}
              </span>
            </summary>
            <div className="issue-group-reports">
              {group.items.map((item) => (
                <article className="issue-row" key={item.id}>
                  <div className="issue-summary">
                    <h2>{issueLabels[item.kind] || "Dashboard issue"}</h2>
                    <time dateTime={new Date(item.at * 1000).toISOString()}>
                      {formatDateTime(new Date(item.at * 1000))}
                    </time>
                    <span className="issue-reference">
                      Reference <code>{item.id}</code>
                      <button type="button" onClick={() => void copy(item.id)}>
                        {copiedRef !== item.id
                          ? "Copy"
                          : copied === "done"
                            ? "Copied"
                            : copied === "failed"
                              ? "Could not copy"
                              : "Copy"}
                      </button>
                    </span>
                  </div>
                  <div className="issue-member">
                    <span className="issues-hint">Affected user</span>
                    {item.member ? (
                      <DiscordIdentity
                        userId={item.member}
                        resolvedMember={members[item.member] || null}
                      />
                    ) : (
                      <p className="issues-unsigned">
                        Not signed in{" "}
                        <small>No Discord identity was recorded.</small>
                      </p>
                    )}
                    {item.member && !/^\d{15,22}$/.test(item.member) && (
                      <small>Recorded ID: {item.member}</small>
                    )}
                  </div>
                  <details className="issue-details">
                    <summary>Technical details</summary>
                    <dl>
                      <dt>Request</dt>
                      <dd>
                        <code>
                          {item.method} {item.action}
                        </code>
                      </dd>
                      {item.error_type && (
                        <>
                          <dt>Error type</dt>
                          <dd>
                            <code>{item.error_type}</code>
                          </dd>
                        </>
                      )}
                      <dt>Response</dt>
                      <dd>
                        {item.status
                          ? `HTTP ${item.status}`
                          : "Browser report · not independently verified"}
                      </dd>
                    </dl>
                    {item.kind === "action_rejected" && (
                      <p>
                        A permission or input check may have rejected this
                        action.
                      </p>
                    )}
                  </details>
                </article>
              ))}
            </div>
          </details>
        ))}
      </div>
      {groups.length > limit && (
        <button
          className="issues-more"
          type="button"
          onClick={() => setLimit((value) => value + 25)}
        >
          Show more · {countLabel(groups.length - limit, "group")} remaining
        </button>
      )}
      <details className="issues-history">
        <summary>About this history</summary>
        <p>
          Up to 500 reports from the last 30 days. Rejected actions may be
          permission or input problems. Successful signups remain in signup
          history.
        </p>
        <p>
          Each member can send one browser report each minute. A browser that is
          offline cannot send reports. Problems with storage show in the service
          logs. This page does not send Discord alerts.
        </p>
      </details>
    </section>
  );
}
