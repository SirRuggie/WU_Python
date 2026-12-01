import { useEffect, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { api } from "../api";
import { message } from "../managementRequests";
import SectionTabs, { SectionTabPanel } from "../SectionTabs";
import { parsePageParam, replacePageParam } from "../pageUrlState";
import { Button, StatusPill } from "../rosterUi/primitives";
import type {
  ManagementDocument,
  ManagementSection,
  ManagementValue,
} from "../serverManagement";
import "./FwaPointsPage.css";

type Props = {
  document: ManagementDocument;
  currentEndpoint: string;
  monitoringEnabled: boolean | null;
  draft: Record<string, ManagementValue>;
  records: ManagementSection[];
  busy: boolean;
  dirty: boolean;
  actions: ReactNode;
  onChange: (value: boolean) => void;
  onSave: () => void;
  onCancel: () => void;
  onOpen: (record: ManagementSection) => void;
  onNavigate?: (destination: string) => void;
};
type ClanResult = { value: string; error?: string };
const settingsEndpoint = "/manage/operations/fwa_points/settings";

export default function FwaPointsPage({
  document,
  currentEndpoint,
  monitoringEnabled,
  draft,
  records,
  busy,
  dirty,
  actions,
  onChange,
  onSave,
  onCancel,
  onOpen,
  onNavigate,
}: Props) {
  const [tab, setTab] = useState<"settings" | "clans">(() =>
    parsePageParam("fwa-settings", "points", window.location.search) === "clans"
      ? "clans"
      : "settings",
  );
  const [results, setResults] = useState<Record<string, ClanResult>>({});
  const [attempt, setAttempt] = useState(0);
  const clans = records.filter((record) => record.id !== "settings");
  const clanKey = JSON.stringify(
    clans.map((record) => [record.id, record.endpoint]),
  );
  const settings = records.find((record) => record.id === "settings");
  const viewingSettings = currentEndpoint === settingsEndpoint;
  const autoPost = document.fields.find((field) => field.key === "auto_post");

  useEffect(() => {
    replacePageParam("fwa-settings", "points", tab);
  }, [tab]);
  useEffect(() => {
    if (tab !== "clans") return;
    let alive = true;
    setResults({});
    for (const clan of clans) {
      if (!clan.endpoint) continue;
      void api<ManagementDocument>(clan.endpoint)
        .then((record) => {
          if (alive)
            setResults((current) => ({
              ...current,
              [clan.id]: {
                value: String(
                  record.fields.find((field) => field.key === "verdict")
                    ?.value || "No result yet",
                ),
              },
            }));
        })
        .catch((error) => {
          if (alive)
            setResults((current) => ({
              ...current,
              [clan.id]: { value: "Not available", error: message(error) },
            }));
        });
    }
    return () => {
      alive = false;
    };
  }, [tab, clanKey, attempt]);

  const changeTab = (next: "settings" | "clans") => {
    setTab(next);
    if (next === "settings" && !viewingSettings && settings) onOpen(settings);
  };
  return (
    <div className="fwa-points-page">
      <div className="fwa-points-monitoring">
        <div className="fwa-points-monitoring-status">
          <span>Monitoring</span>
          <StatusPill
            tone={
              monitoringEnabled === null
                ? "neutral"
                : monitoringEnabled
                  ? "success"
                  : "danger"
            }
          >
            {monitoringEnabled === null
              ? "Not available"
              : monitoringEnabled
                ? "On"
                : "Paused"}
          </StatusPill>
        </div>
        {actions}
      </div>
      <SectionTabs
        id="fwa-points"
        label="FWA points view"
        value={tab}
        onChange={changeTab}
        disabled={busy}
        items={[
          { id: "settings", label: "Settings" },
          { id: "clans", label: `Clans ${clans.length}` },
        ]}
      />
      <SectionTabPanel id="fwa-points" value={tab}>
        {tab === "settings" ? (
          viewingSettings && (
            <form
              className="fwa-points-settings"
              onSubmit={(event) => {
                event.preventDefault();
                if (dirty && !busy) onSave();
              }}
            >
              {autoPost ? (
                <label className="fwa-points-setting">
                  <input
                    type="checkbox"
                    checked={draft.auto_post === true}
                    disabled={busy || autoPost.readonly || document.readonly}
                    onChange={(event) => onChange(event.target.checked)}
                  />
                  <span>
                    <span className="fwa-points-setting-label">
                      Auto-post war plans
                    </span>
                    <span className="fwa-points-setting-description">
                      {autoPost.description}
                    </span>
                  </span>
                </label>
              ) : null}
              {dirty && (
                <div className="fwa-points-save">
                  <Button disabled={busy} onClick={onCancel}>
                    Cancel
                  </Button>
                  <Button variant="primary" type="submit" disabled={busy}>
                    {busy ? "Saving…" : "Save changes"}
                  </Button>
                </div>
              )}
            </form>
          )
        ) : (
          <div className="fwa-points-clans">
            {!viewingSettings && (
              <section
                className="fwa-points-record"
                aria-label={`${document.label} record`}
              >
                <h2>{document.label}</h2>
                <dl>
                  {document.fields.map((field) => (
                    <div key={field.key}>
                      <dt>{field.label}</dt>
                      <dd>{String(field.value ?? "Not available")}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            )}
            {!clans.length ? (
              <p>
                No FWA clans. Set a clan&apos;s type to FWA in{" "}
                <a
                  href="/clans"
                  onClick={
                    onNavigate
                      ? (event) => {
                          event.preventDefault();
                          onNavigate("clan-management");
                        }
                      : undefined
                  }
                >
                  Family clans
                </a>
                .
              </p>
            ) : (
              <ul className="fwa-points-clan-list">
                {clans.map((clan) => (
                  <li key={clan.id}>
                    <button
                      type="button"
                      disabled={busy}
                      aria-current={
                        currentEndpoint === clan.endpoint ? "true" : undefined
                      }
                      onClick={() => onOpen(clan)}
                    >
                      <span>
                        <span className="fwa-points-clan-name">
                          {clan.label}
                        </span>
                        <span className="fwa-points-clan-result">
                          {results[clan.id]?.value || "Loading result…"}
                        </span>
                      </span>
                      <ChevronRight size={20} aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {Object.values(results).some((result) => !!result.error) && (
              <div className="fwa-points-results-error">
                <p>Some clan results are not available.</p>
                <Button
                  disabled={busy}
                  onClick={() => setAttempt((value) => value + 1)}
                >
                  Retry clan results
                </Button>
              </div>
            )}
          </div>
        )}
      </SectionTabPanel>
    </div>
  );
}
