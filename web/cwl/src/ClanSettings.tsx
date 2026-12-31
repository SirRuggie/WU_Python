import RosterSavingStatus from "./RosterSavingStatus";
import { rosterCapacity } from "./rosterCapacity";
import HostingClanControls, {
  ArchiveHostingClan,
  type HostingClanAttempt,
} from "./HostingClanControls";
import { compactRosterWeight } from "./rosterCompactWeight";
import {
  capacityState,
  rangeImpact,
  settingsWeight,
  clanRulesDraft,
  validateClanRules,
} from "./clanSettingsModel";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import ListToolbar from "./rosterUi/ListToolbar";
import { Bell, BellOff, Check, Clock, TriangleAlert } from "lucide-react";
import { api, ApiError, type Pool, type Season } from "./api";
import type { AnnouncementChannel } from "./announcements";
import LoadError from "./LoadError";
import { useHostingReminderData } from "./hostingReminders/useHostingReminderData";
import {
  hasHostingLazySchedule,
  lazyHostingReminderLine,
  mainHostingReminderLine,
  mainHostingReminderSummary,
  sharedLazyReminderSummary,
  type HostingReminderAction,
  type HostingReminderLine,
} from "./hostingReminders/hostingReminderModel";
import HostingReminderPanel, {
  type HostingReminderTarget,
} from "./hostingReminders/HostingReminderPanel";
import type { RosterAccount, RosterClan, RosterSnapshot } from "./roster";
import { comparisonWeightRange } from "./comparePresentation";
import {
  poolChangeReason,
  settingsClans,
  type ClanRules,
} from "./clanSettingsModel";
import ActionPanel from "./ActionPanel";
import ClanRulesFields from "./ClanRulesFields";
import { Button, ProgressBar } from "./rosterUi/primitives";
import "./RosterClanChips.css";
import "./ClanSettings.css";

const reminderActions = {
  setup: "Set up",
  edit: "Edit",
  channel: "Select channel",
  review: "Review",
};
const reminderIcons = {
  bell: Bell,
  off: BellOff,
  warning: TriangleAlert,
  clock: Clock,
};

type Props = {
  season?: Season | null;
  memberMonth?: string | null;
  remindersWritable?: boolean;
  seasonId?: string;
  hostingAttempts?: Map<string, HostingClanAttempt>;
  eligibilityUnavailable?: boolean;
  toolbarScope?: ReactNode;
  toolbarActions?: ReactNode;
  focusClanTag?: string | null;
  focusClanRequest?: number;
  onFocusHandled?: () => void;
  onHostingChanged?: () => Promise<RosterSnapshot | void>;
  notice?: string | null;
  onNotice?: (text: string | null) => void;
  onHostingBusy?: (busy: boolean) => void;
  onFamily?: () => void;
  clans: RosterClan[];
  accounts?: RosterAccount[];
  pool: Pool;
  busy: boolean;
  saving?: boolean;
  onEditorOpenChange?: (open: boolean) => void;
  archived: boolean;
  onPoolChange: (pool: Pool) => void;
  onDirty: (dirty: boolean) => void;
  onLeave: (action: () => void) => boolean;
  onSave: (clan: RosterClan, rules: ClanRules) => Promise<boolean>;
};

export default function ClanSettings(props: Props) {
  const reminders = useHostingReminderData({
    active: true,
    rosterReady: true,
    season: props.season || null,
    memberMonth: props.memberMonth || null,
    pool: props.pool,
  });
  const [channels, setChannels] = useState<AnnouncementChannel[]>([]);
  const [channelError, setChannelError] = useState("");
  const [channelLoading, setChannelLoading] = useState(false);
  const reminderScope = `${props.seasonId}:${props.pool}`;
  const [panel, setReminderPanel] = useState<{
    scope: string;
    target: HostingReminderTarget;
    trigger: HTMLElement;
    reviewChannelId?: string;
  } | null>(null);
  const [reminderFocus, setReminderFocus] = useState<{
    scope: string;
    target: HostingReminderTarget;
  } | null>(null);
  const reminderFocusContext = useRef({
    scope: reminderScope,
    panelOpen: !!panel,
    visible: false,
    canReadClans: reminders.canReadClans,
    canReadLazy: reminders.canReadLazy,
  });
  const channelRead = useRef<Promise<void> | null>(null);
  const channelsKnown = useRef(false);
  const lazySummaryRequested = useRef(false);
  const mounted = useRef(true);
  const added = useRef<Pick<RosterClan, "name" | "tag" | "pool"> | null>(null);
  const noticeTurn = useRef(0);
  const noticeSeason = useRef(props.seasonId);
  noticeSeason.current = props.seasonId;
  const [hostingNotice, setHostingNotice] = useState<string | null>(null);
  const notify = (text: string | null) => {
    const turn = ++noticeTurn.current;
    const host = added.current;
    if (text) added.current = null;
    const publish = (message: string | null) => {
      if (
        !mounted.current ||
        noticeTurn.current !== turn ||
        noticeSeason.current !== props.seasonId
      )
        return;
      setHostingNotice(message);
      props.onNotice?.(message);
    };
    if (
      !text ||
      host?.pool !== "lazy" ||
      !text.startsWith(`${host.name} added`) ||
      !reminders.canReadLazy
    ) {
      publish(text);
      return;
    }
    const withSchedule = (lazy: typeof reminders.lazy) =>
      publish(
        hasHostingLazySchedule(lazy) &&
          !lazy.season_error &&
          lazy.settings.enabled &&
          !lazy.clans.some((row) => row.tag === host.tag && row.own_reminders)
          ? text + " War reminders use the shared Lazy schedule."
          : text,
      );
    if (props.pool === "lazy" && reminders.lazy) {
      withSchedule(reminders.lazy);
    } else if (reminders.readLazyForNotice) {
      void reminders
        .readLazyForNotice()
        .then(withSchedule, () => publish(text));
    } else {
      publish(text);
    }
  };
  const previousNoticeScope = useRef(`${props.seasonId}:${props.pool}`);
  useEffect(() => {
    const scope = `${props.seasonId}:${props.pool}`;
    if (previousNoticeScope.current === scope) return;
    previousNoticeScope.current = scope;
    noticeTurn.current++;
    added.current = null;
    setHostingNotice(null);
    props.onNotice?.(null);
  }, [props.pool, props.seasonId, props.onNotice]);
  const visibleNotice =
    props.notice === undefined ? hostingNotice : props.notice;
  const loadChannels = useCallback(() => {
    if (channelsKnown.current) return Promise.resolve();
    if (channelRead.current) return channelRead.current;
    setChannelLoading(true);
    channelRead.current = api<{ channels: AnnouncementChannel[] }>(
      "/announcement-channels",
    )
      .then((value) => {
        if (!mounted.current) return;
        if (!Array.isArray(value.channels))
          throw new Error("Reminder channels unavailable");
        channelsKnown.current = true;
        setChannels(value.channels);
        setChannelError("");
      })
      .catch(() => {
        if (mounted.current) setChannelError("Reminder channels unavailable");
      })
      .finally(() => {
        channelRead.current = null;
        if (mounted.current) setChannelLoading(false);
      });
    return channelRead.current;
  }, []);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const writable = !!props.remindersWritable && !props.archived;
  const visibleReminders =
    reminders.visibility !== "hidden" && reminders.visibility !== "unknown";
  const showLazyChannelName =
    props.pool === "lazy" &&
    reminders.canReadLazy &&
    writable &&
    visibleReminders &&
    !!reminders.lazy &&
    !reminders.error;
  useEffect(() => {
    if (!showLazyChannelName || lazySummaryRequested.current) return;
    lazySummaryRequested.current = true;
    void loadChannels();
  }, [loadChannels, showLazyChannelName]);
  reminderFocusContext.current = {
    scope: reminderScope,
    panelOpen: !!panel,
    visible: visibleReminders,
    canReadClans: reminders.canReadClans,
    canReadLazy: reminders.canReadLazy,
  };
  const lines = new Map<string, HostingReminderLine>();
  if (visibleReminders && !reminders.loading && !reminders.error) {
    for (const clan of props.clans) {
      const line =
        props.pool === "main"
          ? reminders.overview &&
            reminders.familyClans &&
            reminders.canReadClans
            ? mainHostingReminderLine(
                clan,
                reminders.overview,
                reminders.familyClans,
                writable,
              )
            : null
          : reminders.lazy && reminders.canReadLazy
            ? lazyHostingReminderLine(
                clan,
                reminders.lazy,
                reminders.visibility,
                props.season?.cwl_month || null,
                reminders.canReadClans ? reminders.overview : null,
                writable,
                reminders.canReadClans ? reminders.familyClans : null,
              )
            : null;
      if (line && clan.pool === props.pool) lines.set(clan.tag, line);
    }
  }
  const sharedSummary =
    reminders.lazy &&
    sharedLazyReminderSummary(
      reminders.lazy,
      showLazyChannelName && !channelError
        ? channels.find(
            (item) => item.id === reminders.lazy?.settings.channel_id,
          )?.name
        : undefined,
    );
  const hasReminders =
    (visibleReminders || !!reminders.error) &&
    (props.pool === "main" ? reminders.canReadClans : reminders.canReadLazy);
  const openReminder = (
    clan: RosterClan,
    action: HostingReminderAction,
    trigger: HTMLElement,
  ) => {
    const overviewRow = reminders.overview?.clans.find(
      (row) => row.clan.tag === clan.tag,
    );
    const lazyOwnSchedule =
      reminders.lazy?.clans.find((row) => row.tag === clan.tag)
        ?.own_reminders ??
      (reminders.visibility === "future" && overviewRow?.settings.enabled);
    const lazyReview =
      props.pool === "lazy" && action === "review" && !lazyOwnSchedule;
    if (
      !writable ||
      (lazyReview ? !reminders.canReadLazy : !reminders.canReadClans)
    )
      return;
    const family = reminders.familyClans?.find((item) => item.tag === clan.tag);
    const reason =
      action === "review" && !lazyReview
        ? overviewRow?.health.label
        : undefined;
    const reviewChannelId =
      action === "review"
        ? lazyReview
          ? reminders.lazy?.settings.channel_id
          : overviewRow?.settings.channel_id
        : undefined;
    setReminderPanel({
      scope: reminderScope,
      target: {
        kind: "clan",
        mode: action,
        scope: lazyReview ? "lazy" : undefined,
        clan: {
          tag: clan.tag,
          name: clan.name,
          type: family?.type,
          revision: family?.revision,
        },
        missingFamily: !family,
        reason,
      },
      trigger,
      reviewChannelId,
    });
    if (action !== "review" || reviewChannelId) void loadChannels();
  };
  const focusReminder = (target: HostingReminderTarget) => {
    const node =
      target.kind === "shared"
        ? list.current?.parentElement?.querySelector<HTMLElement>(
            "[data-shared-reminders]",
          )
        : [
            ...(list.current?.querySelectorAll<HTMLElement>(
              "[data-reminder-clan]",
            ) || []),
          ].find((item) => item.dataset.reminderClan === target.clan.tag);
    const fallback =
      target.kind === "clan"
        ? [
            ...(list.current?.querySelectorAll<HTMLElement>("[data-clan]") ||
              []),
          ].find((item) => item.dataset.clan === target.clan.tag)
        : null;
    (node || fallback)?.focus({ preventScroll: true });
  };
  const [tag, setTag] = useState<string | null>(null);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const [moved, setMoved] = useState<{
    tag: string;
    name: string;
    pool: Pool;
  } | null>(null);
  const [highlight, setHighlight] = useState<string | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const addedHighlight = useRef(false);
  useEffect(() => {
    if (!reminderFocus) return;
    const hasAccess = () => {
      const current = reminderFocusContext.current;
      const needsLazy =
        reminderFocus.target.kind === "shared" ||
        reminderFocus.target.scope === "lazy";
      return (
        mounted.current &&
        current.scope === reminderFocus.scope &&
        current.visible &&
        (needsLazy ? current.canReadLazy : current.canReadClans)
      );
    };
    if (!hasAccess()) {
      setReminderFocus(null);
      return;
    }
    if (panel) {
      setReminderFocus(null);
      return;
    }
    if (reminders.loading) return;
    let secondFrame = 0;
    const firstFrame = requestAnimationFrame(() => {
      secondFrame = requestAnimationFrame(() => {
        if (hasAccess() && !reminderFocusContext.current.panelOpen)
          focusReminder(reminderFocus.target);
        setReminderFocus(null);
      });
    });
    return () => {
      cancelAnimationFrame(firstFrame);
      cancelAnimationFrame(secondFrame);
    };
  }, [
    reminderFocus,
    reminderScope,
    panel,
    reminders.loading,
    visibleReminders,
    reminders.canReadClans,
    reminders.canReadLazy,
  ]);
  const liveClan = props.clans.find(
    (item) => item.tag === tag && !item.archived && !item.awaiting,
  );
  const selectedClan = useRef<RosterClan | null>(null);
  const editorDirty = useRef(false);
  const savingClan = useRef<string | null>(null);
  const invalidatedSave = useRef<string | null>(null);
  const reportEditorDirty = useCallback(
    (dirty: boolean) => {
      editorDirty.current = dirty;
      props.onDirty(dirty);
    },
    [props.onDirty],
  );
  if (liveClan) {
    selectedClan.current = liveClan;
    invalidatedSave.current = null;
  } else if (tag && savingClan.current === tag) {
    invalidatedSave.current = tag;
  }
  const retainEditor =
    editorDirty.current ||
    savingClan.current === tag ||
    invalidatedSave.current === tag;
  const clan =
    liveClan ||
    (retainEditor && selectedClan.current?.tag === tag
      ? selectedClan.current
      : undefined);
  useEffect(() => {
    if (tag && !clan) {
      setTag(null);
      requestAnimationFrame(() =>
        requestAnimationFrame(() =>
          list.current?.focus({ preventScroll: true }),
        ),
      );
    }
  }, [tag, clan]);
  const visible = settingsClans(props.clans, props.pool);
  useEffect(() => {
    setTag(null);
    setReminderPanel(null);
  }, [props.pool, props.seasonId]);
  useEffect(() => {
    if (props.focusClanTag) setHighlight(props.focusClanTag);
  }, [props.focusClanTag, props.focusClanRequest]);
  useEffect(() => {
    if (!highlight) return;
    const reveal = () => {
      const row = Array.from(
        list.current?.querySelectorAll<HTMLButtonElement>("[data-clan]") || [],
      ).find((item) => item.dataset.clan === highlight);
      row?.scrollIntoView({
        block: addedHighlight.current ? "center" : "nearest",
        behavior: "auto",
      });
      row?.focus({ preventScroll: true });
      if (row) addedHighlight.current = false;
      if (row && highlight === props.focusClanTag) props.onFocusHandled?.();
    };
    if (!addedHighlight.current) {
      reveal();
      return;
    }
    // The native panel restores focus and consumes its history entry on close.
    // Reveal the new row after those close effects have completed.
    let secondFrame = 0;
    const firstFrame = requestAnimationFrame(() => {
      secondFrame = requestAnimationFrame(reveal);
    });
    return () => {
      cancelAnimationFrame(firstFrame);
      cancelAnimationFrame(secondFrame);
    };
  }, [highlight, props.pool, props.focusClanRequest]);
  useLayoutEffect(() => {
    props.onEditorOpenChange?.(!!clan);
    return () => props.onEditorOpenChange?.(false);
  }, [!!clan, props.onEditorOpenChange]);
  const close = () => {
    if (liveClan && !props.archived && !props.onLeave(() => setTag(null)))
      return false;
    setTag(null);
    return true;
  };
  return (
    <section className="roster-ui clan-settings" aria-label="Hosting clans">
      {props.onHostingChanged && props.onHostingBusy && !props.archived && (
        <HostingClanControls
          toolbarScope={props.toolbarScope}
          toolbarActions={props.toolbarActions}
          clans={props.clans}
          seasonId={props.seasonId}
          attempts={props.hostingAttempts}
          pool={props.pool}
          onDirty={props.onDirty}
          onLeave={props.onLeave}
          eligibilityUnavailable={props.eligibilityUnavailable}
          onChanged={props.onHostingChanged}
          onBusy={props.onHostingBusy}
          onFamily={props.onFamily}
          onNotice={notify}
          onAdded={(host) => {
            added.current = { name: host.name, tag: host.tag, pool: host.pool };
            void reminders.refresh();
            addedHighlight.current = true;
            if (host.pool) props.onPoolChange(host.pool);
            setHighlight(host.tag);
          }}
          disabled={props.busy || !!clan || !!panel}
        />
      )}
      {(!props.onHostingChanged || !props.onHostingBusy || props.archived) && (
        <ListToolbar
          className="hosting-list-toolbar"
          scope={props.toolbarScope}
          actions={props.toolbarActions}
        />
      )}
      {hasReminders && (
        <div
          className="hosting-reminder-summary"
          data-shared-reminders={props.pool === "lazy" || undefined}
          tabIndex={-1}
        >
          {reminders.error ? (
            <LoadError
              message="Reminder status unavailable"
              busy={reminders.loading}
              onRetry={() => void reminders.retry()}
            />
          ) : reminders.loading ? (
            <span role="status">Loading reminder status…</span>
          ) : props.pool === "main" ? (
            <>
              <strong>War reminders</strong>
              <span>{mainHostingReminderSummary([...lines.values()])}</span>
            </>
          ) : sharedSummary ? (
            <>
              <strong>{sharedSummary.label}</strong>
              <span>{sharedSummary.detail}</span>
              {writable && (
                <button
                  type="button"
                  className="hosting-reminder-action"
                  onClick={(event) => {
                    setReminderPanel({
                      scope: reminderScope,
                      target: {
                        kind: "shared",
                        clanCount: reminders.lazy!.clans.filter(
                          (item) => !item.own_reminders,
                        ).length,
                        ownClanNames: reminders
                          .lazy!.clans.filter((item) => item.own_reminders)
                          .map((item) => item.name),
                      },
                      trigger: event.currentTarget,
                    });
                    void loadChannels();
                  }}
                >
                  Edit shared
                </button>
              )}
            </>
          ) : null}
        </div>
      )}
      {moved && (
        <div role="status" className="clan-settings-moved">
          {moved.name} moved to {moved.pool === "main" ? "Main" : "Lazy"} CWL ·{" "}
          <Button
            onClick={() => {
              props.onPoolChange(moved.pool);
              setHighlight(moved.tag);
              setMoved(null);
            }}
            disabled={props.busy}
          >
            View
          </Button>
          <Button aria-label="Dismiss message" onClick={() => setMoved(null)}>
            ×
          </Button>
        </div>
      )}
      {visibleNotice && (
        <p
          className={`notice success clan-settings-notice${highlight ? " is-highlighted" : ""}`}
          role="status"
        >
          {visibleNotice}
        </p>
      )}
      <div
        ref={list}
        className="clan-settings-list"
        tabIndex={-1}
        aria-label="Hosting clans list"
      >
        {props.archived && (
          <p className="clan-settings-archived">
            Archived season · settings are read-only.
          </p>
        )}
        {[null, props.pool].map((group) => {
          const rows = visible.filter((item) => item.pool === group);
          return rows.length ? (
            <div key={group || "unset"} className="clan-settings-group">
              {!group && <h3>Needs a pool</h3>}
              {rows.map((item) => {
                const reminder = lines.get(item.tag);
                const action = reminder?.action;
                const ReminderIcon = reminderIcons[reminder?.icon ?? "bell"];
                return (
                  <div className="hosting-clan-card" key={item.tag}>
                    <Button
                      data-clan={item.tag}
                      className={`roster-clan-chip clan-settings-row is-${capacityState(item.assigned_count, item.capacity, item.assigned_filler_count || 0)}${highlight === item.tag ? " is-selected" : ""}`}
                      disabled={props.busy}
                      onClick={(event) => {
                        notify(null);
                        setTrigger(event.currentTarget);
                        setTag(item.tag);
                        setHighlight(null);
                        setMoved(null);
                      }}
                    >
                      <span className="roster-clan-chip-content">
                        <span className="roster-clan-chip-top">
                          <strong>
                            <bdi>{item.name}</bdi>
                          </strong>
                          <span className="roster-clan-chip-count">
                            {item.assigned_count} / {item.capacity ?? "—"}
                            {rosterCapacity(
                              item.assigned_count,
                              item.assigned_filler_count || 0,
                              item.capacity,
                            ).fillerLabel && (
                              <small>
                                {" "}
                                ·{" "}
                                {
                                  rosterCapacity(
                                    item.assigned_count,
                                    item.assigned_filler_count || 0,
                                    item.capacity,
                                  ).fillerLabel
                                }
                              </small>
                            )}
                            {item.capacity &&
                              rosterCapacity(
                                item.assigned_count,
                                item.assigned_filler_count || 0,
                                item.capacity,
                              ).over && (
                                <span className="clan-settings-over">
                                  {" "}
                                  · +
                                  {
                                    rosterCapacity(
                                      item.assigned_count,
                                      item.assigned_filler_count || 0,
                                      item.capacity,
                                    ).regularOverflow
                                  }{" "}
                                  over
                                </span>
                              )}
                          </span>
                        </span>
                        <span className="clan-settings-description">
                          {item.pool && item.capacity
                            ? `${item.capacity}v${item.capacity} · ${comparisonWeightRange(item) || "Any weight"} · ${item.cwl_league || "League unavailable"}`
                            : "Not set up"}
                        </span>
                        {item.capacity && (
                          <ProgressBar
                            decorative
                            value={item.assigned_count}
                            max={item.capacity}
                            label={`${item.name} assigned accounts`}
                          />
                        )}
                      </span>
                    </Button>
                    {reminder && (
                      <div
                        className={`hosting-reminder-line is-${reminder.tone}`}
                        data-reminder-clan={item.tag}
                        tabIndex={-1}
                        role="group"
                        aria-label={`${item.name} reminders`}
                      >
                        <ReminderIcon size={16} aria-hidden="true" />
                        <span className="hosting-reminder-copy">
                          <strong>{reminder.label}</strong>
                          {reminder.detail && <span>{reminder.detail}</span>}
                        </span>
                        {action && (
                          <button
                            type="button"
                            className="hosting-reminder-action"
                            disabled={props.busy}
                            aria-label={`${reminderActions[action]} ${item.name}`}
                            onClick={(event) =>
                              openReminder(item, action, event.currentTarget)
                            }
                          >
                            {reminderActions[action]}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : null;
        })}
        {!visible.length && <p>No hosting clans in this pool.</p>}
      </div>
      {panel && panel.scope === reminderScope && (
        <>
          <HostingReminderPanel
            key={`${props.seasonId}:${panel.target.kind}:${panel.target.kind === "clan" ? `${panel.target.clan.tag}:${panel.target.mode}` : "shared"}`}
            target={
              panel.target.kind === "clan" && panel.reviewChannelId
                ? {
                    ...panel.target,
                    channelName: channels.find(
                      (channel) => channel.id === panel.reviewChannelId,
                    )?.name,
                  }
                : panel.target
            }
            channels={channels}
            channelsComplete={channelsKnown.current}
            channelsLoading={channelLoading}
            channelsError={channelError}
            onRetryChannels={() => void loadChannels()}
            onDirty={props.onDirty}
            onBusy={props.onHostingBusy}
            onUpdated={() => void reminders.refresh()}
            trigger={panel.trigger}
            writable={writable}
            onClose={() => {
              if (!panel.trigger.isConnected)
                setReminderFocus({ scope: panel.scope, target: panel.target });
              setReminderPanel(null);
            }}
            onSetupProgress={() => void reminders.refresh()}
            onSaved={(message) => {
              const target = panel.target;
              setReminderPanel(null);
              notify(message);
              setReminderFocus({ scope: panel.scope, target });
              void reminders.refresh();
            }}
          />
        </>
      )}
      {clan && (
        <ClanSettingsEditor
          key={clan.tag}
          onArchiveChanged={
            props.onHostingChanged
              ? async () => {
                  await props.onHostingChanged!();
                  notify(`${clan.name} archived.`);
                  setTag(null);
                  requestAnimationFrame(() =>
                    requestAnimationFrame(() =>
                      list.current?.focus({ preventScroll: true }),
                    ),
                  );
                }
              : undefined
          }
          onArchiveStart={() => notify(null)}
          onArchiveBusy={props.onHostingBusy}
          clan={clan}
          clans={props.clans}
          accounts={props.accounts || []}
          busy={props.busy}
          saving={props.saving}
          archived={props.archived}
          clanUnavailable={!liveClan}
          trigger={trigger}
          onClose={close}
          onDirty={reportEditorDirty}
          onSave={async (rules) => {
            savingClan.current = clan.tag;
            try {
              const saved = await props.onSave(clan, rules);
              if (saved) {
                setTag(null);
                invalidatedSave.current = null;
                if (clan.pool !== rules.pool)
                  setMoved({
                    tag: clan.tag,
                    name: clan.name,
                    pool: rules.pool,
                  });
              }
              return saved;
            } finally {
              savingClan.current = null;
            }
          }}
        />
      )}
    </section>
  );
}

export function ClanSettingsEditor({
  onArchiveChanged,
  onArchiveStart,
  onArchiveBusy,
  clan,
  clans = [],
  accounts = [],
  busy,
  saving,
  archived,
  clanUnavailable = false,
  trigger,
  onClose,
  onDirty,
  onSave,
}: {
  onArchiveChanged?: () => Promise<void>;
  onArchiveStart?: () => void;
  onArchiveBusy?: (busy: boolean) => void;
  clan: RosterClan;
  clans?: RosterClan[];
  accounts?: RosterAccount[];
  busy: boolean;
  saving?: boolean;
  archived: boolean;
  clanUnavailable?: boolean;
  trigger: HTMLElement | null;
  onClose: () => boolean;
  onDirty: (dirty: boolean) => void;
  onSave: (rules: ClanRules) => Promise<boolean>;
}) {
  const savingNow = saving ?? false;
  const values = () => clanRulesDraft(clan);
  const [base, setBase] = useState(values);
  const [draft, setDraft] = useState(values);
  const [error, setError] = useState("");
  const errorFocus = useRef<HTMLParagraphElement>(null);
  const submitting = useRef(false);
  const changed = JSON.stringify(base) !== JSON.stringify(draft);
  const stale = JSON.stringify(base) !== JSON.stringify(values());
  const settingsConflict = stale && changed;
  useEffect(() => {
    if (error || clanUnavailable || settingsConflict)
      errorFocus.current?.focus();
  }, [error, clanUnavailable, settingsConflict]);
  const latest = (focusTitle = false) => {
    setBase(values());
    setDraft(values());
    setError("");
    if (focusTitle) {
      const title = errorFocus.current
        ?.closest("dialog")
        ?.querySelector<HTMLElement>(".action-panel-heading h2");
      if (title) {
        title.tabIndex = -1;
        title.focus();
      }
    }
  };
  useEffect(() => {
    if (!changed && stale) latest();
  }, [clan, changed, stale]);
  useEffect(() => {
    onDirty(changed);
    return () => onDirty(false);
  }, [changed, onDirty]);
  const min = settingsWeight(draft.min),
    max = settingsWeight(draft.max);
  const { invalid } = validateClanRules(draft);
  const poolError = draft.pool
    ? poolChangeReason(clan, draft.pool as Pool)
    : "";
  const rangeChanged = draft.min !== base.min || draft.max !== base.max;
  const oldOutside = rangeImpact(
    accounts,
    clan.tag,
    settingsWeight(base.min).value,
    settingsWeight(base.max).value,
  );
  const newOutside = rangeImpact(accounts, clan.tag, min.value, max.value);
  const impact =
    rangeChanged && !invalid
      ? newOutside.filter(
          (account) => !oldOutside.some((old) => old.tag === account.tag),
        )
      : [];
  const inside =
    rangeChanged && !invalid
      ? oldOutside.filter(
          (account) => !newOutside.some((next) => next.tag === account.tag),
        )
      : [];
  const capacity = draft.capacity ? Number(draft.capacity) : null;
  const count = (
    <p className="clan-settings-count">
      {clan.assigned_count} assigned
      {rosterCapacity(
        clan.assigned_count,
        clan.assigned_filler_count || 0,
        capacity,
      ).fillerLabel &&
        ` · ${rosterCapacity(clan.assigned_count, clan.assigned_filler_count || 0, capacity).fillerLabel}`}
      {capacity && (
        <>
          {" "}
          · {capacity}v{capacity}
          {rosterCapacity(
            clan.assigned_count,
            clan.assigned_filler_count || 0,
            capacity,
          ).over && (
            <span className="clan-settings-over">
              {" "}
              · +
              {
                rosterCapacity(
                  clan.assigned_count,
                  clan.assigned_filler_count || 0,
                  capacity,
                ).regularOverflow
              }{" "}
              over
            </span>
          )}
        </>
      )}
    </p>
  );
  const submit = async () => {
    if (
      busy ||
      submitting.current ||
      archived ||
      clanUnavailable ||
      stale ||
      !changed ||
      !draft.pool ||
      !draft.capacity ||
      invalid ||
      poolError
    )
      return;
    try {
      submitting.current = true;
      setError("");
      if (
        await onSave({
          pool: draft.pool as Pool,
          capacity: Number(draft.capacity),
          min_weight: min.value,
          max_weight: max.value,
        })
      )
        setBase(draft);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 409
          ? "Another person changed the roster. Check your settings and save again."
          : err instanceof Error
            ? err.message
            : "Settings could not be saved.",
      );
    } finally {
      submitting.current = false;
    }
  };
  return (
    <ActionPanel
      title={`${clan.name} · ${clan.tag}`}
      trigger={trigger}
      onClose={onClose}
      busy={busy}
      ariaBusy={savingNow}
      className="roster-ui clan-settings-panel"
      footer={
        !archived &&
        !clanUnavailable && (
          <Button
            variant="primary"
            icon={savingNow ? undefined : Check}
            disabled={
              busy ||
              stale ||
              !changed ||
              !draft.pool ||
              !draft.capacity ||
              invalid ||
              !!poolError
            }
            onClick={() => void submit()}
          >
            {savingNow ? (
              <RosterSavingStatus label={clan.name} />
            ) : clan.pool && clan.capacity ? (
              "Save settings"
            ) : (
              "Set up clan"
            )}
          </Button>
        )
      }
    >
      {archived || clanUnavailable ? (
        <>
          <p
            className="clan-settings-archived"
            role={clanUnavailable ? "alert" : undefined}
            tabIndex={-1}
            ref={errorFocus}
          >
            {clanUnavailable
              ? "This clan was archived or removed by another person. Settings are read-only."
              : "Archived season · settings are read-only."}
          </p>
          <dl>
            <dt>Pool</dt>
            <dd>
              {clan.pool
                ? `${clan.pool === "main" ? "Main" : "Lazy"} CWL`
                : "Not set up"}
            </dd>
            <dt>Clan size</dt>
            <dd>
              {clan.capacity
                ? `${clan.capacity}v${clan.capacity}`
                : "Not set up"}
            </dd>
            <dt>Range</dt>
            <dd>{comparisonWeightRange(clan) || "Any weight"}</dd>
          </dl>
        </>
      ) : (
        <>
          <p className="clan-settings-description">
            Auto-place uses these settings. Existing assignments do not change.
          </p>
          <ClanRulesFields
            clan={clan}
            clans={clans}
            draft={draft}
            onChange={setDraft}
            busy={busy}
            saving={saving === undefined ? undefined : false}
          />
          {count}
          {(impact.length > 0 || inside.length > 0) && (
            <details className="clan-settings-impact">
              <summary>
                {impact.length > 0 &&
                  `${impact.length} more assigned ${impact.length === 1 ? "player" : "players"} would be outside the range`}
                {impact.length > 0 && inside.length > 0 && " · "}
                {inside.length > 0 && `${inside.length} would move inside`}
              </summary>
              <ul>
                {impact.map((account) => (
                  <li key={account.tag}>
                    {account.player_name} ·{" "}
                    {compactRosterWeight(account.effective_weight)} · Would move
                    outside
                  </li>
                ))}
                {inside.map((account) => (
                  <li key={account.tag}>
                    {account.player_name} ·{" "}
                    {compactRosterWeight(account.effective_weight)} · Would move
                    inside
                  </li>
                ))}
              </ul>
            </details>
          )}
          {poolError && (
            <p className="notice error" role="alert">
              {poolError}
            </p>
          )}
          {error && !settingsConflict && (
            <p
              className="notice error"
              role="alert"
              tabIndex={-1}
              ref={errorFocus}
            >
              {error}
            </p>
          )}
          {settingsConflict && (
            <p
              className="notice error"
              role="alert"
              tabIndex={-1}
              ref={errorFocus}
            >
              Hosting clans changed elsewhere. Select Use latest settings to
              replace your edits.{" "}
              <Button disabled={busy} onClick={() => latest(true)}>
                Use latest settings
              </Button>
            </p>
          )}
        </>
      )}
      {!archived && !clanUnavailable && onArchiveChanged && onArchiveBusy && (
        <ArchiveHostingClan
          clan={clan}
          disabled={busy || changed}
          disabledReason={
            changed
              ? "Save or discard your clan settings before archiving."
              : ""
          }
          onChanged={onArchiveChanged}
          onStart={onArchiveStart}
          onBusy={onArchiveBusy}
        />
      )}
    </ActionPanel>
  );
}
