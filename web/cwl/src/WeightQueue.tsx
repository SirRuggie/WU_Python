import { searchInputProps } from "./inputProps";
import { RefreshButton } from "./RefreshControl";
import { useDashboardPermission } from "./DashboardPermissions";
import { usesClanWeights } from "./clanWeightPolicy";
import { useEffect, useRef, useState, type ReactNode } from "react";
import SectionTabs from "./SectionTabs";
import ListToolbar from "./rosterUi/ListToolbar";
import SortTrigger from "./rosterUi/SortTrigger";
import ActionPanel from "./ActionPanel";
import { Input, Button } from "./rosterUi/primitives";
import { compactWeightState } from "./CompactWeightField";
import type { ManualWeightDraft } from "./manualWeight";
import type { RosterAccount, RosterClan } from "./roster";
import WeightQueueRow from "./WeightQueueRow";
import useLocationNow from "./useLocationNow";
import "./WeightQueue.css";

type Props = {
  toolbarActions?: ReactNode;
  onOrderChange?: (tags: string[]) => void;
  onDirty?: (dirty: boolean) => void;
  onDirtyCount?: (count: number) => void;
  resetToken?: number;
  accounts: RosterAccount[];
  clans?: RosterClan[];
  busy: boolean;
  archived?: boolean;
  metadataUpdating?: boolean;
  onEdit: (tag: string) => void;
  onSave: (tag: string, weight: number) => Promise<boolean>;
  onRefresh: () => void;
};
const emptyDraft: ManualWeightDraft = { unit: "loot", text: "" };

export default function WeightQueue({
  toolbarActions,
  accounts,
  onOrderChange,
  clans = [],
  busy,
  archived = false,
  metadataUpdating = false,
  onEdit,
  onSave,
  onRefresh,
  onDirty,
  onDirtyCount,
  resetToken,
}: Props) {
  const [search, setSearch] = useState("");
  const [scope, setScope] = useState<"all" | "main" | "lazy">(() =>
    accounts.some(
      (account) => account.pool === "lazy" && account.effective_weight === null,
    )
      ? "lazy"
      : "all",
  );
  const [sort, setSort] = useState<"th" | "name" | "pool" | "clan">("th");
  const [sortOpen, setSortOpen] = useState(false);
  const sortTrigger = useRef<HTMLButtonElement>(null);
  const sortLabels = {
    th: "Highest TH first",
    name: "Name A–Z",
    pool: "Pool",
    clan: "Current clan A–Z",
  };
  const [now] = useLocationNow();
  const [focusedWeight, setFocusedWeight] = useState(false);
  const [refreshOrder, setRefreshOrder] = useState(0);
  const [clanOrder, setClanOrder] = useState<{
    key: string;
    tags: string[];
    fwaTags: string[];
  }>({ key: "", tags: [], fwaTags: [] });
  const [permissionNotice, setPermissionNotice] = useState(false);
  const [limit, setLimit] = useState(50);
  const [drafts, setDrafts] = useState<Record<string, ManualWeightDraft>>({});
  const [unit, setUnit] = useState<ManualWeightDraft["unit"]>("loot");
  const previousResetToken = useRef(resetToken);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const mounted = useRef(true);
  const inputs = useRef(new Map<string, HTMLInputElement>());
  const searchInput = useRef<HTMLInputElement>(null);
  const [focusTarget, setFocusTarget] = useState<string | null>(null);
  const missing = accounts.filter(
    (account) => account.effective_weight === null,
  );
  const query = search.trim().toLocaleLowerCase();
  const scoped = missing.filter(
    (account) => scope === "all" || account.pool === scope,
  );
  const dirtyCount = missing.filter(
    (account) => !!drafts[account.tag]?.text.trim(),
  ).length;
  const dirty = dirtyCount > 0;
  const currentClan = (account: RosterAccount) =>
    Number.isFinite(Date.parse(account.current_clan_checked_at || "")) &&
    account.current_clan_tag
      ? account.current_clan_name || account.current_clan_tag
      : "";
  const latestMatching = scoped
    .filter((account) =>
      `${account.player_name} ${account.tag} ${account.current_clan_name || ""} ${account.current_clan_tag || ""}`
        .toLocaleLowerCase()
        .includes(query),
    )
    .sort(
      (a, b) =>
        Number(usesClanWeights(b)) - Number(usesClanWeights(a)) ||
        (sort === "th"
          ? (b.town_hall ?? 0) - (a.town_hall ?? 0)
          : sort === "pool"
            ? a.pool.localeCompare(b.pool)
            : sort === "clan"
              ? Number(!currentClan(a)) - Number(!currentClan(b)) ||
                currentClan(a).localeCompare(currentClan(b)) ||
                (b.town_hall ?? 0) - (a.town_hall ?? 0)
              : 0) ||
        a.player_name.localeCompare(b.player_name) ||
        a.tag.localeCompare(b.tag),
    );
  const listKey = JSON.stringify([sort, scope, search, refreshOrder]);
  const holdClanOrder = sort === "clan" && (dirty || focusedWeight);
  const retainedOrder = holdClanOrder && clanOrder.key === listKey;
  const byTag = new Map(scoped.map((account) => [account.tag, account]));
  const matching = retainedOrder
    ? clanOrder.tags.flatMap((tag) => {
        const account = byTag.get(tag);
        return account ? [account] : [];
      })
    : latestMatching;
  const fwaTags = retainedOrder
    ? new Set(clanOrder.fwaTags)
    : new Set(matching.filter(usesClanWeights).map((account) => account.tag));
  const latestOrderKey = latestMatching.map((account) => account.tag).join("|");
  const latestFwaKey = latestMatching
    .filter(usesClanWeights)
    .map((account) => account.tag)
    .join("|");
  useEffect(() => {
    if (holdClanOrder && clanOrder.key === listKey) return;
    setClanOrder((current) => {
      const tags = latestOrderKey ? latestOrderKey.split("|") : [];
      const fwaTags = latestFwaKey ? latestFwaKey.split("|") : [];
      return current.key === listKey &&
        current.tags.join("|") === latestOrderKey &&
        current.fwaTags.join("|") === latestFwaKey
        ? current
        : { key: listKey, tags, fwaTags };
    });
  }, [holdClanOrder, clanOrder.key, listKey, latestOrderKey, latestFwaKey]);
  const shown = matching.slice(0, limit);
  const orderKey = matching.map((account) => account.tag).join("|");
  useEffect(() => {
    onOrderChange?.(orderKey ? orderKey.split("|") : []);
  }, [orderKey, onOrderChange]);
  const canWeight = useDashboardPermission("clan_weights");
  const disabled = busy || saving || archived;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    onDirty?.(dirty);
    onDirtyCount?.(dirtyCount);
    return () => {
      onDirty?.(false);
      onDirtyCount?.(0);
    };
  }, [dirty, dirtyCount, onDirty, onDirtyCount]);
  useEffect(() => {
    if (previousResetToken.current === resetToken) return;
    previousResetToken.current = resetToken;
    setDrafts({});
    setErrors({});
    setFocusTarget(null);
  }, [resetToken]);
  useEffect(() => {
    if (disabled || focusTarget === null) return;
    (inputs.current.get(focusTarget) || searchInput.current)?.focus();
    setFocusTarget(null);
  }, [disabled, focusTarget, accounts]);

  async function save(account: RosterAccount) {
    if (disabled || !canWeight || pending.current) return;
    const state = compactWeightState({
      ...(drafts[account.tag] || emptyDraft),
      unit,
    });
    if (state.weight === null || state.error) return;
    const index = matching.findIndex((item) => item.tag === account.tag);
    const next = [
      ...matching.slice(index + 1),
      ...matching.slice(0, index).reverse(),
    ][0];
    pending.current = true;
    setSaving(true);
    try {
      const saved = await onSave(account.tag, state.weight);
      if (!mounted.current) return;
      if (saved) {
        setDrafts((current) => {
          const copy = { ...current };
          delete copy[account.tag];
          return copy;
        });
        setFocusTarget(next?.tag || "");
      } else
        setErrors((current) => ({
          ...current,
          [account.tag]:
            "Weight was not saved. Check the message above and try again.",
        }));
    } catch (error) {
      if (mounted.current)
        setErrors((current) => ({
          ...current,
          [account.tag]:
            error instanceof Error
              ? error.message
              : "Weight could not be saved.",
        }));
    } finally {
      pending.current = false;
      if (mounted.current) setSaving(false);
    }
  }

  return (
    <section
      className="card roster-ui weight-queue"
      aria-labelledby="weight-queue-title"
      onFocusCapture={(event) => {
        if (
          event.target instanceof HTMLInputElement &&
          event.target.closest(".compact-weight-field")
        )
          setFocusedWeight(true);
      }}
      onBlurCapture={(event) => {
        if (
          event.target instanceof HTMLInputElement &&
          event.target.closest(".compact-weight-field")
        )
          setFocusedWeight(
            event.relatedTarget instanceof HTMLInputElement &&
              !!event.relatedTarget.closest(".compact-weight-field"),
          );
      }}
    >
      <div className="weight-queue-heading">
        <h2 id="weight-queue-title">Needs weight · {scoped.length}</h2>
        <RefreshButton
          busy={busy || saving}
          disabled={archived}
          onRefresh={() => {
            setRefreshOrder((current) => current + 1);
            onRefresh();
          }}
          label="Refresh weights"
        />
      </div>
      {permissionNotice && (
        <p role="status">
          Permission needed: changing weights needs Clan weights access. Ask an
          owner.
        </p>
      )}

      <ListToolbar
        className="weight-queue-toolbar"
        search={
          <Input
            aria-label="Find account"
            {...searchInputProps}
            ref={searchInput}
            type="search"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setLimit(50);
            }}
            placeholder="Name, tag or clan"
          />
        }
        scope={
          <SectionTabs
            mode="segmented"
            label="Missing weight pool"
            items={[
              { id: "all", label: `All ${missing.length}` },
              {
                id: "main",
                label: `Main ${missing.filter((account) => account.pool === "main").length}`,
              },
              {
                id: "lazy",
                label: `Lazy ${missing.filter((account) => account.pool === "lazy").length}`,
              },
            ]}
            value={scope}
            onChange={(next) => {
              setScope(next);
              setLimit(50);
            }}
            disabled={busy || saving}
          />
        }
        sort={
          <SortTrigger
            ref={sortTrigger}
            label={sortLabels[sort]}
            aria-expanded={sortOpen}
            disabled={busy || saving}
            onClick={() => setSortOpen(true)}
          />
        }
        actions={toolbarActions}
      />
      {sortOpen && (
        <ActionPanel
          title="Sort missing weights"
          trigger={sortTrigger.current}
          className="roster-ui"
          onClose={() => setSortOpen(false)}
        >
          {(Object.keys(sortLabels) as (keyof typeof sortLabels)[]).map(
            (key) => (
              <Button
                key={key}
                aria-pressed={sort === key}
                onClick={() => {
                  setSort(key);
                  setRefreshOrder((current) => current + 1);
                  setLimit(50);
                  setSortOpen(false);
                }}
              >
                {sortLabels[key]}
              </Button>
            ),
          )}
        </ActionPanel>
      )}
      {!!missing.length && (
        <div
          className="weight-queue-unit-picker"
          role="group"
          aria-label="Enter weights as"
        >
          <span>Enter weights as:</span>
          <div className="weight-queue-unit-buttons">
            {(["loot", "full"] as const).map((option) => (
              <Button
                key={option}
                aria-pressed={unit === option}
                disabled={disabled}
                onClick={() => setUnit(option)}
              >
                {option === "loot" ? "Loot" : "Full"}
              </Button>
            ))}
          </div>
        </div>
      )}
      <div className="weight-queue-help">Saving does not move players.</div>
      {accounts.some((account) => account.current_fwa_status === "stale") && (
        <p role="status">
          Clan membership could not be checked. Showing last known groups.
        </p>
      )}
      {archived && (
        <div className="weight-queue-help">Archived season · view only</div>
      )}
      {!missing.length ? (
        <div role="status">
          <h3>All accounts have a weight ✓</h3>
          <div className="weight-queue-help">
            Return to the roster to preview automatic placement.
          </div>
        </div>
      ) : (
        <>
          {!matching.length && (
            <div role="status">No missing-weight accounts match this view.</div>
          )}
          {([true, false] as const).map((fwa) => (
            <div key={String(fwa)}>
              {shown.some((account) => fwaTags.has(account.tag) === fwa) && (
                <h3>{fwa ? "FWA players" : "Non-FWA accounts"}</h3>
              )}
              {shown
                .filter((account) => fwaTags.has(account.tag) === fwa)
                .map((account) => (
                  <WeightQueueRow
                    key={account.tag}
                    account={account}
                    clans={clans}
                    now={now}
                    metadataUpdating={metadataUpdating}
                    value={{ ...(drafts[account.tag] || emptyDraft), unit }}
                    onChange={(value) => {
                      setDrafts((current) => ({
                        ...current,
                        [account.tag]: value,
                      }));
                      setErrors((current) => ({
                        ...current,
                        [account.tag]: "",
                      }));
                    }}
                    disabled={disabled || !canWeight}
                    busy={busy || saving}
                    onEdit={(tag) => {
                      if (!canWeight) setPermissionNotice(true);
                      else onEdit(tag);
                    }}
                    onSave={() => void save(account)}
                    error={errors[account.tag]}
                    inputRef={(node) => {
                      if (node) inputs.current.set(account.tag, node);
                      else inputs.current.delete(account.tag);
                    }}
                  />
                ))}
            </div>
          ))}
          <div className="weight-queue-more">
            <span>
              Showing {shown.length} of {matching.length}
            </span>
            {shown.length < matching.length && (
              <Button
                disabled={busy || saving}
                onClick={() => setLimit((current) => current + 50)}
              >
                Load more
              </Button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
