import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import ChannelCombobox from "./ChannelCombobox";
import Switch from "./rosterUi/Switch";
import type { AnnouncementChannel } from "./announcements";
import type { ReminderEditor } from "./WarReminders";
import CopyClanSettings from "./clanManagement/CopyClanSettings";
import TestHistory from "./warFeed/TestHistory";
import type { FeedData, FeedSettings } from "./warFeed/types";
import ConfirmDialog from "./ConfirmDialog";
import "./WarReminders.css";
import "./warFeed/WarFeed.css";

const copyLabels = { enabled: "On/off" };
export default function WarFeed({
  tag,
  channels,
  active = true,
  disabled = false,
  paused = false,
  embedded = false,
  onDirty,
  onBusy,
  onEditor,
}: {
  tag: string;
  channels: AnnouncementChannel[];
  active?: boolean;
  disabled?: boolean;
  paused?: boolean;
  embedded?: boolean;
  onDirty: (dirty: boolean) => void;
  onBusy?: (busy: boolean) => void;
  onEditor?: (editor: ReminderEditor | null) => void;
}) {
  const base = `/manage/clans/${encodeURIComponent(tag)}/war-feed`;
  const [data, setData] = useState<FeedData | null>(null),
    [draft, setDraft] = useState<FeedSettings | null>(null),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [switchError, setSwitchError] = useState(""),
    [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false),
    [copyBusy, setCopyBusy] = useState(false),
    [testBusy, setTestBusy] = useState(false),
    [confirmRefresh, setConfirmRefresh] = useState(false);
  const generation = useRef(0),
    saving = useRef(false),
    mounted = useRef(true),
    historyGeneration = useRef(0);
  const choices = channels.filter((channel) => [0, 5].includes(channel.type)),
    names = new Map(choices.map((channel) => [channel.id, channel.name]));
  const changes =
    data && draft
      ? (["channel_id", "cwl_channel_id"] as const).filter(
          (key) => data.settings[key] !== draft[key],
        ).length
      : 0;
  const dirty = changes > 0,
    locked = disabled || loading || busy || copyBusy || testBusy;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      ++generation.current;
      ++historyGeneration.current;
    };
  }, []);
  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);
  useEffect(() => {
    onBusy?.(busy || copyBusy || testBusy);
    return () => onBusy?.(false);
  }, [busy, copyBusy, testBusy, onBusy]);
  const load = useCallback(async () => {
    const turn = ++generation.current;
    setLoading(true);
    setError("");
    try {
      const result = await api<FeedData>(base);
      if (turn === generation.current) {
        setData(result);
        setDraft(result.settings);
        setSwitchError("");
      }
    } catch (e) {
      if (turn === generation.current)
        setError(e instanceof Error ? e.message : "Could not load war feed.");
    } finally {
      if (turn === generation.current) setLoading(false);
    }
  }, [base]);
  useEffect(() => {
    if (active && !data) void load();
  }, [active, load]);
  const refreshHistory = useCallback(async () => {
    const turn = ++historyGeneration.current;
    const result = await api<FeedData>(base);
    if (turn === historyGeneration.current && mounted.current)
      setData((current) =>
        current
          ? {
              ...current,
              history: result.history,
              health: result.health,
              status: result.status,
            }
          : current,
      );
  }, [base]);
  useEffect(() => {
    if (!data || !active || locked) return;
    const timer = setInterval(() => {
      if (!document.hidden) void refreshHistory().catch(() => {});
    }, 30000);
    return () => {
      clearInterval(timer);
      ++historyGeneration.current;
    };
  }, [!!data, active, locked, refreshHistory]);
  async function save() {
    if (!data || !draft || saving.current || locked) return false;
    saving.current = true;
    const turn = ++generation.current;
    ++historyGeneration.current;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api<FeedData>(base, "PUT", {
        revision: data.revision,
        settings: { ...draft, enabled: data.settings.enabled },
      });
      if (turn === generation.current) {
        setData(result);
        setDraft(result.settings);
        setNotice("War feed settings saved.");
      }
      return true;
    } catch (e) {
      if (turn === generation.current)
        setError(e instanceof Error ? e.message : "Could not save war feed.");
      return false;
    } finally {
      saving.current = false;
      if (turn === generation.current) setBusy(false);
    }
  }
  async function toggle(next: boolean) {
    if (
      !data ||
      !draft ||
      saving.current ||
      locked ||
      !data.settings.channel_id
    )
      return;
    saving.current = true;
    const turn = ++generation.current;
    ++historyGeneration.current;
    setBusy(true);
    setSwitchError("");
    setNotice("");
    setDraft((current) => (current ? { ...current, enabled: next } : current));
    try {
      const result = await api<FeedData>(base, "PUT", {
        revision: data.revision,
        settings: { ...data.settings, enabled: next },
      });
      if (turn === generation.current) {
        setData(result);
        setDraft((current) =>
          current ? { ...current, enabled: result.settings.enabled } : current,
        );
      }
    } catch (e) {
      if (turn === generation.current) {
        setDraft((current) =>
          current ? { ...current, enabled: data.settings.enabled } : current,
        );
        setSwitchError(
          e instanceof Error ? e.message : "Could not change war feed.",
        );
        if (e instanceof ApiError && e.status === 409)
          setError(
            "War feed changed elsewhere. Refresh this section to resolve the conflict; your draft is kept.",
          );
      }
    } finally {
      saving.current = false;
      if (turn === generation.current) setBusy(false);
    }
  }
  useEffect(() => {
    onEditor?.(
      data && draft
        ? {
            changes,
            summary: `${data.settings.enabled ? "On" : "Off"} · ${data.settings.channel_id ? (names.get(data.settings.channel_id) ? `#${names.get(data.settings.channel_id)}` : "Channel unavailable") : "No channel selected"}`,
            save,
            discard: () => {
              setDraft(data.settings);
              setError("");
              setNotice("");
            },
          }
        : null,
    );
    return () => onEditor?.(null);
  }, [onEditor, data, draft]);
  function change(key: "channel_id" | "cwl_channel_id", value: string) {
    setDraft((current) => (current ? { ...current, [key]: value } : current));
    setNotice("");
  }
  if (!data || !draft)
    return (
      <section className="war-feed">
        <p role="status">
          {loading ? "Loading war feed…" : "War feed unavailable."}
        </p>
        {error && <p role="alert">{error}</p>}
        <button disabled={loading} onClick={() => void load()}>
          Try again
        </button>
      </section>
    );
  return (
    <section className="war-reminders war-feed" aria-label="War feed settings">
      <div className="war-feed-heading">
        {paused && data.settings.enabled && <span>Paused: Awaiting</span>}
        <Switch
          className="log-switch"
          checked={draft.enabled}
          disabled={locked || !data.settings.channel_id}
          aria-label="War feed"
          onChange={(next) => void toggle(next)}
        />
        {!data.settings.channel_id && <span>Select a channel first</span>}
        <button
          disabled={locked}
          onClick={() => (dirty ? setConfirmRefresh(true) : void load())}
        >
          Refresh war feed
        </button>
      </div>
      <p>
        One live board per war, updated as attacks land. War reminders keeps
        start and end reminders. The feed sends no mentions.
      </p>
      {error && <p role="alert">{error}</p>}
      {switchError && <p role="alert">{switchError}</p>}
      {notice && (
        <p role="status" className="notice">
          {notice}
        </p>
      )}
      <ChannelCombobox
        label="War feed channel"
        channels={choices}
        value={draft.channel_id}
        disabled={locked}
        onChange={(value) => change("channel_id", value)}
      />
      <ChannelCombobox
        label="CWL channel"
        channels={choices}
        value={draft.cwl_channel_id}
        disabled={locked}
        emptyLabel="None · CWL not posted"
        onChange={(value) => change("cwl_channel_id", value)}
      />
      <p>No CWL channel means CWL boards are not posted anywhere.</p>
      {!embedded && (
        <button
          className={dirty ? "primary" : undefined}
          disabled={locked || !dirty}
          onClick={() => void save()}
        >
          Save war feed
        </button>
      )}
      {data.health && (
        <p
          role="status"
          className={data.health.category === "attention" ? "error" : ""}
        >
          <strong>{data.health.label}</strong> · {data.health.detail}
        </p>
      )}
      <TestHistory
        base={base}
        data={data}
        settings={draft}
        channels={names}
        active={active}
        disabled={disabled || loading || busy || copyBusy || dirty}
        onBusy={setTestBusy}
        onDelivered={refreshHistory}
      />
      <CopyClanSettings
        base={base}
        source={data}
        disabled={locked || dirty}
        onBusy={setCopyBusy}
        featureName="war feed"
        labels={copyLabels}
        defaultFields={[]}
        formatValue={() => (data.settings.enabled ? "On" : "Off")}
      />
      {confirmRefresh && (
        <ConfirmDialog
          text="Discard unsaved war feed channels and load current settings?"
          onCancel={() => setConfirmRefresh(false)}
          onConfirm={() => {
            setConfirmRefresh(false);
            void load();
          }}
        />
      )}
    </section>
  );
}
