import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import { api } from "./api";
import type { PreviewPart } from "./DiscordMessagePreview";
import {
  actionConfirmation,
  actionNeedsConfirmation,
  fieldError,
  fieldValues,
  type ManagementDocument,
  type ManagementRequestIds,
  type ManagementResult,
  type ManagementSection,
  type ManagementValue,
} from "./serverManagement";
import {
  apiPath,
  hydrateFields,
  message,
  sectionEndpoint,
} from "./managementRequests";

export type ManagementActionRunnerProps = {
  onReloaded?: (document: ManagementDocument) => void;
  selected: ManagementSection;
  document: ManagementDocument;
  draft: Record<string, ManagementValue>;
  busy: boolean;
  dirty: boolean;
  statusUrl: string;
  ask: (
    text: string,
    label?: string,
    options?: { danger?: boolean; preserveLines?: boolean },
  ) => Promise<boolean>;
  writing: MutableRefObject<boolean>;
  sequence: MutableRefObject<number>;
  requestIds: MutableRefObject<ManagementRequestIds>;
  pendingKeys: MutableRefObject<Map<string, string>>;
  checkAction: (url: string, wait?: boolean) => Promise<string | undefined>;
  setBusy: Dispatch<SetStateAction<boolean>>;
  setError: Dispatch<SetStateAction<string>>;
  setNotice: Dispatch<SetStateAction<string>>;
  setActionResult: Dispatch<SetStateAction<ManagementResult | null>>;
  setDraft: Dispatch<SetStateAction<Record<string, ManagementValue>>>;
  setPreview: Dispatch<SetStateAction<PreviewPart[] | null>>;
  setSelected: Dispatch<SetStateAction<ManagementSection | null>>;
  setDocument: Dispatch<SetStateAction<ManagementDocument | null>>;
  setDocuments: Dispatch<SetStateAction<ManagementSection[]>>;
};

export default function useManagementActionRunner(
  props: ManagementActionRunnerProps,
) {
  const {
    onReloaded,
    selected,
    document,
    draft,
    dirty,
    statusUrl,
    ask,
    writing,
    sequence,
    requestIds,
    pendingKeys,
    checkAction,
    setBusy,
    setError,
    setNotice,
    setActionResult,
    setDraft,
    setPreview,
    setSelected,
    setDocument,
    setDocuments,
  } = props;
  return async (
    action: NonNullable<ManagementDocument["actions"]>[number],
    options: {
      values?: Record<string, ManagementValue>;
      reviewedValues?: Record<string, unknown>;
      isReviewCurrent?: () => boolean;
      confirm?: string;
      label?: string;
      danger?: boolean;
      preserveLines?: boolean;
      onError?: (message: string) => void;
    } = {},
  ) => {
    const values = { ...draft, ...options.values };
    if (props.busy || statusUrl) return false;
    if (
      writing.current ||
      action.disabled_reason ||
      (dirty && !document.action_only)
    )
      return false;
    const invalid = document.fields
      .map((field) => fieldError(field, values[field.key]))
      .find(Boolean);
    if (invalid) {
      setError(invalid);
      return false;
    }
    const turn = sequence.current;
    if (
      (options.confirm !== undefined ||
        actionNeedsConfirmation(document.id, action.id)) &&
      !(await ask(
        options.confirm ??
          actionConfirmation(
            action.confirm ||
              `${action.label}? This changes the shared server settings.`,
            document.fields,
            values,
          ),
        options.label || action.label,
        {
          danger: options.danger,
          ...(options.preserveLines ? { preserveLines: true } : {}),
        },
      ))
    )
      return false;
    if (writing.current || turn !== sequence.current) return false;
    if (options.isReviewCurrent && !options.isReviewCurrent()) {
      setError("The reviewed action changed. Refresh and review again.");
      return false;
    }
    writing.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    setActionResult(null);
    const actionEndpoint = apiPath(
      action.endpoint ||
        `${sectionEndpoint(selected)}/actions/${encodeURIComponent(action.id)}`,
    );
    const requestValues = { ...options.reviewedValues, ...values };
    const requestKey = requestIds.current.key(
      actionEndpoint,
      document.revision,
      requestValues,
    );
    try {
      const outcome = await api<{
        message?: string;
        url?: string;
        details?: string;
        accounts?: ManagementResult["accounts"];
        draft_values?: Record<string, ManagementValue>;
        status?: string;
        status_url?: string;
        removed?: boolean;
        return_endpoint?: string;
        return_label?: string;
      }>(actionEndpoint, "POST", {
        revision: document.revision,
        values: requestValues,
        request_id: requestIds.current.get(requestKey),
      });
      if (outcome.status_url) {
        setNotice(outcome.message || "Waiting for Discord…");
        pendingKeys.current.set(outcome.status_url, requestKey);
        const status = await checkAction(outcome.status_url, true);
        if (status !== "done")
          return status === "failed" || status === "uncertain"
            ? false
            : "pending";
      } else {
        requestIds.current.complete(requestKey);
        setNotice("");
        setActionResult({
          ...outcome,
          message: outcome.message || "Change saved.",
        });
      }
      if (outcome.draft_values) {
        setDraft((current) => ({
          ...current,
          ...outcome.draft_values,
        }));
        setPreview(null);
        return false;
      }
      if (outcome.removed && outcome.return_endpoint) {
        const next = {
          ...selected,
          endpoint: outcome.return_endpoint,
          label: outcome.return_label || selected.label,
        };
        const root = await api<ManagementDocument>(
          apiPath(outcome.return_endpoint),
        );
        setSelected(next);
        setDocument(null);
        setDraft({});
        setDocuments(
          (root.documents || []).map((record) => ({
            ...next,
            ...record,
          })),
        );
        return false;
      }
      if (!onReloaded) setDraft(fieldValues(document.fields));
      const result = await api<ManagementDocument>(sectionEndpoint(selected));
      const refreshed = {
        ...result,
        member_refresh: Date.now(),
        fields: await hydrateFields(result.fields || []),
      };
      if (turn !== sequence.current) return false;
      if (onReloaded) onReloaded(refreshed);
      else {
        setDocument(refreshed);
        setDraft(fieldValues(refreshed.fields));
      }
      return true;
    } catch (error) {
      setError(message(error));
      options.onError?.(message(error));
      return false;
    } finally {
      writing.current = false;
      setBusy(false);
    }
  };
}
