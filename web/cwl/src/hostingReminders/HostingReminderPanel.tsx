import { useEffect, useId, useRef, useState } from "react";
import ActionPanel from "../ActionPanel";
import LoadError from "../LoadError";
import ConfirmDialog from "../ConfirmDialog";
import { api, ApiError } from "../api";
import { managementPaths } from "../managementLinks";
import { useDashboardPermission } from "../DashboardPermissions";
import type { AnnouncementChannel } from "../announcements";
import ScheduleEditor from "../warReminders/ScheduleEditor";
import type { ReminderData, ReminderSettings } from "../warReminders/types";
import {
  readLazyReminderSettings,
  saveLazyReminderSettings,
  lazyEditorSettings,
  lazySavedSettings,
} from "../warReminders/lazyReminderSettings";
import {
  HostingSetupFailure,
  HostingReminderSettingsConflict,
  hasSavedReminderSettings,
  HostingClanTypeConflict,
  RemovedHostingClan,
  reminderPath,
  saveHostingSetup,
  type SetupClan,
  type SetupProgress,
} from "./hostingReminderSetup";
import "./HostingReminderPanel.css";
import "../WarReminders.css";

export type HostingReminderTarget =
  | {
      kind: "clan";
      mode: "setup" | "edit" | "channel" | "review";
      clan: { tag: string; name: string; type?: string; revision?: string };
      missingFamily?: boolean;
      reason?: string;
      channelName?: string;
      scope?: "lazy";
    }
  | { kind: "shared"; clanCount: number; ownClanNames: string[] };
type Props = {
  target: HostingReminderTarget;
  channels: AnnouncementChannel[];
  channelsComplete?: boolean;
  channelsLoading?: boolean;
  channelsError?: string;
  onRetryChannels?: () => void;
  trigger: HTMLElement | null;
  writable: boolean;
  onClose: () => void;
  onSaved: (message: string) => void;
  onSetupProgress?: (tag: string) => void;
  onUpdated?: () => void;
  onDirty?: (dirty: boolean) => void;
  onBusy?: (busy: boolean) => void;
};
const defaults: ReminderSettings = {
  enabled: true,
  channel_id: "",
  war_started: true,
  minutes: [720, 480, 60],
  audience: "remaining",
};
export default function HostingReminderPanel({
  target,
  channels,
  channelsComplete = false,
  channelsLoading = false,
  channelsError = "",
  onRetryChannels,
  trigger,
  writable,
  onClose,
  onSaved,
  onSetupProgress,
  onUpdated,
  onDirty,
  onBusy,
}: Props) {
  const shared = target.kind === "shared";
  const lazyReview =
    target.kind === "clan" &&
    target.mode === "review" &&
    target.scope === "lazy";
  const allowed = useDashboardPermission(
    shared || lazyReview ? "cwl_reminders" : "clans",
  );
  const setup = target.kind === "clan" && target.mode === "setup";
  const review = target.kind === "clan" && target.mode === "review";
  const channelAlertId = useId();
  const [draft, setDraft] = useState<ReminderSettings>(defaults);
  const [saved, setSaved] = useState<ReminderData | null>(null);
  const [loading, setLoading] = useState(
    !review && (!setup || !target.missingFamily),
  );
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const [typeConflict, setTypeConflict] = useState(false);
  const [latestSettings, setLatestSettings] = useState<ReminderData | null>(
    null,
  );
  const [switchFailed, setSwitchFailed] = useState(false);
  const [conflictPending, setConflictPending] = useState(false);
  const [removed, setRemoved] = useState(false);
  const [accessLost, setAccessLost] = useState(false);
  const [discard, setDiscard] = useState(false);
  const [type, setType] = useState(
    target.kind === "clan" ? target.clan.type || "" : "",
  );
  const [, renderProgress] = useState(0);
  const errorElement = useRef<HTMLDivElement>(null);
  const scheduleElement = useRef<HTMLDivElement>(null);
  const pendingFocus = useRef<HTMLElement | null>(null);
  const focusSchedule = useRef(false);
  useEffect(() => {
    if (busy) return;
    if (focusSchedule.current) {
      focusSchedule.current = false;
      scheduleElement.current
        ?.querySelector<HTMLElement>(
          '[role="switch"]:not(:disabled), button:not(:disabled), input:not(:disabled)',
        )
        ?.focus();
    } else if (pendingFocus.current) {
      const control = pendingFocus.current;
      pendingFocus.current = null;
      if (control.isConnected && !control.matches(":disabled")) control.focus();
    }
  });
  const operation = useRef(false);
  const loadedAllowed = useRef(allowed);
  loadedAllowed.current = allowed;
  const mounted = useRef(true);
  const access = useRef(false);
  access.current = allowed && writable && !accessLost;
  const progress = useRef<SetupProgress>({
    clan:
      target.kind === "clan" && !target.missingFamily
        ? (target.clan as SetupClan)
        : null,
    addAttempted: false,
    typeSaved: false,
  });
  const initial = useRef(JSON.stringify(defaults));
  const initialType = useRef(type);
  const changed =
    JSON.stringify(draft) !== initial.current || type !== initialType.current;
  const title = shared
    ? "Shared Lazy schedule"
    : `${target.clan.name} reminders`;
  const canWrite = allowed && writable && !accessLost;
  const needsType =
    target.kind === "clan" &&
    !review &&
    (!target.clan.type || target.missingFamily);
  const showType =
    needsType &&
    ((!progress.current.typeSaved && !progress.current.clan?.type) ||
      typeConflict);
  const channelPanel = target.kind === "clan" && target.mode === "channel";
  const inventoryReady = channelsComplete && !channelsLoading && !channelsError;
  const isAvailableChannel = (id: string) =>
    channels.some(
      (channel) => channel.id === id && [0, 5].includes(channel.type),
    );
  const draftChannelValid =
    inventoryReady && isAvailableChannel(draft.channel_id);
  const missingSavedChannel =
    !!saved &&
    !!saved.settings.channel_id &&
    inventoryReady &&
    !isAvailableChannel(saved.settings.channel_id);
  const showChannelAlert =
    inventoryReady &&
    (missingSavedChannel ||
      (!draftChannelValid &&
        (channelPanel || (!setup && !!saved && !saved.settings.channel_id))));
  const editorDraft =
    !inventoryReady || (draft.channel_id && !draftChannelValid)
      ? { ...draft, channel_id: "" }
      : draft;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (error) errorElement.current?.focus();
  }, [error]);
  useEffect(() => {
    onDirty?.(changed);
    return () => onDirty?.(false);
  }, [changed, onDirty]);
  useEffect(() => {
    onBusy?.(busy);
    return () => onBusy?.(false);
  }, [busy, onBusy]);
  async function load() {
    if (
      !allowed ||
      accessLost ||
      review ||
      (setup && target.kind === "clan" && target.missingFamily)
    )
      return;
    setLoading(true);
    setError("");
    try {
      const result = shared
        ? await readLazyReminderSettings()
        : await api<ReminderData>(reminderPath(target.clan.tag));
      if (!mounted.current || !loadedAllowed.current) return;
      const settings = shared
        ? lazyEditorSettings(result.settings)
        : (result.settings as ReminderSettings);
      const loaded = { ...result, settings } as ReminderData;
      setSaved(loaded);
      const form =
        setup && !hasSavedReminderSettings(loaded) ? defaults : settings;
      setDraft(form);
      initial.current = JSON.stringify(form);
    } catch (cause) {
      if (mounted.current) {
        const denied =
          cause instanceof ApiError &&
          (cause.status === 401 || cause.status === 403);
        if (denied) setAccessLost(true);
        setError(
          denied
            ? "Your reminder access changed. Refresh after access is restored."
            : "Reminders could not be loaded. Try again.",
        );
      }
    } finally {
      if (mounted.current) setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, [allowed]);
  function close() {
    if (operation.current) return false;
    if (changed) {
      setDiscard(true);
      return false;
    }
    onClose();
    return true;
  }
  async function save(toggle?: boolean) {
    if (
      !canWrite ||
      operation.current ||
      removed ||
      conflictPending ||
      loading ||
      channelsLoading ||
      !channelsComplete ||
      !!channelsError
    )
      return;
    if (toggle !== undefined && missingSavedChannel) return;
    if (
      toggle === true &&
      (!saved || !isAvailableChannel(saved.settings.channel_id))
    )
      return;
    if (toggle === undefined && (!draftChannelValid || (needsType && !type)))
      return;
    if (toggle !== undefined && document.activeElement instanceof HTMLElement)
      pendingFocus.current = document.activeElement;
    operation.current = true;
    setBusy(true);
    setTypeConflict(false);
    setSwitchFailed(false);
    setError("");
    const expected =
      toggle === undefined
        ? {
            ...draft,
            enabled: setup ? true : (saved?.settings.enabled ?? draft.enabled),
          }
        : { ...saved!.settings, enabled: toggle };
    const sameSettings = (a: ReminderSettings, b: ReminderSettings) =>
      a.enabled === b.enabled &&
      a.channel_id === b.channel_id &&
      a.war_started === b.war_started &&
      a.audience === b.audience &&
      JSON.stringify(a.minutes) === JSON.stringify(b.minutes);
    const unchanged = !!saved && sameSettings(saved.settings, expected);
    const savedMessage =
      target.kind === "shared"
        ? "Shared Lazy schedule saved."
        : `${target.clan.name} reminders saved.`;
    let reminderAttempt = false;
    try {
      if (
        (setup || needsType) &&
        target.kind === "clan" &&
        toggle === undefined
      ) {
        const result = await saveHostingSetup(
          target.clan.tag,
          type || target.clan.type || "",
          draft,
          progress.current,
          () => {
            if (mounted.current) {
              renderProgress((n) => n + 1);
              onSetupProgress?.(target.clan.tag);
            }
          },
          () => mounted.current && access.current,
          saved?.revision ?? null,
          setup,
        );
        if (!result || !mounted.current || !access.current) return;
        setSaved(result);
      } else {
        if (!saved) return;
        // A switch applies only to the saved schedule; retain the user's other edits.
        const desired =
          toggle === undefined
            ? { ...draft, enabled: saved.settings.enabled }
            : { ...saved.settings, enabled: toggle };
        reminderAttempt = true;
        const result = shared
          ? await saveLazyReminderSettings(
              lazySavedSettings(desired),
              saved.revision,
            )
          : await api<ReminderData>(reminderPath(target.clan.tag), "PUT", {
              settings: desired,
              revision: saved.revision,
            });
        if (!mounted.current || !access.current) return;
        const settings = shared
          ? lazyEditorSettings(result.settings)
          : (result.settings as ReminderSettings);
        setSaved({ ...result, settings } as ReminderData);
        if (toggle !== undefined) {
          setDraft((current) => ({ ...current, enabled: settings.enabled }));
          initial.current = JSON.stringify({
            ...JSON.parse(initial.current),
            enabled: settings.enabled,
          });
          onUpdated?.();
          return;
        }
      }
      initial.current = JSON.stringify(draft);
      initialType.current = type;
      onSaved(
        (
          (setup || needsType) && target.kind === "clan"
            ? progress.current.reminderSave === "unchanged"
            : unchanged
        )
          ? "Reminders are already up to date."
          : savedMessage,
      );
      onClose();
    } catch (cause) {
      if (!mounted.current) return;
      const failure =
        cause instanceof HostingSetupFailure ? cause.cause : cause;
      const conflict =
        cause instanceof HostingReminderSettingsConflict ||
        ((reminderAttempt ||
          (cause instanceof HostingSetupFailure &&
            cause.step === "reminders")) &&
          failure instanceof ApiError &&
          failure.status === 409);
      const denied =
        failure instanceof ApiError &&
        (failure.status === 401 || failure.status === 403);
      if (denied) setAccessLost(true);
      if (conflict) setConflictPending(true);
      setRemoved(cause instanceof RemovedHostingClan);
      if (cause instanceof HostingClanTypeConflict) {
        setType(cause.clan.type);
        setTypeConflict(true);
      }
      const rechecking =
        (reminderAttempt ||
          conflict ||
          (cause instanceof HostingSetupFailure &&
            cause.step === "reminders")) &&
        !denied;
      setChecking(rechecking);
      setSwitchFailed(toggle !== undefined && !rechecking);
      const failureMessage = denied
        ? "Your reminder access changed. Refresh after access is restored."
        : conflict
          ? "Reminders changed elsewhere."
          : toggle !== undefined
            ? "The switch did not save. Select it again."
            : cause instanceof HostingSetupFailure ||
                cause instanceof RemovedHostingClan ||
                cause instanceof HostingClanTypeConflict
              ? cause.message
              : "Reminders did not save. Try again.";
      setError(rechecking ? "Checking…" : failureMessage);
      // A fresh revision is needed after conflicts or a lost PUT response. Keep typed fields.
      if (rechecking) {
        try {
          const fresh =
            cause instanceof HostingReminderSettingsConflict
              ? cause.data
              : shared
                ? await readLazyReminderSettings()
                : await api<ReminderData>(reminderPath(target.clan.tag));
          if (mounted.current && loadedAllowed.current) {
            const settings = shared
              ? lazyEditorSettings(fresh.settings)
              : (fresh.settings as ReminderSettings);
            const latest = { ...fresh, settings } as ReminderData;
            setSaved(latest);
            onUpdated?.();
            if (sameSettings(settings, expected)) {
              setError("");
              setConflictPending(false);
              setSwitchFailed(false);
              if (toggle === undefined) {
                initial.current = JSON.stringify(draft);
                initialType.current = type;
                const pending = progress.current.pendingReminderSettings;
                const recoveredWrite =
                  !unchanged &&
                  (reminderAttempt ||
                    !!(pending && sameSettings(pending, settings)));
                onSaved(
                  recoveredWrite
                    ? savedMessage
                    : "Reminders are already up to date.",
                );
                onClose();
              }
            } else if (conflict || fresh.revision !== saved?.revision) {
              setConflictPending(true);
              setLatestSettings(latest);
              setError("Reminders changed elsewhere.");
              setSwitchFailed(toggle !== undefined);
            } else {
              setError(failureMessage);
              setSwitchFailed(toggle !== undefined);
            }
            setDraft((current) => ({ ...current, enabled: settings.enabled }));
            initial.current = JSON.stringify({
              ...JSON.parse(initial.current),
              enabled: settings.enabled,
            });
          }
        } catch (readError) {
          if (
            mounted.current &&
            readError instanceof ApiError &&
            (readError.status === 401 || readError.status === 403)
          ) {
            setAccessLost(true);
            setError(
              "Your reminder access changed. Refresh after access is restored.",
            );
          }
          const readDenied =
            readError instanceof ApiError &&
            (readError.status === 401 || readError.status === 403);
          if (mounted.current && !denied && !readDenied && !accessLost) {
            onUpdated?.();
            setError(
              "The reminder change could not be confirmed. Refresh the roster before trying again.",
            );
          }
          /* Keep the draft and retry the read explicitly after a conflict. */
        }
      }
    } finally {
      operation.current = false;
      if (mounted.current) {
        setChecking(false);
        setBusy(false);
      }
    }
  }
  async function retryConflictRead() {
    if (!canWrite || operation.current || !conflictPending) return;
    operation.current = true;
    setBusy(true);
    try {
      const fresh = shared
        ? await readLazyReminderSettings()
        : target.kind === "clan"
          ? await api<ReminderData>(reminderPath(target.clan.tag))
          : null;
      if (!fresh || !mounted.current || !access.current) return;
      const settings = shared
        ? lazyEditorSettings(fresh.settings)
        : (fresh.settings as ReminderSettings);
      const latest = { ...fresh, settings } as ReminderData;
      setSaved(latest);
      setLatestSettings(latest);
      onUpdated?.();
      setDraft((current) => ({ ...current, enabled: settings.enabled }));
      initial.current = JSON.stringify({
        ...JSON.parse(initial.current),
        enabled: settings.enabled,
      });
    } catch (cause) {
      if (
        mounted.current &&
        cause instanceof ApiError &&
        (cause.status === 401 || cause.status === 403)
      ) {
        setAccessLost(true);
        setError(
          "Your reminder access changed. Refresh after access is restored.",
        );
      }
    } finally {
      operation.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  if (!allowed) return null;
  return (
    <ActionPanel
      title={title}
      trigger={trigger}
      onClose={close}
      busy={busy}
      variant="side"
      className="hosting-reminder-panel"
      footer={
        !review && canWrite ? (
          <button
            className="primary"
            disabled={
              busy ||
              loading ||
              channelsLoading ||
              !channelsComplete ||
              !!channelsError ||
              removed ||
              conflictPending ||
              ((setup || !!saved) && !draftChannelValid) ||
              (needsType && !type)
            }
            onClick={() => void (!saved && !setup ? load() : save())}
          >
            {busy
              ? checking
                ? "Checking…"
                : "Saving…"
              : error && !typeConflict && !switchFailed && !conflictPending
                ? "Try again"
                : setup
                  ? target.kind === "clan" &&
                    target.missingFamily &&
                    !progress.current.clan
                    ? "Add clan and turn on reminders"
                    : "Turn on reminders"
                  : "Save schedule"}
          </button>
        ) : undefined
      }
    >
      {!review &&
        ((needsType && !type) || !draftChannelValid) &&
        !loading &&
        inventoryReady &&
        !showChannelAlert && (
          <p className="hosting-reminder-help">
            {needsType && !type
              ? "Select a type and channel"
              : "Select a channel"}
          </p>
        )}
      {review ? (
        <>
          <div className="notice error" role="alert">
            {target.kind === "clan" && target.reason
              ? target.reason
              : "Reminders need attention"}
          </div>
          <p>Check these items:</p>
          <ul>
            <li>The war log is public in Clash.</li>
            <li>Players have linked accounts.</li>
            <li>
              {target.kind === "clan" && target.channelName
                ? `#${target.channelName.replace(/^#/, "")} can receive posts.`
                : "The channel can receive posts."}
            </li>
          </ul>
          <p>Checks run each minute. This clears when a check passes.</p>
        </>
      ) : (
        <>
          {error && (
            <div
              className={checking ? "notice" : "notice error"}
              role={checking ? "status" : "alert"}
              ref={errorElement}
              tabIndex={-1}
            >
              {error}
              {conflictPending && (
                <p>
                  Your form stays here until you discard it and use the latest
                  settings.
                </p>
              )}
              {conflictPending && !latestSettings && (
                <button
                  type="button"
                  disabled={busy || !canWrite}
                  onClick={() => void retryConflictRead()}
                >
                  Load latest settings
                </button>
              )}
              {latestSettings && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    focusSchedule.current = true;
                    setDraft(latestSettings.settings);
                    initial.current = JSON.stringify(latestSettings.settings);
                    setLatestSettings(null);
                    setConflictPending(false);
                    setSwitchFailed(false);
                    setError("");
                  }}
                >
                  Discard edits and use latest settings
                </button>
              )}
              {removed && (
                <p>
                  <a href={managementPaths["clan-management"]}>
                    Open Family clans
                  </a>
                </p>
              )}
              {!saved && !setup && !removed && (
                <button disabled={busy} onClick={() => void load()}>
                  Try again
                </button>
              )}
            </div>
          )}
          {channelsLoading && <p role="status">Loading reminder channels…</p>}
          {channelsError && (
            <LoadError
              message="Reminder channels unavailable"
              onRetry={onRetryChannels}
              busy={channelsLoading}
              disabled={busy}
            />
          )}
          {loading ? (
            <p role="status">Loading reminders…</p>
          ) : (
            <>
              {showType && (
                <label>
                  Clan type
                  <select
                    value={type}
                    disabled={
                      busy ||
                      !canWrite ||
                      channelsLoading ||
                      !channelsComplete ||
                      !!channelsError
                    }
                    onChange={(e) => setType(e.target.value)}
                  >
                    <option value="">Select a type</option>
                    {["Tactical", "Flexible Fun", "FWA", "CWL"].map((value) => (
                      <option key={value}>{value}</option>
                    ))}
                  </select>
                </label>
              )}
              {showType && (
                <p className="hosting-reminder-help">
                  {target.kind === "clan" && target.missingFamily
                    ? "Adds the clan to Family clans and starts war tracking. The type sets the strike rules."
                    : "The type sets the strike rules."}
                </p>
              )}
              {shared && (
                <p>
                  Applies to {target.clanCount} Lazy clans.
                  {target.ownClanNames.length > 0
                    ? ` ${target.ownClanNames.join(", ")} ${target.ownClanNames.length === 1 ? "keeps its own schedule" : "keep their own schedule"}.`
                    : ""}
                </p>
              )}
              {showChannelAlert && (
                <p id={channelAlertId} className="notice error" role="alert">
                  No reminder channel. Select one.
                </p>
              )}
              {progress.current.addedHere &&
                progress.current.clan &&
                error &&
                setup && (
                  <p>
                    Family clans · Added ·{" "}
                    {progress.current.clan.type || "Type not set"}
                  </p>
                )}
              {!(channelPanel && channelsLoading) && (setup || saved) && (
                <div
                  ref={scheduleElement}
                  className={setup ? "hosting-reminder-setup-schedule" : ""}
                >
                  <ScheduleEditor
                    settings={editorDraft}
                    channels={channels}
                    disabled={
                      busy ||
                      !canWrite ||
                      channelsLoading ||
                      !channelsComplete ||
                      !!channelsError
                    }
                    hasChannel={
                      !!saved &&
                      inventoryReady &&
                      isAvailableChannel(saved.settings.channel_id)
                    }
                    hideAudience
                    switchDisabled={missingSavedChannel || conflictPending}
                    switchDescribedBy={
                      missingSavedChannel ? channelAlertId : undefined
                    }
                    onToggle={(next) => void save(next)}
                    onChange={(patch) =>
                      setDraft((current) => ({ ...current, ...patch }))
                    }
                  />
                </div>
              )}
              <p className="hosting-reminder-help">
                Pings players with attacks left, in{" "}
                {shared ? "CWL wars only." : "regular and CWL wars."}
              </p>
              <p className="hosting-reminder-help">
                {shared
                  ? "New Lazy clans join each month."
                  : "Set this once. It stays on each month."}
              </p>
            </>
          )}
        </>
      )}
      {discard && (
        <ConfirmDialog
          heading="Unsaved changes"
          text="You have unsaved reminder settings."
          confirmLabel="Discard"
          cancelLabel="Keep editing"
          disabled={busy}
          onCancel={() => setDiscard(false)}
          onConfirm={() => {
            setDiscard(false);
            onClose();
          }}
        />
      )}
    </ActionPanel>
  );
}
