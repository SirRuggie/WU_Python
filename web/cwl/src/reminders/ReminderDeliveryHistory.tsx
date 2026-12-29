import { useState } from "react";
import { shortReminderTime } from "./reminderFormat";
import {
  reminderHistoryRows,
  type ReminderHistoryRow,
} from "./reminderHistory";

function HistoryRows({ rows }: { rows: ReminderHistoryRow[] }) {
  return rows.map((row, index) => (
    <div className="reminder-history-row" key={index}>
      <strong>{row.title}</strong>
      {row.status && <span>{row.status}</span>}
      <small>
        {row.stamp ? (
          <time dateTime={row.stamp}>{shortReminderTime(row.stamp)}</time>
        ) : (
          "Time unavailable"
        )}
      </small>
      {row.detail && (
        <small className="reminder-history-detail">
          {"scheduled" in row.detail
            ? `Scheduled ${shortReminderTime(row.detail.scheduled)}`
            : row.detail.reason}
        </small>
      )}
    </div>
  ));
}

export default function ReminderDeliveryHistory({
  history,
  cycle,
}: {
  history?: Record<string, unknown>[];
  cycle?: string | null;
}) {
  const [showAll, setShowAll] = useState(false);
  if (!Array.isArray(history)) return <p>Delivery history unavailable.</p>;
  const rows = reminderHistoryRows(history, cycle);
  const current = rows.filter((row) => row.primary);
  const extra = rows.filter((row) => !row.primary);
  return (
    <>
      {!current.length && (
        <p>No recorded delivery activity for this CWL month.</p>
      )}
      <HistoryRows rows={showAll ? rows : current} />
      {extra.length > 0 && (
        <button
          type="button"
          className="reminder-history-extra"
          aria-expanded={showAll}
          onClick={() => setShowAll((value) => !value)}
        >
          {showAll ? "Show fewer" : "Show all"}
        </button>
      )}
    </>
  );
}
