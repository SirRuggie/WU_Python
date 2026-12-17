import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import Switch from "../rosterUi/Switch";

type DmSettings = { enabled: boolean; revision: number };
const path = "/strikes/settings/dms";
function validSettings(value: DmSettings): boolean {
  return (
    typeof value?.enabled === "boolean" &&
    Number.isInteger(value?.revision) &&
    value.revision >= 0
  );
}

export default function StrikeDmSettings({
  onDirty,
  onBusy,
}: {
  onDirty: (dirty: boolean) => void;
  onBusy: (busy: boolean) => void;
}) {
  const [settings, setSettings] = useState<DmSettings | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [testResult, setTestResult] = useState("");
  const [testError, setTestError] = useState(false);
  const [testUncertain, setTestUncertain] = useState(false);
  const [conflict, setConflict] = useState(false);
  const active = useRef(false);
  const working = useRef(false);
  const dirty = settings !== null && settings.enabled !== enabled;

  useEffect(() => {
    active.current = true;
    void load();
    return () => {
      active.current = false;
    };
  }, []);
  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);

  function failure(cause: unknown, fallback: string) {
    if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
      setSettings(null);
      setEnabled(false);
    }
    setError(cause instanceof Error ? cause.message : fallback);
  }
  async function load() {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      const value = await api<DmSettings>(path);
      if (!active.current) return;
      if (!validSettings(value)) throw new Error("Could not load Strike DMs.");
      setSettings(value);
      setEnabled(value.enabled);
      setConflict(false);
      setNotice("");
    } catch (cause) {
      if (active.current) failure(cause, "Could not load Strike DMs.");
    } finally {
      working.current = false;
      if (active.current) setBusy(false);
    }
  }
  async function save() {
    if (working.current || !settings || !dirty || conflict) return;
    working.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const value = await api<DmSettings>(path, "PUT", {
        enabled,
        revision: settings.revision,
      });
      if (!active.current) return;
      if (!validSettings(value))
        throw new Error("Save could not be confirmed. Refresh Strike DMs.");
      setSettings(value);
      setEnabled(value.enabled);
      setNotice("Strike DMs saved.");
    } catch (cause) {
      if (!active.current) return;
      // A failed/unknown write must be read again before another save.
      setConflict(true);
      failure(
        cause,
        "Save could not be confirmed. Refresh Strike DMs before saving again.",
      );
    } finally {
      working.current = false;
      if (active.current) setBusy(false);
    }
  }
  async function sendTest() {
    if (working.current || !settings || dirty || conflict || testUncertain)
      return;
    working.current = true;
    setBusy(true);
    setTestResult("");
    setTestError(false);
    try {
      const value = await api<{ result: string }>(`${path}/test`, "POST", {});
      if (!active.current) return;
      const labels: Record<string, string> = {
        sent: "Test DM sent to you.",
        dms_closed: "Test DM not delivered · DMs closed.",
        failed: "Test DM failed.",
      };
      if (
        value?.result === "uncertain" ||
        !Object.hasOwn(labels, value?.result)
      ) {
        showUncertainTest();
        return;
      }
      setTestResult(labels[value.result]);
      setTestError(value.result !== "sent");
    } catch (cause) {
      if (!active.current) return;
      showUncertainTest();
      if (cause instanceof ApiError && [401, 403].includes(cause.status))
        failure(cause, "You do not have access to this action.");
    } finally {
      working.current = false;
      if (active.current) setBusy(false);
    }
  }
  function showUncertainTest() {
    setTestUncertain(true);
    setTestError(true);
    setTestResult("Test DM status unknown. Check your DMs. No retry was sent.");
  }

  return (
    <section
      className="card strikes-form strikes-settings-editor"
      aria-label="Strike DMs"
      aria-busy={busy}
    >
      <h2>Strike DMs</h2>
      <p>
        Send members a DM for each new war or manual strike. All clans. Imports
        never send DMs.
      </p>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      {!settings && !error && <p role="status">Loading Strike DMs…</p>}
      {settings && (
        <>
          <Switch
            checked={enabled}
            aria-label="Strike DMs"
            disabled={busy || conflict}
            onChange={(value) => {
              setEnabled(value);
              setNotice("");
              if (!testUncertain) setTestResult("");
            }}
          />
          <div className="strikes-inline">
            <button
              disabled={busy || !dirty || conflict}
              className={dirty ? "primary" : undefined}
              onClick={() => void save()}
            >
              Save Strike DMs
            </button>
            {dirty && <span>Unsaved changes</span>}
          </div>
          <details className="strikes-dm-test">
            <summary>Test DM</summary>
            <p>
              Send a sample to yourself only. No strike is added. Works while
              Strike DMs is Off.
            </p>
            <button
              disabled={busy || dirty || conflict || testUncertain}
              onClick={() => void sendTest()}
            >
              Send test DM
            </button>
            {dirty && <p>Save or discard your changes before testing.</p>}
          </details>
        </>
      )}
      {notice && <p role="status">{notice}</p>}
      {testResult && (
        <p
          className={testError ? "notice error" : undefined}
          role={testError ? "alert" : "status"}
        >
          {testResult}
        </p>
      )}
      {(error || conflict) && (
        <button disabled={busy} onClick={() => void load()}>
          {dirty
            ? "Discard changes and refresh Strike DMs"
            : "Refresh Strike DMs"}
        </button>
      )}
    </section>
  );
}
