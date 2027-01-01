import { formatDateTime } from "./format";
import { visibleRefresh } from "./visibleRefresh";
import DiscordIdentity from "./DiscordIdentity";
import useDiscordIdentities from "./useDiscordIdentities";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import ChannelCombobox from "./ChannelCombobox";
import ConfirmDialog from "./ConfirmDialog";
import { cwlDialogReturnTarget } from "./cwlDialogFocus";
import DeclarationPingReview from "./DeclarationPingReview";
import type { PingReceipt, PingReview, PingState } from "./declarationPings";
import "./DeclarationPingPanel.css";
import { Button } from "./rosterUi/primitives";
import { DISCORD_GUILD_ID } from "./discordGuild";
import { dashboardPath } from "./dashboardHistory";

export type PingAttention = { message: string; reveal: () => void };

export default function DeclarationPingPanel({
  seasonId,
  pool,
  missing,
  allStarted = false,
  locationStatus,
  onDirty = () => {},
  onWorking = () => {},
  onAttentionChange,
}: {
  seasonId: string;
  pool: "main" | "lazy";
  missing: number;
  allStarted?: boolean;
  locationStatus?: "checking" | "unavailable";
  onDirty?: (dirty: boolean) => void;
  onWorking?: (working: boolean) => void;
  onAttentionChange?: (attention: PingAttention | null) => void;
}) {
  const base = `/seasons/${seasonId}/declaration-pings/${pool}`;
  const [state, setState] = useState<PingState>();
  const [channel, setChannel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [review, setReview] = useState<PingReview>();
  const [closing, setClosing] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [receipt, setReceipt] = useState<PingReceipt>();
  const [clock, setClock] = useState(Date.now() / 1000);
  const reviewOpener = useRef<HTMLButtonElement>(null);
  const receiptStatus = useRef<HTMLParagraphElement>(null);
  const errorStatus = useRef<HTMLParagraphElement>(null);
  const generation = useRef(0),
    readSequence = useRef(0),
    locked = useRef(false),
    dirty = useRef(false);
  const active =
    state?.active || (receipt?.state === "sending" ? receipt : undefined);
  const otherSeasonActive = !!active && String(active.season_id) !== seasonId;
  const otherSeasonMessage = otherSeasonActive
    ? active.state === "uncertain"
      ? "Another season's ping was interrupted."
      : "Another season's ping is in progress."
    : "";
  const waiting = Math.max(0, Math.ceil((state?.cooldown_until || 0) - clock));
  async function load(signal?: AbortSignal, includeChannels = true) {
    const current = generation.current;
    const sequence = ++readSequence.current;
    try {
      const value = await api<PingState>(
        base + (includeChannels ? "" : "?channels=0"),
        "GET",
        undefined,
        { signal },
      );
      if (
        current !== generation.current ||
        sequence !== readSequence.current ||
        signal?.aborted
      )
        return;
      setError("");
      setState((old) =>
        includeChannels || !value.can_send
          ? value
          : { ...value, channels: old?.channels || [], warning: old?.warning },
      );
      if (!dirty.current) setChannel(value.channel?.id || "");
      if (!value.can_send) {
        setReview(undefined);
        dirty.current = false;
        onDirty(false);
      }
    } catch (e) {
      if (
        current === generation.current &&
        sequence === readSequence.current &&
        !signal?.aborted
      ) {
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
          setState(undefined);
          setReview(undefined);
          setReceipt(undefined);
          dirty.current = false;
          onDirty(false);
        }
        setError(String((e as Error).message));
      }
    }
  }
  useEffect(() => {
    const abort = new AbortController();
    generation.current++;
    setState(undefined);
    setChannel("");
    setReceipt(undefined);
    setReview(undefined);
    setClosing(false);
    setError("");
    setExpanded(false);
    dirty.current = false;
    onDirty(false);
    void load(abort.signal);
    return () => {
      abort.abort();
      generation.current++;
      onDirty(false);
      onWorking(false);
    };
  }, [base]);
  useEffect(() => {
    if (active?.state !== "sending" && !state?.test_running) return;
    let stopped = false,
      pending = false;
    const stopRefresh = visibleRefresh(async () => {
      if (stopped || pending || document.hidden || locked.current) return;
      pending = true;
      try {
        if (receipt?.state === "sending") {
          const result = await api<{ receipt: PingReceipt }>(
            `${base}/jobs/${receipt.token}`,
          );
          if (!stopped) setReceipt(result.receipt);
        }
        if (!stopped) await load(undefined, false);
      } catch (e) {
        if (!stopped) {
          if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
            setState(undefined);
            setReview(undefined);
            setReceipt(undefined);
            setClosing(false);
            dirty.current = false;
            onDirty(false);
          }
          setError((e as Error).message);
        }
      } finally {
        pending = false;
      }
    }, 3000);
    return () => {
      stopped = true;
      stopRefresh();
    };
  }, [base, active?.token, active?.state, state?.test_running, receipt?.state]);
  useEffect(() => {
    if (!waiting) return;
    return visibleRefresh(() => setClock(Date.now() / 1000), 1000);
  }, [waiting > 0]);
  const edited = channel !== (state?.channel?.id || "");
  const chosen = state?.channels.find((c) => c.id === channel);
  const reason =
    state?.warning ||
    (!chosen?.can_send ? chosen?.reason || "Select an available channel" : "");
  async function mutate(run: () => Promise<void>) {
    if (locked.current) return;
    locked.current = true;
    const current = generation.current;
    setBusy(true);
    onWorking(true);
    setError("");
    try {
      await run();
    } catch (e) {
      if (current !== generation.current) return;
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
        setState(undefined);
        setReview(undefined);
        setReceipt(undefined);
        dirty.current = false;
        onDirty(false);
      }
      setError((e as Error).message);
    } finally {
      locked.current = false;
      setBusy(false);
      onWorking(false);
    }
  }
  function choose(value: string) {
    setChannel(value);
    dirty.current = value !== (state?.channel?.id || "");
    onDirty(dirty.current);
    setReview(undefined);
  }
  async function save() {
    const current = generation.current;
    await mutate(async () => {
      await api(base, "PUT", {
        channel_id: channel,
        revision: state!.revision,
      });
      if (current !== generation.current) return;
      dirty.current = false;
      onDirty(false);
      await load();
    });
  }
  async function prepare(mode: "live" | "test", opener: HTMLButtonElement) {
    if (mode === "live" && locationStatus) return;
    const current = generation.current;
    await mutate(async () => {
      reviewOpener.current = opener;
      const next = await api<PingReview>(`${base}/preview`, "POST", {
        revision: state!.revision,
        mode,
      });
      if (current === generation.current) setReview(next);
    });
  }
  async function send() {
    if (!review) return;
    const current = review;
    const currentGeneration = generation.current;
    setReview(undefined);
    await mutate(async () => {
      const result = await api<{ receipt: PingReceipt }>(
        `${base}/send`,
        "POST",
        {
          token: current.token,
          confirm: true,
          send_again: !!state?.sent_this_season,
        },
      );
      if (currentGeneration !== generation.current) return;
      setReceipt(result.receipt);
      await load();
    });
    requestAnimationFrame(() =>
      receiptStatus.current?.focus({ preventScroll: true }),
    );
  }
  const last = [receipt, state?.active, state?.history[0]]
    .filter((r): r is PingReceipt => !!r && String(r.season_id) === seasonId)
    .sort((a, b) => b.created_at - a.created_at)[0];
  const uncertain = receipt?.state === "uncertain";
  const attentionMessage =
    error ||
    (!otherSeasonActive && (active?.state === "uncertain" || uncertain)
      ? active?.error ||
        receipt?.error ||
        "We do not know if the pings were sent. Check the confirmed messages in Discord first."
      : "");
  const revealAttention = useCallback(() => {
    const target = errorStatus.current || receiptStatus.current;
    target?.scrollIntoView({ block: "center" });
    target?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    onAttentionChange?.(
      attentionMessage
        ? { message: attentionMessage, reveal: revealAttention }
        : null,
    );
    return () => onAttentionChange?.(null);
  }, [attentionMessage, revealAttention, onAttentionChange]);
  const pingLabel = `Ping ${missing} missing${state?.sent_this_season ? " again" : ""}`;
  const showPingButton = !!state?.can_send && !allStarted;
  const locationLabel = locationStatus
    ? locationStatus === "checking"
      ? "Checking locations…"
      : "Locations unavailable"
    : "";
  const blockedReason = error
    ? "Ping settings unavailable"
    : !state
      ? "Checking ping settings…"
      : !state.can_send
        ? "Read-only access"
        : allStarted
          ? "CWL started"
          : locationLabel
            ? locationLabel
            : busy
              ? "Checking…"
              : active || state.test_running
                ? otherSeasonMessage ||
                  "A delivery is in progress. Check its receipt."
                : edited
                  ? "Save or discard the channel change before pinging."
                  : state.lineup_changes?.length
                    ? "Publish the changed lineup before pinging."
                    : reason
                      ? reason
                      : waiting > 0
                        ? `Next ping available in ${Math.ceil(waiting / 60)} min.`
                        : missing === 0
                          ? "No missing players."
                          : "";
  const senderProfiles = useDiscordIdentities(last ? [last.actor_id] : []);
  return (
    <section className="declaration-ping-section">
      <details
        open={
          expanded ||
          busy ||
          !!error ||
          !!active ||
          uncertain ||
          !!review ||
          closing ||
          !!state?.test_running
        }
        onToggle={(event) => setExpanded(event.currentTarget.open)}
        className="declaration-ping-panel"
        aria-label={`${pool === "main" ? "Main" : "Lazy"} declaration pings`}
      >
        <summary
          onClick={(event) => {
            if (
              busy ||
              error ||
              active ||
              uncertain ||
              review ||
              closing ||
              state?.test_running
            )
              event.preventDefault();
          }}
        >
          <span className="declaration-ping-chevron" aria-hidden="true" />
          <strong>Declaration pings</strong>
          <span>
            {error
              ? "Ping settings unavailable"
              : last
                ? `${last.test ? "Last no-ping test" : last.state === "done" ? "Last pinged" : `Last delivery ${last.state}`} ${formatDateTime(new Date(last.created_at * 1000))}`
                : state
                  ? "No pings yet"
                  : "Checking last ping…"}
          </span>
        </summary>
        <div className="declaration-ping-body">
          {!!state?.lineup_changes?.length && (
            <div role="status">
              <p>
                Publish these changed {pool === "main" ? "Main" : "Lazy"}{" "}
                assignments before pinging:
              </p>
              <ul>
                {state.lineup_changes.map((row) => (
                  <li key={row.tag}>
                    {row.name} ({row.tag}): {row.published_clan || "Unplaced"} →{" "}
                    {row.draft_clan || "Unplaced"}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {!state && !error && <p role="status">Loading ping settings…</p>}
          {error && (
            <p ref={errorStatus} tabIndex={-1} role="alert">
              {error}{" "}
              <button disabled={busy} onClick={() => void load()}>
                Refresh latest settings
              </button>
            </p>
          )}
          {state?.can_send ? (
            <>
              <div className="declaration-ping-controls">
                <ChannelCombobox
                  nameOnly
                  label="Ping channel"
                  channels={state.channels}
                  value={channel}
                  disabled={busy || !!active || state.test_running}
                  onChange={choose}
                />
                {edited && (
                  <>
                    <button
                      disabled={
                        busy || !!active || state.test_running || !!reason
                      }
                      onClick={() => void save()}
                    >
                      Save channel
                    </button>
                    <button
                      disabled={busy}
                      onClick={() => choose(state.channel?.id || "")}
                    >
                      Discard
                    </button>
                  </>
                )}
              </div>
              {reason && <p>{reason}</p>}
              {edited && (
                <p>Save or discard the channel change before pinging.</p>
              )}
              {waiting > 0 && (
                <p role="status">
                  Next ping available in {Math.ceil(waiting / 60)} min.
                </p>
              )}
              <details>
                <summary className="target-summary-44">No-ping test</summary>
                <button
                  disabled={
                    busy ||
                    !!active ||
                    state.test_running ||
                    !state.test_channel.id
                  }
                  onClick={(event) => void prepare("test", event.currentTarget)}
                >
                  Send test
                </button>
                {!state.test_channel.id && (
                  <small>
                    Set the shared Test channel in Announcements for a no-ping
                    test.
                  </small>
                )}
              </details>
            </>
          ) : (
            state && (
              <p>
                Posting channel:{" "}
                {state.channel ? `#${state.channel.name}` : "Not set"} ·
                Read-only access
              </p>
            )
          )}
          {otherSeasonActive && (
            <p ref={receiptStatus} tabIndex={-1} role="status">
              {otherSeasonMessage}{" "}
              <a
                href={dashboardPath({
                  view: "declaration",
                  season: String(active.season_id),
                })}
              >
                Open that season
              </a>
            </p>
          )}
          {((!otherSeasonActive && active?.state === "sending") ||
            state?.test_running) && (
            <p role="status">
              Sending the reviewed messages… You can leave this page.
            </p>
          )}
          {state?.can_send &&
            !otherSeasonActive &&
            active?.state === "uncertain" && (
              <Button disabled={busy} onClick={() => setClosing(true)}>
                I checked Discord
              </Button>
            )}
          {closing && (
            <ConfirmDialog
              heading="I checked Discord"
              text="This sends nothing. Check the confirmed messages and the message that is not confirmed in Discord. It is not sent again automatically. Wait for the cooldown to end. Then review again before you send a new message."
              confirmLabel="I checked Discord"
              onCancel={() => setClosing(false)}
              onConfirm={() => {
                const current = generation.current;
                setClosing(false);
                void mutate(async () => {
                  await api(`${base}/close-interrupted`, "POST", {
                    token: active!.token,
                    confirm: true,
                  });
                  if (current !== generation.current) return;
                  setReceipt(undefined);
                  await load();
                });
              }}
            />
          )}
          {last && (
            <p ref={receiptStatus} tabIndex={-1} role="status">
              {last.test
                ? "No-ping test " + last.state
                : last.state === "done"
                  ? "Last pinged"
                  : "Delivery " + last.state}{" "}
              by{" "}
              <DiscordIdentity
                userId={last.actor_id}
                displayName={last.actor_name}
                resolvedMember={senderProfiles.members[last.actor_id] || null}
                resolving={senderProfiles.loading}
                variant="compact"
              />{" "}
              at {formatDateTime(new Date(last.created_at * 1000))} ·{" "}
              {last.count} players · {last.posted.length}/{last.chunks} messages
              confirmed
              {last.attempting !== null
                ? ` · message ${last.attempting + 1} not confirmed`
                : ""}
              . {last.error}
            </p>
          )}
          {last && last.posted.length > 0 && (
            <details>
              <summary className="target-summary-44">Posted messages</summary>
              <ul>
                {last.posted.map((p) => (
                  <li key={p.message_id}>
                    {/^\d+$/.test(last.channel.id) &&
                    /^\d+$/.test(p.message_id) ? (
                      <a
                        className="declaration-ping-message-link"
                        href={`https://discord.com/channels/${DISCORD_GUILD_ID}/${last.channel.id}/${p.message_id}`}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        Message {p.chunk + 1} ↗
                      </a>
                    ) : (
                      <span>Message {p.chunk + 1} · Link unavailable</span>
                    )}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {review && (
            <DeclarationPingReview
              review={review}
              busy={busy}
              onCancel={() => setReview(undefined)}
              onConfirm={() => void send()}
              returnFocus={() => cwlDialogReturnTarget(reviewOpener.current)}
            />
          )}
        </div>
      </details>
      <div className="declaration-ping-action">
        {showPingButton && (
          <Button
            disabled={!!blockedReason}
            aria-busy={
              locationStatus === "checking" ||
              (!locationStatus && busy) ||
              undefined
            }
            onClick={(event) => void prepare("live", event.currentTarget)}
          >
            {locationLabel || (busy ? "Checking…" : pingLabel)}
          </Button>
        )}
        {blockedReason &&
          !otherSeasonActive &&
          !(showPingButton && locationLabel === blockedReason) && (
            <span role="status">{blockedReason}</span>
          )}
      </div>
    </section>
  );
}
