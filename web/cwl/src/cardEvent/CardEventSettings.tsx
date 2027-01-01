import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import LoadError from "../LoadError";
import { type RoleChoice } from "../RolePicker";
import RoleSelect from "../RoleSelect";
import Switch from "../rosterUi/Switch";
import useCardAccess from "./useCardAccess";
import { CARDS_API, type CardSettings } from "./types";

export default function CardEventSettings() {
  const { access, error: readError, refresh } = useCardAccess();
  const [roles, setRoles] = useState<RoleChoice[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const [optimistic, setOptimistic] = useState<CardSettings>();
  useEffect(() => {
    if (!access?.is_owner) return;
    const controller = new AbortController();
    void api<{ roles: RoleChoice[] }>(`${CARDS_API}/roles`, "GET", undefined, {
      signal: controller.signal,
    })
      .then((result) => setRoles(result.roles))
      .catch(() => {
        if (!controller.signal.aborted)
          setError("Could not load roles. Try again.");
      });
    return () => controller.abort();
  }, [access?.is_owner]);
  useEffect(() => {
    if (
      optimistic &&
      access?.settings &&
      access.settings.revision >= optimistic.revision &&
      !saving.current
    )
      setOptimistic(undefined);
  }, [access?.settings, optimistic]);
  const settings = optimistic || access?.settings;
  if (!access?.is_owner || !settings)
    return readError ? (
      <LoadError message={readError} onRetry={() => void refresh()} />
    ) : null;
  async function save(enabled: boolean, roleId: string | null) {
    if (!settings || saving.current) return;
    const previous = settings;
    saving.current = true;
    setBusy(true);
    setError("");
    setOptimistic({ ...settings, enabled, role_id: roleId });
    try {
      const next = await api<CardSettings>(`${CARDS_API}/settings`, "PATCH", {
        revision: settings.revision,
        enabled,
        role_id: roleId,
      });
      setOptimistic(next);
      window.dispatchEvent(new Event("card-event-changed"));
    } catch (cause) {
      setOptimistic(previous);
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not save Clash of Cards settings.",
      );
      await refresh();
      setOptimistic(undefined);
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  return (
    <section
      className="card-event-settings card"
      aria-labelledby="card-event-settings-title"
    >
      <h2 id="card-event-settings-title">Clash of Cards</h2>
      <div className="card-event-setting-row">
        <Switch
          label="Show Clash of Cards"
          aria-describedby={
            !settings.role_id ? "card-role-required" : undefined
          }
          checked={settings.enabled}
          disabled={busy || !settings.role_id}
          onChange={(enabled) => void save(enabled, settings.role_id)}
        />
        {!settings.role_id && (
          <p id="card-role-required">Select a role first.</p>
        )}
        <div>
          <RoleSelect
            roles={roles}
            value={settings.role_id || ""}
            disabled={busy}
            label="Who can open it"
            clearable={!settings.enabled}
            onChange={(id) => {
              if (!id && settings.enabled) {
                setError("Turn off Clash of Cards before clearing the role.");
                return;
              }
              void save(settings.enabled, id || null);
            }}
          />
        </div>
      </div>
      {busy && <p role="status">Saving…</p>}
      {error && (
        <LoadError
          message={error}
          onRetry={() => {
            setError("");
            void refresh();
          }}
        />
      )}
    </section>
  );
}
