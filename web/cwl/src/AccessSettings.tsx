import ListToolbar from "./rosterUi/ListToolbar";
import RefreshControl, { useRefreshTime } from "./RefreshControl";
import HelpButton from "./HelpButton";
import { countLabel } from "./countLabel";
import { searchInputProps } from "./inputProps";
import { formatDateTime } from "./format";
import useConfirmDialog from "./useConfirmDialog";
import LoadError from "./LoadError";
import CwlPageHeader from "./CwlPageHeader";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import MemberPicker, { type MemberOption } from "./MemberPicker";
import AccessPermissions from "./AccessPermissions";
import "./AccessSettings.css";
import DiscordIdentity, { discordIdentityName } from "./DiscordIdentity";
import DashboardIcon from "./DashboardIcon";
import { Button } from "./rosterUi/primitives";

type Grant = {
  kind: "user" | "role";
  id: string;
  label: string;
  permissions: string[];
  display_name?: string;
  username?: string;
  avatar_url?: string | null;
  identity_status?: "current" | "missing" | "unavailable";
};
type Permission = { id: string; label: string; description: string };
type AccessData = {
  revision: number;
  grants: Grant[];
  owners: string[];
  owner_identities?: Omit<Grant, "permissions">[];
  groups: { label: string; permissions: Permission[] }[];
  history: {
    at: string;
    actor_id: string;
    kind: string;
    subject_id: string;
    before: Grant | null;
    after: Grant | null;
  }[];
};
export default function AccessSettings({
  onDirty,
}: {
  onDirty?: (dirty: boolean) => void;
}) {
  const { confirm, dialog: confirmation } = useConfirmDialog();
  const [data, setData] = useState<AccessData | null>(null);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState<"user" | "role">("user");
  const [id, setId] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [members, setMembers] = useState<MemberOption[]>([]);
  const [choosing, setChoosing] = useState(false);
  const [roles, setRoles] = useState<{ id: string; name: string }[]>([]);
  const [roleSearch, setRoleSearch] = useState("");
  const [rolesLoading, setRolesLoading] = useState(false);
  const [roleError, setRoleError] = useState("");
  const [roleReload, setRoleReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const updatedAt = useRefreshTime(loading, !!data, error);
  const [notice, setNotice] = useState("");
  const [remove, setRemove] = useState<Grant | null>(null);
  const [editing, setEditing] = useState(false);
  const saving = useRef(false);
  const [conflict, setConflict] = useState(false);
  const sequence = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const current = data?.grants.find((g) => g.kind === kind && g.id === id);
  const dirty =
    JSON.stringify([...selected].sort()) !==
    JSON.stringify([...(current?.permissions || [])].sort());

  useEffect(() => {
    onDirty?.(dirty || busy);
    return () => onDirty?.(false);
  }, [dirty, busy, onDirty]);

  async function load() {
    const turn = ++sequence.current;
    setLoading(true);
    setError("");
    try {
      const result = await api<AccessData>("/access");
      if (turn === sequence.current) {
        setData(result);
        setConflict(false);
      }
    } catch (e) {
      if (turn !== sequence.current) return;
      if (e instanceof ApiError && [401, 403].includes(e.status)) setData(null);
      setError(e instanceof Error ? e.message : "Could not load access.");
    } finally {
      if (turn === sequence.current) setLoading(false);
    }
  }
  useEffect(() => {
    void load();
    return () => {
      sequence.current++;
    };
  }, []);
  useEffect(() => {
    if (!editing || !choosing || kind !== "role") return;
    let active = true;
    setRoleError("");
    setRolesLoading(true);
    api<{ roles: { id: string; name: string }[] }>("/access/roles")
      .then((result) => {
        if (active) setRoles(result.roles);
      })
      .catch((e) => {
        if (active) setRoleError(e.message);
      })
      .finally(() => {
        if (active) setRolesLoading(false);
      });
    return () => {
      active = false;
    };
  }, [editing, choosing, kind, roleReload]);
  useEffect(() => {
    const protect = (event: BeforeUnloadEvent) => {
      if (dirty || busy) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", protect);
    return () => window.removeEventListener("beforeunload", protect);
  }, [dirty, busy]);
  // Runs the step now, or after the person confirms discarding their edits.
  function leave(step: () => void) {
    if (saving.current) return;
    if (!dirty) return step();
    void confirm("Discard unsaved access changes?", "Discard").then(
      (confirmed) => {
        if (confirmed) step();
      },
    );
  }
  function edit(grant?: Grant) {
    leave(() => {
      setKind(grant?.kind || "user");
      setId(grant?.id || "");
      setSelected(grant?.permissions || []);
      setChoosing(!grant);
      setEditing(true);
      setRemove(null);
      setError("");
      setNotice("");
      setConflict(false);
      requestAnimationFrame(() => heading.current?.focus());
    });
  }
  async function save(target: Grant | null = null) {
    if (!data || saving.current || conflict) return;
    saving.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api<AccessData>("/access", "POST", {
        revision: data.revision,
        kind: target?.kind || kind,
        id: target?.id || id,
        permissions: target ? null : selected,
      });
      setData(result);
      setEditing(false);
      setId("");
      setSelected([]);
      setRemove(null);
      requestAnimationFrame(() =>
        document.getElementById("access-list-title")?.focus(),
      );
      setNotice(
        target
          ? "Access entry removed. Other user or role grants still apply."
          : "Access saved. Only the selected actions are granted.",
      );
    } catch (e) {
      if (e instanceof ApiError && [401, 403].includes(e.status)) {
        setData(null);
        setEditing(false);
      }
      setConflict(e instanceof ApiError && e.status === 409);
      setError(
        e instanceof ApiError && e.status === 409
          ? "Access changed while you were editing. Your selections are kept. Review the latest access before saving again."
          : e instanceof Error
            ? e.message
            : "Save could not be confirmed. Refresh access before trying again.",
      );
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  function closeEditor() {
    leave(() => {
      setEditing(false);
      setChoosing(false);
      setSelected([]);
      setId("");
      setRemove(null);
      requestAnimationFrame(() =>
        document.getElementById("access-list-title")?.focus(),
      );
    });
  }
  function choose(next: string) {
    leave(() => {
      setId(next);
      setSelected(
        data?.grants.find((grant) => grant.kind === kind && grant.id === next)
          ?.permissions || [],
      );
    });
  }
  const picked = members.find(
    (member) => member.id === id || member.value === id,
  );
  const rawTitle =
    current?.display_name ||
    picked?.display_name ||
    (kind === "role" ? roles.find((role) => role.id === id)?.name : "") ||
    (current?.label !== id ? current?.label : "") ||
    (kind === "role" ? "Unknown role" : "Identity unavailable");
  const title =
    kind === "user"
      ? discordIdentityName(id, current || picked, rawTitle) ||
        "Identity unavailable"
      : rawTitle;
  const username = current?.username || picked?.username;
  const matches =
    data?.grants.filter((grant) =>
      [grant.display_name, grant.username, grant.label, grant.id]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
    ) || [];
  const labels = Object.fromEntries(
    data?.groups.flatMap((g) => g.permissions.map((p) => [p.id, p.label])) ||
      [],
  );
  function refreshAccess() {
    leave(() => {
      setEditing(false);
      setSelected([]);
      setId("");
      void load();
    });
  }
  return (
    <div className={`access-workspace ${editing ? "access-editing" : ""}`}>
      {confirmation}
      <CwlPageHeader
        help={
          <HelpButton title="About Staff access">
            <p>
              <strong>Entries</strong> Select a person or role to review their
              access.
            </p>
            <p>
              <strong>Permissions</strong> Select the areas they can manage.
            </p>
            <p>
              <strong>Save</strong> Review your changes, then save access.
            </p>
          </HelpButton>
        }
        title={<h1>Staff access</h1>}
        description="Select a person or role, select what they can do, then save."
      >
        <RefreshControl
          updatedAt={updatedAt}
          busy={loading}
          disabled={busy}
          onRefresh={refreshAccess}
          showRefresh={!error}
        />
      </CwlPageHeader>
      <div className="access-toolbar">
        <span>
          {data
            ? `${data.grants.length} access entries · ${data.owners.length} protected owners`
            : "Staff permissions"}
        </span>
      </div>
      <LoadError
        message={error}
        note="Try again to check saved permissions."
        disabled={busy || loading}
        onRetry={refreshAccess}
      />
      {notice && (
        <div className="notice success" role="status">
          {notice}
        </div>
      )}
      {loading && <p role="status">Loading access…</p>}
      {data && (
        <div className="access-layout">
          <section className="access-directory" aria-label="People and roles">
            <h2 id="access-list-title" tabIndex={-1}>
              People &amp; roles
            </h2>
            <button
              className={editing ? undefined : "primary"}
              disabled={busy || loading}
              onClick={() => edit()}
            >
              + Add access
            </button>
            <ListToolbar
              search={
                <div className="roster-ui roster-ui-input">
                  <div className="roster-ui-input-control">
                    <input
                      aria-label="Find existing access"
                      {...searchInputProps}
                      type="search"
                      value={search}
                      onChange={(event) => setSearch(event.target.value)}
                      placeholder="Name, username or ID"
                    />
                  </div>
                </div>
              }
            />
            {!matches.length && (
              <p>
                {data.grants.length
                  ? "No matching entries."
                  : "No staff added yet. Select Add access."}
              </p>
            )}
            {matches.map((grant) => (
              <button
                className="access-person"
                key={`${grant.kind}:${grant.id}`}
                disabled={busy || loading}
                aria-pressed={editing && kind === grant.kind && id === grant.id}
                onClick={() => edit(grant)}
              >
                {grant.kind === "user" ? (
                  <span className="access-person-info">
                    <DiscordIdentity
                      userId={grant.id}
                      displayName={
                        grant.display_name ||
                        (grant.label !== grant.id ? grant.label : undefined)
                      }
                      resolvedMember={{
                        id: grant.id,
                        display_name: grant.display_name,
                        username: grant.username,
                        avatar_url: grant.avatar_url,
                      }}
                      variant="compact"
                      contact={false}
                    />
                    <small>
                      {countLabel(grant.permissions.length, "action")}
                    </small>
                  </span>
                ) : (
                  <>
                    <DashboardIcon name="shield" />
                    <span className="access-person-info">
                      <strong>
                        {grant.display_name ||
                          (grant.label !== grant.id
                            ? grant.label
                            : "Unknown role")}
                      </strong>
                      <small>Role · {grant.permissions.length} actions</small>
                    </span>
                  </>
                )}
              </button>
            ))}
            <details className="access-owners">
              <summary>Protected owners · {data.owners.length}</summary>
              <p>Only these owners can change dashboard access.</p>
              {data.owners.map((owner) => {
                const identity = data.owner_identities?.find(
                  (item) => item.id === owner,
                );
                return (
                  <div className="access-owner" key={owner}>
                    <div>
                      <DiscordIdentity
                        userId={owner}
                        displayName={
                          identity?.display_name || "Protected owner"
                        }
                        resolvedMember={identity || null}
                        variant="compact"
                        contact={false}
                        diagnostics
                      />
                      {identity?.identity_status !== "current" && (
                        <small>
                          {identity?.identity_status === "missing"
                            ? "Not found in this server."
                            : "Discord identity unavailable. Refresh to retry."}
                        </small>
                      )}
                    </div>
                  </div>
                );
              })}
            </details>
          </section>
          <section className="access-editor" aria-label="Permission editor">
            {!editing ? (
              <div className="access-empty">
                <h2>Select whose access to manage</h2>
                <p>
                  Select an existing person or role, or add someone by searching
                  their Discord name.
                </p>
                <p>
                  CWL covers Main and Lazy. Clan management applies to all
                  family clans.
                </p>
              </div>
            ) : (
              <>
                <button
                  className="access-back"
                  disabled={busy}
                  onClick={closeEditor}
                >
                  ← Back to people &amp; roles
                </button>
                <h2 ref={heading} tabIndex={-1}>
                  {choosing ? "Select a person or role" : title}
                </h2>
                {choosing ? (
                  <>
                    <fieldset disabled={busy}>
                      <legend>Who gets access?</legend>
                      <div className="access-subject">
                        <label>
                          <input
                            type="radio"
                            checked={kind === "user"}
                            onChange={() => {
                              leave(() => {
                                setKind("user");
                                setId("");
                                setSelected([]);
                              });
                            }}
                          />
                          Person
                        </label>
                        <label>
                          <input
                            type="radio"
                            checked={kind === "role"}
                            onChange={() => {
                              leave(() => {
                                setKind("role");
                                setId("");
                                setSelected([]);
                              });
                            }}
                          />
                          Discord role
                        </label>
                      </div>
                    </fieldset>
                    {kind === "user" ? (
                      <MemberPicker
                        compactSelection
                        label="Staff member"
                        value={id}
                        disabled={busy}
                        showRoles={false}
                        onOptions={(rows) =>
                          setMembers((old) => [
                            ...new Map(
                              [...old, ...rows].map((row) => [row.id, row]),
                            ).values(),
                          ])
                        }
                        onChange={(value) => choose(String(value || ""))}
                      />
                    ) : (
                      <div className="access-role-picker">
                        <label>
                          Search roles
                          <input
                            {...searchInputProps}
                            type="search"
                            value={roleSearch}
                            onChange={(event) =>
                              setRoleSearch(event.target.value)
                            }
                            placeholder="Type a role name"
                          />
                        </label>
                        {roleError ? (
                          <LoadError
                            message={roleError}
                            onRetry={() => setRoleReload((value) => value + 1)}
                          />
                        ) : (
                          <div className="access-role-results">
                            {roles
                              .filter((role) =>
                                role.name
                                  .toLowerCase()
                                  .includes(roleSearch.toLowerCase()),
                              )
                              .map((role) => (
                                <button
                                  key={role.id}
                                  aria-pressed={id === role.id}
                                  onClick={() => choose(role.id)}
                                >
                                  <strong>{role.name}</strong>
                                </button>
                              ))}
                            {rolesLoading && (
                              <p role="status">Loading roles…</p>
                            )}
                            {!rolesLoading && !roles.length && (
                              <p>No available roles.</p>
                            )}
                            {!!roles.length &&
                              !roles.some((role) =>
                                role.name
                                  .toLowerCase()
                                  .includes(roleSearch.toLowerCase()),
                              ) && <p>No matching roles.</p>}
                          </div>
                        )}
                      </div>
                    )}
                    {id && (
                      <p>
                        Selected: <strong>{title}</strong>
                      </p>
                    )}
                    {kind === "user" && data.owners.includes(id) && (
                      <p role="status">
                        This is a protected owner. Their access cannot be
                        edited.
                      </p>
                    )}
                    <button
                      className="primary"
                      disabled={
                        !id ||
                        busy ||
                        (kind === "role" && (rolesLoading || !!roleError)) ||
                        (kind === "user" && data.owners.includes(id))
                      }
                      onClick={() => {
                        setChoosing(false);
                        requestAnimationFrame(() => heading.current?.focus());
                      }}
                    >
                      Select permissions{" "}
                      <ArrowRight size={16} aria-hidden="true" />
                    </button>
                  </>
                ) : (
                  <>
                    <div className="access-identity-header">
                      {kind === "user" ? (
                        <DiscordIdentity
                          userId={id}
                          displayName={title}
                          resolvedMember={{
                            id,
                            display_name:
                              current?.display_name || picked?.display_name,
                            username,
                            avatar_url:
                              current?.avatar_url || picked?.avatar_url,
                          }}
                          contact={false}
                          diagnostics
                        />
                      ) : (
                        <>
                          <DashboardIcon name="shield" />
                          <p className="access-identity">Discord role</p>
                        </>
                      )}
                    </div>
                    {current && current.identity_status !== "current" && (
                      <p className="inline-reason">
                        {current.identity_status === "missing"
                          ? "Not found in this server. Saved access remains until removed."
                          : "Live identity unavailable. Refresh access to retry."}
                      </p>
                    )}
                    {kind === "user" && (
                      <a
                        href={`https://discord.com/users/${id}`}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open Discord profile{" "}
                        <ArrowUpRight size={16} aria-hidden="true" />
                      </a>
                    )}
                    <p>
                      CWL includes Main and Lazy. Clan permissions apply to all
                      clans. A person gets the access given to the person and
                      the access given to their roles.
                    </p>
                    {dirty && (
                      <div className="access-change-summary" role="status">
                        <strong>Changes to save</strong>
                        <p>
                          {selected.filter(
                            (p) => !current?.permissions.includes(p),
                          ).length
                            ? "Enable: " +
                              selected
                                .filter(
                                  (p) => !current?.permissions.includes(p),
                                )
                                .map((p) => labels[p] || p)
                                .join(", ")
                            : "No new actions."}
                        </p>
                        {current?.permissions.some(
                          (p) => !selected.includes(p),
                        ) && (
                          <p>
                            Remove:{" "}
                            {current.permissions
                              .filter((p) => !selected.includes(p))
                              .map((p) => labels[p] || p)
                              .join(", ")}
                          </p>
                        )}
                      </div>
                    )}
                    <AccessPermissions
                      groups={data.groups}
                      selected={selected}
                      disabled={busy || loading}
                      onChange={setSelected}
                    />
                    <p className="small">
                      Only owners can manage access. The controls in this
                      section give only the actions listed here.
                    </p>
                    {current && (
                      <button
                        disabled={busy || dirty || conflict}
                        onClick={() => setRemove(current)}
                      >
                        Remove this access entry
                      </button>
                    )}
                    {remove && (
                      <div
                        className="notice error access-remove-confirm"
                        role="alert"
                      >
                        <p>
                          Remove access for <strong>{title}</strong>? Other role
                          or user grants still apply.
                        </p>
                        <div className="access-remove-actions">
                          <button
                            disabled={busy}
                            onClick={() => setRemove(null)}
                          >
                            Cancel removal
                          </button>
                          <Button
                            variant="danger"
                            disabled={busy || conflict}
                            onClick={() => void save(remove)}
                          >
                            Confirm removal
                          </Button>
                        </div>
                      </div>
                    )}
                    {!remove && (
                      <div className="access-savebar">
                        <span role="status">
                          {dirty ? "Unsaved changes" : "No unsaved changes"} ·{" "}
                          {countLabel(selected.length, "action")}
                        </span>
                        <div>
                          <button
                            disabled={busy || !dirty}
                            onClick={() => {
                              setSelected(current?.permissions || []);
                              setRemove(null);
                            }}
                          >
                            Reset
                          </button>
                          <button
                            className={dirty ? "primary" : undefined}
                            disabled={
                              busy ||
                              loading ||
                              conflict ||
                              !dirty ||
                              !selected.length ||
                              (kind === "user" && data.owners.includes(id))
                            }
                            onClick={() => void save()}
                          >
                            {busy ? "Saving…" : "Save access"}
                          </button>
                        </div>
                        {!selected.length && (
                          <small>
                            Select an action to save. To revoke an existing
                            entry, use Remove this access entry.
                          </small>
                        )}
                      </div>
                    )}
                  </>
                )}
              </>
            )}
          </section>
        </div>
      )}
      {data && !editing && (
        <details className="access-history">
          <summary>Access history · latest 200 changes</summary>
          {data.history.length ? (
            [...data.history].reverse().map((row, i) => (
              <p key={i}>
                <strong>
                  {row.after ? "Saved" : "Removed"}{" "}
                  {row.after?.label || row.before?.label || "Access entry"}
                </strong>
                <br />
                <small>
                  {formatDateTime(new Date(row.at))} · Owner{" "}
                  <DiscordIdentity
                    userId={row.actor_id}
                    resolvedMember={
                      data.owner_identities?.find(
                        (owner) => owner.id === row.actor_id,
                      ) || null
                    }
                    variant="compact"
                    contact={false}
                  />
                </small>
                <br />
                {row.after?.permissions
                  .map((p) => labels[p] || p)
                  .join(" · ") || "Entry removed"}
              </p>
            ))
          ) : (
            <p>No changes recorded yet.</p>
          )}
        </details>
      )}
    </div>
  );
}
