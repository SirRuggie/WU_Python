import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import DashboardLink from "../DashboardLink";
import LoadError from "../LoadError";
import { RefreshButton } from "../RefreshControl";
import ClanFeatureOverview, {
  type OverviewFeature,
  type OverviewProps,
} from "./ClanFeatureOverview";
import HistoryTime from "./HistoryTime";
import { clanPath } from "./routes";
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
};
type UpgradeSettings = OverviewSettings & { alert: UpgradeAlert | null };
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

const feature: OverviewFeature<UpgradeSettings> = {
  slug: "th-upgrade-alerts",
  name: "TH upgrades",
  noun: "TH upgrades",
  readOnly: true,
  loading: "Loading TH upgrades…",
  empty: "",
  note: "",
  noDelivery: "No alerts yet",
  summary: () => "",
  normalize: (value) => {
    const result = value as { clans: UpgradeClan[]; generated_at: string };
    return {
      generated_at: result.generated_at,
      clans: result.clans.map((clan) => ({
        clan: {
          tag: clan.tag,
          name: clan.name,
          type: clan.type,
          revision: "",
          logo: "",
        },
        settings: {
          enabled: true,
          channel_id: clan.chat_channel_id,
          alert: clan.last_alert,
        },
        revision: "",
        checked_at: null,
        last_delivery: null,
        health: {
          category:
            !clan.chat_channel_id ||
            (clan.last_alert && clan.last_alert.state !== "sent")
              ? "attention"
              : "tracking",
          label: "",
          detail: "",
        },
      })),
    };
  },
  renderRow: (row, context) => (
    <UpgradeRow key={row.clan.tag} row={row} {...context} />
  ),
};
function UpgradeRow({
  row,
  names,
  channelsReady,
  active,
  remember,
  onOpen,
  onDenied,
}: {
  row: OverviewRow<UpgradeSettings>;
  names: Map<string, string>;
  channelsReady: boolean;
  active: boolean;
  remember: (element: HTMLAnchorElement | null) => void;
  onOpen: () => void;
  onDenied: () => void;
}) {
  const clan = row.clan;
  const alert = row.settings.alert;
  const channel = row.settings.channel_id;
  const missing = !channel || (channelsReady && !names.has(channel));
  const label = missing ? "No chat channel" : alert ? alertLabel(alert) : "";
  const problem = missing || (alert && alert.state !== "sent");
  return (
    <li className={`overview-row upgrade-row${problem ? " is-problem" : ""}`}>
      <div className="overview-row-text">
        <p className="overview-row-name">
          <strong title={clan.name}>{clan.name}</strong>
          <span>{clan.type}</span>
        </p>
        <p className="overview-row-line">
          {missing
            ? "No chat channel · alerts skipped"
            : `${names.has(channel) ? `#${names.get(channel)}` : "Channel name unavailable"} · Clan chat channel`}
        </p>
        <div className="overview-row-line upgrade-alert">
          {alert ? <AlertText alert={alert} /> : "No alerts yet"}
        </div>
      </div>
      {label && (
        <span
          className={`roster-ui-status upgrade-status ${missing || alert?.state === "failed" ? "is-danger" : alert?.state === "claimed" ? "is-warning" : "is-success"}`}
        >
          {label}
        </span>
      )}
      <div
        className="upgrade-actions"
        ref={(element) => remember(element?.querySelector("a") || null)}
      >
        <DashboardLink
          href={clanPath({ tab: "clans", tag: clan.tag, section: "Channels" })}
          onNavigate={onOpen}
          aria-label={`Change chat channel for ${clan.name}`}
        >
          Change in Channels
        </DashboardLink>
        {alert && <AlertLink alert={alert} />}
      </div>
      <RecentAlerts
        tag={clan.tag}
        name={clan.name}
        active={active}
        onDenied={onDenied}
      />
    </li>
  );
}
export default function ThUpgradeOverview(props: OverviewProps) {
  return <ClanFeatureOverview {...props} feature={feature} />;
}
