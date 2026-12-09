import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import LoadError from "../LoadError";
import { message } from "../managementRequests";
import {
  ManagementRequestIds,
  type ManagementDocument,
} from "../serverManagement";
import Switch from "../rosterUi/Switch";

const endpoint = "/manage/operations/fwa_points/settings";
// A remounted view waits for a submitted save before reading its revision.
let pendingSave: Promise<ManagementDocument> | null = null;
function autoPostField(document: ManagementDocument | null) {
  return document && Array.isArray(document.fields)
    ? document.fields.find(
        (field) => field.key === "auto_post" && field.type === "boolean",
      )
    : undefined;
}
function usableDocument(document: ManagementDocument | null) {
  return (
    !!document &&
    !document.readonly &&
    ((typeof document.revision === "string" && document.revision.length > 0) ||
      (typeof document.revision === "number" &&
        Number.isFinite(document.revision))) &&
    autoPostField(document)?.readonly !== true &&
    typeof autoPostField(document)?.value === "boolean"
  );
}

export default function FamilyAutoPost({
  active,
  value,
  onSaved,
}: {
  active: boolean;
  value?: boolean;
  onSaved: () => Promise<void>;
}) {
  const [document, setDocument] = useState<ManagementDocument | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [denied, setDenied] = useState(false);
  const generation = useRef(0);
  const pending = useRef(false);
  const requests = useRef(new ManagementRequestIds());
  const refreshed = useRef(onSaved);
  refreshed.current = onSaved;
  async function load(turn: number, refreshSettledOverview = false) {
    const submitted = pendingSave;
    try {
      if (submitted) await submitted.catch(() => {});
      if (generation.current !== turn) return;
      const result = await api<ManagementDocument>(endpoint);
      if (generation.current !== turn) return;
      setDocument(result);
      setDenied(false);
      if (submitted && refreshSettledOverview && generation.current === turn)
        await refreshed.current();
    } catch (failure) {
      if (generation.current !== turn) return;
      setDocument(null);
      if (failure instanceof ApiError && [401, 403].includes(failure.status))
        setDenied(true);
      else setError(message(failure));
    }
  }
  useEffect(() => {
    const turn = ++generation.current;
    setDocument(null);
    setBusy(false);
    setDenied(false);
    if (active && typeof value === "boolean") void load(turn, true);
    return () => {
      ++generation.current;
    };
  }, [active, value]);
  async function save(next: boolean) {
    if (!active || pending.current || pendingSave || !usableDocument(document))
      return;
    if (autoPostField(document)?.value === next) return;
    pending.current = true;
    setBusy(true);
    setError("");
    const turn = ++generation.current;
    const revision = document!.revision;
    const values = { auto_post: next };
    const key = requests.current.key(endpoint, revision, values);
    const operation = api<ManagementDocument>(endpoint, "PATCH", {
      revision,
      values,
      request_id: requests.current.get(key),
    });
    pendingSave = operation;
    try {
      const result = await operation;
      if (pendingSave === operation) pendingSave = null;
      if (generation.current !== turn) return;
      setDocument(result);
      await onSaved();
    } catch (failure) {
      if (pendingSave === operation) pendingSave = null;
      if (generation.current !== turn) return;
      setError(message(failure));
      if (failure instanceof ApiError && [401, 403].includes(failure.status)) {
        setDocument(null);
        setDenied(true);
      } else if (failure instanceof ApiError && failure.status === 409) {
        setDocument(null);
        await load(turn);
        if (generation.current === turn) await onSaved();
      }
    } finally {
      if (pendingSave === operation) pendingSave = null;
      pending.current = false;
      if (generation.current === turn) setBusy(false);
    }
  }
  const checked = autoPostField(document)?.value;
  const state = denied
    ? undefined
    : typeof checked === "boolean"
      ? checked
      : value;
  return (
    <div className="overview-family-setting">
      {active && usableDocument(document) ? (
        <Switch
          className="log-switch"
          label="Auto-post"
          checked={checked === true}
          disabled={busy}
          onChange={(next) => void save(next)}
        />
      ) : (
        <span>
          {state === undefined
            ? "Auto-post unavailable"
            : state
              ? "Auto-post on"
              : "Auto-post off"}
        </span>
      )}
      <LoadError
        message={error}
        disabled={busy}
        onRetry={
          !denied && typeof value === "boolean"
            ? () => {
                setError("");
                void load(++generation.current);
              }
            : undefined
        }
      />
    </div>
  );
}
