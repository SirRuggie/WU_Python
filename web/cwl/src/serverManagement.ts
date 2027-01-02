import type { PreviewPart } from "./DiscordPreview";
import { countLabel } from "./countLabel";
import { formatNumber } from "./format";
export type ManagementValue = string | number | boolean | string[] | null;
export type ManagementOption = {
  value: string;
  label: string;
  type?: number;
  color?: number;
  paused_before_group_pause?: boolean;
};
export type ManagementField = {
  key: string;
  label: string;
  type:
    | "text"
    | "textarea"
    | "number"
    | "boolean"
    | "select"
    | "channel"
    | "role"
    | "member"
    | "multiselect"
    | "emoji"
    | "server_roles";
  value: ManagementValue;
  description?: string;
  group?: string;
  options_endpoint?: string;
  source?: "roles" | "members" | "channels";
  options?: ManagementOption[];
  required?: boolean;
  min?: number;
  max?: number;
  max_length?: number;
  readonly?: boolean;
  error?: string;
  role_conflicts?: string[];
  placeholder?: string;
  upload_label?: string;
  upload_endpoint?: string;
  upload_max_bytes?: number;
};
export type ReturnStatus = {
  automatic_enabled?: boolean;
  attention?: boolean;
  future_start?: boolean;
  list_expired?: boolean;
  start_expires_at?: string | null;
  last_run_at?: string | null;
  last_result?: "sent" | "nobody_away" | "failed" | null;
  last_error?: string | null;
  starts_at?: string | null;
  list_expires_at?: string | null;
  state: string;
  label: string;
  players: number;
  expires_at: string | null;
  last_sent_at: string | null;
  every_minutes: number | null;
};
export type ManagementSection = {
  list_role?: "add" | "setting" | "level";
  list_group?: "fwa" | "other";
  meta?: string;
  value?: string;
  emoji_url?: string | null;
  bases_meta?: string;
  role_name?: string;
  readonly?: boolean;
  return_status?: ReturnStatus;
  id: string;
  label: string;
  description: string;
  group: string;
  allowed?: boolean;
  endpoint?: string;
  destination?: string;
};
export type ManagementDocument = ManagementSection & {
  return_recipient_review_available?: boolean;
  return_expiry_window_available?: boolean;
  return_retry_operation?: string;
  role_revision?: number;
  partial_result?: {
    registry_saved: boolean;
    role_saved: boolean | null;
    role_outcome: "not_saved" | "unknown";
    role_error: string;
  };
  base_management?: boolean;
  partial_save?: boolean;
  section_readonly?: Record<string, boolean>;
  base_status?: Record<string, boolean>;
  base_originals?: Record<string, { exists: boolean; value?: string }>;
  create?: boolean;
  submit_label?: string;
  level?: number;
  lowest_fwa_town_hall?: number;
  help?: string;
  history_saved?: boolean;
  saved?: boolean;
  member_refresh?: number;
  action_only?: boolean;
  documents?: ManagementSection[];
  revision: string | number;
  fields: ManagementField[];
  publish_endpoint?: string | null;
  preview_supported?: boolean;
  preview?: PreviewPart[];
  hint?: string;
  warning?: string;
  readonly?: boolean;
  desk_readiness?: {
    ready: boolean;
    live: boolean;
    missing: { key: string; label: string }[];
  };
  actions?: {
    advanced?: boolean;
    primary?: boolean;
    disabled_reason?: string;
    id: string;
    label: string;
    description?: string;
    confirm?: string;
    endpoint?: string;
  }[];
};
export function fieldValues(
  fields: ManagementField[],
): Record<string, ManagementValue> {
  return Object.fromEntries(fields.map((field) => [field.key, field.value]));
}
export function changedValues(
  fields: ManagementField[],
  draft: Record<string, ManagementValue>,
) {
  return Object.fromEntries(
    fields
      .filter(
        (field) =>
          JSON.stringify(field.value) !== JSON.stringify(draft[field.key]),
      )
      .map((field) => [field.key, draft[field.key]]),
  );
}
export function filterSections(sections: ManagementSection[], query: string) {
  const words = query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  return sections.filter(
    (section) =>
      section.allowed !== false &&
      words.every((word) =>
        `${section.label} ${section.description} ${section.group}`
          .toLocaleLowerCase()
          .includes(word),
      ),
  );
}
/** Match Python len(): astral characters count once, line breaks count normally. */
export function textCodePointLength(value: string): number {
  return Array.from(value).length;
}
export function managementFieldId(key: string): string {
  return `manage-${key.replace(/[^a-z0-9]/gi, "-")}`;
}
export function textareaLimitError(
  field: ManagementField,
  value: ManagementValue,
): string | null {
  if (field.type !== "textarea" || field.max_length === undefined) return null;
  const over = textCodePointLength(String(value ?? "")) - field.max_length;
  return over > 0
    ? `${countLabel(over, "character")} over the limit of ${formatNumber(field.max_length)}.`
    : null;
}
export function fieldError(
  field: ManagementField,
  value: ManagementValue,
): string | null {
  if (
    field.required &&
    (value === null ||
      value === "" ||
      (field.type === "textarea" &&
        typeof value === "string" &&
        !value.trim()) ||
      (Array.isArray(value) && !value.length))
  )
    return `${field.label} is required.`;
  const limitError = textareaLimitError(field, value);
  if (limitError) return limitError;
  if (field.type === "number" && value !== "" && value !== null) {
    const number = Number(value);
    if (!Number.isFinite(number)) return `Enter a number for ${field.label}.`;
    if (field.min !== undefined && number < field.min)
      return `${field.label} must be ${field.min} or more.`;
    if (field.max !== undefined && number > field.max)
      return `${field.label} must be ${field.max} or less.`;
  }
  return null;
}

export class ManagementRequestIds {
  private ids = new Map<string, string>();
  constructor(private create: () => string = () => crypto.randomUUID()) {}
  key(
    endpoint: string,
    revision: string | number,
    values: Record<string, unknown>,
  ) {
    return JSON.stringify([
      endpoint,
      revision,
      Object.keys(values)
        .sort()
        .map((key) => [key, values[key]]),
    ]);
  }
  get(key: string) {
    let value = this.ids.get(key);
    if (!value) {
      value = this.create();
      this.ids.set(key, value);
    }
    return value;
  }
  complete(key: string) {
    this.ids.delete(key);
  }
}

export type ManagementResult = {
  message?: string;
  url?: string;
  details?: string;
  accounts?: {
    name?: string;
    player_name?: string;
    tag?: string;
    player_tag?: string;
    current_clan?: string | { name?: string; tag?: string };
    current_clan_name?: string;
    clan_name?: string;
    clan?: { name?: string; tag?: string };
  }[];
};
export function safeDiscordUrl(value?: string): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" &&
      url.hostname === "discord.com" &&
      /^\/channels\/\d+\/\d+(?:\/\d+)?\/?$/.test(url.pathname) &&
      !url.username &&
      !url.password
      ? url.href
      : null;
  } catch {
    return null;
  }
}

export function actionConfirmation(
  prompt: string,
  fields: ManagementField[],
  draft: Record<string, ManagementValue>,
): string {
  const clans = fields.find((field) => field.key === "clans");
  const selected = draft.clans;
  if (!clans || !Array.isArray(selected)) return prompt;
  const names = selected.map(
    (value) =>
      clans.options?.find((option) => option.value === value)?.label || value,
  );
  return `${prompt}\n\n${names.length} clans selected:\n${names.join("\n")}`;
}

export function recordPickerCopy(records: ManagementSection[]) {
  const paths = records.map((record) => record.endpoint || "").join(" ");
  if (paths.includes("/ticket-settings/"))
    return {
      label: "Ticket settings",
      placeholder: "Channels, wait times or staff access",
    };
  if (/\/fwa_(weight|bases)\//.test(paths))
    return { label: "Town Hall settings", placeholder: "Town Hall level" };
  if (paths.includes("/fwa_blacklist/"))
    return { label: "Blocked clan", placeholder: "Clan name or tag" };
  if (paths.includes("/fwa_points/"))
    return {
      label: "Clan or points settings",
      placeholder: "Clan name, tag or monitoring",
    };
  if (paths.includes("/return-batches/"))
    return { label: "Previous bulk action", placeholder: "Action or date" };
  if (paths.includes("/return-"))
    return {
      label: "Clan or reminder setting",
      placeholder: "Clan name, tag or action",
    };
  return { label: "Setting", placeholder: "Setting name" };
}

/** Only known read-only bot checks can bypass mutation confirmation. */
export function actionNeedsConfirmation(
  documentId: string,
  actionId: string,
): boolean {
  return !(
    (documentId === "band_monitor" && actionId === "status") ||
    (documentId === "fwa_sync" && actionId === "check_feed")
  );
}
