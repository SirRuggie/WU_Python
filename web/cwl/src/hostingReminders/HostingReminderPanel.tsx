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
  const [loading, setLoading] = useState(!setup && !review);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [typeConflict, setTypeConflict] = useState(false);
  const [removed, setRemoved] = useState(false);
  const [accessLost, setAccessLost] = useState(false);
  const [discard, setDiscard] = useState(false);
  const [type, setType] = useState(
    target.kind === "clan" ? target.clan.type || "" : "",
  );
  const [, renderProgress] = useState(0);
  const errorElement = useRef<HTMLDivElement>(null);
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
    setup &&
    target.kind === "clan" &&
    (!target.clan.type || target.missingFamily);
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
        ((target.kind === "clan" && target.mode === "channel") ||
          (!setup && !!saved && !saved.settings.channel_id))));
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
    if (!allowed || accessLost || setup || review) return;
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
      setSaved({ ...result, settings } as ReminderData);
      setDraft(settings);
      initial.current = JSON.stringify(settings);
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
    operation.current = true;
    setBusy(true);
    setTypeConflict(false);
    setError("");
    try {
      if (setup && target.kind === "clan") {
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
        );
        if (!result || !mounted.current || !access.current) return;
      } else {
        if (!saved) return;
        // A switch applies only to the saved schedule; retain the user's other edits.
        const desired =
          toggle === undefined
            ? { ...draft, enabled: saved.settings.enabled }
            : { ...saved.settings, enabled: toggle };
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
        shared
          ? "Shared Lazy schedule saved."
          : `${target.clan.name} reminders saved.`,
      );
      onClose();
    } catch (cause) {
      if (!mounted.current) return;
      const failure =
        cause instanceof HostingSetupFailure ? cause.cause : cause;
      const denied =
        failure instanceof ApiError &&
        (failure.status === 401 || failure.status === 403);
      if (denied) setAccessLost(true);
      setRemoved(cause instanceof RemovedHostingClan);
      if (cause instanceof HostingClanTypeConflict) {
        setType(cause.clan.type);
        setTypeConflict(true);
      }
      setError(
        denied
          ? "Your reminder access changed. Refresh after access is restored."
          : cause instanceof HostingSetupFailure ||
              cause instanceof RemovedHostingClan ||
              cause instanceof HostingClanTypeConflict
            ? cause.message
            : "Reminders did not save. Try again.",
      );
      // A fresh revision is needed after conflicts or a lost PUT response. Keep typed fields.
      if (!setup && !denied) {
        try {
          const fresh = shared
            ? await readLazyReminderSettings()
            : await api<ReminderData>(reminderPath(target.clan.tag));
          if (mounted.current && loadedAllowed.current) {
            const settings = shared
              ? lazyEditorSettings(fresh.settings)
              : fresh.settings;
            setSaved({ ...fresh, settings } as ReminderData);
            setDraft((current) => ({ ...current, enabled: settings.enabled }));
            initial.current = JSON.stringify({
              ...JSON.parse(initial.current),
              enabled: settings.enabled,
            });
          }
        } catch {
          /* Keep the draft and retry explicitly. */
        }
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
              ((setup || !!saved) && !draftChannelValid) ||
              (needsType && !type)
            }
            onClick={() => void (!saved && !setup ? load() : save())}
          >
            {busy
              ? "Saving…"
              : error && !typeConflict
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
      {review ? (
        <>
          <div className="notice error" role="alert">
            Reminders need attention
          </div>
          <p>Check these items:</p>
          <ul>
            <li>The war log is public in Clash.</li>
            <li>Players have linked accounts.</li>
            <li>The channel can receive posts.</li>
          </ul>
          <p>Checks run each minute. This clears when a check passes.</p>
        </>
      ) : (
        <>
          {error && (
            <div
              className="notice error"
              role="alert"
              ref={errorElement}
              tabIndex={-1}
            >
              {error}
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
              {needsType && (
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
              {setup && needsType && (
                <p>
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
              {(setup || saved) && (
                <div className={setup ? "hosting-reminder-setup-schedule" : ""}>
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
                    switchDisabled={missingSavedChannel}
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
              <p>
                Pings players with attacks left, in{" "}
                {shared ? "CWL wars only." : "regular and CWL wars."}
              </p>
              <p>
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
