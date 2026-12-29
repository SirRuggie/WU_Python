import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import RoleSelect from "./RoleSelect";
import ConfirmDialog from "./ConfirmDialog";
import type { RoleChoice } from "./CommandExtras";
import { useDashboardPermission } from "./DashboardPermissions";
import { Button } from "./rosterUi/primitives";
import "./CwlPoolRoles.css";
import { countLabel } from "./countLabel";
import type { RoleWorkState, RoleWorkStatus } from "./CwlRoleWorkWarning";

type Pool = "main" | "lazy";
type Setting = {
  pool: Pool;
  role_id: string | null;
  revision: number;
  member_basis: string;
  member_count: number;
  progress: Record<string, number>;
  failure: string | null;
  scanning?: boolean;
};
type State = {
  pools: Setting[];
  roles?: RoleChoice[];
  saved_roles?: Partial<Record<Pool, { name: string; allowed: boolean }>>;
  roles_error?: string;
  worker_warning?: string;
  work_state?: RoleWorkState;
  waiting?: number;
  unverified?: Partial<Record<Pool, number>>;
  unverified_count?: number;
};
function validState(value: State) {
  return (
    !!value &&
    Array.isArray(value.pools) &&
    value.pools.length === 2 &&
    new Set(value.pools.map((row) => row?.pool)).size === 2 &&
    value.pools.every(
      (row) =>
        row &&
        ["main", "lazy"].includes(row.pool) &&
        (row.role_id === null || typeof row.role_id === "string") &&
        Number.isSafeInteger(row.revision) &&
        row.revision >= 0 &&
        Number.isSafeInteger(row.member_count) &&
        row.member_count >= 0 &&
        typeof row.member_basis === "string" &&
        !!row.progress &&
        typeof row.progress === "object" &&
        Object.values(row.progress).every(
          (count) => Number.isSafeInteger(count) && count >= 0,
        ) &&
        (row.failure === null || typeof row.failure === "string"),
    ) &&
    (value.roles === undefined ||
      (Array.isArray(value.roles) &&
        value.roles.every(
          (role) =>
            typeof role.id === "string" && typeof role.name === "string",
        ))) &&
    (value.saved_roles === undefined ||
      (!!value.saved_roles &&
        typeof value.saved_roles === "object" &&
        Object.values(value.saved_roles).every(
          (role) =>
            !!role &&
            typeof role.name === "string" &&
            typeof role.allowed === "boolean",
        ))) &&
    (value.roles_error === undefined ||
      typeof value.roles_error === "string") &&
    (value.worker_warning === undefined ||
      typeof value.worker_warning === "string") &&
    (value.work_state === undefined ||
      ["ok", "paused", "unavailable"].includes(value.work_state))
  );
}
const title = (pool: Pool) => (pool === "main" ? "Main" : "Lazy");
const nothing = () => {};

export default function CwlPoolRoles({
  onBusy = nothing,
  onDirty = nothing,
  onWorkStatus = nothing,
  onRestarted = nothing,
}: {
  onBusy?: (value: boolean) => void;
  onDirty?: (value: boolean) => void;
  onWorkStatus?: (value: RoleWorkStatus | null) => void;
  onRestarted?: (opener: HTMLElement | null) => void;
}) {
  const allowed = useDashboardPermission("cwl_settings");
  const [data, setData] = useState<State>();
  const [drafts, setDrafts] = useState<Partial<Record<Pool, string>>>({});
  const [confirmation, setConfirmation] = useState<{
    row: Setting;
    role: string;
  }>();
  const [restartReview, setRestartReview] = useState<State>();
  const [restartNeedsRead, setRestartNeedsRead] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [restartError, setRestartError] = useState("");
  const restartErrorState = useRef<RoleWorkState | undefined>(undefined);
  const [notice, setNotice] = useState("");
  const sequence = useRef(0);
  const choosing = useRef(false);
  const choicesRequested = useRef(false);
  const [choicesLoaded, setChoicesLoaded] = useState(false);
  const [choicesLoading, setChoicesLoading] = useState(false);
  const opener = useRef<HTMLElement | null>(null);
  const pending = useRef(false);
  const mounted = useRef(true);
  const dirty = !!data?.pools.some(
    (row) =>
      drafts[row.pool] !== undefined &&
      drafts[row.pool] !== (row.role_id || ""),
  );
  useEffect(() => {
    if (!allowed || !data?.work_state) {
      onWorkStatus(null);
      return;
    }
    onWorkStatus({
      state: data.work_state,
      waiting:
        Number.isSafeInteger(data.waiting) && data.waiting! >= 0
          ? data.waiting!
          : null,
      restart: () => {
        if (pending.current || restartNeedsRead) return;
        opener.current =
          document.activeElement instanceof HTMLElement
            ? document.activeElement
            : null;
        setRestartError("");
        restartErrorState.current = undefined;
        setRestartReview(data);
      },
      restarting: loading || saving || restartNeedsRead,
      error: restartError || undefined,
      notice: notice.startsWith("Role work restarted.") ? notice : undefined,
    });
  }, [
    allowed,
    data,
    loading,
    saving,
    restartNeedsRead,
    notice,
    restartError,
    onWorkStatus,
  ]);
  useEffect(() => () => onWorkStatus(null), [onWorkStatus]);
  useEffect(() => {
    onBusy(saving);
    return () => onBusy(false);
  }, [saving, onBusy]);
  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);

  function failure(cause: unknown) {
    if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
      setData(undefined);
      setDrafts({});
      setConfirmation(undefined);
      setRestartReview(undefined);
      setChoicesLoaded(false);
      choicesRequested.current = false;
    }
    setError(
      cause instanceof Error ? cause.message : "Could not load CWL roles.",
    );
  }
  async function read(
    status = false,
    choices = false,
    preserveRestartError = false,
  ) {
    const generation = ++sequence.current;
    const result = await api<State>(
      "/pool-roles" + (choices ? "?choices=1" : status ? "?status=1" : ""),
    );
    if (!mounted.current || generation !== sequence.current) return undefined;
    if (!validState(result) || (choices && !Array.isArray(result.roles)))
      throw new Error("Could not load CWL roles.");
    if (restartErrorState.current !== undefined) {
      if (
        !preserveRestartError &&
        result.work_state !== restartErrorState.current
      )
        setRestartError("");
      restartErrorState.current = result.work_state;
    }
    setData((previous) => ({
      ...result,
      roles: result.roles || previous?.roles || [],
      saved_roles: result.saved_roles || previous?.saved_roles,
      roles_error:
        result.roles === undefined ? previous?.roles_error : result.roles_error,
    }));
    return result;
  }
  async function openChoices() {
    if (choosing.current || choicesLoaded || !allowed) return;
    choicesRequested.current = true;
    choosing.current = true;
    setChoicesLoading(true);
    try {
      const result = await read(false, true);
      if (result && !result.roles_error) setChoicesLoaded(true);
    } catch (cause) {
      if (mounted.current) {
        if (cause instanceof ApiError && [401, 403].includes(cause.status))
          failure(cause);
        else
          setError(
            "Role choices unavailable. Refresh or turn off a saved role.",
          );
      }
    } finally {
      choosing.current = false;
      if (mounted.current) setChoicesLoading(false);
    }
  }
  async function refresh() {
    setRestartError("");
    restartErrorState.current = undefined;
    setLoading(true);
    try {
      const latest = await read(false, choicesRequested.current);
      if (latest) {
        setRestartNeedsRead(false);
        setError("");
      }
    } catch (cause) {
      if (mounted.current) failure(cause);
    } finally {
      if (mounted.current) setLoading(false);
    }
  }
  useEffect(() => {
    mounted.current = true;
    if (allowed) void refresh();
    else {
      setChoicesLoaded(false);
      choicesRequested.current = false;
      setData(undefined);
      setDrafts({});
      setConfirmation(undefined);
    }
    return () => {
      mounted.current = false;
      sequence.current++;
    };
  }, [allowed]);
  const active =
    (data?.work_state && data.work_state !== "ok") ||
    data?.pools.some(
      (row) =>
        row.scanning ||
        (row.progress.pending || 0) + (row.progress.leased || 0) > 0,
    );
  useEffect(() => {
    if (!allowed || !active || saving || confirmation || restartReview) return;
    let stopped = false,
      running = false;
    const timer = window.setInterval(async () => {
      if (
        stopped ||
        running ||
        pending.current ||
        choosing.current ||
        document.visibilityState === "hidden"
      )
        return;
      running = true;
      try {
        const latest = await read(true);
        if (latest) setRestartNeedsRead(false);
      } catch (cause) {
        if (!stopped) failure(cause);
      } finally {
        running = false;
      }
    }, 5000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [allowed, active, saving, confirmation, restartReview]);

  async function restart() {
    if (pending.current || !allowed || !restartReview) return;
    pending.current = true;
    setSaving(true);
    setError("");
    setNotice("");
    setRestartReview(undefined);
    const reviewed = restartReview;
    const generation = ++sequence.current;
    try {
      const result = await api<State>("/pool-roles/restart", "POST", {
        pools: reviewed.pools.map(({ pool, revision, member_basis }) => ({
          pool,
          revision,
          member_basis,
        })),
      });
      if (!mounted.current || generation !== sequence.current) return;
      if (
        !validState(result) ||
        !result.unverified ||
        Object.keys(result.unverified).length !== 2 ||
        !Number.isSafeInteger(result.unverified_count) ||
        result.unverified_count! < 0 ||
        (["main", "lazy"] as const).some(
          (pool) =>
            !Number.isSafeInteger(result.unverified![pool]) ||
            result.unverified![pool]! < 0,
        )
      )
        throw new Error(
          "Restart could not be confirmed. Refresh roles before trying again.",
        );
      const count = result.unverified_count!;
      setData((previous) => ({
        ...result,
        roles: previous?.roles,
        saved_roles: previous?.saved_roles,
        roles_error: previous?.roles_error,
      }));
      setNotice(
        "Role work restarted." +
          (count === 1
            ? " 1 member was not checked. Check their role in Discord."
            : count > 1
              ? ` ${count} members were not checked. Check their roles in Discord.`
              : ""),
      );
      setRestartNeedsRead(false);
      onRestarted(opener.current);
    } catch (cause) {
      if (!mounted.current) return;
      if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
        failure(cause);
      } else {
        const reason =
          cause instanceof Error
            ? cause.message
            : "Could not restart role work.";
        setRestartError(
          cause instanceof ApiError && cause.status === 409
            ? reason
            : `Restart is not confirmed. ${reason}`,
        );
        restartErrorState.current = data?.work_state;
        setRestartNeedsRead(true);
        try {
          const latest = await read(true, false, true);
          if (latest) setRestartNeedsRead(false);
        } catch (readCause) {
          if (
            mounted.current &&
            readCause instanceof ApiError &&
            [401, 403].includes(readCause.status)
          )
            failure(readCause);
          // A confirmed read must precede another restart attempt.
        }
      }
    } finally {
      pending.current = false;
      if (mounted.current) setSaving(false);
    }
  }

  async function review(pool: Pool, trigger: HTMLElement) {
    opener.current = trigger;
    if (pending.current) return;
    pending.current = true;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const clearing =
        (drafts[pool] ??
          data?.pools.find((row) => row.pool === pool)?.role_id ??
          "") === "";
      const latest = await read(clearing);
      const row = latest?.pools.find((item) => item.pool === pool);
      if (row)
        setConfirmation({ row, role: drafts[pool] ?? row.role_id ?? "" });
    } catch (cause) {
      if (mounted.current) failure(cause);
    } finally {
      pending.current = false;
      if (mounted.current) setLoading(false);
    }
  }
  async function save() {
    if (pending.current || !confirmation || !allowed) return;
    pending.current = true;
    setSaving(true);
    setError("");
    const generation = ++sequence.current;
    const choice = confirmation;
    setConfirmation(undefined);
    try {
      const result = await api<State>("/pool-roles", "POST", {
        pool: choice.row.pool,
        role_id: choice.role || null,
        revision: choice.row.revision,
        member_basis: choice.row.member_basis,
      });
      if (!mounted.current || generation !== sequence.current) return;
      if (!validState(result))
        throw new Error(
          "Save could not be confirmed. Refresh roles before trying again.",
        );
      setData((previous) => ({
        ...result,
        roles: result.roles || previous?.roles || [],
        saved_roles: result.saved_roles || previous?.saved_roles,
        roles_error:
          result.roles === undefined
            ? previous?.roles_error
            : result.roles_error,
      }));
      setDrafts((current) => {
        const next = { ...current };
        delete next[choice.row.pool];
        return next;
      });
      setNotice(
        choice.role
          ? "Role saved. Updates are queued."
          : "Role turned off. Existing roles stay.",
      );
    } catch (cause) {
      if (mounted.current) failure(cause);
    } finally {
      pending.current = false;
      if (mounted.current) setSaving(false);
    }
  }
  if (!allowed) return null;
  return (
    <section className="cwl-pool-roles" aria-label="CWL roles">
      <div className="cwl-pool-role-heading">
        <h2>CWL roles</h2>
        <Button disabled={loading || saving} onClick={() => void refresh()}>
          Refresh roles
        </Button>
      </div>
      <p>
        Optional. Blank means off. Roles are removed from everyone on the 16th
        at midnight UTC.
      </p>
      {loading && <p role="status">Loading roles…</p>}
      {error && <p role="alert">{error}</p>}
      {data?.worker_warning &&
        (!data.work_state || data.work_state === "ok") && (
          <p role="status">{data.worker_warning}</p>
        )}
      {data?.roles_error && <p role="status">{data.roles_error}</p>}
      {notice &&
        (onWorkStatus === nothing ||
          !notice.startsWith("Role work restarted.")) && (
          <p role="status">{notice}</p>
        )}
      {data?.pools
        .slice()
        .sort((a, b) => Number(a.pool !== "main") - Number(b.pool !== "main"))
        .map((row) => {
          const selected = drafts[row.pool] ?? row.role_id ?? "";
          const progress = row.progress;
          const done = (progress.done || 0) + (progress.failed || 0);
          const total = Object.values(progress).reduce((a, b) => a + b, 0);
          return (
            <fieldset className="cwl-pool-role" key={row.pool}>
              <legend>{title(row.pool)}</legend>
              <RoleSelect
                label={title(row.pool) + " role"}
                roles={data.roles || []}
                unavailableLabel={
                  data.saved_roles?.[row.pool]?.name || "Saved role"
                }
                value={selected}
                disabled={loading || saving}
                onOpen={() => void openChoices()}
                onChange={(value) =>
                  setDrafts((old) => ({ ...old, [row.pool]: value }))
                }
              />
              {row.role_id &&
                data.saved_roles?.[row.pool]?.allowed === false && (
                  <p role="status">
                    Saved role is no longer eligible. Select another role or
                    turn it off.
                  </p>
                )}
              <Button
                disabled={
                  loading ||
                  saving ||
                  choicesLoading ||
                  selected === (row.role_id || "")
                }
                onClick={(event) => void review(row.pool, event.currentTarget)}
              >
                Save {title(row.pool)} role
              </Button>
              <p role="status">
                {row.scanning
                  ? "Checking role holders…"
                  : total
                    ? `${done} of ${total} done${progress.failed ? ` · ${progress.failed} failed` : ""}`
                    : row.failure
                      ? "Needs attention."
                      : row.role_id
                        ? "Role is on."
                        : "Off."}
                {row.failure && ` · ${row.failure}`}
              </p>
            </fieldset>
          );
        })}
      {restartReview && (
        <ConfirmDialog
          returnFocus={() =>
            opener.current?.isConnected
              ? opener.current
              : document.querySelector<HTMLElement>(".seasons-page h1")
          }
          heading="Restart role work?"
          text="Checks the CWL roles of signed-up members again."
          confirmLabel="Restart role work"
          disabled={saving}
          onCancel={() => setRestartReview(undefined)}
          onConfirm={() => void restart()}
        />
      )}
      {confirmation && (
        <ConfirmDialog
          returnFocus={() => opener.current}
          heading={title(confirmation.row.pool) + " CWL role"}
          text={
            confirmation.role
              ? `Adds role to ${countLabel(confirmation.row.member_count, "member")}`
              : "Turn off this role? Existing roles stay."
          }
          confirmLabel={confirmation.role ? "Save role" : "Turn off role"}
          cancelLabel="Keep current setting"
          disabled={saving}
          onCancel={() => setConfirmation(undefined)}
          onConfirm={() => void save()}
        />
      )}
    </section>
  );
}
