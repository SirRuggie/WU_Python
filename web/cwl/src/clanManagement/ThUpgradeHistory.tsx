import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import LoadError from "../LoadError";
import { RefreshButton } from "../RefreshControl";
import HistoryTime from "./HistoryTime";
import type { Clan } from "./types";
import type { OverviewRow, OverviewSettings } from "./reminderOverview";

export type UpgradeAlert = {
  player_tag: string;
  player_name: string;
  town_hall: number;
  state: "sent" | "failed" | "claimed";
  ping_kind: "user" | "rep_role" | null;
  claimed_at: string | null;
  sent_at: string | null;
  failed_at: string | null;
  message_url: string | null;
};
export type UpgradeClan = Pick<Clan, "tag" | "name" | "type"> & {
  chat_channel_id: string;
  last_alert: UpgradeAlert | null;
  settings?: { enabled: boolean } | null;
  revision?: string | null;
};
const messageUrl = (alert: UpgradeAlert) =>
  alert.state === "sent" &&
  /^https:\/\/discord\.com\/channels\/\d+\/\d+\/\d+$/.test(
    alert.message_url || "",
  )
    ? alert.message_url!
    : null;
const alertLabel = (alert: UpgradeAlert) =>
  alert.state === "sent"
    ? "Sent"
    : alert.state === "failed"
      ? "Failed"
      : "Status unknown";

function AlertText({ alert }: { alert: UpgradeAlert }) {
  return (
    <>
      {alert.player_name || alert.player_tag} · TH{alert.town_hall} ·{" "}
      {alertLabel(alert)}{" "}
      <HistoryTime at={alert.sent_at || alert.failed_at || alert.claimed_at} />
      {alert.ping_kind === "user"
        ? " · pinged member"
        : alert.ping_kind === "rep_role"
          ? " · pinged FWA Rep"
          : ""}
      {alert.state === "claimed" && " · check the channel"}
    </>
  );
}
function AlertLink({
  alert,
  historyFor,
}: {
  alert: UpgradeAlert;
  historyFor?: string;
}) {
  const url = messageUrl(alert);
  return url ? (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      aria-label={`Open ${alert.player_name || alert.player_tag}'s TH${alert.town_hall} alert in Discord${historyFor ? ` from recent alerts for ${historyFor}` : ""}`}
    >
      Open in Discord
    </a>
  ) : null;
}
function RecentAlerts({
  tag,
  name,
  active,
  onDenied,
}: {
  tag: string;
  name: string;
  active: boolean;
  onDenied: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [alerts, setAlerts] = useState<UpgradeAlert[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const requested = useRef(false);
  const pending = useRef(false);
  useEffect(
    () => () => {
      ++generation.current;
      pending.current = false;
    },
    [],
  );
  useEffect(() => {
    if (!active) {
      ++generation.current;
      if (pending.current) requested.current = false;
      pending.current = false;
      setBusy(false);
    } else if (open && !requested.current) {
      void load();
    }
  }, [active, open]);
  async function load() {
    if (!active || pending.current) return;
    requested.current = true;
    pending.current = true;
    const turn = ++generation.current;
    setBusy(true);
    try {
      const result = await api<{ alerts: UpgradeAlert[] }>(
        `/manage/th-upgrade-alerts/${encodeURIComponent(tag)}/recent`,
      );
      if (turn !== generation.current) return;
      setAlerts(result.alerts);
      setError("");
    } catch (failure) {
      if (turn !== generation.current) return;
      if (failure instanceof ApiError && [401, 403].includes(failure.status)) {
        setAlerts(null);
        onDenied();
      }
      setError(
        failure instanceof Error
          ? failure.message
          : "Could not load recent alerts.",
      );
    } finally {
      if (turn === generation.current) {
        pending.current = false;
        setBusy(false);
      }
    }
  }
  return (
    <details
      className="upgrade-recent"
      open={open}
      onToggle={(event) => {
        const next = event.currentTarget.open;
        setOpen(next);
        if (next && !requested.current) void load();
      }}
    >
      <summary>Recent alerts</summary>
      {open && (
        <div className="upgrade-recent-content">
          <RefreshButton
            busy={busy}
            disabled={!active}
            onRefresh={load}
            label={`Refresh recent alerts for ${name}`}
          />
          <LoadError
            message={error}
            disabled={busy}
            onRetry={() => void load()}
          />
          {busy && !alerts ? (
            <p>Loading recent alerts…</p>
          ) : alerts && !alerts.length ? (
            <p>No alerts yet</p>
          ) : (
            alerts && (
              <ul>
                {alerts.map((alert, index) => (
                  <li
                    key={`${alert.player_tag}-${alert.town_hall}-${alert.claimed_at}-${index}`}
                  >
                    <AlertText alert={alert} />{" "}
                    <AlertLink alert={alert} historyFor={name} />
                  </li>
                ))}
              </ul>
            )
          )}
        </div>
      )}
    </details>
  );
}

export function renderUpgradeHistory(
  row: OverviewRow<OverviewSettings>,
  context: { active: boolean; onDenied: () => void },
) {
  const alert = row.details as UpgradeAlert | null;
  return (
    <div className="upgrade-history">
      {alert && (
        <details className="upgrade-latest">
          <summary>Latest alert</summary>
          <div className="upgrade-latest-content">
            <AlertText alert={alert} /> <AlertLink alert={alert} />
          </div>
        </details>
      )}
      <RecentAlerts
        tag={row.clan.tag}
        name={row.clan.name}
        active={context.active}
        onDenied={context.onDenied}
      />
    </div>
  );
}

/** The existing alert reads run only while the editor section is open. */
export function ThUpgradeHistoryEditor({
  clan,
  active,
}: {
  clan: Clan;
  active: boolean;
}) {
  const [row, setRow] = useState<UpgradeClan | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  async function load() {
    const turn = ++generation.current;
    setBusy(true);
    try {
      const result = await api<{ clans: UpgradeClan[] }>(
        "/manage/th-upgrade-alerts/overview",
      );
      if (generation.current !== turn) return;
      setRow(result.clans.find((item) => item.tag === clan.tag) || null);
      setError("");
    } catch (failure) {
      if (generation.current !== turn) return;
      if (failure instanceof ApiError && [401, 403].includes(failure.status))
        setRow(null);
      setError(
        failure instanceof Error
          ? failure.message
          : "Could not load TH upgrades.",
      );
    } finally {
      if (generation.current === turn) setBusy(false);
    }
  }
  useEffect(() => {
    if (active) void load();
    else setBusy(false);
    return () => {
      ++generation.current;
    };
  }, [active, clan.tag]);
  const currentRow = row?.tag === clan.tag ? row : null;
  return (
    <section aria-label="TH upgrades history" hidden={!active}>
      <RefreshButton busy={busy} onRefresh={load} label="Refresh TH upgrades" />
      <LoadError
        message={error}
        disabled={busy}
        onRetry={load}
        note={
          currentRow && error ? "Showing the last loaded alerts." : undefined
        }
      />
      {busy && !currentRow ? (
        <p role="status">Loading TH upgrades…</p>
      ) : !currentRow ? (
        <p>{error ? "TH upgrades unavailable." : "No alerts yet"}</p>
      ) : (
        renderUpgradeHistory(
          {
            clan,
            details: currentRow.last_alert,
          } as OverviewRow<OverviewSettings>,
          {
            active,
            onDenied: () => {
              ++generation.current;
              setBusy(false);
              setRow(null);
              setError(
                "Your session or permission changed. Select Try again to reload.",
              );
            },
          },
        )
      )}
    </section>
  );
}
