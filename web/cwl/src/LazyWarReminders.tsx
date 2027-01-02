import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { api, ApiError } from "./api";
import type { AnnouncementChannel } from "./announcements";
import CwlPageHeader from "./CwlPageHeader";
import HelpButton from "./HelpButton";
import RefreshControl from "./RefreshControl";
import ConfirmDialog from "./ConfirmDialog";
import LoadError from "./LoadError";
import ScheduleEditor from "./warReminders/ScheduleEditor";
import TestPanel from "./warReminders/TestPanel";
import DeliveryHistory, {
  historySummary,
} from "./warReminders/DeliveryHistory";
import type { ReminderData, ReminderSettings } from "./warReminders/types";
import "./WarReminders.css";
import "./clanManagement/ReminderOverview.css";
import "./ClanManagement.css";
import "./LazyWarReminders.css";

import type {
  LazyReminderClan,
  LazyReminderData,
  LazyReminderSettings,
} from "./lazyWarReminders";
export type {
  LazyReminderClan,
  LazyReminderData,
  LazyReminderSettings,
} from "./lazyWarReminders";
import LazyReminderClans from "./LazyReminderClans";
import {
  lazyReminderBase as base,
  readLazyReminderSettings,
  saveLazyReminderSettings,
  lazyEditorSettings as editorSettings,
  lazySavedSettings as savedSettings,
} from "./warReminders/lazyReminderSettings";
function preserveClanOrder(
  previous: LazyReminderClan[],
  next: LazyReminderClan[],
) {
  const positions = new Map(previous.map((clan, index) => [clan.tag, index]));
  return [...next].sort(
    (a, b) =>
      (positions.get(a.tag) ?? previous.length) -
      (positions.get(b.tag) ?? previous.length),
  );
}
export default function LazyWarReminders({
  disabled = false,
  onDirty,
  onOpenClan,
}: {
  disabled?: boolean;
  onDirty?: (dirty: boolean) => void;
  onOpenClan?: (tag: string) => void;
}) {
  const [data, setData] = useState<LazyReminderData | null>(null);
  const [draft, setDraft] = useState<ReminderSettings | null>(null);
  const [channels, setChannels] = useState<AnnouncementChannel[]>([]);
  const [channelError, setChannelError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [switchBusy, setSwitchBusy] = useState(false);
  const [switchError, setSwitchError] = useState("");
  const [error, setError] = useState("");
  const [listError, setListError] = useState("");
  const [accessLost, setAccessLost] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [confirmRefresh, setConfirmRefresh] = useState(false);
  const [testOpen, setTestOpen] = useState(false);
  const [testBusy, setTestBusy] = useState(false);
  const [sampleClan, setSampleClan] = useState("");
  const [settingsChanged, setSettingsChanged] = useState(false);
  const settingsChangedId = useId();
  const container = useRef<HTMLElement>(null);
  const clanFocus = useRef<{ element: HTMLElement; tag: string } | null>(null);
  const captureClanFocus = useCallback(() => {
    const element = document.activeElement;
    const row =
      element instanceof HTMLElement
        ? element.closest<HTMLElement>("[data-lazy-clan]")
        : null;
    clanFocus.current =
      element instanceof HTMLElement && row && container.current?.contains(row)
        ? { element, tag: row.dataset.lazyClan || "" }
        : null;
  }, []);
  useLayoutEffect(() => {
    const previous = clanFocus.current;
    clanFocus.current = null;
    if (
      previous &&
      previous.element.isConnected &&
      previous.element.closest<HTMLElement>("[data-lazy-clan]")?.dataset
        .lazyClan === previous.tag &&
      document.activeElement === document.body
    ) {
      previous.element.focus({ preventScroll: true });
    }
  }, [data]);
  const generation = useRef(0);
  const writing = useRef(false);
  const mounted = useRef(true);
  const pendingRead = useRef<number | null>(null);
  const dirty =
    !!data &&
    !!draft &&
    (Object.keys(data.settings) as (keyof LazyReminderSettings)[]).some(
      (key) =>
        key !== "enabled" &&
        JSON.stringify(draft[key]) !== JSON.stringify(data.settings[key]),
    );
  const currentForm = useRef({ dirty, revision: data?.revision });
  currentForm.current = { dirty, revision: data?.revision };

  const accept = useCallback(
    (result: LazyReminderData, replaceDraft: boolean) => {
      captureClanFocus();
      setData((old) => ({
        ...result,
        clans:
          result.season_error && old
            ? old.clans
            : preserveClanOrder(old?.clans || [], result.clans),
        season: result.season_error && old ? old.season : result.season,
      }));
      if (replaceDraft) {
        setDraft(editorSettings(result.settings));
        setSettingsChanged(false);
      }
      setListError(result.season_error || "");
      setUpdatedAt(Date.now());
      setSampleClan((current) =>
        result.clans.some((row) => row.tag === current)
          ? current
          : result.clans.find((row) => !row.own_reminders)?.tag ||
            result.clans[0]?.tag ||
            "",
      );
    },
    [captureClanFocus],
  );

  const denied = useCallback((cause: unknown) => {
    if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
      ++generation.current;
      setLoading(false);
      setData(null);
      setDraft(null);
      setSampleClan("");
      setChannels([]);
      setAccessLost(true);
      setSettingsChanged(false);
      return true;
    }
    return false;
  }, []);

  const load = useCallback(
    async (replaceDraft: boolean) => {
      if (writing.current || (pendingRead.current !== null && !replaceDraft))
        return;
      const turn = ++generation.current;
      pendingRead.current = turn;
      if (replaceDraft) setLoading(true);
      try {
        const result = await readLazyReminderSettings();
        if (!mounted.current || turn !== generation.current || writing.current)
          return;
        if (replaceDraft || !currentForm.current.dirty) {
          accept(result, true);
          setError("");
        } else {
          captureClanFocus();
          setSettingsChanged(result.revision !== currentForm.current.revision);
          setData((old) => {
            if (!old) return old;
            return {
              ...old,
              clans: result.season_error
                ? old.clans
                : preserveClanOrder(old.clans, result.clans),
              season: result.season_error ? old.season : result.season,
              history: result.history,
            };
          });
          setListError(result.season_error || "");
          setUpdatedAt(Date.now());
          setSampleClan((current) =>
            result.clans.some((row) => row.tag === current)
              ? current
              : result.clans.find((row) => !row.own_reminders)?.tag ||
                result.clans[0]?.tag ||
                "",
          );
        }
      } catch (cause) {
        if (!mounted.current || turn !== generation.current) return;
        denied(cause);
        const message =
          cause instanceof Error
            ? cause.message
            : "Could not load Lazy war reminders.";
        if (replaceDraft) setError(message);
        else setListError(message);
      } finally {
        if (pendingRead.current === turn) pendingRead.current = null;
        if (mounted.current && turn === generation.current) setLoading(false);
      }
    },
    [accept, denied, captureClanFocus],
  );

  const loadChannels = useCallback(async () => {
    try {
      const result = await api<{ channels: AnnouncementChannel[] }>(
        "/announcement-channels",
      );
      if (mounted.current) {
        setChannels(result.channels);
        setChannelError("");
      }
    } catch (cause) {
      if (mounted.current) {
        denied(cause);
        setChannelError("Channel names could not be loaded.");
      }
    }
  }, [denied]);

  useEffect(() => {
    mounted.current = true;
    void load(true);
    void loadChannels();
    return () => {
      mounted.current = false;
      ++generation.current;
    };
  }, [load, loadChannels]);
  useEffect(() => {
    onDirty?.(dirty || busy || testBusy || switchBusy);
    return () => onDirty?.(false);
  }, [dirty, busy, testBusy, switchBusy, onDirty]);
  useEffect(() => {
    if (paused || accessLost) return;
    const timer = setInterval(() => {
      if (!document.hidden) void load(false);
    }, 30000);
    return () => clearInterval(timer);
  }, [paused, accessLost, load]);

  async function save(nextEnabled?: boolean) {
    if (
      !data ||
      !draft ||
      writing.current ||
      disabled ||
      accessLost ||
      settingsChanged ||
      (nextEnabled === undefined && !dirty)
    )
      return;
    writing.current = true;
    pendingRead.current = null;
    ++generation.current;
    const toggle = nextEnabled !== undefined;
    if (toggle) {
      setSwitchBusy(true);
      setDraft({ ...draft, enabled: nextEnabled });
    } else setBusy(true);
    setError("");
    setSwitchError("");
    try {
      const result = await saveLazyReminderSettings(
        toggle
          ? { ...data.settings, enabled: nextEnabled }
          : { ...savedSettings(draft), enabled: data.settings.enabled },
        data.revision,
      );
      if (!mounted.current) return;
      accept(result, !toggle);
      if (toggle)
        setDraft((current) =>
          current ? { ...current, enabled: result.settings.enabled } : current,
        );
    } catch (cause) {
      if (!mounted.current) return;
      const lost = denied(cause);
      if (toggle && !lost)
        setDraft((current) =>
          current ? { ...current, enabled: data.settings.enabled } : current,
        );
      const message =
        cause instanceof Error ? cause.message : "Could not save reminders.";
      if (toggle && !(cause instanceof ApiError && cause.status === 409))
        setSwitchError(message);
      else setError(message);
    } finally {
      writing.current = false;
      if (mounted.current) {
        setBusy(false);
        setSwitchBusy(false);
      }
    }
  }
  function refresh() {
    if (dirty) setConfirmRefresh(true);
    else void load(true);
  }
  const attentionCount =
    data?.clans.filter((clan) => clan.health === "attention").length || 0;
  function showFirstProblem() {
    const row = container.current?.querySelector<HTMLElement>(
      ".lazy-reminder-row.is-problem",
    );
    row?.scrollIntoView({ block: "center" });
    row?.focus({ preventScroll: true });
  }
  const locked =
    disabled || accessLost || busy || switchBusy || testBusy || loading;
  const historyData: ReminderData | null = data
    ? {
        settings: editorSettings(data.settings),
        revision: data.revision,
        history: data.history,
      }
    : null;
  return (
    <section ref={container} className="lazy-war-reminders clan-management">
      <CwlPageHeader
        title={<h1>Lazy war reminders</h1>}
        description="One schedule for every Lazy CWL clan this season."
        help={
          <HelpButton title="About this page">
            <p>Times count back from the end of each CWL battle day.</p>
            <p>
              A Lazy clan with its own War reminders on is skipped so nobody is
              pinged twice.
            </p>
            <p>A status check does not prove a delivery.</p>
          </HelpButton>
        }
      >
        <RefreshControl
          updatedAt={updatedAt}
          busy={loading}
          onRefresh={refresh}
          disabled={busy || switchBusy || testBusy}
          intervalSeconds={30}
          paused={paused}
          onPauseChange={setPaused}
        />
      </CwlPageHeader>
      {attentionCount > 0 && (
        <button
          type="button"
          className="lazy-attention-link"
          onClick={showFirstProblem}
        >
          {attentionCount === 1
            ? "1 clan needs attention"
            : `${attentionCount} clans need attention`}
        </button>
      )}
      {error && (
        <p className="notice error" role="status">
          {error}{" "}
          <button disabled={locked} onClick={refresh}>
            Refresh
          </button>
        </p>
      )}
      {disabled && (
        <p className="notice">
          Read only. You need permission to change reminders or send tests.
        </p>
      )}
      <LoadError
        message={channelError}
        retryContext="reminder channels"
        onRetry={() => void loadChannels()}
        disabled={locked}
      />
      {data && draft && (
        <>
          <section
            className="war-reminders"
            aria-label="Lazy reminder schedule"
          >
            <h2>Schedule</h2>
            {settingsChanged && (
              <p className="notice" role="status" id={settingsChangedId}>
                Settings changed by other staff.{" "}
                <button disabled={locked} onClick={() => void load(true)}>
                  Load latest
                </button>
              </p>
            )}
            <ScheduleEditor
              settings={draft}
              channels={channels}
              disabled={locked}
              hideAudience
              channelHelp={
                <details className="lazy-channel-help">
                  <summary>Check channel permissions</summary>
                  <p>
                    In Discord, check WU Wizard's permissions to view and send
                    messages in the selected channel.
                  </p>
                </details>
              }
              hasChannel={!!data.settings.channel_id}
              switchBusy={switchBusy}
              switchDisabled={settingsChanged}
              switchDescribedBy={
                settingsChanged ? settingsChangedId : undefined
              }
              switchError={switchError}
              onToggle={(next) => void save(next)}
              onChange={(patch) =>
                setDraft((old) => (old ? { ...old, ...patch } : old))
              }
            />
            <div className="clan-actions">
              <small role="status">
                {busy
                  ? "Saving reminders…"
                  : dirty
                    ? "Unsaved reminder changes"
                    : "Reminder settings saved"}
              </small>
              <button
                className={dirty ? "primary" : undefined}
                disabled={
                  disabled || accessLost || loading || switchBusy || testBusy
                }
                aria-disabled={busy || !dirty || settingsChanged}
                onClick={() => void save()}
              >
                Save reminders
              </button>
            </div>
          </section>
        </>
      )}
      <LazyReminderClans
        data={data}
        loading={loading}
        listError={listError}
        locked={locked}
        onRetry={() => void load(false)}
        onOpenClan={onOpenClan}
      />
      {data && draft && historyData && (
        <details
          className="war-disclosure"
          onToggle={(event) => setTestOpen(event.currentTarget.open)}
        >
          <summary
            aria-disabled={testBusy}
            onClick={(event) => {
              if (testBusy) event.preventDefault();
            }}
          >
            {historySummary(historyData)}
            {testBusy ? " · Sending…" : ""}
          </summary>
          <DeliveryHistory data={historyData} />
          <label className="lazy-sample-clan">
            Sample clan
            <select
              value={sampleClan}
              disabled={locked || !data.clans.length}
              onChange={(event) => setSampleClan(event.target.value)}
            >
              {!data.clans.length && (
                <option value="">No Lazy clans available</option>
              )}
              {data.clans.map((clan) => (
                <option key={clan.tag} value={clan.tag}>
                  {clan.name}
                </option>
              ))}
            </select>
          </label>
          <TestPanel
            base={base}
            clanTag={sampleClan}
            settings={draft}
            channelName={
              channels.find((channel) => channel.id === draft.channel_id)
                ?.name || ""
            }
            active={testOpen && !!sampleClan}
            disabled={
              disabled ||
              accessLost ||
              busy ||
              switchBusy ||
              loading ||
              !sampleClan
            }
            onBusy={setTestBusy}
            onDelivered={() => load(false)}
          />
        </details>
      )}
      {confirmRefresh && (
        <ConfirmDialog
          text="Discard unsaved war reminder changes?"
          confirmLabel="Discard"
          onCancel={() => setConfirmRefresh(false)}
          onConfirm={() => {
            setConfirmRefresh(false);
            void load(true);
          }}
        />
      )}
    </section>
  );
}
