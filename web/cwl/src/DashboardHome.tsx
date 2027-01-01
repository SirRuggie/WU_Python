import CardEventLink from "./cardEvent/CardEventLink";
import { seasonMonthLabel } from "./seasonLabels";
import HelpButton from "./HelpButton";
import { countLabel } from "./countLabel";
import { formatTime } from "./format";
import { searchInputProps } from "./inputProps";
import GameSearch from "./GameSearch";
import HomeSignupSummary from "./HomeSignupSummary";
import EmptyState from "./EmptyState";
import LoadError from "./LoadError";
import RefreshControl from "./RefreshControl";
import CwlPageHeader from "./CwlPageHeader";
import { visibleRefresh } from "./visibleRefresh";
import { ArrowRight } from "lucide-react";
import { cwlEnded, memberSignupsOpen } from "./memberSeason";
import { signupHeading } from "./MemberSignupStatus";
import { useJourneyState, useJourneyPosition } from "./journeyState";
import {
  loadAccountDisplay,
  mergeAccountProgress,
  type AccountDisplay,
} from "./accountDisplay";
import { weightText } from "./roster";
import AccountLinkHelp from "./AccountLinkHelp";
import DashboardIcon from "./DashboardIcon";
import DashboardLink from "./DashboardLink";
import { dashboardPath } from "./dashboardHistory";
import { readSnapshot, writeSnapshot } from "./snapshotCache";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  ApiError,
  type Account,
  type Clan,
  type Pool,
  type Season,
  type Session,
  type Signup,
} from "./api";
import { memberPlacementStatus, type MyAssignments } from "./publication";
import {
  availableSelection,
  dashboardRows,
  filterDashboardRows,
  type AccountFilter,
} from "./dashboard";
import TownHallIcon from "./TownHallIcon";
import "./DashboardHome.css";
import PlayerClanDetailsDialog from "./PlayerClanDetailsDialog";
import MemberDetailActivity from "./MemberDetailActivity";
import MyStrikesCard from "./MyStrikesCard";

type Snapshot = {
  season?: Season;
  accounts: Account[];
  signups: Signup[];
  assignments: MyAssignments;
  checkedAt: string;
  linkInstruction: string;
};
export function homeAttentionState(
  complete: boolean,
  error: string,
  hasData: boolean,
  accountCount: number,
) {
  if (error)
    return {
      kind: "error" as const,
      title: "Could not refresh your dashboard",
      detail: hasData
        ? `${error} Account details shown may be out of date.`
        : error,
      actionLabel: "Refresh",
    };
  if (complete && accountCount === 0)
    return {
      kind: "empty" as const,
      title: "No linked accounts found",
      detail: "Link your Clash accounts in Discord, then check again here.",
      actionLabel: "Link an account",
    };
  return null;
}

export function homeNextStep(
  complete: boolean,
  season: Season | undefined,
  accountCount: number,
  unsigned: number,
  issue: "loading" | "saved" = "loading",
) {
  if (cwlEnded(season))
    return {
      title: `${seasonMonthLabel(season!).replace(/\s+\d{4}$/, "")} CWL ended`,
      detail: "Next signups open during Clan Games.",
      destination: null,
    };
  if (!complete && issue === "saved")
    return {
      title: "Checking saved CWL status",
      detail:
        "Saved account details may be out of date. Checking signup availability…",
      destination: null,
    };
  if (!complete)
    return {
      title: "Checking your CWL status",
      detail:
        "Account and signup details are still loading. Review the latest status below when the check finishes.",
      destination: null,
    };
  if (!season)
    return {
      title: "Your next CWL starts here",
      detail: "Staff will open a season when signups are ready.",
      destination: null,
    };
  if (!accountCount)
    return {
      title: "Link an account",
      detail: "Link your Clash accounts in Discord, then refresh this page.",
      destination: "help" as const,
    };
  if (accountCount > unsigned)
    return {
      title: signupHeading(accountCount - unsigned, accountCount),
      detail:
        "Your signup is saved. Your clan appears here after staff finish the roster.",
      destination: "assignments" as const,
    };
  if (memberSignupsOpen(season) && unsigned)
    return {
      title: `${countLabel(unsigned, "account")} to sign up`,
      detail:
        "Select Main or Lazy for your accounts. Then review your choices and save.",
      destination: "signup" as const,
    };
  if (memberSignupsOpen(season))
    return {
      title: "Your accounts are signed up",
      detail: "Your saved signups and clan assignments are ready to review.",
      destination: "assignments" as const,
    };
  return {
    title: "Review your CWL status",
    detail:
      "Signups are closed. Your saved accounts and clan assignments remain available.",
    destination: "assignments" as const,
  };
}
type Props = {
  onTasks?: (tag: string) => void;
  session: Session;
  seasonId: string;
  /** Season and step the staff-tool links open with. */
  staffSeasonId?: string;
  publicationStep?: "review" | "announce";
  seasons: Season[];
  seasonsKnown?: boolean;
  seasonError?: string;
  onRetrySeasons?: () => void;
  onNavigate: (
    view:
      | "search"
      | "wars"
      | "events"
      | "card-event"
      | "todo"
      | "saved"
      | "signup"
      | "assignments"
      | "roster"
      | "publication"
      | "staff",
  ) => void;
  onStart: (
    pool: Pool,
    tags: string[],
    accounts: Account[],
    signups: Signup[],
  ) => void;
};
function ClanBadge({ url, name }: { url?: string | null; name: string }) {
  const [failed, setFailed] = useState("");
  return url && failed !== url ? (
    <img
      className="hub-clan-badge"
      src={url}
      alt={`${name} badge`}
      width={40}
      height={40}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(url)}
    />
  ) : (
    <span className="hub-clan-fallback" aria-hidden="true">
      <DashboardIcon name="shield" />
    </span>
  );
}
export default function DashboardHome(props: Props) {
  const {
    session,
    seasonId,
    staffSeasonId = "",
    publicationStep = "review",
    seasons,
    seasonsKnown = true,
    seasonError = "",
    onRetrySeasons,
    onNavigate,
    onStart,
  } = props;
  const cacheKey = `home:${session.user.id}:${seasonId}`;
  const [data, setData] = useState<Snapshot | null>(() =>
    readSnapshot<Snapshot>(cacheKey, (value): value is Snapshot => {
      const v = value as Snapshot;
      return (
        !!v &&
        Array.isArray(v.accounts) &&
        Array.isArray(v.signups) &&
        Array.isArray(v.assignments?.accounts) &&
        typeof v.checkedAt === "string"
      );
    }),
  );
  const lastComplete = useRef(data);
  const readGeneration = useRef(0);
  const [cached, setCached] = useState(!!data);
  const [partial, setPartial] = useState(false);
  const [detail, setDetail] = useState<{
    kind: "player" | "clan";
    tag: string;
  } | null>(null);
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const sessionKey = `${session.user.id}:${session.csrf_token}:${session.can_edit}`;
  const authDenied = useRef(false);
  const [directoryAttempt, setDirectoryAttempt] = useState(0);
  const [directory, setDirectory] = useState<{
    key: string;
    clans: Clan[];
    busy: boolean;
    error: string;
  }>({ key: sessionKey, clans: [], busy: session.can_edit, error: "" });
  useEffect(() => {
    authDenied.current = false;
  }, [sessionKey]);
  useEffect(() => {
    let active = true;
    setDirectory({
      key: sessionKey,
      clans: [],
      busy: session.can_edit,
      error: "",
    });
    if (!session.can_edit) return;
    void api<{ clans: Clan[] }>("/approved-clans").then(
      (result) => {
        if (active && !authDenied.current)
          setDirectory({
            key: sessionKey,
            clans: result.clans,
            busy: false,
            error: "",
          });
      },
      (failure) => {
        if (!active) return;
        const denied =
          failure instanceof ApiError && [401, 403].includes(failure.status);
        if (denied) {
          authDenied.current = true;
          lastComplete.current = null;
          setData(null);
          setSelected([]);
          setDetail(null);
          setCached(false);
          setPartial(false);
          setError("Your dashboard access changed. Sign in again.");
        }
        setDirectory({
          key: sessionKey,
          clans: [],
          busy: false,
          error: denied ? "" : "Some family results could not load. Try again.",
        });
      },
    );
    return () => {
      active = false;
    };
  }, [sessionKey, directoryAttempt]);
  const currentDirectory =
    directory.key === sessionKey && session.can_edit
      ? directory
      : { clans: [], busy: session.can_edit, error: "" };

  const [paused, setPaused] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [filter, setFilter] = useJourneyState<AccountFilter>(
    `home:${session.user.id}:filter`,
    "all",
  );
  const [search, setSearch] = useJourneyState(
    `home:${session.user.id}:search`,
    "",
  );
  const [sort, setSort] = useJourneyState(`home:${session.user.id}:sort`, "th");
  const [page, setPage] = useJourneyState(`home:${session.user.id}:page`, 0);
  useJourneyPosition(`home:${session.user.id}`, !!data || !!error);
  const season = data
    ? data.season
    : seasons.find((item) => String(item.id) === seasonId);
  const refreshRead = useRef<() => unknown | Promise<unknown>>(() => {});
  useEffect(() => {
    const generation = ++readGeneration.current;
    let cancelled = false,
      inFlight = false,
      firstLoad = true;
    const load = async () => {
      if (
        !seasonsKnown ||
        inFlight ||
        cancelled ||
        generation !== readGeneration.current ||
        (!firstLoad && document.hidden)
      )
        return;
      firstLoad = false;
      inFlight = true;
      setRefreshing(true);
      let accepting = true;
      try {
        let progress: AccountDisplay | null = null;
        let context: {
          signups: Signup[];
          assignments: MyAssignments;
          season?: Season;
        } | null = null;
        const showProgress = () => {
          if (
            cancelled ||
            authDenied.current ||
            generation !== readGeneration.current ||
            !accepting ||
            !context ||
            !progress ||
            (progress.total === null && progress.updating)
          )
            return;
          const partial = progress;
          const resolved = context;
          setPartial(true);
          setData((previous) => ({
            ...resolved,
            accounts: mergeAccountProgress(previous?.accounts || [], partial),
            checkedAt: new Date().toISOString(),
            linkInstruction: partial.link_instruction,
          }));
          // Partial results are view-only and never persisted as a complete snapshot.
        };
        const accountRead = loadAccountDisplay(
          (snapshot) => {
            progress = snapshot;
            showProgress();
          },
          () =>
            !cancelled &&
            !authDenied.current &&
            generation === readGeneration.current &&
            accepting,
          refreshKey > 0,
        );
        const contextRead = Promise.all([
          seasonId
            ? api<{ signups: Signup[] }>(
                `/seasons/${encodeURIComponent(seasonId)}/signups`,
              )
            : Promise.resolve({ signups: [] }),
          seasonId
            ? api<MyAssignments>(
                `/seasons/${encodeURIComponent(seasonId)}/my-assignments`,
              )
            : Promise.resolve({
                accounts: [],
                published: null,
                visibility: "current" as const,
                draft_changed: false,
              }),
          api<{ seasons: Season[] }>("/seasons"),
        ]).then(([signups, assignments, currentSeasons]) => {
          context = {
            signups: signups.signups,
            assignments,
            season: currentSeasons.seasons.find(
              (item) => String(item.id) === seasonId,
            ),
          };
          showProgress();
          return context;
        });
        const [accounts, resolved] = await Promise.all([
          accountRead,
          contextRead,
        ]);
        if (
          !cancelled &&
          !authDenied.current &&
          generation === readGeneration.current
        ) {
          const snapshot: Snapshot = {
            ...resolved,
            accounts: accounts.accounts,
            checkedAt: new Date().toISOString(),
            linkInstruction: accounts.link_instruction,
          };
          lastComplete.current = snapshot;
          setData(snapshot);
          writeSnapshot(cacheKey, snapshot);
          setCached(false);
          setPartial(false);
          setSelected((current) =>
            availableSelection(
              current,
              dashboardRows(
                accounts.accounts,
                resolved.signups,
                resolved.assignments.accounts,
              ),
            ),
          );
          setError("");
        }
      } catch (cause) {
        accepting = false;
        if (!cancelled && generation === readGeneration.current) {
          if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
            authDenied.current = true;
            setDirectory({
              key: sessionKey,
              clans: [],
              busy: false,
              error: "",
            });
            lastComplete.current = null;
            setData(null);
            setSelected([]);
            setCached(false);
            setPartial(false);
            setDetail(null);
          } else if (lastComplete.current) {
            setData(lastComplete.current);
            setPartial(false);
          }
          setError(
            cause instanceof Error
              ? cause.message
              : "Could not refresh your dashboard.",
          );
        }
      } finally {
        accepting = false;
        inFlight = false;
        if (!cancelled) setRefreshing(false);
      }
    };
    refreshRead.current = load;
    void load();
    return () => {
      cancelled = true;
      refreshRead.current = () => {};
    };
  }, [seasonId, seasonsKnown, refreshKey, sessionKey]);
  useEffect(() => {
    if (paused) return;
    const tick = () => refreshRead.current();
    const stopRefresh = visibleRefresh(tick, 30000);
    const online = () => {
      if (!document.hidden) void tick();
    };
    window.addEventListener("online", online);
    return () => {
      stopRefresh();
      window.removeEventListener("online", online);
    };
  }, [paused]);
  const rows = useMemo(
    () =>
      dashboardRows(
        data?.accounts || [],
        data?.signups || [],
        data?.assignments.accounts || [],
      ),
    [data],
  );
  const visible = useMemo(
    () =>
      filterDashboardRows(rows, filter, rows.length > 10 ? search : "", sort),
    [rows, filter, search, sort],
  );
  const detailPlayer =
    detail?.kind === "player"
      ? rows.find((row) => row.tag === detail.tag)
      : undefined;
  const detailClanAccount =
    detail?.kind === "clan"
      ? rows.find((row) => row.current_clan_tag === detail.tag)
      : undefined;
  const denyDetails = () => {
    readGeneration.current++;
    setSelected([]);
    setRefreshing(false);
    setDetail(null);
    setData(null);
    setCached(false);
    setPartial(false);
    setError("Your account access changed. Refresh or sign in again.");
  };
  const detailFreshness =
    error || seasonError
      ? "unavailable"
      : partial
        ? "partial"
        : cached
          ? "saved"
          : "current";
  const unsigned = rows.filter((row) => !row.signup).length;
  const assigned =
    data?.assignments.accounts.filter((item) => item.assigned_clan_tag)
      .length || 0;
  const waiting = (data?.signups.length || 0) - assigned;
  const complete = !!data && !cached && !partial && seasonsKnown;
  const nextStep = homeNextStep(
    complete,
    season,
    rows.length,
    unsigned,
    cached ? "saved" : "loading",
  );
  const lastPage = Math.max(0, Math.ceil(visible.length / 12) - 1);
  const currentPage = Math.min(page, lastPage);
  const pageRows = visible.slice(currentPage * 12, (currentPage + 1) * 12);
  const previousFilters = useRef([filter, search, sort]);
  useEffect(() => {
    const next = [filter, search, sort];
    if (next.some((value, index) => value !== previousFilters.current[index]))
      setPage(0);
    previousFilters.current = next;
  }, [filter, search, sort]);
  const groups = new Map<string, typeof rows>();
  for (const row of pageRows) {
    const key = row.current_clan_tag || "none";
    groups.set(key, [...(groups.get(key) || []), row]);
  }
  const canSignup =
    complete &&
    !refreshing &&
    !error &&
    !seasonError &&
    memberSignupsOpen(season);
  const selectVisible = () =>
    setSelected((current) => [
      ...new Set([
        ...current,
        ...visible.filter((row) => !row.signup).map((row) => row.tag),
      ]),
    ]);
  const refreshDashboard = () => {
    setRefreshKey((value) => value + 1);
    if (seasonError) onRetrySeasons?.();
  };
  const attentionError =
    error && seasonError && error !== seasonError
      ? `${error} Season check: ${seasonError}`
      : error || seasonError;
  const attentionState = homeAttentionState(
    complete,
    data ? "" : attentionError,
    !!data,
    rows.length,
  );
  const openAccountHelp = () => {
    const target = document.getElementById(
      "home-account-help",
    ) as HTMLDetailsElement | null;
    if (!target) return;
    target.open = true;
    target.scrollIntoView({ block: "start" });
    target.querySelector("summary")?.focus({ preventScroll: true });
  };
  if (!seasonsKnown)
    return (
      <div className="dashboard-home">
        <CwlPageHeader
          help={
            <HelpButton title="About Home">
              <p>
                <strong>Accounts</strong> Review your linked accounts and
                current clans.
              </p>
              <p>
                <strong>CWL</strong> Follow the current season action for your
                accounts.
              </p>
              <p>
                <strong>Activity</strong> Review tasks, wars and strike status
                from this page.
              </p>
            </HelpButton>
          }
          title={
            <h1>Hey, {session.user.display_name || session.user.username}</h1>
          }
        />
        <p role="status">
          {seasonError
            ? "CWL seasons could not be checked."
            : "Loading seasons…"}
        </p>
        {seasonError && <button onClick={onRetrySeasons}>Retry</button>}
      </div>
    );
  return (
    <div className="dashboard-home">
      <CwlPageHeader
        help={
          <HelpButton title="About Home">
            <p>
              <strong>Accounts</strong> Review your linked accounts and current
              clans.
            </p>
            <p>
              <strong>CWL</strong> Follow the current season action for your
              accounts.
            </p>
            <p>
              <strong>Activity</strong> Review tasks, wars and strike status
              from this page.
            </p>
          </HelpButton>
        }
        title={
          <h1>Hey, {session.user.display_name || session.user.username}</h1>
        }
        description="Your accounts, your clans, and what to do next."
      >
        <p className="cwl-page-header-season">
          {seasons.find((item) => String(item.id) === seasonId)?.label ||
            (seasonError ? "Season unavailable" : "No CWL season available")}
        </p>
        <RefreshControl
          updatedAt={data?.checkedAt}
          busy={refreshing}
          onRefresh={refreshDashboard}
          intervalSeconds={session.can_edit ? 30 : undefined}
          paused={paused}
          onPauseChange={
            session.can_edit
              ? (next) => {
                  setPaused(next);
                  if (!next) void refreshRead.current();
                }
              : undefined
          }
          showRefresh={!attentionError && !error && !seasonError}
        />
      </CwlPageHeader>
      <CardEventLink onOpen={() => onNavigate("card-event")} />
      <MyStrikesCard
        key={`${session.user.id}:${session.csrf_token}`}
        userKey={`${session.user.id}:${session.csrf_token}`}
      />
      {(cached || refreshing || error || seasonError || !data) && (
        <div className="hub-sync">
          <span role="status">
            <span
              className={`status-dot ${!error && !seasonError && data ? "active" : ""}`}
            />
            {cached
              ? error || seasonError
                ? "Showing saved data · refresh failed"
                : "Showing saved data · checking for updates…"
              : refreshing
                ? "Refreshing…"
                : error || seasonError
                  ? "Refresh needs attention"
                  : data
                    ? `Updated ${formatTime(new Date(data.checkedAt), { format: { hour: "2-digit", minute: "2-digit" } })}`
                    : "Loading your accounts…"}
          </span>
        </div>
      )}
      <LoadError
        message={data && attentionError ? "Could not refresh." : attentionError}
        note={data ? "Showing the last update." : undefined}
        onRetry={refreshDashboard}
        busy={refreshing}
        retryContext="dashboard"
      />
      {attentionState?.kind === "empty" && (
        <EmptyState
          title={attentionState.title}
          line={attentionState.detail}
          action={
            <button onClick={openAccountHelp}>
              {attentionState.actionLabel}
            </button>
          }
        />
      )}
      {!attentionState && complete && data && season && !cwlEnded(season) ? (
        <HomeSignupSummary
          key={`${session.csrf_token}:${seasonId}`}
          sessionKey={`${session.csrf_token}:${seasonId}`}
          signups={data.signups.map((signup) => ({
            ...signup,
            assigned_clan_tag: data.assignments.accounts.find(
              (account) => account.tag === signup.tag,
            )?.assigned_clan_tag,
          }))}
          accounts={data.accounts}
          season={season}
          published={!!data.assignments.published}
          onChange={() => onNavigate("saved")}
          onRemaining={() => onNavigate("signup")}
        />
      ) : (
        (!attentionState || cwlEnded(season)) && (
          <section className="hub-next" aria-labelledby="hub-next-title">
            <div className="hub-next-symbol" aria-hidden="true">
              <DashboardIcon name="war" />
            </div>
            <div className="hub-next-copy">
              <h2 id="hub-next-title">{nextStep.title}</h2>
              <p>{nextStep.detail}</p>
            </div>
            {nextStep.destination === "signup" && (
              <DashboardLink
                className="button primary"
                href={dashboardPath({ view: "signup", season: "" })}
                onNavigate={() => onNavigate("signup")}
              >
                Go to signups →
              </DashboardLink>
            )}
            {nextStep.destination === "assignments" && (
              <DashboardLink
                className="button primary"
                href={dashboardPath({ view: "assignments", season: "" })}
                onNavigate={() => onNavigate("assignments")}
              >
                My clan assignments →
              </DashboardLink>
            )}
          </section>
        )
      )}
      <section className="home-task-entry" aria-labelledby="home-task-title">
        <DashboardIcon name="tasks" />
        <div>
          <h2 id="home-task-title">Your tasks</h2>
          <p>
            Check war and CWL attacks, raids, and Clan Games for your linked
            accounts.
          </p>
        </div>
        <DashboardLink
          className="button"
          href={dashboardPath({ view: "todo", season: "" })}
          onNavigate={() => onNavigate("todo")}
        >
          Open tasks <ArrowRight size={16} aria-hidden="true" />
        </DashboardLink>
      </section>
      <GameSearch
        compact
        accounts={data?.accounts || []}
        family={currentDirectory.clans}
        familyBusy={
          currentDirectory.busy || refreshing || (!data && !attentionError)
        }
        familyError={currentDirectory.error}
        onRetryFamily={() => setDirectoryAttempt((value) => value + 1)}
        session={session}
        onTasks={props.onTasks || (() => onNavigate("todo"))}
      />
      <div className="home-quick-links">
        <nav className="home-activity-links" aria-label="Activity">
          <DashboardLink
            className="button"
            href={dashboardPath({ view: "wars", season: "" })}
            onNavigate={() => onNavigate("wars")}
          >
            <DashboardIcon name="war" /> Wars
          </DashboardLink>
          <DashboardLink
            className="button"
            href={dashboardPath({ view: "events", season: "" })}
            onNavigate={() => onNavigate("events")}
          >
            <DashboardIcon name="calendar" /> Events
          </DashboardLink>
        </nav>
      </div>
      {session.can_edit && (
        <section className="hub-staff">
          <h3>Staff tools</h3>
          <div>
            {(
              [
                ["roster", "Build roster"],
                ["publication", "Finalize roster"],
                ["staff", "Seasons"],
              ] as const
            ).map(([view, label]) => (
              <DashboardLink
                key={view}
                className="button"
                href={dashboardPath({
                  view,
                  season: staffSeasonId,
                  step: view === "publication" ? publicationStep : undefined,
                })}
                onNavigate={() => onNavigate(view)}
              >
                {label}
                <ArrowRight aria-hidden="true" size={16} />
              </DashboardLink>
            ))}
          </div>
        </section>
      )}
      {(rows.length > 0 || !attentionState) && (
        <>
          <div className="hub-stats" aria-label="Account overview">
            {(
              [
                {
                  filter: "all",
                  icon: "accounts",
                  label: "Linked accounts",
                  value: rows.length,
                },
                {
                  filter: "unsigned",
                  icon: "signup",
                  label: "Not signed up",
                  value: unsigned,
                },
                {
                  filter: "waiting",
                  icon: "waiting",
                  label: "Waiting for a clan",
                  value: Math.max(0, waiting),
                },
                {
                  filter: "assigned",
                  icon: "shield",
                  label: "Assigned accounts",
                  value: assigned,
                },
              ] as const
            ).map((item) => (
              <button
                key={item.filter}
                aria-pressed={filter === item.filter}
                onClick={() => setFilter(item.filter)}
              >
                <span aria-hidden="true">
                  <DashboardIcon name={item.icon} />
                </span>
                <strong>{complete ? item.value : "—"}</strong>
                <small>{item.label}</small>
              </button>
            ))}
          </div>
          {!complete && !attentionError && (
            <p className="hub-data-note" role="status">
              {cached
                ? "Checking saved account data before showing totals."
                : "Checking account data before showing totals."}
            </p>
          )}
          <div className="hub-section-heading">
            <div>
              <h2>My accounts</h2>
              {season && !memberSignupsOpen(season) && (
                <p className="signup-closed-line">Signups are closed.</p>
              )}
              <p>
                {canSignup
                  ? "Select accounts to sign up. Signed-up accounts show their assigned clan."
                  : "Your linked accounts, saved signups, and clan assignments."}
              </p>
            </div>
            <DashboardLink
              className="button"
              href={dashboardPath({ view: "assignments", season: "" })}
              onNavigate={() => onNavigate("assignments")}
            >
              My clan assignments ↗
            </DashboardLink>
          </div>
          <div className="hub-toolbar">
            {rows.length > 10 && (
              <label>
                Filter accounts
                <input
                  {...searchInputProps}
                  type="search"
                  placeholder="Filter accounts"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              </label>
            )}
            <label>
              Show
              <select
                value={filter}
                onChange={(event) =>
                  setFilter(event.target.value as AccountFilter)
                }
              >
                <option value="all">All accounts</option>
                <option value="unsigned">Not signed up</option>
                <option value="waiting">Waiting for a clan</option>
                <option value="assigned">Assigned</option>
              </select>
            </label>
            <label>
              Sort
              <select
                value={sort}
                onChange={(event) => setSort(event.target.value)}
              >
                <option value="th">Town Hall · highest first</option>
                <option value="name">Account name · A–Z</option>
              </select>
            </label>
          </div>
          {data && (
            <>
              {memberSignupsOpen(season) && (
                <div className="hub-selection">
                  <span>
                    {selected.length} selected · {visible.length} matching
                    accounts
                  </span>
                  <div>
                    <button
                      disabled={
                        !canSignup || !visible.some((row) => !row.signup)
                      }
                      onClick={selectVisible}
                    >
                      Select accounts not signed up
                    </button>
                    <button
                      disabled={!selected.length}
                      onClick={() => setSelected([])}
                    >
                      Clear
                    </button>
                  </div>
                </div>
              )}
              {!rows.length && refreshing ? (
                <p role="status">Loading account details…</p>
              ) : !rows.length ? null : !visible.length ? (
                <EmptyState
                  title="No matching accounts"
                  line="Try another name or select All accounts."
                  action={
                    <button
                      onClick={() => {
                        setSearch("");
                        setFilter("all");
                      }}
                    >
                      Show all accounts
                    </button>
                  }
                />
              ) : (
                <div className="hub-clans">
                  {[...groups.entries()].map(([key, members]) => (
                    <section className="hub-clan" key={key}>
                      <header>
                        <ClanBadge
                          url={members[0].current_clan_badge_url}
                          name={
                            members[0].current_clan_name || "No current clan"
                          }
                        />
                        <div>
                          <h3>
                            {members[0].current_clan_name || "No current clan"}
                          </h3>
                          <small>
                            Current clan{key !== "none" ? ` · ${key}` : ""}
                          </small>
                        </div>
                        {key !== "none" && (
                          <button
                            className="hub-clan-link"
                            onClick={() =>
                              setDetail({ kind: "clan", tag: key })
                            }
                            aria-label={`Details for ${members[0].current_clan_name || key}`}
                          >
                            Clan details
                          </button>
                        )}
                      </header>
                      <div>
                        {members.map((row) => (
                          <article
                            className={`hub-account ${memberSignupsOpen(season) && selected.includes(row.tag) ? "is-selected" : ""}`}
                            key={row.tag}
                          >
                            <label className="hub-account-pick">
                              {memberSignupsOpen(season) && (
                                <input
                                  type="checkbox"
                                  aria-label={`Select ${row.name}`}
                                  disabled={!canSignup || !!row.signup}
                                  checked={selected.includes(row.tag)}
                                  onChange={(event) =>
                                    setSelected((current) =>
                                      event.target.checked
                                        ? [...new Set([...current, row.tag])]
                                        : current.filter(
                                            (tag) => tag !== row.tag,
                                          ),
                                    )
                                  }
                                />
                              )}
                              <TownHallIcon level={row.town_hall} />
                              <span>
                                <strong>{row.name}</strong>
                                <small>{row.tag}</small>
                                {session.can_edit && (
                                  <small title="Saved clan weight, staff weight, or backup weight from FWA Stats">
                                    War weight:{" "}
                                    {row.war_weight == null
                                      ? "Not Available"
                                      : weightText(row.war_weight)}
                                  </small>
                                )}
                              </span>
                            </label>
                            <div className="hub-account-status">
                              <span
                                className={`hub-state ${row.signup ? "saved" : ""}`}
                              >
                                {row.signup
                                  ? `✓ ${row.signup.pool === "main" ? "Main" : "Lazy"} CWL · Signed Up`
                                  : "Not signed up"}
                              </span>
                              {row.signup && (
                                <small>
                                  {row.assignment?.assigned_clan_tag
                                    ? `${row.assignment.assigned_clan_name || row.assignment.assigned_clan_tag}`
                                    : "Waiting for a clan"}
                                  {row.assignment?.assigned_clan_tag &&
                                  data.assignments &&
                                  memberPlacementStatus(data.assignments) ===
                                    "provisional"
                                    ? " · May change"
                                    : ""}
                                </small>
                              )}
                            </div>
                            <div className="hub-account-actions">
                              <button
                                className="hub-account-detail"
                                onClick={() =>
                                  setDetail({ kind: "player", tag: row.tag })
                                }
                                aria-label={`Details for ${row.name}`}
                              >
                                Details
                              </button>
                              {row.signup && (
                                <button
                                  className="hub-account-action"
                                  onClick={() =>
                                    onNavigate(
                                      row.assignment?.assigned_clan_tag
                                        ? "assignments"
                                        : "saved",
                                    )
                                  }
                                >
                                  {row.assignment?.assigned_clan_tag
                                    ? "My clan assignments"
                                    : "Manage signup"}{" "}
                                  →
                                </button>
                              )}
                            </div>
                          </article>
                        ))}
                      </div>
                    </section>
                  ))}
                </div>
              )}
              {lastPage > 0 && (
                <nav className="hub-pagination" aria-label="Account pages">
                  <button
                    disabled={!currentPage}
                    onClick={() => setPage(currentPage - 1)}
                  >
                    ← Previous
                  </button>
                  <span>
                    Page {currentPage + 1} of {lastPage + 1}
                  </span>
                  <button
                    disabled={currentPage >= lastPage}
                    onClick={() => setPage(currentPage + 1)}
                  >
                    Next →
                  </button>
                </nav>
              )}
              {memberSignupsOpen(season) && selected.length > 0 && (
                <div className="hub-selected-bar">
                  <div>
                    <strong>
                      {countLabel(selected.length, "account")} selected
                    </strong>
                    <small>
                      Select a pool, then review. Nothing is submitted yet.
                    </small>
                  </div>
                  <button
                    disabled={!canSignup}
                    onClick={() =>
                      onStart("main", selected, data.accounts, data.signups)
                    }
                  >
                    Main CWL →
                  </button>
                  <button
                    disabled={!canSignup}
                    onClick={() =>
                      onStart("lazy", selected, data.accounts, data.signups)
                    }
                  >
                    Lazy CWL →
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}
      <div className="hub-bottom">
        <details className="hub-help" id="home-account-help">
          <summary>Link an account</summary>
          <AccountLinkHelp busy={refreshing} onRefresh={refreshDashboard} />
          <p>To move or withdraw a signup, go to My signups.</p>
          <DashboardLink
            className="button"
            href={dashboardPath({
              view: "signup",
              signupPanel: "saved",
              season: "",
            })}
            onNavigate={() => onNavigate("saved")}
          >
            Open My signups →
          </DashboardLink>
        </details>
      </div>
      {detailPlayer && (
        <PlayerClanDetailsDialog
          kind="player"
          account={detailPlayer}
          session={session}
          freshness={detailFreshness}
          loadedAt={data?.checkedAt}
          returnFocusFallbackId="dashboard-main"
          onClose={() => setDetail(null)}
        >
          {detailPlayer.signup && (
            <section className="player-clan-details-section">
              <h3>
                {season?.label || "This season"} ·{" "}
                {detailPlayer.signup.pool === "main" ? "Main CWL" : "Lazy CWL"}
              </h3>
              <p>
                {detailPlayer.assignment?.assigned_clan_name ||
                  detailPlayer.assignment?.assigned_clan_tag ||
                  "Waiting for a clan"}
                {detailPlayer.assignment?.assigned_clan_tag &&
                data &&
                memberPlacementStatus(data.assignments) === "provisional"
                  ? " · May change"
                  : ""}
              </p>
            </section>
          )}
          <MemberDetailActivity
            onDenied={denyDetails}
            key={detailPlayer.tag}
            target="player"
            tag={detailPlayer.tag}
            clanTag={detailPlayer.current_clan_tag}
          />
        </PlayerClanDetailsDialog>
      )}
      {detail?.kind === "clan" && detailClanAccount && (
        <PlayerClanDetailsDialog
          kind="clan"
          tag={detail.tag}
          name={detailClanAccount.current_clan_name || detail.tag}
          badgeUrl={detailClanAccount.current_clan_badge_url}
          linkedAccounts={data?.accounts}
          freshness={detailFreshness}
          loadedAt={data?.checkedAt}
          returnFocusFallbackId="dashboard-main"
          onClose={() => setDetail(null)}
        >
          <MemberDetailActivity
            onDenied={denyDetails}
            key={detail.tag}
            target="clan"
            tag={detail.tag}
          />
        </PlayerClanDetailsDialog>
      )}
    </div>
  );
}
