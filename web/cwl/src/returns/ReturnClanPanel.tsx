import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { sectionEndpoint } from "../managementRequests";
import { Trash2 } from "lucide-react";
import { countLabel } from "../countLabel";
import ActionMenu, { type ActionMenuItem } from "../rosterUi/ActionMenu";
import ManagementActionResult from "../ManagementActionResult";
import useManagementActionRunner, {
  type ManagementActionRunnerProps,
} from "../useManagementActionRunner";
import type { ManagementResult } from "../serverManagement";
import {
  displayDate,
  lastReturnRun,
  returnFrequency,
  sendReviewText,
  sendReviewMatches,
  sendReviewValues,
  type ReturnSendReview,
} from "./model";
import "./ReturnClanPanel.css";

export default function ReturnClanPanel(
  props: ManagementActionRunnerProps & {
    actionResult: ManagementResult | null;
  },
) {
  const { document, draft, setDraft, actionResult } = props;
  const status = document.return_status!;
  const runAction = useManagementActionRunner(props);
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState(false);
  const [addError, setAddError] = useState("");
  const selectAll = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const tagInput = useRef<HTMLInputElement>(null);
  const removeButtons = useRef(new Map<string, HTMLButtonElement>());
  const pendingFocus = useRef(false);
  const acting = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const sendContext = JSON.stringify([
    document.endpoint,
    document.revision,
    document.return_recipient_review_available,
    document.return_expiry_window_available,
  ]);
  const currentSendContext = useRef(sendContext);
  currentSendContext.current = sendContext;
  const isolate = (value: string) => `\u2068${value}\u2069`;
  const focusAfterReload = useRef<string | "heading" | "add" | null>(null);
  const players = (
    document.fields.find((field) => field.key === "player_tags")?.options || []
  ).map((option) => ({
    tag: option.value,
    name: option.label.endsWith(` · ${option.value}`)
      ? option.label.slice(0, -` · ${option.value}`.length)
      : option.label,
  }));
  const selected = Array.isArray(draft.player_tags) ? draft.player_tags : [];
  const selectedPlayers = players.filter((player) =>
    selected.includes(player.tag),
  );
  const matching = players.filter((player) =>
    `${player.name} ${player.tag}`
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );
  const rows = expanded ? matching : matching.slice(0, 20);
  const selectedMatching = matching.filter((player) =>
    selected.includes(player.tag),
  ).length;
  const allSelected =
    matching.length > 0 && selectedMatching === matching.length;
  const expired =
    status.list_expired ??
    (status.state === "expired" &&
      (!status.list_expires_at ||
        new Date(status.list_expires_at).getTime() <= Date.now()));
  const absent = status.state === "not_saved";
  const fwa = draft.section === "FWA";
  const busy = props.busy || !!props.statusUrl;
  const readonly = !!document.readonly || props.selected.allowed === false;
  const disabled = busy || readonly;
  const channelField = document.fields.find(
    (field) => field.key === "destination",
  );
  const channel = channelField?.options?.find(
    (option) => option.value === String(draft.destination),
  )?.label;
  const channelName =
    channel && !/^\d+$/.test(channel)
      ? `#${channel.replace(/^#/, "")}`
      : "the return channel";
  const interval = Number(draft.every_minutes || 60);
  const running =
    status.state === "scheduled" &&
    !status.future_start &&
    status.label !== "Scheduled to start";
  const scheduled =
    status.state === "scheduled" && status.label === "Scheduled to start";
  const stateLabel = absent
    ? "No saved list"
    : status.state === "expired"
      ? "Window ended"
      : scheduled
        ? `Starts ${displayDate(status.starts_at)}`
        : running
          ? `Running · ${returnFrequency(status.every_minutes || 60).toLowerCase()}`
          : status.state === "manual"
            ? "Manual sends"
            : status.state === "paused"
              ? "Paused"
              : "Not started";
  useEffect(() => {
    if (selectAll.current)
      selectAll.current.indeterminate = selectedMatching > 0 && !allSelected;
  }, [selectedMatching, allSelected]);
  useEffect(() => {
    const target = focusAfterReload.current;
    if (!target) return;
    focusAfterReload.current = null;
    pendingFocus.current = false;
    requestAnimationFrame(() => {
      if (target === "add") tagInput.current?.focus();
      else if (target === "heading") heading.current?.focus();
      else (removeButtons.current.get(target) || heading.current)?.focus();
    });
  }, [document]);
  useEffect(() => {
    if (pendingFocus.current && !busy && !props.statusUrl && !actionResult) {
      pendingFocus.current = false;
      focusAfterReload.current = null;
    }
  }, [busy, props.statusUrl, actionResult]);
  const change = (values: Record<string, string | string[] | number>) => {
    if (disabled || props.writing.current) return;
    setDraft((current) => ({ ...current, ...values }));
  };
  const action = (id: string) =>
    document.actions?.find((item) => item.id === id);
  const execute = async (
    id: string,
    options: Parameters<typeof runAction>[1] = {},
  ) => {
    const item = action(id);
    if (id === "start" && document.return_expiry_window_available !== true) {
      props.setError(
        "Start is temporarily unavailable while WU Wizard is being updated.",
      );
      return false;
    }
    if (!item || disabled || acting.current || props.writing.current)
      return false;
    acting.current = true;
    try {
      return await runAction(item, {
        ...options,
        ...(id === "start"
          ? {
              isReviewCurrent: () =>
                currentSendContext.current === sendContext && mounted.current,
            }
          : {}),
      });
    } finally {
      acting.current = false;
    }
  };
  const send = async () => {
    if (disabled || acting.current || props.writing.current) return;
    if (!document.return_recipient_review_available) {
      await execute("send", {
        confirm: `Send to ${channelName} now? Away players and account links are checked again when sent.`,
        label: fwa ? "Send now" : "Send reminder now",
      });
      return;
    }
    acting.current = true;
    props.setBusy(true);
    props.setError("");
    const turn = props.sequence.current;
    const reviewedContext = sendContext;
    try {
      const review = await api<ReturnSendReview>(
        `${sectionEndpoint(props.selected)}/actions/send/preview`,
        "POST",
        {
          revision: document.revision,
        },
      );
      if (!mounted.current || turn !== props.sequence.current) return;
      if (currentSendContext.current !== reviewedContext)
        throw new Error("The clan changed. Review Send now again.");
      const key = `${String(draft.section)}:${String(draft.clan_tag)}`;
      if (!sendReviewMatches(review, document.revision, [key]))
        throw new Error("The clan changed. Refresh and review Send now again.");
      if (review.clans[0].away_count === 0) {
        props.setActionResult({
          message: `${review.clans[0].clan_name}: nobody away. Nothing sent.`,
        });
        return;
      }
      const names = Object.fromEntries(
        (channelField?.options || []).map((option) => [
          option.value,
          option.label,
        ]),
      );
      acting.current = false;
      props.setBusy(false);
      await execute("send", {
        reviewedValues: { send_preview: sendReviewValues(review.clans) },
        isReviewCurrent: () =>
          mounted.current && currentSendContext.current === reviewedContext,
        confirm: sendReviewText(review.clans, names),
        label: fwa ? "Send now" : "Send reminder now",
      });
    } catch (cause) {
      if (mounted.current && turn === props.sequence.current)
        props.setError(
          cause instanceof Error ? cause.message : "Could not review Send now.",
        );
    } finally {
      acting.current = false;
      if (mounted.current && turn === props.sequence.current)
        props.setBusy(false);
    }
  };
  const actionDisabled = (id: string) =>
    disabled ||
    !action(id) ||
    !!action(id)?.disabled_reason ||
    (id === "start" && document.return_expiry_window_available !== true);
  const remove = async (tags: string[]) => {
    if (
      disabled ||
      acting.current ||
      props.writing.current ||
      tags.length > 50 ||
      tags.length === 0
    )
      return;
    const chosen = players.filter((player) => tags.includes(player.tag));
    const single = chosen.length === 1;
    const position = players.findIndex(
      (player) => player.tag === chosen[0]?.tag,
    );
    const next = players
      .slice(position + 1)
      .find((player) => !tags.includes(player.tag));
    focusAfterReload.current = next?.tag || "heading";
    const success = await execute("remove", {
      values: { player_tags: tags },
      confirm: single
        ? `Remove ${isolate(chosen[0].name)} (${isolate(chosen[0].tag)}) from the ${isolate(document.label)} list?`
        : `Remove ${countLabel(chosen.length, "player")} from the ${isolate(document.label)} list?\n\n${chosen.map((player) => `${isolate(player.name)} (${isolate(player.tag)})`).join("\n")}`,
      label: single ? "Remove player" : `Remove ${chosen.length} players`,
      danger: true,
      preserveLines: !single,
    });
    if (success === false) focusAfterReload.current = null;
    if (success === "pending") pendingFocus.current = true;
  };
  const add = async () => {
    if (disabled || acting.current || props.writing.current) return;
    const tag = String(draft.player_tag || "").trim();
    if (!tag) {
      setAddError("Enter a player tag.");
      return;
    }
    setAddError("");
    focusAfterReload.current = "add";
    const result = await execute("add", {
      values: { player_tag: tag },
      confirm: `Add ${isolate(tag)} to the saved list?`,
      label: "Add player",
      onError: setAddError,
    });
    if (result === false) focusAfterReload.current = null;
    if (result === "pending") pendingFocus.current = true;
  };
  const more: ActionMenuItem[] = [
    ...(!expired && action("replace")
      ? [
          {
            id: "replace",
            label: "Replace with current members",
            disabled: actionDisabled("replace"),
            onAction: () => void execute("replace", { danger: true }),
          },
        ]
      : []),
    ...(action("clear")
      ? [
          {
            id: "clear",
            label: "Close list",
            separatorBefore: !expired,
            danger: true,
            disabled: actionDisabled("clear"),
            onAction: () => void execute("clear", { danger: true }),
          },
        ]
      : []),
  ];
  const frequency = (
    <label className="return-clan-frequency">
      Reminder frequency
      <select
        value={interval}
        disabled={disabled}
        onChange={(event) =>
          change({ every_minutes: Number(event.target.value) })
        }
      >
        {[30, 60, 120].map((minutes) => (
          <option key={minutes} value={minutes}>
            {returnFrequency(minutes)}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <section className="return-clan-panel" aria-label="Clan return reminders">
      <div className="return-clan-status">
        <p>
          <strong>{stateLabel}</strong>
          {!absent && <> · {countLabel(status.players, "player")}</>}
        </p>
        {status.last_result !== "sent" && lastReturnRun(status) && (
          <p
            style={{ fontSize: "var(--wu-text-sm)" }}
            className={
              status.last_result === "failed" ? "return-last-failed" : "muted"
            }
          >
            {lastReturnRun(status)}
          </p>
        )}
        {!absent && (
          <p className="muted">
            Last sent{" "}
            {status.last_sent_at
              ? displayDate(status.last_sent_at)
              : "not recorded"}{" "}
            · {status.state === "expired" ? "Stopped" : "Stops"}{" "}
            {displayDate(status.expires_at)} · {channelName} ·{" "}
            {String(draft.clan_tag || "")}
          </p>
        )}
        <p className="muted">
          {fwa
            ? document.return_expiry_window_available === true
              ? status.state === "expired" && status.starts_at
                ? `A new start runs until ${displayDate(status.start_expires_at || status.expires_at || status.list_expires_at)}`
                : ""
              : "The saved reminder window is shown above."
            : "Main reminders are manual."}
        </p>
      </div>
      {fwa && document.return_expiry_window_available !== true && (
        <p role="status">
          Start and schedule changes are temporarily unavailable while WU Wizard
          is being updated. Other reminder actions remain available.
        </p>
      )}
      {readonly && (
        <p className="muted">
          You have read-only access. Changes are unavailable.
        </p>
      )}
      <div className="return-clan-controls">
        {absent ? (
          <button
            className="primary return-clan-main-action"
            disabled={actionDisabled("save")}
            onClick={() => void execute("save")}
          >
            Save current members
          </button>
        ) : (
          <>
            {expired ? (
              action("replace") && (
                <button
                  className="primary return-clan-main-action"
                  disabled={actionDisabled("replace")}
                  onClick={() => void execute("replace", { danger: true })}
                >
                  Replace with current members
                </button>
              )
            ) : (
              <>
                {fwa &&
                  (status.state === "idle" ||
                    status.state === "paused" ||
                    (status.state === "expired" && !expired) ||
                    running) &&
                  frequency}
                {fwa &&
                  (status.state === "idle" ||
                    (status.state === "expired" && !expired)) && (
                    <button
                      className="primary return-clan-main-action"
                      disabled={actionDisabled("start")}
                      onClick={() => void execute("start")}
                    >
                      Start reminders
                    </button>
                  )}
                {fwa && status.state === "paused" && (
                  <button
                    className="primary return-clan-main-action"
                    disabled={actionDisabled("resume")}
                    onClick={() => void execute("resume")}
                  >
                    Resume
                  </button>
                )}
                {fwa && scheduled && (
                  <button
                    className="return-clan-main-action"
                    disabled={actionDisabled("start")}
                    onClick={() => void execute("start")}
                  >
                    Start now
                  </button>
                )}
                {fwa && (running || scheduled) && (
                  <button
                    disabled={actionDisabled("pause")}
                    onClick={() => void execute("pause")}
                  >
                    Pause
                  </button>
                )}
                {running && interval !== status.every_minutes && (
                  <button
                    disabled={actionDisabled("resume")}
                    onClick={() =>
                      void execute("resume", {
                        confirm: `Save ${returnFrequency(interval).toLowerCase()}? The stop time stays the same.`,
                        label: "Save frequency",
                      })
                    }
                  >
                    Save frequency
                  </button>
                )}
                <button
                  className={
                    fwa ? undefined : "primary return-clan-main-action"
                  }
                  disabled={actionDisabled("send") || !draft.destination}
                  onClick={() => void send()}
                >
                  {fwa ? "Send now" : "Send reminder now"}
                </button>
              </>
            )}
            {more.length > 0 && (
              <ActionMenu
                name={document.label}
                label="More"
                items={more}
                disabled={busy}
              />
            )}
          </>
        )}
      </div>
      {!absent && (
        <section
          className="return-clan-list-section"
          aria-labelledby="return-clan-players-heading"
        >
          <div className="return-clan-list-heading">
            <div>
              {!expired && (
                <label className="return-clan-checkbox">
                  <input
                    ref={selectAll}
                    type="checkbox"
                    aria-label="Select all saved players"
                    checked={allSelected}
                    disabled={disabled || !matching.length}
                    onChange={() =>
                      change({
                        player_tags: allSelected
                          ? selected.filter(
                              (tag) =>
                                !matching.some((player) => player.tag === tag),
                            )
                          : [
                              ...new Set([
                                ...selected,
                                ...matching.map((player) => player.tag),
                              ]),
                            ],
                      })
                    }
                  />
                </label>
              )}
              <h2 ref={heading} id="return-clan-players-heading" tabIndex={-1}>
                Saved players · {players.length}
              </h2>
            </div>
            {action("away") && (
              <button
                disabled={actionDisabled("away")}
                onClick={() => void execute("away")}
              >
                Check who is away
              </button>
            )}
          </div>
          {actionResult && (
            <ManagementActionResult actionResult={actionResult} />
          )}
          {!expired && (
            <form
              className="return-clan-add"
              onSubmit={(event) => {
                event.preventDefault();
                void add();
              }}
            >
              <label>
                Player tag
                <input
                  ref={tagInput}
                  value={String(draft.player_tag || "")}
                  placeholder="#2Q2…"
                  autoCapitalize="characters"
                  autoComplete="off"
                  spellCheck={false}
                  disabled={disabled}
                  aria-describedby={addError ? "return-add-error" : undefined}
                  onChange={(event) => {
                    change({ player_tag: event.target.value });
                    setAddError("");
                  }}
                />
              </label>
              <button disabled={actionDisabled("add")} type="submit">
                Add
              </button>
              {addError && (
                <p id="return-add-error" role="alert">
                  {addError}
                </p>
              )}
            </form>
          )}
          {players.length > 10 && (
            <label className="return-clan-search">
              Search players
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
          )}
          <ul className="return-clan-players">
            {rows.map((player) => (
              <li key={player.tag}>
                {!expired && (
                  <label className="return-clan-checkbox">
                    <input
                      type="checkbox"
                      aria-label={`Select ${player.name}`}
                      checked={selected.includes(player.tag)}
                      disabled={disabled}
                      onChange={(event) =>
                        change({
                          player_tags: event.target.checked
                            ? [...selected, player.tag]
                            : selected.filter((tag) => tag !== player.tag),
                        })
                      }
                    />
                  </label>
                )}
                <div className="return-clan-player-name">
                  <strong>
                    <bdi>{player.name}</bdi>
                  </strong>
                  <span>{player.tag}</span>
                </div>
                {!expired && (
                  <button
                    ref={(node) => {
                      if (node) removeButtons.current.set(player.tag, node);
                      else removeButtons.current.delete(player.tag);
                    }}
                    className="return-clan-remove"
                    aria-label={`Remove ${player.name}`}
                    disabled={actionDisabled("remove")}
                    onClick={() => void remove([player.tag])}
                  >
                    <Trash2 size={18} aria-hidden="true" />
                    <span>Remove</span>
                  </button>
                )}
              </li>
            ))}
          </ul>
          {!matching.length && (
            <p>
              {query ? "No players match this search." : "No saved players."}
            </p>
          )}
          {!expanded && matching.length > 20 && (
            <button onClick={() => setExpanded(true)}>
              Show all {matching.length}
            </button>
          )}
          {!expired && selectedPlayers.length > 0 && (
            <div
              className="members-bulk-bar return-clan-selection"
              role="region"
              aria-label="Player selection"
            >
              <strong>{selectedPlayers.length} selected</strong>
              <button
                disabled={
                  actionDisabled("remove") || selectedPlayers.length > 50
                }
                onClick={() =>
                  void remove(selectedPlayers.map((player) => player.tag))
                }
              >
                Remove {selectedPlayers.length}
              </button>
              <button
                disabled={disabled}
                onClick={() => change({ player_tags: [] })}
              >
                Clear
              </button>
              {selectedPlayers.length > 50 && (
                <p role="alert">Select up to 50 players to remove at once.</p>
              )}
            </div>
          )}
        </section>
      )}
      {document.actions
        ?.filter((item) => item.disabled_reason)
        .map((item) => (
          <p key={item.id} className="muted">
            {item.disabled_reason}
          </p>
        ))}
    </section>
  );
}
