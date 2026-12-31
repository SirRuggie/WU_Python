import RosterSavingStatus from "./RosterSavingStatus";
import { rosterEligibilityUnavailable } from "./roster";
import { formatNumber } from "./format";
import { countLabel } from "./countLabel";
import { useEffect, useId, useRef, useState } from "react";
import { Button, Input, StatusPill } from "./rosterUi/primitives";
import { ArrowLeft, Check, Eye, X, LockKeyhole } from "lucide-react";
import ActionPanel from "./ActionPanel";
import { api, ApiError, type Pool } from "./api";
import type { AutoPreview, RosterSnapshot } from "./roster";
import {
  planPresentation,
  publishedMoveCount,
  rosterWeightSummary,
} from "./rosterPlanPresentation";
import "./RosterBalance.css";
import { formattedRosterWeight, totalRosterWeight } from "./rosterTotalWeight";
import { compactRosterWeight } from "./rosterCompactWeight";
import { comparisonWeightRange } from "./comparePresentation";

type Props = {
  roster: RosterSnapshot;
  seasonId: string;
  tags: string[];
  hiddenTags?: string[];
  trigger: HTMLElement | null;
  automatic?: boolean;
  pool?: Pool | "all";
  onClose: () => void;
  onSaved: (actedOnTags: string[]) => Promise<void>;
  onBusy: (busy: boolean) => void;
  onPermissionError?: (error: ApiError) => void;
};
const splitReasons: Record<string, string> = {
  full: "Clan full",
  weight_rule: "Weight rule",
  locked_split: "Already split by locks",
};
const reasons: Record<string, string> = {
  filler_manual_only: "Filler · manual only",
  locked: "Locked placement",
  kept: "Locked placement",
  missing_weight: "Missing weight",
  source_unavailable: "Weight source unavailable",
  full: "Matching clans are full",
  leader_clan_full: "Leader's clan is full",
  no_eligible_rule: "No clan matches the pool and weight rules",
};
const totalText = (value: number | null) =>
  value === null ? "Total: no weights yet" : totalRosterWeight(value);
export default function RosterBalance({
  roster,
  seasonId,
  tags,
  hiddenTags = [],
  trigger,
  automatic = false,
  pool = "all",
  onClose,
  onSaved,
  onBusy,
  onPermissionError,
}: Props) {
  const pending = useRef(false),
    alive = useRef(true);
  const [hosts, setHosts] = useState<string[]>([]),
    [search, setSearch] = useState("");
  const [chosenPool, setChosenPool] = useState<Pool | "">(
    pool === "all" ? "" : pool,
  );
  const [includeLocked, setIncludeLocked] = useState(false),
    [preview, setPreview] = useState<AutoPreview | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [published, setPublished] = useState<
    { tag: string; assigned_clan_tag: string | null }[] | null
  >(null);
  const [publicationStatus, setPublicationStatus] = useState<
    "loading" | "none" | "published" | "unavailable"
  >("loading");
  useEffect(() => {
    alive.current = true;
    let active = true;
    api<{ published: unknown }>(
      `/seasons/${encodeURIComponent(seasonId)}/publication`,
    )
      .then(async (result) => {
        if (!active) return;
        if (!result.published) {
          setPublicationStatus("none");
          return;
        }
        const data = await api<{
          publication_available: boolean;
          accounts: { tag: string; assigned_clan_tag: string | null }[];
        }>(
          `/seasons/${encodeURIComponent(seasonId)}/arrival-check?source=published&background=1`,
        );
        if (active) {
          setPublished(data.publication_available ? data.accounts : []);
          setPublicationStatus(
            data.publication_available ? "published" : "unavailable",
          );
        }
      })
      .catch((cause) => {
        if (active) {
          setPublicationStatus("unavailable");
          if (cause instanceof ApiError && [401, 403].includes(cause.status))
            onPermissionError?.(cause);
        }
      });
    return () => {
      active = false;
      alive.current = false;
    };
  }, [seasonId]);
  const candidates = automatic
    ? roster.accounts
        .filter((a) => !a.assigned_clan_tag && a.pool === chosenPool)
        .map((a) => a.tag)
    : tags;
  const hiddenCandidates = automatic
    ? hiddenTags.filter((tag) => candidates.includes(tag))
    : hiddenTags;
  const pools = new Set(
    roster.accounts
      .filter((a) => candidates.includes(a.tag))
      .map((a) => a.pool),
  );
  const eligibilityUnavailable = rosterEligibilityUnavailable(roster);
  const clans = roster.clans.filter(
    (c) =>
      !eligibilityUnavailable &&
      !c.archived &&
      !c.awaiting &&
      c.pool &&
      (automatic ? c.pool === chosenPool : pools.has(c.pool)),
  );
  const targetTags = automatic
    ? clans
        .filter((c) => c.capacity === 15 || c.capacity === 30)
        .map((c) => c.tag)
    : hosts;
  const allowed =
    !eligibilityUnavailable &&
    (automatic
      ? !!chosenPool && targetTags.length > 0
      : hosts.length >= 2 && tags.length > 0 && tags.length <= 50);
  const summary = preview
    ? planPresentation(
        roster.accounts,
        roster.clans,
        preview,
        candidates,
        targetTags,
      )
    : null;
  const clanName = (tag: string | null) =>
    roster.clans.find((c) => c.tag === tag)?.name || tag || "Unplaced";
  const skippedLocked =
    preview?.unassigned.filter(
      (item) => item.reason === "locked" || item.reason === "kept",
    ) || [];
  const unrankedOrder = new Map(
    automatic ? preview?.unranked?.map((clan, index) => [clan.tag, index]) : [],
  );
  const previewClans = [...(summary?.clans || [])].sort(
    (left, right) =>
      (unrankedOrder.get(left.clan.tag) ?? Number.MAX_SAFE_INTEGER) -
      (unrankedOrder.get(right.clan.tag) ?? Number.MAX_SAFE_INTEGER),
  );
  const destinationOrder = new Map(
    previewClans.map(({ clan }, index) => [clan.tag, index]),
  );
  const displayMoves = [...(preview?.placements || [])];
  if (automatic) {
    const accounts = new Map(
      roster.accounts.map((account) => [account.tag, account]),
    );
    displayMoves.sort(
      (left, right) =>
        (destinationOrder.get(left.assigned_clan_tag) ??
          Number.MAX_SAFE_INTEGER) -
          (destinationOrder.get(right.assigned_clan_tag) ??
            Number.MAX_SAFE_INTEGER) ||
        Number(accounts.get(left.tag)?.effective_weight == null) -
          Number(accounts.get(right.tag)?.effective_weight == null) ||
        (accounts.get(left.tag)?.effective_weight == null
          ? (accounts.get(right.tag)?.town_hall ?? 0) -
            (accounts.get(left.tag)?.town_hall ?? 0)
          : (accounts.get(right.tag)?.effective_weight ?? 0) -
            (accounts.get(left.tag)?.effective_weight ?? 0)) ||
        left.tag.localeCompare(right.tag),
    );
  }
  const [retryPreview, setRetryPreview] = useState(false);
  const [applyReady, setApplyReady] = useState(false);
  const applyAllowed = useRef(false);
  const applyTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const summaryElement = useRef<HTMLParagraphElement>(null);
  const errorElement = useRef<HTMLParagraphElement>(null);
  const retryId = useId();
  function cancelApplyDelay() {
    if (applyTimer.current !== null) clearTimeout(applyTimer.current);
    applyTimer.current = null;
    applyAllowed.current = false;
  }
  function close() {
    cancelApplyDelay();
    onClose();
  }
  useEffect(() => {
    cancelApplyDelay();
    if (!preview) return;
    summaryElement.current?.focus({ preventScroll: true });
    applyTimer.current = setTimeout(() => {
      applyAllowed.current = true;
      applyTimer.current = null;
      setApplyReady(true);
    }, 1000);
    return cancelApplyDelay;
  }, [preview]);
  useEffect(() => {
    if (!error) return;
    errorElement.current?.scrollIntoView({ block: "nearest" });
    if (retryPreview)
      document.getElementById(retryId)?.focus({ preventScroll: true });
    else errorElement.current?.focus({ preventScroll: true });
  }, [error, retryPreview]);
  const [planNotice, setPlanNotice] = useState("");
  const [saving, setSaving] = useState(false);
  async function run(apply: boolean, lockedOverride?: boolean) {
    if (pending.current || !allowed || (apply && !applyAllowed.current)) return;
    pending.current = true;
    setSaving(apply);
    setBusy(true);
    onBusy(true);
    setError("");
    setRetryPreview(false);
    const requestedTags = [...tags];
    const requestedPlacements =
      preview?.placements.map((placement) => ({ ...placement })) ?? [];
    const body = automatic
      ? { revision: preview?.revision ?? roster.revision, pool: chosenPool }
      : {
          mode: "balance",
          revision: preview?.revision ?? roster.revision,
          tags: requestedTags,
          clan_tags: hosts,
          include_locked: lockedOverride ?? includeLocked,
        };
    try {
      if (apply && preview) {
        await api(
          `/seasons/${encodeURIComponent(seasonId)}/roster/auto-apply`,
          "POST",
          {
            ...body,
            placements: requestedPlacements,
            ...(automatic && preview.league_revision
              ? { league_revision: preview.league_revision }
              : {}),
          },
        );
        if (alive.current) {
          await onSaved(
            automatic
              ? requestedPlacements.map((placement) => placement.tag)
              : requestedTags,
          );
          onClose();
        }
      } else {
        const value = await api<AutoPreview>(
          `/seasons/${encodeURIComponent(seasonId)}/roster/auto-preview`,
          "POST",
          body,
        );
        if (alive.current) {
          cancelApplyDelay();
          setApplyReady(false);
          setPreview(value);
          if (lockedOverride === undefined) setPlanNotice("");
          if (lockedOverride !== undefined) {
            setIncludeLocked(lockedOverride);
            setPlanNotice(
              lockedOverride
                ? "Plan updated: locked accounts included. Review the revised moves."
                : "Plan updated: locked accounts excluded.",
            );
          }
        }
      }
    } catch (cause) {
      if (alive.current) {
        setError(
          cause instanceof Error
            ? cause.message
            : "Could not prepare placements. Try again.",
        );
        if (cause instanceof ApiError) {
          if (cause.status === 409 || (automatic && cause.status === 503))
            setPreview(null);
          if (automatic && cause.status === 503) setRetryPreview(true);
          if ([401, 403].includes(cause.status)) onPermissionError?.(cause);
        }
      }
    } finally {
      pending.current = false;
      if (alive.current) {
        setBusy(false);
        setSaving(false);
      }
      onBusy(false);
    }
  }
  return (
    <ActionPanel
      className="roster-ui"
      title={automatic ? "Auto-place unplaced" : "Balance across clans"}
      trigger={trigger}
      busy={busy}
      ariaBusy={saving}
      onClose={close}
      footer={
        preview ? (
          <>
            <Button
              icon={ArrowLeft}
              type="button"
              disabled={busy}
              onClick={() => {
                setPreview(null);
                setPlanNotice("");
              }}
            >
              Back to clans
            </Button>
            <Button
              type="button"
              icon={saving ? undefined : Check}
              variant="primary"
              disabled={
                busy ||
                !allowed ||
                !applyReady ||
                !preview.placements.length ||
                preview.revision !== roster.revision
              }
              onClick={() => void run(true)}
            >
              {busy ? (
                saving ? (
                  <RosterSavingStatus />
                ) : (
                  "Preparing…"
                )
              ) : (
                `Apply ${countLabel(preview.placements.length, "move")}`
              )}
            </Button>
          </>
        ) : (
          <>
            <Button icon={X} disabled={busy} onClick={close}>
              Cancel
            </Button>
            <Button
              icon={Eye}
              id={retryId}
              variant="primary"
              disabled={busy || !allowed}
              onClick={() => void run(false)}
            >
              {busy
                ? "Preparing…"
                : retryPreview
                  ? "Try again"
                  : "Preview placements"}
            </Button>
          </>
        )
      }
      expandOnSearchFocus
    >
      <div className="roster-balance-panel" aria-busy={saving || undefined}>
        {error && (
          <p
            role="alert"
            className="notice error"
            ref={errorElement}
            tabIndex={-1}
          >
            {error}
          </p>
        )}
        {eligibilityUnavailable && (
          <p role="status">
            Hosting clans are unavailable. Refresh before placing accounts.
          </p>
        )}
        {!preview ? (
          <>
            <p>
              {automatic
                ? "Place unplaced accounts using the current clan rules."
                : `${tags.length} selected · Select at least 2 hosting clans.`}
            </p>
            {!!hiddenCandidates.length && (
              <details>
                <summary>
                  {hiddenCandidates.length}{" "}
                  {automatic ? "accounts" : "selected accounts"} not visible in
                  the list
                </summary>
                <ul>
                  {roster.accounts
                    .filter((a) => hiddenCandidates.includes(a.tag))
                    .map((a) => (
                      <li key={a.tag}>
                        {a.player_name} · {a.tag}
                      </li>
                    ))}
                </ul>
              </details>
            )}
            {automatic && pool === "all" && (
              <fieldset disabled={busy}>
                <legend>Select a pool</legend>
                <div className="roster-plan-pools">
                  {(["main", "lazy"] as const).map((p) => (
                    <Button
                      type="button"
                      aria-pressed={chosenPool === p}
                      key={p}
                      onClick={() => {
                        setChosenPool(p);
                        setError("");
                        setRetryPreview(false);
                      }}
                    >
                      {p === "main" ? "Main CWL" : "Lazy CWL"}
                    </Button>
                  ))}
                </div>
              </fieldset>
            )}
            {!automatic && (
              <label>
                Find hosting clans
                <Input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  disabled={busy}
                  placeholder="Clan name or tag"
                />
              </label>
            )}
            {(!automatic || chosenPool) && (
              <fieldset disabled={busy}>
                <legend>
                  {automatic ? "Eligible hosting clans" : "Hosting clans"}
                </legend>
                {clans
                  .filter((c) =>
                    [c.name, c.tag].some((v) =>
                      v.toLowerCase().includes(search.toLowerCase().trim()),
                    ),
                  )
                  .map((c) => {
                    const stats = rosterWeightSummary(
                        roster.accounts.filter(
                          (a) => a.assigned_clan_tag === c.tag,
                        ),
                      ),
                      configured = c.capacity === 15 || c.capacity === 30;
                    return (
                      <label className="roster-plan-clan" key={c.tag}>
                        {!automatic && (
                          <input
                            type="checkbox"
                            checked={hosts.includes(c.tag)}
                            disabled={!configured}
                            onChange={(e) =>
                              setHosts(
                                e.target.checked
                                  ? [...hosts, c.tag]
                                  : hosts.filter((t) => t !== c.tag),
                              )
                            }
                          />
                        )}
                        <span>
                          <strong>{c.name}</strong>
                          <small>
                            {c.pool === "main" ? "Main CWL" : "Lazy CWL"} ·{" "}
                            {stats.count}
                            {c.capacity === null
                              ? " · Not set up"
                              : `/${c.capacity}`}{" "}
                            · {totalText(stats.total)}
                          </small>
                          {stats.weighed < stats.count && (
                            <small>
                              {stats.weighed} of {stats.count} weighed
                            </small>
                          )}
                          {!configured && (
                            <small>Set clan size in Hosting clans first.</small>
                          )}
                        </span>
                      </label>
                    );
                  })}
                {!clans.length && <p>No hosting clans match this pool.</p>}
              </fieldset>
            )}
            {!automatic && (
              <label className="roster-plan-lock">
                <input
                  type="checkbox"
                  checked={includeLocked}
                  disabled={busy}
                  onChange={(e) => setIncludeLocked(e.target.checked)}
                />
                Include locked placements
              </label>
            )}
            <small>
              {automatic
                ? chosenPool === "main"
                  ? "Accounts with no weight go in last. Signups stay unchanged."
                  : chosenPool === "lazy"
                    ? "Missing or unavailable weights are skipped. Signups stay unchanged."
                    : "Signups stay unchanged."
                : "Missing or unavailable weights are skipped. Signups stay unchanged."}
            </small>
          </>
        ) : (
          <>
            {planNotice && <p role="status">{planNotice}</p>}
            {!automatic && (includeLocked || skippedLocked.length > 0) && (
              <Button
                icon={LockKeyhole}
                type="button"
                disabled={
                  busy || !allowed || preview.revision !== roster.revision
                }
                onClick={() => void run(false, !includeLocked)}
              >
                {includeLocked
                  ? "Exclude locked"
                  : `Include ${countLabel(skippedLocked.length, "locked account")}`}
              </Button>
            )}
            <p role="status" ref={summaryElement} tabIndex={-1}>
              {countLabel(preview.placements.length, "move")} ·{" "}
              {formatNumber(preview.unassigned.length)} skipped ·{" "}
              {summary ? formatNumber(summary.unchanged.length) : ""} unchanged
              {automatic &&
                !!preview.split?.length &&
                ` · ${formatNumber(preview.split.length)} split`}
            </p>
            {publicationStatus === "published" && published && (
              <p className="notice warning">
                Changes draft placements for{" "}
                {countLabel(publishedMoveCount(preview, published), "player")}{" "}
                with published assignments. Members see no change until you
                publish.
              </p>
            )}
            {publicationStatus === "loading" && (
              <p role="status">Checking published assignments…</p>
            )}
            {publicationStatus === "unavailable" && (
              <p className="notice warning">
                Published assignments could not be checked. These are draft
                changes; members see no change until you publish.
              </p>
            )}
            {!!preview.leader_unavailable?.length && (
              <p className="roster-leader-notice">
                Leader check unavailable for{" "}
                {preview.leader_unavailable
                  .map(
                    (tag) =>
                      roster.clans.find((clan) => clan.tag === tag)?.name ||
                      "Unavailable clan",
                  )
                  .join(", ")}
              </p>
            )}
            {!!preview.leader_notes?.length && (
              <ul className="roster-leader-notice">
                {preview.leader_notes.map((note) => (
                  <li key={note.tag}>
                    {roster.accounts.find((account) => account.tag === note.tag)
                      ?.player_name || note.tag}{" "}
                    · Leader of {clanName(note.leader_clan_tag)} ·{" "}
                    {note.assigned_clan_tag
                      ? `assigned to ${clanName(note.assigned_clan_tag)}`
                      : "held unassigned"}
                  </li>
                ))}
              </ul>
            )}
            <div className="roster-plan-totals">
              {previewClans.map(({ clan, before, after }) => {
                const unranked = automatic
                  ? preview.unranked?.find((item) => item.tag === clan.tag)
                  : undefined;
                const range = comparisonWeightRange(clan);
                return (
                  <div key={clan.tag}>
                    <strong>{clan.name}</strong>
                    {unrankedOrder.has(clan.tag) && (
                      <StatusPill tone="neutral">Unranked</StatusPill>
                    )}
                    <span>
                      {before.count} → {after.count}
                      {clan.capacity === null
                        ? " · Not set up"
                        : `/${clan.effective_capacity} accounts`}
                    </span>
                    <span>
                      {totalText(before.total)} →{" "}
                      {after.total === null
                        ? "Total: no weights yet"
                        : formattedRosterWeight(after.total)}
                    </span>
                    {unranked && unranked.open > 0 && (
                      <small>
                        {unranked.open} open
                        {range &&
                          ` · no more unplaced accounts ${clan.min_weight !== null ? `at ${range}` : range}`}
                      </small>
                    )}
                    {after.weighed < after.count && (
                      <small>
                        {after.weighed} of {after.count} weighed
                      </small>
                    )}
                  </div>
                );
              })}
            </div>
            <details open>
              <summary>Moves · {preview.placements.length}</summary>
              <ul>
                {displayMoves.map((p) => {
                  const a = roster.accounts.find((a) => a.tag === p.tag);
                  const split =
                    automatic &&
                    preview.split?.find((item) => item.tag === p.tag);
                  return (
                    <li key={p.tag}>
                      <strong>
                        {a?.player_name || p.tag}
                        {automatic &&
                          ` · ${a?.effective_weight == null ? `${a?.town_hall ? `TH${a.town_hall}` : "Town Hall unknown"} · no weight` : compactRosterWeight(a.effective_weight)}`}
                      </strong>
                      <span>
                        {clanName(a?.assigned_clan_tag ?? null)} →{" "}
                        {clanName(p.assigned_clan_tag)}
                      </span>
                      {p.leader && (
                        <StatusPill tone="neutral">Leader</StatusPill>
                      )}
                      {split && (
                        <small>
                          Split from other accounts ·{" "}
                          {splitReasons[split.reason] || split.reason}
                        </small>
                      )}
                      {hiddenTags.includes(p.tag) && (
                        <small>Not visible in list</small>
                      )}
                    </li>
                  );
                })}
              </ul>
            </details>
            <details open={preview.unassigned.length > 0}>
              <summary>Skipped · {preview.unassigned.length}</summary>
              <ul>
                {preview.unassigned.map((p) => (
                  <li key={p.tag}>
                    {roster.accounts.find((a) => a.tag === p.tag)
                      ?.player_name || p.tag}{" "}
                    ·{" "}
                    {automatic &&
                    chosenPool === "main" &&
                    p.reason === "missing_weight"
                      ? "No weight · Main clans have a weight range"
                      : reasons[p.reason] || p.reason}
                    {hiddenTags.includes(p.tag) && " · Not visible in list"}
                  </li>
                ))}
              </ul>
            </details>
            <details>
              <summary>Unchanged · {summary?.unchanged.length}</summary>
              <ul>
                {summary?.unchanged.map((a) => (
                  <li key={a.tag}>
                    {a.player_name} · {clanName(a.assigned_clan_tag)}
                    {hiddenTags.includes(a.tag) && " · Not visible in list"}
                  </li>
                ))}
              </ul>
            </details>
          </>
        )}
      </div>
    </ActionPanel>
  );
}
