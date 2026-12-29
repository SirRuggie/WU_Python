type Entry = Record<string, unknown>;

const statusNames: Record<string, string> = {
  sent: "Sent",
  held: "Held: signups closed",
  waiting_state: "Waiting: season status unavailable",
  waiting_member: "Waiting: member month",
  failed: "Failed",
  skipped: "Skipped",
  uncertain: "Check Discord",
  deleted_confirmed: "Post deleted",
  post_updated: "Post updated",
  pending: "Queued",
  sending: "Sending…",
  stale: "Settings changed",
  expired: "Expired",
  ledger_pending: "Delivery check pending",
};
const actionNames: Record<string, string> = {
  paused: "Paused",
  resumed: "Resumed",
  applied: "Settings saved",
  activated: "Automation on",
  skipped: "Reminder skipped",
  retry_requested: "Retry requested",
  restored: "Settings restored",
};
const ownLabel = (names: Record<string, string>, key: unknown) =>
  typeof key === "string" && Object.prototype.hasOwnProperty.call(names, key)
    ? names[key]
    : undefined;

export function reminderHistoryTitle(entry: Entry) {
  const message = reminderHistoryMessage(entry);
  if (message === "signup") return "Signup message";
  if (message === "roster") return "Roster post";
  if (message) return `Reminder ${message.split(":")[1]}`;
  return ownLabel(actionNames, entry.action) || "Reminder activity";
}

export function reminderHistoryStatus(entry: Entry) {
  const status = String(entry.status || "");
  let label =
    ownLabel(statusNames, status) ||
    ownLabel(actionNames, entry.action) ||
    "Status unavailable";
  if (status === "sent" && entry.late === true) label = "Sent late";
  if (status === "skipped") {
    const reason = typeof entry.reason === "string" ? entry.reason.trim() : "";
    label = reason
      ? /^skipped(?:\s|:|$)/i.test(reason)
        ? reason
        : `Skipped: ${reason}`
      : "Skipped";
  }
  const audience = entry.variant || entry.pool;
  const name =
    audience === "main"
      ? "Main"
      : audience === "lazy"
        ? "Lazy"
        : audience
          ? "Audience unavailable"
          : "";
  return name ? `${name} · ${label}` : label;
}

export function reminderHistoryDetail(entry: Entry) {
  if (
    entry.status === "sent" &&
    entry.late === true &&
    typeof entry.original_due_at === "string" &&
    Number.isFinite(Date.parse(entry.original_due_at))
  )
    return { scheduled: entry.original_due_at };
  if (entry.status === "skipped") return null;
  const reason = entry.reason || entry.error;
  return typeof reason === "string" && reason ? { reason } : null;
}

export function reminderHistoryStamp(entry: Entry) {
  return [entry.at, entry.sent_at, entry.updated_at].find(
    (time): time is string =>
      typeof time === "string" && Number.isFinite(Date.parse(time)),
  );
}

export function reminderHistoryMessage(entry: Entry): string | undefined {
  const occurrence =
    typeof entry.occurrence_id === "string"
      ? entry.occurrence_id.split("|")[1]
      : undefined;
  return [
    entry.message_key,
    entry.message_id_key,
    entry.message_id,
    occurrence,
  ].find(
    (key): key is string =>
      key === "signup" ||
      key === "roster" ||
      (typeof key === "string" && /^reminder:(?:[1-9]|10)$/.test(key)),
  );
}

export type ReminderHistoryRow = {
  entry: Entry;
  title: string;
  status: string;
  stamp?: string;
  detail: ReturnType<typeof reminderHistoryDetail>;
  primary: boolean;
};

export function reminderHistoryRows(
  history: unknown[],
  cycle?: string | null,
): ReminderHistoryRow[] {
  const rows: ReminderHistoryRow[] = [];
  for (const value of history) {
    const entry: Entry =
      value && typeof value === "object" && !Array.isArray(value)
        ? (value as Entry)
        : {};
    const message = reminderHistoryMessage(entry);
    const occurrenceCycle =
      typeof entry.occurrence_id === "string"
        ? entry.occurrence_id.split("|")[0]
        : undefined;
    const entryCycle =
      typeof entry.cycle === "string" ? entry.cycle : occurrenceCycle;
    const currentCycle = !cycle || !entryCycle || entryCycle === cycle;
    const status =
      typeof entry.status === "string"
        ? entry.status
        : entry.action === "skipped"
          ? "skipped"
          : "";
    const primary =
      currentCycle &&
      !!message &&
      message !== "roster" &&
      Object.hasOwn(statusNames, status) &&
      !["deleted_confirmed", "post_updated", "stale"].includes(status);
    const stamp = reminderHistoryStamp(entry);
    const label = reminderHistoryStatus(entry);
    let detail = reminderHistoryDetail(entry);
    if (
      detail &&
      "reason" in detail &&
      typeof detail.reason === "string" &&
      label.toLowerCase().includes(
        detail.reason
          .trim()
          .replace(/[.!?]+$/, "")
          .toLowerCase(),
      )
    )
      detail = null;
    if (!primary && !detail) {
      const text = [entry.text, entry.description, entry.action, entry.status]
        .filter(
          (item): item is string => typeof item === "string" && !!item.trim(),
        )
        .filter(
          (item) =>
            !Object.hasOwn(statusNames, item) &&
            !Object.hasOwn(actionNames, item),
        )
        .join(" · ");
      if (text) detail = { reason: text };
    }
    const title = reminderHistoryTitle(entry);
    const row: ReminderHistoryRow = {
      entry,
      title,
      status: label === title ? "" : label,
      stamp,
      detail,
      primary,
    };
    const audience = entry.variant || entry.pool;
    const counterpart =
      audience === "main" ? "lazy" : audience === "lazy" ? "main" : null;
    const minute = stamp ? Math.floor(Date.parse(stamp) / 60000) : null;
    const existing =
      counterpart && minute !== null
        ? rows.find(
            (other) =>
              (other.entry.variant || other.entry.pool) === counterpart &&
              reminderHistoryMessage(other.entry) === message &&
              message !== undefined &&
              other.entry.status === entry.status &&
              other.entry.late === entry.late &&
              (other.entry.cycle ||
                (typeof other.entry.occurrence_id === "string"
                  ? other.entry.occurrence_id.split("|")[0]
                  : undefined)) === entryCycle &&
              other.primary === primary &&
              !!other.stamp &&
              Math.floor(Date.parse(other.stamp) / 60000) === minute &&
              JSON.stringify(other.detail) === JSON.stringify(detail),
          )
        : undefined;
    if (existing) {
      existing.entry = { ...existing.entry, variant: "both" };
      existing.status = reminderHistoryStatus({
        ...existing.entry,
        variant: undefined,
        pool: undefined,
      });
      existing.status = `Main and Lazy · ${existing.status}`;
      if (
        stamp &&
        existing.stamp &&
        Date.parse(stamp) > Date.parse(existing.stamp)
      )
        existing.stamp = stamp;
    } else {
      rows.push(row);
    }
  }
  return rows.sort(
    (left, right) =>
      (right.stamp ? Date.parse(right.stamp) : -Infinity) -
      (left.stamp ? Date.parse(left.stamp) : -Infinity),
  );
}
