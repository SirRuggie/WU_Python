import type { Pool } from "../api";
import {
  nextReminderOccurrence,
  type Campaign,
  type Occurrence,
} from "../reminderCampaign";
import { shortReminderTime } from "./reminderFormat";
import { variantErrors, type ReminderLookups } from "./reminderErrors";

export type ReminderPoolScope = "all" | Pool;
export type ReminderListFilters = { hasError: boolean; off: boolean };
export type ReminderListSort = "send_time" | "name";
export const reminderPools = ["main", "lazy"] as const;
export const scopePools = (scope: ReminderPoolScope): readonly Pool[] =>
  scope === "all" ? reminderPools : [scope];

export function variantIsOn(campaign: Campaign, id: string, pool: Pool) {
  const item = campaign.messages[id];
  return (
    !!item?.enabled &&
    !!item.variants[pool] &&
    item.variants[pool].enabled !== false
  );
}

export function reminderNextSend(
  campaign: Campaign,
  id: string,
  scope: ReminderPoolScope,
  schedule: Occurrence[],
  activated = true,
) {
  if (!activated || campaign.paused) return undefined;
  return scopePools(scope)
    .filter((pool) => variantIsOn(campaign, id, pool))
    .map(
      (pool) =>
        nextReminderOccurrence(
          schedule.filter(
            (item) =>
              !item.status || ["scheduled", "pending"].includes(item.status),
          ),
          id,
          pool,
        )?.run_at,
    )
    .filter((value): value is string => !!value)
    .sort((left, right) => Date.parse(left) - Date.parse(right))[0];
}

export function initialEditorPool(
  campaign: Campaign,
  id: string,
  scope: ReminderPoolScope,
  lookups: ReminderLookups,
): Pool {
  if (scope !== "all") return scope;
  const main = variantErrors(campaign, id, "main", lookups).length > 0;
  const lazy = variantErrors(campaign, id, "lazy", lookups).length > 0;
  return lazy && !main ? "lazy" : "main";
}

export type MessageTiming = {
  pool: Pool;
  state: string;
  text: string;
  at?: string;
};
const validTime = (value: unknown): value is string =>
  typeof value === "string" && Number.isFinite(Date.parse(value));
export function messageTimings(
  id: string,
  scope: ReminderPoolScope,
  schedule: Occurrence[],
  history: Record<string, unknown>[],
): MessageTiming[] {
  return scopePools(scope).flatMap((pool) => {
    const occurrences = schedule
      .filter((row) => row.message_id === id && row.variant === pool)
      .sort((a, b) => Date.parse(a.run_at || "") - Date.parse(b.run_at || ""));
    return occurrences.map((row) => {
      const state = row.status || "scheduled";
      if (state === "sent") {
        const receipt = history
          .filter(
            (entry) =>
              entry.status === "sent" &&
              (entry.occurrence_id === row.id ||
                (!entry.occurrence_id &&
                  (entry.message_key === id || entry.message_id_key === id) &&
                  (entry.variant === pool || entry.pool === pool))),
          )
          .map((entry) => [entry.sent_at, entry.at].find(validTime))
          .filter(validTime)
          .sort((a, b) => Date.parse(a) - Date.parse(b))[0];
        return {
          pool,
          state,
          at: receipt,
          text: receipt ? `Sent ${shortReminderTime(receipt)}` : "Sent",
        };
      }
      const labels: Record<string, string> = {
        failed: "Failed",
        held: "Held: signups closed",
        skipped: "Skipped",
        cancelled: "Cancelled",
        waiting_state: "Waiting: season status unavailable",
        waiting_member: "Waiting: member month",
        uncertain: "Check Discord",
        ledger_pending: "Delivery check pending",
        sending: "Sending…",
        paused: "Paused",
        inactive: "Not scheduled",
      };
      const upcoming = state === "scheduled" || state === "pending";
      return {
        pool,
        state,
        at: row.run_at || undefined,
        text: upcoming
          ? row.run_at
            ? shortReminderTime(row.run_at)
            : "Time unavailable"
          : labels[state] || "Check History",
      };
    });
  });
}
export function timingLabels(
  timings: MessageTiming[],
  next: string | false | undefined,
) {
  const values = timings.map((item) => ({
    ...item,
    text:
      next &&
      validTime(item.at) &&
      Math.floor(Date.parse(item.at) / 60000) ===
        Math.floor(Date.parse(next) / 60000) &&
      ["scheduled", "pending"].includes(item.state)
        ? `Next: ${item.text}`
        : item.text,
  }));
  if (
    values.length === 2 &&
    values[0].state === values[1].state &&
    (values[0].at ? Math.floor(Date.parse(values[0].at) / 60000) : null) ===
      (values[1].at ? Math.floor(Date.parse(values[1].at) / 60000) : null)
  )
    return [values[0].text];
  return values.map((item) =>
    values.length > 1
      ? `${item.pool === "main" ? "Main" : "Lazy"}: ${item.text}`
      : item.text,
  );
}

export function reminderRows(
  campaign: Campaign,
  scope: ReminderPoolScope,
  lookups: ReminderLookups,
  schedule: Occurrence[],
  activated: boolean,
  history: Record<string, unknown>[] = [],
  saved?: Campaign,
) {
  return Object.entries(campaign.messages)
    .filter(([id]) => id !== "roster")
    .map(([id, message]) => {
      const timings = messageTimings(id, scope, schedule, history).map(
        (item) => {
          if (!["scheduled", "pending"].includes(item.state)) return item;
          const state = !activated
            ? "inactive"
            : !variantIsOn(campaign, id, item.pool)
              ? "off"
              : campaign.paused
                ? "paused"
                : item.state;
          return {
            ...item,
            state,
            text:
              state === "inactive"
                ? "Not scheduled"
                : state === "off"
                  ? "Off"
                  : state === "paused"
                    ? "Paused"
                    : item.text,
          };
        },
      );
      const sent =
        timings.length > 0 && timings.every((item) => item.state === "sent");
      const next = reminderNextSend(campaign, id, scope, schedule, activated);
      const times = timings
        .map(
          (item) =>
            item.at ||
            schedule.find(
              (row) => row.message_id === id && row.variant === item.pool,
            )?.run_at,
        )
        .filter(validTime)
        .map(Date.parse);
      return {
        id,
        message,
        timings,
        sent,
        unused: timings.length === 0,
        unsaved:
          !!saved &&
          (JSON.stringify(message) !== JSON.stringify(saved.messages[id]) ||
            JSON.stringify({ ...campaign, messages: null }) !==
              JSON.stringify({ ...saved, messages: null })),
        orderTime: next
          ? Date.parse(next)
          : times.length
            ? Math.min(...times)
            : Infinity,
        hasError: scopePools(scope).some(
          (pool) => variantErrors(campaign, id, pool, lookups).length > 0,
        ),
        off: scopePools(scope).some((pool) => !variantIsOn(campaign, id, pool)),
        next,
      };
    });
}

export function visibleReminderRows(
  rows: ReturnType<typeof reminderRows>,
  filters: ReminderListFilters,
  sort: ReminderListSort,
) {
  const names = new Intl.Collator(undefined, {
    numeric: true,
    sensitivity: "base",
  });
  return rows
    .filter(
      (row) => (!filters.hasError || row.hasError) && (!filters.off || row.off),
    )
    .sort((a, b) => {
      const byName = names.compare(
        a.message.label || a.id,
        b.message.label || b.id,
      );
      if (sort === "name") return byName;
      if (a.sent !== b.sent) return a.sent ? -1 : 1;
      if (a.unused !== b.unused) return a.unused ? 1 : -1;
      const left = a.orderTime;
      const right = b.orderTime;
      return left === right ? byName : left - right;
    });
}
