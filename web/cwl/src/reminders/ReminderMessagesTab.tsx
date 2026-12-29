import { useEffect, useId, useRef, useState } from "react";
import type { Pool } from "../api";
import type { AnnouncementChannel } from "../announcements";
import type { Campaign, Occurrence } from "../reminderCampaign";
import { dashboardPath } from "../dashboardHistory";
import {
  backOutOfPanelEntry,
  installPanelBackHandler,
  isTopActionPanel,
  panelHistoryState,
  registerActionPanel,
} from "../actionPanelHistory";
import ActionPanel from "../ActionPanel";
import SectionTabs from "../SectionTabs";
import ListToolbar from "../rosterUi/ListToolbar";
import FiltersTrigger from "../rosterUi/FiltersTrigger";
import SortTrigger from "../rosterUi/SortTrigger";
import useCompactPreview from "../useCompactPreview";
import ReminderMessageRow from "./ReminderMessageRow";
import ReminderMessageEditor from "./ReminderMessageEditor";
import type { ReminderLookup } from "./reminderErrors";
import {
  initialEditorPool,
  reminderRows,
  visibleReminderRows,
  type ReminderListFilters,
  type ReminderListSort,
  type ReminderPoolScope,
} from "./reminderList";

type Lookup<T extends { id: string }> = ReminderLookup<T> & {
  retry: () => void;
};

export default function ReminderMessagesTab({
  draft,
  saved,
  schedule,
  history: deliveryHistory = [],
  activated,
  seasonId,
  active,
  busy,
  disabled,
  channelLookup,
  roleLookup,
  edit,
  previewDeadline,
}: {
  draft: Campaign;
  saved: Campaign;
  schedule: Occurrence[];
  history?: Record<string, unknown>[];
  activated: boolean;
  seasonId: string;
  active: boolean;
  busy: boolean;
  disabled: boolean;
  channelLookup: Lookup<AnnouncementChannel>;
  roleLookup: Lookup<{ id: string; name: string }>;
  edit: (next: Campaign) => void;
  previewDeadline?: string;
}) {
  const [scope, setScope] = useState<ReminderPoolScope>("all");
  const [filters, setFilters] = useState<ReminderListFilters>({
    hasError: false,
    off: false,
  });
  const [sort, setSort] = useState<ReminderListSort>("send_time");
  const [panel, setPanel] = useState<"filters" | "sort" | null>(null);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [pool, setPool] = useState<Pool>("main");
  const [editorOpen, setEditorOpen] = useState(false);
  const compact = useCompactPreview(1099);
  const lookups = { channels: channelLookup, roles: roleLookup };
  const rows = reminderRows(
    draft,
    scope,
    lookups,
    schedule,
    activated,
    deliveryHistory,
    saved,
  );
  const visible = visibleReminderRows(rows, filters, sort);
  const nextId = rows
    .filter((row) => row.next)
    .sort((a, b) => Date.parse(a.next!) - Date.parse(b.next!))[0]?.id;
  const grouped = (row: (typeof visible)[number]) =>
    sort === "send_time" && row.unused && !row.hasError && !row.unsaved;
  const unusedRows = visible.filter(grouped);
  const selectedId =
    selected && draft.messages[selected]
      ? selected
      : !compact
        ? visible.find((row) => row.id === nextId)?.id || visible[0]?.id
        : undefined;
  const errorCount = rows.filter((row) => row.hasError).length;
  const filterCount = Number(filters.hasError) + Number(filters.off);
  const busyRef = useRef(busy);
  busyRef.current = busy;
  const marker = `reminder-editor:${useId()}`;
  const rowButtons = useRef(new Map<string, HTMLButtonElement>());
  const backButton = useRef<HTMLButtonElement>(null);
  const selectRow = (id: string) => {
    setSelected(id);
    setPool(initialEditorPool(draft, id, scope, lookups));
    setEditorOpen(true);
  };
  const selectionRef = useRef(selectedId);
  selectionRef.current = selectedId;
  const returnToRow = (id: string | null | undefined) => {
    if (!id) return;
    const row = rowButtons.current.get(id);
    const disclosure = row?.closest<HTMLDetailsElement>(
      "details.reminder-unused-messages",
    );
    if (disclosure) disclosure.open = true;
    row?.focus({ preventScroll: true });
  };
  const closeEditor = () => {
    if (busyRef.current) return;
    setEditorOpen(false);
    window.requestAnimationFrame(() => {
      returnToRow(selectedId);
    });
  };
  useEffect(() => {
    if (!compact || !active || !editorOpen) return;
    const unregister = registerActionPanel(marker);
    const panelState = panelHistoryState(history.state, marker);
    history.pushState(panelState, "", location.href);
    backButton.current?.focus({ preventScroll: true });
    const remove = installPanelBackHandler({
      windowPort: window,
      historyPort: history,
      marker,
      panelState,
      isBusy: () => busyRef.current,
      isTop: () => isTopActionPanel(marker),
      close: () => {
        setEditorOpen(false);
        window.requestAnimationFrame(() => {
          returnToRow(selectionRef.current);
        });
      },
    });
    return () => {
      remove();
      backOutOfPanelEntry({ windowPort: window, historyPort: history, marker });
      unregister();
    };
  }, [compact, active, editorOpen, marker]);
  const currentIndex = visible.findIndex((row) => row.id === selectedId);
  const move = (offset: number) => {
    const row = visible[currentIndex + offset];
    if (row) selectRow(row.id);
  };
  const renderRow = (row: (typeof visible)[number]) => (
    <ReminderMessageRow
      key={row.id}
      campaign={draft}
      id={row.id}
      scope={scope}
      next={row.next}
      timings={row.timings}
      isNext={row.id === nextId}
      activated={activated}
      channels={channelLookup.items}
      lookups={lookups}
      selected={row.id === selectedId}
      busy={busy}
      unsaved={
        JSON.stringify(draft.messages[row.id]) !==
        JSON.stringify(saved.messages[row.id])
      }
      onOpen={() => selectRow(row.id)}
      rowRef={(node) => {
        if (node) rowButtons.current.set(row.id, node);
        else rowButtons.current.delete(row.id);
      }}
    />
  );
  return (
    <div
      className={`reminder-message-layout${compact && editorOpen ? " is-editing" : ""}`}
    >
      <div className="reminder-list-pane" hidden={compact && editorOpen}>
        <ListToolbar
          className="reminder-list-toolbar"
          scope={
            <SectionTabs
              mode="segmented"
              label="Message pool"
              value={scope}
              disabled={busy}
              items={[
                {
                  id: "all",
                  label: (
                    <>
                      All
                      <span className="roster-pool-label-extra"> messages</span>
                    </>
                  ),
                },
                {
                  id: "main",
                  label: (
                    <>
                      Main<span className="roster-pool-label-extra"> CWL</span>
                    </>
                  ),
                },
                {
                  id: "lazy",
                  label: (
                    <>
                      Lazy<span className="roster-pool-label-extra"> CWL</span>
                    </>
                  ),
                },
              ]}
              onChange={(value) => {
                setScope(value);
                if (value !== "all") setPool(value);
              }}
            />
          }
          filters={
            <FiltersTrigger
              count={filterCount}
              open={panel === "filters"}
              disabled={busy}
              onClick={(event) => {
                setTrigger(event.currentTarget);
                setPanel("filters");
              }}
            />
          }
          sort={
            <SortTrigger
              label={sort === "name" ? "Name" : "Send time"}
              disabled={busy}
              onClick={(event) => {
                setTrigger(event.currentTarget);
                setPanel("sort");
              }}
            />
          }
        />
        {(channelLookup.error ||
          roleLookup.error ||
          channelLookup.loading ||
          roleLookup.loading) && (
          <p className="reminder-names-unavailable">Names unavailable</p>
        )}
        <p className="reminder-timezone">
          Times in {Intl.DateTimeFormat().resolvedOptions().timeZone}
        </p>
        {errorCount > 0 && (
          <p className="reminder-error-line" role="status">
            {errorCount === 1
              ? "1 message has an error"
              : `${errorCount} messages have an error`}
          </p>
        )}
        <p className="reminder-list-count">
          {filterCount
            ? `${visible.length} of ${rows.length} messages · ${[filters.hasError && "Has error", filters.off && "Off"].filter(Boolean).join(" · ")}`
            : `${rows.length} messages`}
        </p>
        <div className="reminder-message-list">
          {visible.filter((row) => !grouped(row)).map(renderRow)}
          {unusedRows.length > 0 && (
            <details className="reminder-unused-messages">
              <summary>
                {unusedRows.length}{" "}
                {unusedRows.length === 1 ? "message" : "messages"} not used
              </summary>
              <div className="reminder-message-list">
                {unusedRows.map(renderRow)}
              </div>
            </details>
          )}
        </div>
        {!rows.length ? (
          <p>No messages set up for this month.</p>
        ) : !visible.length ? (
          <div className="reminder-list-empty">
            <p>No messages match these filters.</p>
            <button
              type="button"
              onClick={() => setFilters({ hasError: false, off: false })}
            >
              Clear filters
            </button>
          </div>
        ) : null}
        <p className="reminder-announcements">
          Roster posts are on{" "}
          <a
            href={dashboardPath({
              view: "publication",
              step: "announce",
              season: seasonId,
            })}
          >
            Announcements ›
          </a>
        </p>
      </div>
      {selectedId && (!compact || editorOpen) && (
        <div className="reminder-editor-pane">
          {compact && (
            <nav
              className="reminder-editor-navigation"
              aria-label="Message navigation"
            >
              <button
                ref={backButton}
                type="button"
                onClick={closeEditor}
                disabled={busy}
              >
                Back to messages
              </button>
              <button
                type="button"
                disabled={busy || currentIndex <= 0}
                onClick={() => move(-1)}
              >
                Previous
              </button>
              <button
                type="button"
                disabled={
                  busy || currentIndex < 0 || currentIndex >= visible.length - 1
                }
                onClick={() => move(1)}
              >
                Next
              </button>
            </nav>
          )}
          <ReminderMessageEditor
            draft={draft}
            messageId={selectedId}
            pool={
              selected
                ? pool
                : initialEditorPool(draft, selectedId, scope, lookups)
            }
            setPool={(value) => {
              setSelected(selectedId);
              setPool(value);
            }}
            showPoolSwitch={scope === "all"}
            disabled={disabled}
            compact={compact}
            channelLookup={channelLookup}
            roleLookup={roleLookup}
            edit={edit}
            previewDeadline={previewDeadline}
          />
        </div>
      )}
      {panel && (
        <ActionPanel
          title={panel === "filters" ? "Filter messages" : "Sort messages"}
          trigger={trigger}
          onClose={() => setPanel(null)}
          busy={busy}
          footer={
            <button type="button" onClick={() => setPanel(null)}>
              Done
            </button>
          }
        >
          {panel === "filters" ? (
            <>
              <label className="check-label">
                <input
                  type="checkbox"
                  checked={filters.hasError}
                  onChange={(event) =>
                    setFilters({ ...filters, hasError: event.target.checked })
                  }
                />
                Has error
              </label>
              <label className="check-label">
                <input
                  type="checkbox"
                  checked={filters.off}
                  onChange={(event) =>
                    setFilters({ ...filters, off: event.target.checked })
                  }
                />
                Off
              </label>
              <button
                type="button"
                onClick={() => setFilters({ hasError: false, off: false })}
              >
                Clear
              </button>
            </>
          ) : (
            <fieldset>
              <legend>Sort messages</legend>
              {(["send_time", "name"] as const).map((value) => (
                <label className="check-label" key={value}>
                  <input
                    type="radio"
                    name="reminder-sort"
                    value={value}
                    checked={sort === value}
                    onChange={() => setSort(value)}
                  />
                  {value === "name" ? "Name" : "Send time"}
                </label>
              ))}
            </fieldset>
          )}
        </ActionPanel>
      )}
    </div>
  );
}
