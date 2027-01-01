import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../api";
import CwlPageHeader from "../CwlPageHeader";
import DashboardLink from "../DashboardLink";
import EmptyState from "../EmptyState";
import LoadError from "../LoadError";
import SectionTabs from "../SectionTabs";
import FilterChips from "../FilterChips";
import { parsePageParam, replacePageParam } from "../pageUrlState";
import ConfirmDialog from "../ConfirmDialog";
import useUnsavedWork from "../useUnsavedWork";
import { Button } from "../rosterUi/primitives";
import RosterMenu from "../rosterUi/Menu";
import TownHallIcon from "../TownHallIcon";
import Switch from "../rosterUi/Switch";
import CardDirectory from "./CardDirectory";
import CardGrid from "./CardGrid";
import TradeList, { updatedLabel } from "./TradeList";
import {
  CARDS_API,
  changeCard,
  collectionFor,
  groupCollected,
  groupValue,
  type CardAccess,
  type CardAccount,
  type CardsMe,
  type Collection,
  type SavedGroup,
  type MatchPage,
} from "./types";
import "./cards.css";

function accountClanLabel(account: CardAccount) {
  if (!account.clan_tag) return "No clan";
  return `${account.clan_name || "Clan unavailable"}${account.in_family ? "" : " · Not a family clan"}`;
}

type Tab = "mine" | "trades" | "everyone";
export default function CardEventWorkspace({
  onBack,
  onDirty,
  onWorking,
}: {
  onBack: () => void;
  onDirty?: (dirty: boolean) => void;
  onWorking?: (working: boolean) => void;
}) {
  const [data, setData] = useState<CardsMe>();
  const [access, setAccess] = useState<CardAccess>();
  const [tag, setTag] = useState("");
  const [unavailableTag, setUnavailableTag] = useState("");
  const [groupId, setGroupId] = useState("");
  const [tab, setTab] = useState<Tab>(
    () =>
      (parsePageParam("card-event", "tab", window.location.search) as Tab) ||
      "mine",
  );
  const [directoryRefresh, setDirectoryRefresh] = useState(0);
  const [directoryVisited, setDirectoryVisited] = useState(tab === "everyone");
  const [drafts, setDrafts] = useState<Record<string, SavedGroup>>({});
  const [busy, setBusy] = useState(true);
  const [saving, setSaving] = useState(false);
  const [pageError, setPageError] = useState("");
  const [groupError, setGroupError] = useState("");
  const [message, setMessage] = useState("");
  const [saveAttempted, setSaveAttempted] = useState("");
  const [conflictGroups, setConflictGroups] = useState<string[]>([]);
  const [discard, setDiscard] = useState<{ action: () => void }>();
  useEffect(() => {
    const restoreTab = () => {
      const next =
        (parsePageParam("card-event", "tab", window.location.search) as Tab) ||
        "mine";
      setTab(next);
      if (next === "everyone") setDirectoryVisited(true);
    };
    window.addEventListener("popstate", restoreTab);
    return () => window.removeEventListener("popstate", restoreTab);
  }, []);

  const activeTag = useRef(tag);
  activeTag.current = tag;
  const sequence = useRef(0);
  const mutation = useRef(false);
  const saveBar = useRef<HTMLDivElement>(null);
  const account = data?.accounts.find((row) => row.tag === tag);
  const selectedUnavailable = !!tag && tag === unavailableTag;
  const loadedAccounts =
    data?.accounts.filter((row) => row.tag !== unavailableTag) || [];
  const collection = data && tag ? collectionFor(data, tag) : undefined;
  const group =
    data?.groups.find((row) => row.id === groupId) || data?.groups[0];
  const savedGroup =
    collection && group ? groupValue(group, collection) : undefined;
  const draft = group ? drafts[group.id] : undefined;
  const dirty = Object.keys(drafts).length > 0;
  const conflict = !!group && conflictGroups.includes(group.id);
  useUnsavedWork(dirty, onDirty);
  useEffect(() => {
    onWorking?.(saving);
    return () => onWorking?.(false);
  }, [saving, onWorking]);
  useEffect(() => {
    const node = saveBar.current;
    if (!node) return;
    const measure = () =>
      node
        .closest<HTMLElement>(".card-event-workspace")
        ?.style.setProperty(
          "--card-save-height",
          `${node.getBoundingClientRect().height + 24}px`,
        );
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [dirty, groupError, message, tab, saving]);
  const denied = useCallback((cause: unknown) => {
    if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) {
      sequence.current += 1;
      setData(undefined);
      setDrafts({});
      setConflictGroups([]);
      setSaveAttempted("");
      setGroupError("");
      setMessage("");
      setDiscard(undefined);
      setAccess(undefined);
      setPageError(cause.message || "Clash of Cards is unavailable.");
      setBusy(false);
    }
  }, []);
  const load = useCallback(
    async (refreshDirectory = false) => {
      const current = ++sequence.current;
      setBusy(true);
      setPageError("");
      setMessage("");
      try {
        const nextAccess = await api<CardAccess>(`${CARDS_API}/access`);
        if (current !== sequence.current) return;
        setAccess(nextAccess);
        if (!nextAccess.enabled || !nextAccess.can_open) {
          setData(undefined);
          setDrafts({});
          setConflictGroups([]);
          setSaveAttempted("");
          setGroupError("");
          setDiscard(undefined);
          return;
        }
        const result = await api<CardsMe>(`${CARDS_API}/me`);
        if (current !== sequence.current) return;
        if (
          result.accounts_incomplete &&
          activeTag.current &&
          !result.accounts.some((account) => account.tag === activeTag.current)
        ) {
          const missingTag = activeTag.current;
          setUnavailableTag(missingTag);
          setData((old) => {
            const previous = old?.accounts.find(
              (row) => row.tag === missingTag,
            );
            const previousCollection = old?.collections.find(
              (row) => row.tag === missingTag,
            );
            return {
              ...result,
              accounts: previous
                ? [...result.accounts, previous]
                : result.accounts,
              collections: previousCollection
                ? [
                    ...result.collections.filter(
                      (row) => row.tag !== missingTag,
                    ),
                    previousCollection,
                  ]
                : result.collections,
            };
          });
          setPageError("Linked accounts could not be checked. Try again.");
          return;
        }
        setUnavailableTag("");
        setData(result);
        if (refreshDirectory) setDirectoryRefresh((value) => value + 1);
        setTag((currentTag) =>
          result.accounts.some((account) => account.tag === currentTag)
            ? currentTag
            : result.accounts[0]?.tag || "",
        );
        setGroupId((currentGroup) =>
          result.groups.some((row) => row.id === currentGroup)
            ? currentGroup
            : result.groups[0]?.id || "",
        );
        if (
          !refreshDirectory ||
          !result.accounts.some((account) => account.tag === activeTag.current)
        ) {
          setDrafts({});
          setConflictGroups([]);
          setSaveAttempted("");
          setGroupError("");
        }
      } catch (cause) {
        if (current === sequence.current) {
          denied(cause);
          setPageError(
            cause instanceof Error
              ? cause.message
              : "Could not load Clash of Cards.",
          );
        }
      } finally {
        if (current === sequence.current) setBusy(false);
      }
    },
    [denied],
  );
  useEffect(() => {
    void load();
    return () => {
      sequence.current += 1;
    };
  }, [load]);
  useEffect(() => {
    const update = () => {
      if (!mutation.current) void load();
    };
    const revoke = () => {
      sequence.current += 1;
      setData(undefined);
      setDrafts({});
      setConflictGroups([]);
      setSaveAttempted("");
      setGroupError("");
      setMessage("");
      setDiscard(undefined);
      setAccess(undefined);
      setBusy(false);
      setPageError("Your access changed. Try again.");
    };
    window.addEventListener("card-event-changed", update);
    window.addEventListener("dashboard-access-changed", revoke);
    return () => {
      window.removeEventListener("card-event-changed", update);
      window.removeEventListener("dashboard-access-changed", revoke);
    };
  }, [load]);
  function leave(action: () => void) {
    if (mutation.current) return;
    if (dirty) setDiscard({ action });
    else action();
  }
  function remember(next: Collection) {
    setData((old) =>
      old
        ? {
            ...old,
            collections: [
              ...old.collections.filter((row) => row.tag !== next.tag),
              next,
            ],
          }
        : old,
    );
  }
  const failedSaveGroup =
    saveAttempted && (groupError || conflictGroups.includes(saveAttempted))
      ? data?.groups.find((row) => row.id === saveAttempted)
      : undefined;
  const saveGroup = group;
  const recoveryGroup = failedSaveGroup || group;
  const saveConflict = !!saveGroup && conflictGroups.includes(saveGroup.id);
  async function loadLatest() {
    if (
      !collection ||
      !recoveryGroup ||
      mutation.current ||
      selectedUnavailable
    )
      return;
    const id = recoveryGroup.id;
    mutation.current = true;
    setSaving(true);
    try {
      const result = await api<CardsMe>(`${CARDS_API}/me`);
      const latest = result.collections.find((row) => row.tag === tag);
      if (!result.accounts.some((account) => account.tag === tag) || !latest) {
        setPageError("Linked accounts could not be checked. Try again.");
        return;
      }
      setPageError((current) =>
        current === "Linked accounts could not be checked. Try again."
          ? ""
          : current,
      );
      remember({
        ...collection,
        groups: { ...collection.groups, [id]: latest.groups[id] },
      });
      setDrafts((old) => {
        const next = { ...old };
        delete next[id];
        return next;
      });
      setConflictGroups((old) => old.filter((value) => value !== id));
      setGroupError("");
    } catch (cause) {
      denied(cause);
      setGroupError(
        cause instanceof Error ? cause.message : "Could not load latest cards.",
      );
    } finally {
      mutation.current = false;
      setSaving(false);
    }
  }
  async function save(target = saveGroup) {
    if (
      !collection ||
      selectedUnavailable ||
      !target ||
      mutation.current ||
      conflictGroups.includes(target.id)
    )
      return;
    const group = target;
    setSaveAttempted(group.id);
    const savedGroup = groupValue(group, collection);
    const draft = drafts[group.id];
    mutation.current = true;
    setSaving(true);
    setGroupError("");
    setMessage("");
    const value = draft || savedGroup!;
    try {
      const saved = await api<{ collection: Collection }>(
        `${CARDS_API}/accounts/${encodeURIComponent(tag)}/groups/${group.id}`,
        "PATCH",
        {
          revision: value.revision,
          missing: value.missing.filter((id) =>
            group.cards.some((card) => card.id === id),
          ),
          spare: value.spare.filter((id) =>
            group.cards.some((card) => card.id === id),
          ),
        },
      );
      remember(saved.collection);
      setDrafts((old) => {
        const next = { ...old };
        delete next[group.id];
        return next;
      });
      setSaveAttempted("");
      setGroupError("");
      setMessage(`${group.name} saved`);
    } catch (cause) {
      denied(cause);
      if (cause instanceof ApiError && cause.status === 409)
        setConflictGroups((old) => [...new Set([...old, group!.id])]);
      setGroupError(
        cause instanceof ApiError && cause.status === 409
          ? "These cards changed somewhere else."
          : cause instanceof Error
            ? cause.message
            : "Could not save cards.",
      );
    } finally {
      mutation.current = false;
      setSaving(false);
    }
  }
  async function visible(next: boolean) {
    if (!collection || mutation.current || selectedUnavailable) return;
    mutation.current = true;
    setSaving(true);
    setPageError("");
    try {
      const saved = await api<{ collection: Collection }>(
        `${CARDS_API}/accounts/${encodeURIComponent(tag)}/visibility`,
        "PATCH",
        { revision: collection.visibility_revision, visible: next },
      );
      remember(saved.collection);
      setMessage(next ? "Your cards are shared" : "Your cards are hidden");
    } catch (cause) {
      denied(cause);
      setPageError(
        cause instanceof Error ? cause.message : "Could not update visibility.",
      );
      if (cause instanceof ApiError && cause.status === 409)
        setPageError(
          "Your visibility setting changed somewhere else. Refresh to load the latest setting.",
        );
    } finally {
      mutation.current = false;
      setSaving(false);
    }
  }
  const cards = useMemo(
    () =>
      new Map(
        data?.groups.flatMap((row) => row.cards).map((card) => [card.id, card]),
      ),
    [data],
  );
  return (
    <section className="card-event-workspace page-wide">
      <CwlPageHeader
        title={<h1>Clash of Cards</h1>}
        description="Enter your cards. Find members to trade with in the game."
      >
        <div className="cwl-page-header-actions">
          <DashboardLink href="/events" onNavigate={() => leave(onBack)}>
            Events
          </DashboardLink>
          <Button disabled={saving || busy} onClick={() => void load(true)}>
            Refresh
          </Button>
        </div>
      </CwlPageHeader>
      {busy && <p role="status">Loading Clash of Cards…</p>}
      {pageError && (
        <LoadError
          message={pageError}
          onRetry={() => void load(true)}
          disabled={saving || busy}
        />
      )}
      {!pageError && data?.accounts_incomplete && loadedAccounts.length > 0 && (
        <LoadError
          message="Some linked accounts could not be checked. Try again."
          onRetry={() => void load(true)}
          disabled={saving || busy}
        />
      )}
      {!busy &&
        !pageError &&
        access &&
        (!access.enabled || !access.can_open) && (
          <EmptyState
            title={
              access.enabled
                ? "Clash of Cards access required"
                : "Clash of Cards has ended"
            }
            action={<Button onClick={() => void load()}>Try again</Button>}
            line={
              access.reason ||
              (access.enabled
                ? "Ask staff for the WU family member role, then try again."
                : "Your saved cards will be available when the event opens again.")
            }
          />
        )}
      {data && (
        <>
          <SectionTabs
            className="section-tabs--flow"
            label="Clash of Cards"
            value={tab}
            mode="segmented"
            items={[
              { id: "mine", label: "My cards" },
              { id: "trades", label: "Find trades" },
              { id: "everyone", label: "Everyone" },
            ]}
            disabled={saving}
            onChange={(next) => {
              setTab(next);
              if (next === "everyone") setDirectoryVisited(true);
              replacePageParam("card-event", "tab", next);
              setMessage("");
            }}
          />
          {tab !== "everyone" && selectedUnavailable && account && (
            <div className="card-event-unavailable-account" role="status">
              <h2>{account.name}</h2>
              <p>{accountClanLabel(account)} · Could not load account</p>
            </div>
          )}
          {tab !== "everyone" &&
            (loadedAccounts.length > 1 ||
              (selectedUnavailable && loadedAccounts.length > 0)) && (
              <div className="card-event-toolbar">
                <RosterMenu
                  label="Account"
                  value={tag}
                  placeholder="Select an account"
                  aria-label={
                    selectedUnavailable
                      ? "Account: Select an account"
                      : undefined
                  }
                  disabled={saving}
                  panelClassName="card-event-account-panel"
                  options={loadedAccounts.map((account) => {
                    const duplicates =
                      data.accounts.filter(
                        (other) =>
                          other.name === account.name &&
                          other.town_hall === account.town_hall &&
                          other.clan_name === account.clan_name,
                      ).length > 1;
                    const clan = accountClanLabel(account);
                    return {
                      value: account.tag,
                      label: account.name,
                      description: `${clan}${duplicates ? ` · ${account.tag}` : ""}`,
                      leading: <TownHallIcon level={account.town_hall} />,
                      spokenName: `${account.name}, Town Hall ${account.town_hall ?? "unknown"}, ${clan}${duplicates ? `, ${account.tag}` : ""}`,
                    };
                  })}
                  onValueChange={(next) =>
                    leave(() => {
                      setTag(next);
                      setDrafts({});
                      setConflictGroups([]);
                      setSaveAttempted("");
                      setGroupError("");
                      setPageError("");
                      setMessage("");
                    })
                  }
                />
              </div>
            )}
          {tab !== "everyone" &&
            loadedAccounts.length === 1 &&
            !selectedUnavailable &&
            account && (
              <div className="card-event-single-account">
                <h2>{account.name}</h2>
                <p>{accountClanLabel(account)}</p>
              </div>
            )}
          {tab !== "everyone" && !data.accounts.length && (
            <EmptyState
              title={
                data.accounts_incomplete
                  ? "Linked accounts could not be checked"
                  : "No linked accounts"
              }
              line={
                data.accounts_incomplete
                  ? "Try refreshing your linked accounts again."
                  : "Link an account, then refresh."
              }
            />
          )}
          {tab === "mine" && collection && group && (
            <>
              <div className="card-event-toolbar card-event-visibility-toolbar">
                <Switch
                  label="Show my cards"
                  checked={collection.visible}
                  disabled={saving || conflict || selectedUnavailable}
                  onChange={(next) => void visible(next)}
                />
                <small
                  className={
                    Object.values(collection.groups).some(Boolean)
                      ? undefined
                      : "is-reserved"
                  }
                  aria-hidden={
                    Object.values(collection.groups).some(Boolean)
                      ? undefined
                      : true
                  }
                >
                  {Object.values(collection.groups).some(Boolean)
                    ? updatedLabel(collection.updated_at)
                    : "Updated just now"}
                </small>
              </div>
              {account && !account.in_family && (
                <p className="card-event-family-note">
                  Members can see these cards when this account is in a family
                  clan.
                </p>
              )}
              <FilterChips
                label="Card group"
                value={group.id}
                disabled={saving}
                onChange={(next) => {
                  setGroupId(next);
                  setMessage("");

                  if (!saveAttempted)
                    setGroupError(
                      conflictGroups.includes(next)
                        ? "These cards changed somewhere else."
                        : "",
                    );
                }}
                options={data.groups.map((row) => ({
                  value: row.id,
                  label: `${row.name}${collection.groups[row.id] ? ` ${groupCollected(row, collection)}/${row.cards.length}` : ""}${drafts[row.id] ? " · Unsaved" : ""}`,
                }))}
              />
              <div className="card-event-editor-status">
                <h2 className="sr-only">{group.name}</h2>
                <p
                  aria-hidden={collection.groups[group.id] ? true : undefined}
                  className={
                    collection.groups[group.id] ? "is-reserved" : undefined
                  }
                >
                  Not entered yet. Select a card once for Have, twice for x2+.
                </p>
              </div>
              <CardGrid
                group={group}
                collection={draft || savedGroup!}
                known
                disabled={saving || conflict || selectedUnavailable}
                onChange={(card) => {
                  setDrafts((old) => ({
                    ...old,
                    [group.id]: {
                      ...(old[group.id] || savedGroup!),
                      ...changeCard(old[group.id] || savedGroup!, card.id),
                    },
                  }));
                  setMessage("");
                }}
              />
            </>
          )}
          {tab === "trades" && account && !account.in_family && (
            <EmptyState
              title="This account is not in a family clan"
              line="Find trades works when it joins a family clan."
            />
          )}
          {tab === "trades" &&
            account?.in_family &&
            !selectedUnavailable &&
            collection &&
            !Object.keys(collection.groups).length && (
              <EmptyState
                title="Enter your cards first"
                line="Save at least one group to find members to trade with."
              />
            )}
          {tab === "trades" &&
            account?.in_family &&
            !selectedUnavailable &&
            collection &&
            !!Object.keys(collection.groups).length && (
              <Trades
                key={`${tag}:${JSON.stringify(collection.groups)}`}
                tag={tag}
                revision={JSON.stringify(collection.groups)}
                cards={cards}
                onDenied={denied}
              />
            )}
          {directoryVisited && (
            <div hidden={tab !== "everyone"}>
              <CardDirectory
                groups={data.groups}
                onDenied={denied}
                active={tab === "everyone"}
                refreshKey={directoryRefresh}
              />
            </div>
          )}
        </>
      )}
      {data &&
        collection &&
        saveGroup &&
        tab === "mine" &&
        (!collection.groups[saveGroup.id] ||
          dirty ||
          message ||
          (saveAttempted && (groupError || saveConflict))) && (
          <div
            ref={saveBar}
            className="card-event-save is-dirty"
            role="region"
            aria-label="Save cards"
          >
            {(drafts[saveGroup.id] || !collection.groups[saveGroup.id]) && (
              <Button
                variant="primary"
                disabled={saving || saveConflict || selectedUnavailable}
                onClick={() => void save()}
              >
                {saving ? "Saving…" : `Save ${saveGroup.name}`}
              </Button>
            )}
            {groupError && (
              <LoadError
                message={`${failedSaveGroup?.name || group?.name}: ${groupError}`}
              />
            )}
            {recoveryGroup && conflictGroups.includes(recoveryGroup.id) && (
              <Button
                disabled={saving || selectedUnavailable}
                onClick={() => void loadLatest()}
              >
                Load latest
              </Button>
            )}
            {(message || dirty) && (
              <span role="status">
                {message ||
                  `${Object.keys(drafts).length} unsaved group${Object.keys(drafts).length === 1 ? "" : "s"}`}
              </span>
            )}
          </div>
        )}
      {discard && (
        <ConfirmDialog
          heading="Discard unsaved cards?"
          text="Your card changes have not been saved."
          confirmLabel="Discard"
          danger
          onCancel={() => setDiscard(undefined)}
          onConfirm={() => {
            const action = discard.action;
            setDiscard(undefined);
            setDrafts({});
            setSaveAttempted("");
            setGroupError("");
            setPageError("");
            setConflictGroups([]);
            setMessage("");
            action();
          }}
        />
      )}
    </section>
  );
}
function Trades({
  tag,
  revision,
  cards,
  onDenied,
}: {
  tag: string;
  revision: string;
  cards: Map<string, import("./types").Card>;
  onDenied: (cause: unknown) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [kind, setKind] = useState<"have" | "need">("have");
  const [data, setData] = useState<MatchPage>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [nonce, setNonce] = useState(0);
  useEffect(() => {
    setOffset(0);
  }, [tag]);
  useEffect(() => {
    const controller = new AbortController();
    if (offset === 0) setData(undefined);
    setError("");
    setBusy(true);
    void api<MatchPage>(
      `${CARDS_API}/accounts/${encodeURIComponent(tag)}/matches?offset=${offset}&limit=50`,
      "GET",
      undefined,
      { signal: controller.signal },
    )
      .then((result) => {
        if (!controller.signal.aborted)
          setData((previous) =>
            offset === 0 || !previous
              ? result
              : {
                  ...result,
                  have: [...previous.have, ...result.have],
                  need: [...previous.need, ...result.need],
                },
          );
      })
      .catch((cause) => {
        if (!controller.signal.aborted) {
          if (
            cause instanceof ApiError &&
            cause.status === 403 &&
            cause.message === "This account is not in a family clan"
          ) {
            setData(undefined);
          } else onDenied(cause);
          setError(
            cause instanceof Error ? cause.message : "Could not find trades.",
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [tag, revision, offset, nonce, onDenied]);
  return (
    <>
      {busy && <p role="status">Finding trades…</p>}
      {error === "This account is not in a family clan" ? (
        <EmptyState
          title={error}
          line="Find trades works when it joins a family clan."
        />
      ) : (
        error && (
          <LoadError
            message={error}
            onRetry={() => setNonce((value) => value + 1)}
          />
        )
      )}
      {data && (
        <>
          <FilterChips
            label="Trade list"
            value={kind}
            options={[
              {
                value: "have",
                label: "Have a card you need",
                count: data.have_total ?? data.have.length,
              },
              {
                value: "need",
                label: "Need your spares",
                count: data.need_total ?? data.need.length,
              },
            ]}
            onChange={setKind}
          />
          <TradeList
            title={
              kind === "have"
                ? "Members who have a card you need"
                : "Members who need your spares"
            }
            rows={data[kind]}
            cards={cards}
          />
          {(data.has_more ??
            Math.max(data.have_total || 0, data.need_total || 0) >
              offset + 50) && (
            <Button
              disabled={busy}
              onClick={() => setOffset((value) => value + 50)}
            >
              Load more
            </Button>
          )}
        </>
      )}
    </>
  );
}
