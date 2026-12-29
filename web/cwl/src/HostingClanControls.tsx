import { identifierInputProps, searchInputProps } from "./inputProps";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import ListToolbar from "./rosterUi/ListToolbar";
import useChoiceRail from "./useChoiceRail";
import "./SectionTabs.css";
import "./ChoiceGroupLayout.css";
import { Archive, Plus, Search } from "lucide-react";
import { api, ApiError, type Pool } from "./api";
import type { RosterClan, RosterSnapshot } from "./roster";
import { useDashboardPermission } from "./DashboardPermissions";
import ActionPanel from "./ActionPanel";
import ConfirmDialog from "./ConfirmDialog";
import ClanRulesFields from "./ClanRulesFields";
import {
  clanRulesDraft,
  sameClanRulesDraft,
  assignedPlayersReason,
  hasClanRules,
  validateClanRules,
  type ClanRulesDraft,
} from "./clanSettingsModel";
import { Button, Input } from "./rosterUi/primitives";
import "./HostingClanControls.css";

type Choice = {
  tag: string;
  name: string;
  awaiting?: boolean;
  archived?: boolean;
};
export type HostingClanAttempt = { choice: Choice; confirmed: boolean };
export function availableFamily(clans: Choice[], hosts: RosterClan[]) {
  const existing = new Set(
    hosts.filter((item) => !item.archived).map((item) => item.tag),
  );
  return clans.filter((item) => !item.awaiting && !existing.has(item.tag));
}

function emptyHost(choice: Choice): RosterClan {
  return {
    ...choice,
    pool: null,
    capacity: null,
    effective_capacity: 30,
    min_weight: null,
    max_weight: null,
    assigned_count: 0,
    archived: false,
  };
}

export default function HostingClanControls({
  clans,
  seasonId,
  attempts: providedAttempts,
  pool = "main",
  toolbarScope,
  toolbarActions,
  onChanged,
  onBusy,
  onFamily,
  onAdded,
  onNotice,
  onDirty,
  onLeave,
  disabled: providedDisabled,
  eligibilityUnavailable = false,
}: {
  clans: RosterClan[];
  seasonId?: string;
  attempts?: Map<string, HostingClanAttempt>;
  pool?: Pool;
  eligibilityUnavailable?: boolean;
  toolbarScope?: ReactNode;
  toolbarActions?: ReactNode;
  onChanged: () => Promise<RosterSnapshot | void>;
  onBusy: (value: boolean) => void;
  onFamily?: () => void;
  onAdded?: (clan: RosterClan) => void;
  onNotice?: (text: string | null) => void;
  onDirty?: (dirty: boolean) => void;
  onLeave?: (action: () => void) => boolean;
  disabled: boolean;
}) {
  const disabled =
    providedDisabled ||
    eligibilityUnavailable ||
    clans.some((clan) => clan.eligibility_unavailable);
  const canSettings = useDashboardPermission("cwl_settings");
  const canRoster = useDashboardPermission("cwl_roster");
  const canSignups = useDashboardPermission("cwl_signups");
  const allowed = canSettings && (canRoster || canSignups);
  const setupAllowed = canSettings && canRoster && !!seasonId;
  const permission = useRef({ allowed, setupAllowed });
  permission.current = { allowed, setupAllowed };
  const familyAllowed = useDashboardPermission("clans");
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"family" | "tag">("family");
  const modeTabs = useChoiceRail<HTMLDivElement>(mode);
  const [family, setFamily] = useState<Choice[]>([]);
  const [directory, setDirectory] = useState<Choice[] | null>(null);
  const [directoryLoading, setDirectoryLoading] = useState(false);
  const [search, setSearch] = useState("");
  const [tag, setTag] = useState("");
  const [choice, setChoice] = useState<Choice | null>(null);
  const [draft, setDraft] = useState<ClanRulesDraft>({
    pool,
    capacity: "",
    min: "",
    max: "",
  });
  const [base, setBase] = useState(draft);
  const [posted, setPosted] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [partialFailure, setPartialFailure] = useState(false);
  const [hasSavedRules, setHasSavedRules] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [familyLoading, setFamilyLoading] = useState(false);
  const [familyError, setFamilyError] = useState("");
  const [lookupError, setLookupError] = useState("");
  const lookupErrorId = useId();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pendingSelection, setPendingSelection] = useState<(() => void) | null>(
    null,
  );
  const generation = useRef(0);
  const submitted = useRef(false);
  const mounted = useRef(true);
  const addedHost = useRef<RosterClan | null>(null);
  const rulesSaved = useRef(false);
  const settingsUncertain = useRef(false);
  const selectedFocus = useRef(false);
  const selectionInputFocus = useRef(false);
  const familySearch = useRef<HTMLInputElement>(null);
  const tagInput = useRef<HTMLInputElement>(null);
  const selectedElement = useRef<HTMLDivElement>(null);
  const errorElement = useRef<HTMLDivElement>(null);
  const needsSettingsRead = useRef(false);
  const [staleSettings, setStaleSettings] = useState<RosterClan | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const localAttempts = useRef(new Map<string, HostingClanAttempt>());
  const attempts = providedAttempts || localAttempts.current;
  const returning =
    directory === null || !!directory.find((item) => item.tag === choice?.tag);
  const choiceAlreadyHosting =
    !!choice &&
    !attempts.has(choice.tag) &&
    !posted &&
    !uncertain &&
    [...clans, ...(directory || [])].some(
      (item) => item.tag === choice.tag && item.archived === false,
    );
  const showFields =
    !!choice &&
    !choice.awaiting &&
    setupAllowed &&
    !directoryLoading &&
    !choiceAlreadyHosting &&
    (!returning || posted) &&
    !needsSettingsRead.current;
  const changed = JSON.stringify(draft) !== JSON.stringify(base);
  const validation = validateClanRules(draft);
  const canFinish =
    posted &&
    hasSavedRules &&
    !changed &&
    !partialFailure &&
    !needsSettingsRead.current &&
    !staleSettings;
  useEffect(() => {
    if (busy) return;
    if (error) errorElement.current?.focus();
    else if (selectedFocus.current && choice) {
      selectedElement.current?.focus();
      selectedFocus.current = false;
    } else if (selectionInputFocus.current && !choice) {
      (mode === "family" ? familySearch : tagInput).current?.focus();
      selectionInputFocus.current = false;
    }
  }, [choice, posted, busy, error, mode]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      generation.current++;
    };
  }, []);
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);
  useEffect(() => {
    onDirty?.(open && showFields && changed);
    return () => onDirty?.(false);
  }, [open, showFields, changed, onDirty]);
  useEffect(() => {
    if (!open) return;
    let active = true;
    setFamilyLoading(true);
    setFamily([]);
    setFamilyError("");
    setDirectory(null);
    setDirectoryLoading(setupAllowed);
    void api<{ clans: Choice[] }>("/approved-clans")
      .then((result) => {
        if (active) setFamily(result.clans);
      })
      .catch(() => {
        if (active)
          setFamilyError("The family clans list could not load. Try again.");
      })
      .finally(() => {
        if (active) setFamilyLoading(false);
      });
    if (setupAllowed) {
      void api<{ clans: Choice[] }>("/clans")
        .then((result) => {
          if (active) setDirectory(result.clans);
        })
        .catch(() => {
          if (active) setDirectory(null);
        })
        .finally(() => {
          if (active) setDirectoryLoading(false);
        });
    }
    return () => {
      active = false;
      generation.current++;
    };
  }, [open, setupAllowed]);

  function select(next: Choice | null) {
    setChoice(next);
    selectedFocus.current = !!next;
    settingsUncertain.current = false;
    const initial = clanRulesDraft(
      next ? emptyHost(next) : emptyHost({ tag: "", name: "" }),
      pool,
    );
    setDraft(initial);
    setBase(initial);
    const attempt = next ? attempts.get(next.tag) : undefined;
    setPosted(!!attempt?.confirmed);
    setUncertain(!!attempt && !attempt.confirmed);
    setPartialFailure(!!attempt?.confirmed);
    setHasSavedRules(false);
    addedHost.current = null;
    rulesSaved.current = false;
    needsSettingsRead.current = !!attempt && setupAllowed;
    setStaleSettings(null);
    setError("");
  }

  function changeSelection(action: () => void) {
    if (busy || submitted.current) return;
    if (showFields && changed) {
      setPendingSelection(() => action);
      return;
    }
    action();
  }

  function finish(message?: string) {
    setOpen(false);
    setError("");
    setLookupError("");
    onDirty?.(false);
    const host = addedHost.current;
    if (host) {
      attempts.delete(host.tag);
      onAdded?.(host);
    }
    const text =
      message ||
      (host
        ? setupAllowed &&
          !rulesSaved.current &&
          (!hasSavedRules ||
            changed ||
            partialFailure ||
            settingsUncertain.current)
          ? `${host.name} added. Set its size and weights.`
          : `${host.name} added as a hosting clan.`
        : null);
    if (text) {
      if (onNotice) onNotice(text);
      else setNotice(text);
    }
  }

  async function checkClosedAdd(selected: Choice, after?: () => void) {
    if (submitted.current) return;
    submitted.current = true;
    setBusy(true);
    const id = generation.current;
    let message = `The add of ${selected.name} is not confirmed. Refresh the roster.`;
    try {
      const result = await refreshAdded(selected);
      if (
        !mounted.current ||
        id !== generation.current ||
        !permission.current.allowed
      )
        return;
      if (result?.host) {
        message = `${selected.name} added. Set its size and weights.`;
      } else {
        attempts.delete(selected.tag);
        message = `${selected.name} was not added.`;
      }
    } catch {
      // The outcome remains unresolved. Keep its identity for a later Check add.
      addedHost.current = null;
    } finally {
      submitted.current = false;
      if (mounted.current) setBusy(false);
    }
    if (
      !mounted.current ||
      id !== generation.current ||
      !permission.current.allowed
    )
      return;
    finish(message);
    after?.();
  }

  function close(after?: () => void) {
    if (busy || submitted.current) return false;
    if (
      choice &&
      attempts.has(choice.tag) &&
      (uncertain || !addedHost.current)
    ) {
      const selected = choice;
      const complete = () => void checkClosedAdd(selected, after);
      if (showFields && changed) setPendingSelection(() => complete);
      else complete();
      return false;
    }
    const complete = () => {
      finish();
      after?.();
    };
    if (onLeave) return onLeave(complete);
    complete();
    return true;
  }

  async function lookup() {
    if (busy || disabled || !allowed || posted || uncertain) return;
    const id = ++generation.current;
    setLoading(true);
    setLookupError("");
    select(null);
    try {
      const result = await api<Choice>(
        `/clans/lookup?tag=${encodeURIComponent(tag.trim())}`,
      );
      if (id !== generation.current || !mounted.current) return;
      if (
        !attempts.has(result.tag) &&
        (clans.some((item) => item.tag === result.tag && !item.archived) ||
          directory?.some(
            (item) => item.tag === result.tag && item.archived === false,
          ))
      )
        throw new Error("This clan is already hosting.");
      select(result);
    } catch (cause) {
      if (id === generation.current && mounted.current) {
        setLookupError(
          cause instanceof Error ? cause.message : "Could not find clan.",
        );
        tagInput.current?.focus();
      }
    } finally {
      if (id === generation.current && mounted.current) setLoading(false);
    }
  }

  async function refreshAdded(selected: Choice) {
    const snapshot = await onChanged();
    if (!mounted.current) return null;
    if (!snapshot || !Array.isArray(snapshot.clans))
      throw new Error(
        "The added clan could not be confirmed. Refresh before making more changes.",
      );
    const host = snapshot.clans.find(
      (item) => item.tag === selected.tag && !item.archived && !item.awaiting,
    );
    addedHost.current = host || null;
    return { snapshot, host };
  }

  function clearMissingAttempt(selected: Choice, confirmed: boolean) {
    attempts.delete(selected.tag);
    setDirectory(
      (current) =>
        current?.map((item) =>
          item.tag === selected.tag ? { ...item, archived: true } : item,
        ) ?? null,
    );
    setPosted(false);
    setUncertain(false);
    setPartialFailure(false);
    setHasSavedRules(false);
    rulesSaved.current = false;
    settingsUncertain.current = false;
    needsSettingsRead.current = false;
    addedHost.current = null;
    setStaleSettings(null);
    setError(
      confirmed
        ? `${selected.name} is no longer a hosting clan.`
        : `${selected.name} was not added. Select Add clan to try again.`,
    );
  }

  function revealSettings(host: RosterClan) {
    selectedFocus.current = true;
    settingsUncertain.current = false;
    const initial = clanRulesDraft(host, pool);
    setDraft(initial);
    setBase(initial);
    setHasSavedRules(hasClanRules(host));
  }

  async function add() {
    if (
      !choice ||
      choice.awaiting ||
      choiceAlreadyHosting ||
      submitted.current ||
      disabled ||
      !permission.current.allowed ||
      loading ||
      directoryLoading
    )
      return;
    if (canFinish) {
      close();
      return;
    }
    if (
      showFields &&
      !rulesSaved.current &&
      !needsSettingsRead.current &&
      (validation.invalid ||
        staleSettings ||
        (posted && hasSavedRules && !changed && !partialFailure))
    )
      return;
    submitted.current = true;
    setBusy(true);
    setError("");
    onNotice?.(null);
    const selected = choice;
    const id = generation.current;
    const stillCurrent = () =>
      mounted.current &&
      id === generation.current &&
      permission.current.allowed;
    try {
      if (uncertain) {
        const result = await refreshAdded(selected);
        if (!result || !stillCurrent()) return;
        if (!result.host) {
          clearMissingAttempt(selected, false);
          return;
        }
        attempts.set(selected.tag, { choice: selected, confirmed: true });
        selectedFocus.current = true;
        setUncertain(false);
        setPosted(true);
        if (returning) revealSettings(result.host);
        else if (hasClanRules(result.host)) {
          const saved = clanRulesDraft(result.host, pool);
          if (
            !sameClanRulesDraft(saved, base) &&
            !sameClanRulesDraft(saved, draft)
          ) {
            setStaleSettings(result.host);
            setError(
              "Hosting clans changed elsewhere. Select Use latest settings to replace your edits.",
            );
          }
        }
        needsSettingsRead.current = false;
        setPartialFailure(false);
        return;
      }
      if (!posted) {
        // The existing add endpoint has no request identity. Retain an uncertain
        // attempt through panel closes until a read confirms its outcome.
        attempts.set(selected.tag, { choice: selected, confirmed: false });
        needsSettingsRead.current = setupAllowed && returning;
        try {
          await api("/clans", "POST", { tag: selected.tag, pool: null });
          attempts.set(selected.tag, { choice: selected, confirmed: true });
        } catch (cause) {
          if (!stillCurrent()) return;
          if (
            !(cause instanceof ApiError) ||
            cause.status === 0 ||
            cause.status === 408 ||
            cause.status >= 500
          ) {
            setUncertain(true);
            setError(
              "The add could not be confirmed. Check whether it was saved before continuing.",
            );
          } else {
            attempts.delete(selected.tag);
            setError(cause.message);
          }
          return;
        }
        if (!stillCurrent()) return;
        setPosted(true);
        if (!setupAllowed) {
          const snapshot = await onChanged();
          if (!stillCurrent()) return;
          addedHost.current =
            snapshot?.clans.find((item) => item.tag === selected.tag) ||
            emptyHost(selected);
          finish();
          return;
        }
      }
      const result = await refreshAdded(selected);
      if (!result || !stillCurrent() || !permission.current.setupAllowed)
        return;
      if (!result.host) {
        clearMissingAttempt(selected, true);
        return;
      }
      const { snapshot } = result;
      settingsUncertain.current = false;
      if (needsSettingsRead.current) {
        revealSettings(addedHost.current!);
        needsSettingsRead.current = false;
        setPartialFailure(false);
        return;
      }
      const refreshedDraft = clanRulesDraft(addedHost.current!, pool);
      if (!rulesSaved.current && sameClanRulesDraft(refreshedDraft, draft))
        rulesSaved.current = true;
      if (!rulesSaved.current && !sameClanRulesDraft(refreshedDraft, base)) {
        setStaleSettings(addedHost.current!);
        throw new Error(
          "Hosting clans changed elsewhere. Select Use latest settings to replace your edits.",
        );
      }
      if (!rulesSaved.current) {
        const current = validateClanRules(draft);
        if (current.invalid) return;
        try {
          await api(
            `/seasons/${encodeURIComponent(seasonId!)}/lineup/${encodeURIComponent(selected.tag)}/rules`,
            "PATCH",
            {
              revision: snapshot.revision,
              pool: draft.pool,
              capacity: Number(draft.capacity),
              min_weight: current.min.value,
              max_weight: current.max.value,
            },
          );
        } catch (cause) {
          settingsUncertain.current =
            !(cause instanceof ApiError) ||
            cause.status === 0 ||
            cause.status === 408 ||
            cause.status >= 500;
          throw cause;
        }
        rulesSaved.current = true;
      }
      if (!stillCurrent()) return;
      const latest = await refreshAdded(selected);
      if (!latest || !stillCurrent()) return;
      if (!latest.host) {
        clearMissingAttempt(selected, true);
        return;
      }
      finish();
    } catch (cause) {
      if (!stillCurrent()) return;
      setPartialFailure(!uncertain);
      setError(
        uncertain
          ? "Could not check. Try again."
          : rulesSaved.current
            ? "Settings saved. Select Refresh roster to finish."
            : settingsUncertain.current
              ? "Settings save could not be confirmed. Select Try again to check the saved settings."
              : `${selected.name} added. Its settings were not saved. Select Try again to save them.`,
      );
      if (
        !rulesSaved.current &&
        cause instanceof Error &&
        cause.message.startsWith("Hosting clans changed elsewhere")
      ) {
        setError(
          "Hosting clans changed elsewhere. Select Use latest settings to replace your edits.",
        );
      }
    } finally {
      submitted.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  if (!allowed)
    return toolbarScope || toolbarActions ? (
      <ListToolbar
        className="hosting-list-toolbar"
        scope={toolbarScope}
        actions={toolbarActions}
      />
    ) : null;
  const knownHosts = [
    ...clans.filter((item) => !attempts.has(item.tag)),
    ...(directory || [])
      .filter((item) => item.archived === false && !attempts.has(item.tag))
      .map(emptyHost),
  ];
  const available = availableFamily(family, knownHosts);
  const matches = available.filter((item) =>
    `${item.name} ${item.tag}`
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const fieldsClan = addedHost.current || (choice ? emptyHost(choice) : null);
  const checking = uncertain || needsSettingsRead.current;
  const savedRefreshPending = rulesSaved.current && !!error;
  const submitLabel = busy
    ? checking
      ? "Checking…"
      : "Saving…"
    : canFinish
      ? "Done"
      : rulesSaved.current
        ? "Refresh roster"
        : uncertain
          ? "Check add"
          : posted
            ? partialFailure
              ? "Try again"
              : "Save settings"
            : "Add clan";
  return (
    <>
      <ListToolbar
        className="hosting-list-toolbar"
        scope={toolbarScope}
        actions={
          <>
            <button
              ref={trigger}
              type="button"
              className="roster-ui roster-ui-button is-primary hosting-add-trigger"
              aria-label="Add hosting clan"
              disabled={disabled || busy}
              onClick={() => {
                onNotice?.(null);
                setMode("family");
                setSearch("");
                setTag("");
                setNotice("");
                setDirectoryLoading(setupAllowed);
                select(null);
                setOpen(true);
              }}
            >
              <Plus size={18} aria-hidden="true" />{" "}
              <span>Add hosting clan</span>
            </button>
            {toolbarActions}
          </>
        }
      />
      {notice && <p role="status">{notice}</p>}
      {!open && error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      {open && (
        <ActionPanel
          title="Add hosting clan"
          className="roster-ui clan-settings-panel"
          trigger={trigger.current}
          busy={busy}
          onClose={() => close()}
          footer={
            <Button
              variant="primary"
              disabled={
                !choice ||
                choice.awaiting ||
                choiceAlreadyHosting ||
                busy ||
                disabled ||
                loading ||
                directoryLoading ||
                (showFields &&
                  !canFinish &&
                  !rulesSaved.current &&
                  !uncertain &&
                  !needsSettingsRead.current &&
                  (validation.invalid ||
                    !!staleSettings ||
                    (posted &&
                      hasSavedRules &&
                      !changed &&
                      !partialFailure &&
                      !canFinish)))
              }
              onClick={() => void add()}
            >
              {submitLabel}
            </Button>
          }
        >
          {!posted && !uncertain && !choice && (
            <>
              <div
                {...modeTabs.fadeProps}
                ref={modeTabs.ref}
                className="workflow-tabs section-tabs section-tabs--flow has-horizontal-fades"
              >
                <Button
                  aria-pressed={mode === "family"}
                  disabled={busy}
                  onClick={() => {
                    changeSelection(() => {
                      generation.current++;
                      setLoading(false);
                      setMode("family");
                      select(null);
                    });
                  }}
                >
                  From family clans
                </Button>
                <Button
                  aria-pressed={mode === "tag"}
                  disabled={busy}
                  onClick={() => {
                    changeSelection(() => {
                      generation.current++;
                      setLoading(false);
                      setMode("tag");
                      select(null);
                    });
                  }}
                >
                  By clan tag
                </Button>
              </div>
              {mode === "family" ? (
                <>
                  <Input
                    {...searchInputProps}
                    ref={familySearch}
                    label="Search family clans"
                    value={search}
                    disabled={busy}
                    onChange={(event) => setSearch(event.target.value)}
                  />
                  {familyLoading ? (
                    <p role="status">Loading family clans…</p>
                  ) : (
                    <div className="hosting-clan-choices">
                      {matches.map((item) => (
                        <Button
                          key={item.tag}
                          disabled={busy}
                          onClick={() => {
                            changeSelection(() => select(item));
                          }}
                        >
                          <bdi>{item.name}</bdi> · {item.tag}
                        </Button>
                      ))}
                      {!matches.length &&
                        (familyError ? (
                          <p className="notice error" role="alert">
                            {familyError}
                          </p>
                        ) : (
                          <p>
                            {!search.trim() && available.length === 0
                              ? "All family clans are hosting."
                              : "No family clans match."}
                          </p>
                        ))}
                    </div>
                  )}
                  {familyAllowed && onFamily && (
                    <Button
                      className="hosting-family-link"
                      disabled={busy}
                      onClick={() => {
                        close(onFamily);
                      }}
                    >
                      Family clans are managed in Clan management ›
                    </Button>
                  )}
                </>
              ) : (
                <>
                  <Input
                    {...identifierInputProps}
                    ref={tagInput}
                    label="Clan tag"
                    value={tag}
                    className={lookupError ? "has-error" : ""}
                    aria-invalid={!!lookupError}
                    aria-describedby={lookupError ? lookupErrorId : undefined}
                    disabled={busy}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && !loading && tag.trim()) {
                        event.preventDefault();
                        void lookup();
                      }
                    }}
                    onChange={(event) => {
                      const value = event.target.value;
                      changeSelection(() => {
                        generation.current++;
                        setLoading(false);
                        setTag(value);
                        setLookupError("");
                        select(null);
                      });
                    }}
                    placeholder="#CLANTAG"
                    autoComplete="off"
                    inputMode="text"
                  />
                  {lookupError && (
                    <p
                      id={lookupErrorId}
                      className="roster-ui-input-error"
                      role="alert"
                    >
                      {lookupError}
                    </p>
                  )}
                  <Button
                    icon={Search}
                    disabled={!tag.trim() || busy || loading}
                    onClick={() => void lookup()}
                  >
                    Look up clan
                  </Button>
                </>
              )}
            </>
          )}
          {choice && (
            <div
              aria-label={`Selected clan: ${choice.name}`}
              className="hosting-clan-selected"
              role="group"
              ref={selectedElement}
              tabIndex={-1}
            >
              <strong>
                <bdi>{choice.name}</bdi>
              </strong>
              <span className="hosting-clan-selected-tag">{choice.tag}</span>
              {choice.awaiting && (
                <>
                  <br />
                  <span className="small">
                    Paused: Awaiting. Change its type in Clans before adding it
                    as a host.
                  </span>
                </>
              )}
              {!posted && !uncertain && (
                <Button
                  disabled={busy}
                  onClick={() =>
                    changeSelection(() => {
                      selectionInputFocus.current = true;
                      select(null);
                    })
                  }
                >
                  Change
                </Button>
              )}
            </div>
          )}
          {choiceAlreadyHosting && (
            <p role="status">This clan is already hosting.</p>
          )}
          {choice &&
            !choiceAlreadyHosting &&
            setupAllowed &&
            returning &&
            !posted &&
            !uncertain &&
            !choice.awaiting && (
              <p role={directoryLoading ? "status" : undefined}>
                {directoryLoading
                  ? "Loading…"
                  : directory === null
                    ? "Add it to see its saved settings."
                    : "Hosted before. Add it to see its saved settings."}
              </p>
            )}
          {busy && needsSettingsRead.current && (
            <p role="status">Loading saved settings…</p>
          )}
          {posted && !partialFailure && !needsSettingsRead.current && (
            <p role="status">{choice?.name} added.</p>
          )}
          {error && (
            <div
              className={
                savedRefreshPending ? "notice success" : "notice error"
              }
              role={savedRefreshPending ? "status" : "alert"}
              ref={errorElement}
              tabIndex={-1}
            >
              <p>{error}</p>
            </div>
          )}
          {showFields && fieldsClan && (
            <ClanRulesFields
              clan={fieldsClan}
              clans={clans}
              draft={draft}
              onChange={setDraft}
              saving={busy}
              busy={busy || rulesSaved.current}
            />
          )}
          {pendingSelection && (
            <ConfirmDialog
              heading="Unsaved changes"
              text="You have unsaved clan settings."
              confirmLabel="Discard"
              cancelLabel="Keep editing"
              danger
              disabled={busy}
              onCancel={() => setPendingSelection(null)}
              onConfirm={() => {
                const action = pendingSelection;
                setPendingSelection(null);
                action();
              }}
            />
          )}
          {staleSettings && (
            <Button
              disabled={busy}
              onClick={() => {
                revealSettings(staleSettings);
                setStaleSettings(null);
                setError("");
                setPartialFailure(false);
              }}
            >
              Use latest settings
            </Button>
          )}
        </ActionPanel>
      )}
    </>
  );
}

export function ArchiveHostingClan({
  clan,
  disabled,
  disabledReason = "",
  onChanged,
  onStart,
  onBusy,
}: {
  clan: RosterClan;
  disabled: boolean;
  disabledReason?: string;
  onChanged: () => Promise<void>;
  onStart?: () => void;
  onBusy: (value: boolean) => void;
}) {
  const canSettings = useDashboardPermission("cwl_settings");
  const canRoster = useDashboardPermission("cwl_roster");
  const canSignups = useDashboardPermission("cwl_signups");
  const allowed = canSettings && (canRoster || canSignups);
  const [confirm, setConfirm] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const submitted = useRef(false);
  const assignedReasonId = useId();
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);
  async function archive() {
    if (!allowed || disabled || clan.assigned_count > 0 || submitted.current)
      return;
    submitted.current = true;
    onStart?.();
    setBusy(true);
    setConfirm(false);
    setError("");
    try {
      await api(`/clans/${encodeURIComponent(clan.tag)}`, "PATCH", {
        archived: true,
      });
      await onChanged();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not archive clan. Refresh before trying again.",
      );
    } finally {
      submitted.current = false;
      setBusy(false);
    }
  }
  if (!allowed) return null;
  return (
    <>
      <Button
        variant="danger"
        icon={Archive}
        aria-describedby={
          clan.assigned_count > 0 || disabledReason
            ? assignedReasonId
            : undefined
        }
        disabled={disabled || busy || clan.assigned_count > 0}
        onClick={() => {
          onStart?.();
          setConfirm(true);
        }}
      >
        Archive hosting clan
      </Button>
      {(clan.assigned_count > 0 || disabledReason) && (
        <p id={assignedReasonId}>
          {clan.assigned_count > 0
            ? assignedPlayersReason(clan.assigned_count)
            : disabledReason}
        </p>
      )}
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      {confirm && (
        <ConfirmDialog
          heading="Archive hosting clan"
          danger
          text={`Archive ${clan.name} from hosting in every season while keeping existing assignments and history?`}
          confirmLabel="Archive clan"
          disabled={disabled || busy || clan.assigned_count > 0}
          onCancel={() => setConfirm(false)}
          onConfirm={() => void archive()}
        />
      )}
    </>
  );
}
