import { useEffect, useState } from "react";
import { api } from "./api";
import ChannelCombobox from "./ChannelCombobox";
import LoadError from "./LoadError";
import { countLabel } from "./countLabel";
import type { AnnouncementChannel } from "./announcements";
import type { RaffleData } from "./bonusRaffle";

type Setting = NonNullable<RaffleData["main_settings"]>[number];
export type MainSettingDraft = { months: number; channel_id: string };

export default function BonusMainSettings({
  rows,
  drafts,
  disabled,
  onChange,
  onSave,
}: {
  rows: Setting[];
  drafts: Record<string, MainSettingDraft>;
  disabled: boolean;
  onChange: (tag: string, draft: MainSettingDraft) => void;
  onSave: (tag: string, draft: MainSettingDraft) => void;
}) {
  const [open, setOpen] = useState(false);
  const [channels, setChannels] = useState<AnnouncementChannel[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    setError("");
    api<{ channels: AnnouncementChannel[] }>("/announcement-channels")
      .then((result) => {
        if (active) setChannels(result.channels);
      })
      .catch((cause) => {
        if (active)
          setError(
            cause instanceof Error ? cause.message : "Channels could not load.",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [open, retry]);
  const dirty = rows.some(
    (row) =>
      drafts[row.tag] &&
      (drafts[row.tag].months !== row.months ||
        drafts[row.tag].channel_id !== row.channel_id),
  );
  return (
    <details
      className="results-settings-section"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>Main bonus settings{dirty ? " · Unsaved" : ""}</summary>
      <p>
        From January 2027. Cooldown applies to draw wins. Top 3 awards stay
        available.
      </p>
      {open && (
        <>
          <LoadError
            message={error}
            onRetry={() => setRetry((value) => value + 1)}
            disabled={disabled || loading}
          />
          {loading && <p role="status">Loading clan chat channels…</p>}
          {rows.map((row) => {
            const draft = drafts[row.tag] || row;
            const changed =
              draft.months !== row.months ||
              draft.channel_id !== row.channel_id;
            return (
              <section key={row.tag} className="bonus-main-setting">
                <h3>{row.name}</h3>
                <label>
                  Cooldown after a draw win
                  <select
                    value={draft.months}
                    disabled={disabled}
                    onChange={(event) =>
                      onChange(row.tag, {
                        ...draft,
                        months: Number(event.target.value),
                      })
                    }
                  >
                    {[0, 1, 2, 3, 4, 5, 6].map((months) => (
                      <option value={months} key={months}>
                        {months ? countLabel(months, "CWL month") : "None"}
                      </option>
                    ))}
                  </select>
                </label>
                <ChannelCombobox
                  label="Clan chat channel"
                  channels={channels}
                  value={draft.channel_id}
                  emptyLabel="Not set"
                  disabled={disabled || loading || !!error}
                  onChange={(channel_id) =>
                    onChange(row.tag, { ...draft, channel_id })
                  }
                />
                {!draft.channel_id && (
                  <p>Set the clan chat channel before announcing winners.</p>
                )}
                {changed && (
                  <button
                    type="button"
                    disabled={
                      disabled ||
                      loading ||
                      !!error ||
                      (!!draft.channel_id &&
                        !channels.some(
                          (channel) => channel.id === draft.channel_id,
                        ))
                    }
                    onClick={() =>
                      onSave(row.tag, {
                        months: draft.months,
                        channel_id: draft.channel_id,
                      })
                    }
                  >
                    Save {row.name} bonus settings
                  </button>
                )}
              </section>
            );
          })}
          {!rows.length && <p>No Main clans in this season.</p>}
        </>
      )}
    </details>
  );
}
