import ReturnClanPanel from "./returns/ReturnClanPanel";
import { Info, TriangleAlert } from "lucide-react";
import TownHallRecords from "./TownHallRecords";
import FwaPointsPage from "./fwaPoints/FwaPointsPage";
import { replacePageParam } from "./pageUrlState";
import LoadError from "./LoadError";
import RefreshControl, { type RefreshControlProps } from "./RefreshControl";
import HelpButton from "./HelpButton";
import CwlPageHeader from "./CwlPageHeader";
import SectionTabs, { SectionTabPanel } from "./SectionTabs";
import ServerSettingsIndex from "./ServerSettingsIndex";
import { bandStatusWarning } from "./BandStatusSummary";
import ApplicationSettingsIndex from "./ApplicationSettingsIndex";
import ReturnReminderOverview, {
  ReturnStatusSummary,
} from "./ReturnReminderOverview";
import ChangeHistory, { supportsHistory } from "./ChangeHistory";
import MessagePublish from "./MessagePublish";
import {
  areaSections,
  managementAreas,
  type ManagementArea,
} from "./managementAreas";
import DiscordPreview, { type PreviewPart } from "./DiscordMessagePreview";
import useCompactPreview from "./useCompactPreview";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import {
  recordPickerCopy,
  type ManagementResult,
  ManagementRequestIds,
  changedValues,
  fieldError,
  managementFieldId,
  textareaLimitError,
  fieldValues,
  type ManagementDocument,
  type ManagementSection,
  type ManagementValue,
} from "./serverManagement";
import {
  apiPath,
  hydrateFields,
  message,
  sectionEndpoint,
} from "./managementRequests";
import useManagementConfirmation from "./useManagementConfirmation";
import ManagementActionResult from "./ManagementActionResult";
import ManagementActions from "./ManagementActions";
import ManagementEditorForm from "./ManagementEditorForm";
import ManagementRecordNavigation from "./ManagementRecordNavigation";
import ManagementStatusCheck from "./ManagementStatusCheck";
import "./ServerManagement.css";
import "./navList.css";
const pointsSettingsEndpoint = "/manage/operations/fwa_points/settings";

type Props = {
  area?: ManagementArea;
  townHallPath?: string;
  onTownHallNavigate?: (path: string) => void;
  onNavigate?: (destination: string) => void;
  onDirty?: (dirty: boolean) => void;
};

export default function ServerManagement({
  onNavigate,
  onDirty,
  area,
  townHallPath,
  onTownHallNavigate,
}: Props) {
  const [sections, setSections] = useState<ManagementSection[]>([]),
    [query, setQuery] = useState(""),
    [documents, setDocuments] = useState<ManagementSection[]>([]),
    [selected, setSelected] = useState<ManagementSection | null>(null),
    [document, setDocument] = useState<ManagementDocument | null>(null),
    [pointsSettings, setPointsSettings] = useState<ManagementDocument | null>(
      null,
    ),
    [draft, setDraft] = useState<Record<string, ManagementValue>>({}),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [preview, setPreview] = useState<PreviewPart[] | null>(null),
    [conflict, setConflict] = useState(false),
    [fieldPage, setFieldPage] = useState(0),
    [statusUrl, setStatusUrl] = useState(""),
    [actionResult, setActionResult] = useState<ManagementResult | null>(null);
  const pickerCopy = recordPickerCopy(documents);
  const fwaPoints =
    selected?.id === "fwa_points" &&
    sectionEndpoint(selected).startsWith("/manage/operations/fwa_points");
  const pointsSettingsFields = Array.isArray(pointsSettings?.fields)
    ? pointsSettings.fields
    : [];
  const savedMonitoring = pointsSettingsFields.find(
    (field) => field.key === "enabled" && field.type === "boolean",
  )?.value;
  const pointsMonitoringEnabled =
    typeof savedMonitoring === "boolean" ? savedMonitoring : null;
  useEffect(() => {
    if (fwaPoints && selected?.endpoint === pointsSettingsEndpoint && document)
      setPointsSettings(document);
  }, [fwaPoints, selected?.endpoint, document]);
  const [previewStatus, setPreviewStatus] = useState(""),
    [mobilePane, setMobilePane] = useState<"edit" | "preview">("edit"),
    [helpSlot, setHelpSlot] = useState<HTMLElement | null>(null);
  const compactPreview = useCompactPreview(900);
  const operationsWorkspace =
    !area || area === "fwa-settings" || area === "connections-settings";

  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [returnDirty, setReturnDirty] = useState(false);
  const [publishDirty, setPublishDirty] = useState(false);
  const [failedTownHallIcon, setFailedTownHallIcon] = useState<string | null>(
    null,
  );
  const [returnRefreshControl, setReturnRefreshControl] =
    useState<RefreshControlProps | null>(null);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);

  const writing = useRef(false),
    indexTrigger = useRef<HTMLButtonElement | null>(null),
    editorHeading = useRef<HTMLHeadingElement | null>(null);
  const sequence = useRef(0),
    requestIds = useRef(new ManagementRequestIds()),
    pendingKeys = useRef(new Map<string, string>()),
    explicitPreviewKey = useRef<string | null>(null),
    pendingPreview = useRef<{ key: string } | null>(null);
  const changes = document ? changedValues(document.fields, draft) : {};
  const dirty = Object.keys(changes).length > 0;
  const draftPreviewKey = JSON.stringify(changes);
  const previewKey =
    selected && document
      ? `${selected.id}:${document.revision}:${draftPreviewKey}`
      : "";
  const previewVisible =
    (!operationsWorkspace && !compactPreview) || mobilePane === "preview";
  useEffect(() => {
    onDirty?.(
      dirty ||
        returnDirty ||
        publishDirty ||
        (busy && writing.current) ||
        !!statusUrl,
    );
    return () => onDirty?.(false);
  }, [dirty, returnDirty, publishDirty, busy, statusUrl, onDirty]);
  useEffect(() => {
    if (
      !dirty &&
      !returnDirty &&
      !publishDirty &&
      !writing.current &&
      !statusUrl
    )
      return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, returnDirty, publishDirty, busy, statusUrl]);
  useEffect(() => {
    if (area === "cwl-returns") return;
    let alive = true;
    setBusy(true);
    setError("");
    api<{ sections: ManagementSection[] }>("/manage")
      .then((result) => {
        if (alive) {
          setSections(result.sections);
          setUpdatedAt(Date.now());
        }
      })
      .catch((error) => {
        if (alive) setError(message(error));
      })
      .finally(() => {
        if (alive) setBusy(false);
      });
    return () => {
      alive = false;
    };
  }, [catalogAttempt, area]);
  const endpoint = sectionEndpoint;
  useEffect(() => {
    if (!selected || !document?.preview_supported || !previewVisible || busy)
      return;
    let alive = true;
    if (!dirty && document.preview !== undefined) {
      setPreview(document.preview);
      setPreviewStatus("");
      return;
    }
    const limitError = document.fields
      .map((field) =>
        ["decision--approval", "decision--denial"].includes(document.id)
          ? fieldError(field, draft[field.key])
          : textareaLimitError(field, draft[field.key]),
      )
      .find(Boolean);
    if (limitError) {
      setPreviewStatus(
        (preview?.length
          ? "Showing the last valid preview. "
          : "Preview unavailable. ") + limitError,
      );
      return;
    }
    if (explicitPreviewKey.current === previewKey) return;
    const request = { key: previewKey };
    pendingPreview.current = request;
    setPreviewStatus("Updating preview…");
    const timer = window.setTimeout(() => {
      api<ManagementDocument>(endpoint(selected) + "/preview", "POST", {
        revision: document.revision,
        values: JSON.parse(draftPreviewKey),
      })
        .then((result) => {
          if (alive) {
            setPreview(result.preview || []);
            explicitPreviewKey.current = previewKey;
            setPreviewStatus(dirty ? "Draft preview · not saved" : "");
          }
        })
        .catch((error) => {
          if (alive)
            setPreviewStatus(
              (preview?.length
                ? "Showing the last valid preview. "
                : "Preview unavailable. ") + message(error),
            );
        })
        .finally(() => {
          if (pendingPreview.current === request) pendingPreview.current = null;
        });
    }, 700);
    return () => {
      alive = false;
      window.clearTimeout(timer);
      if (pendingPreview.current === request) pendingPreview.current = null;
    };
  }, [
    selected?.id,
    document?.revision,
    document?.preview_supported,
    draftPreviewKey,
    dirty,
    previewVisible,
    busy,
    previewKey,
  ]);
  const { ask, dialog } = useManagementConfirmation();
  const leaving = useRef(false);
  const mayLeave = async () => {
    if (writing.current || statusUrl || leaving.current) return false;
    leaving.current = true;
    const turn = sequence.current;
    try {
      const allowed =
        !(dirty || publishDirty) ||
        (await ask(
          "You have changes that are not saved. Leave without saving?",
        ));
      return allowed && !writing.current && turn === sequence.current;
    } finally {
      leaving.current = false;
    }
  };
  async function hydrateDocumentFields(
    result: ManagementDocument,
    previous?: ManagementDocument,
  ) {
    const fields = (result.fields || []).map((field) =>
      result.id === "town_halls" &&
      field.key === "role" &&
      field.options === undefined
        ? {
            ...field,
            options:
              previous?.fields.find((item) => item.key === "role")?.options ||
              [],
          }
        : field,
    );
    return hydrateFields(fields);
  }
  const open = async (
    section: ManagementSection,
    keepDocuments = false,
    navigate = true,
    leaveChecked = false,
    refreshPoints = false,
  ) => {
    if (!leaveChecked && !(await mayLeave())) return;
    if (section.destination) {
      onNavigate?.(section.destination);
      return;
    }
    const turn = ++sequence.current;
    setFieldPage(0);
    setMobilePane("edit");
    setPreviewStatus("");
    explicitPreviewKey.current = null;
    setSelected(section);
    window.requestAnimationFrame(() => editorHeading.current?.focus());
    setActionResult(null);
    if (!keepDocuments) {
      setDocuments([]);
    }
    setDocument(null);
    setDraft({});
    setPreview(null);
    setError("");
    setNotice("");
    setConflict(false);
    setBusy(true);
    try {
      const pointsRoot = "/manage/operations/fwa_points";
      const loadPointsList =
        section.id === "fwa_points" &&
        (endpoint(section) === pointsRoot || refreshPoints);
      let result = await api<ManagementDocument>(
        loadPointsList ? pointsRoot : endpoint(section),
      );
      if (turn !== sequence.current) return;
      setUpdatedAt(Date.now());
      if (loadPointsList) {
        const records = result.documents || [];
        const settings = records.find((record) => record.id === "settings");
        const currentRecord = records.find(
          (record) => record.endpoint === endpoint(section),
        );
        const activeRecord = currentRecord || settings;
        if (!activeRecord?.endpoint || !settings?.endpoint)
          throw new Error("FWA points settings are unavailable.");
        const [activeDocument, settingsDocument] = await Promise.all([
          api<ManagementDocument>(activeRecord.endpoint),
          activeRecord.endpoint === settings.endpoint
            ? Promise.resolve(null)
            : api<ManagementDocument>(settings.endpoint),
        ]);
        if (turn !== sequence.current) return;
        result = activeDocument;
        setPointsSettings(settingsDocument || activeDocument);
        setDocuments(records.map((record) => ({ ...section, ...record })));
        setSelected({ ...section, ...activeRecord, id: "fwa_points" });
        if (
          refreshPoints &&
          !currentRecord &&
          endpoint(section) !== pointsRoot
        ) {
          replacePageParam("fwa-settings", "points", "settings");
          setNotice("This clan is no longer watched. Showing settings.");
        }
      }
      if (turn === sequence.current) {
        if (
          result.documents &&
          (result.id !== "town_halls" || !result.endpoint)
        ) {
          setDocuments(
            result.documents
              .filter(
                (record) =>
                  !(
                    area === "applications-settings" &&
                    result.id === "ticket_settings" &&
                    record.id === "desk"
                  ),
              )
              .map((record) => ({ ...section, ...record })),
          );
          setDocument(null);
        } else {
          const fields = await hydrateDocumentFields(result);
          if (turn !== sequence.current) return;
          setDocument({ ...result, fields });
          setDraft(fieldValues(fields));
          setPreview(result.preview || null);
          if (result.id === "town_halls") {
            setSelected({
              ...section,
              label: result.label,
              endpoint: result.endpoint,
              emoji_url: result.emoji_url,
            });
            setDocuments(
              (result.documents || []).map((record) => ({
                ...section,
                ...record,
              })),
            );
          }
        }
        if (result.id === "town_halls" && navigate)
          onTownHallNavigate?.(result.endpoint || "/manage/town-halls");
      }
    } catch (error) {
      if (turn === sequence.current) setError(message(error));
    } finally {
      if (turn === sequence.current) setBusy(false);
    }
  };
  const home = async () => {
    if (!(await mayLeave())) return;
    ++sequence.current;
    if (fwaPoints) replacePageParam("fwa-settings", "points", "");
    setSelected(null);
    setPointsSettings(null);
    setActionResult(null);
    setDocuments([]);
    setDocument(null);
    setDraft({});
    setError("");
    setNotice("");
    setBusy(false);
    if (selected && endpoint(selected).startsWith("/manage/town-halls"))
      onTownHallNavigate?.("/server/fwa");
    window.requestAnimationFrame(() => indexTrigger.current?.focus());
  };
  // Band monitor holds one section: open it directly (D7). Once per visit,
  // so a failed load shows its error instead of retrying in a loop.
  const areaList = area ? areaSections(sections, area) : sections;
  const directSection =
    area === "connections-settings" && areaList.length === 1
      ? areaList[0]
      : null;
  const autoOpened = useRef(false);
  useEffect(() => {
    if (!directSection || selected || busy || error || autoOpened.current)
      return;
    autoOpened.current = true;
    void open(directSection);
  });
  useEffect(() => {
    if (
      selected ||
      busy ||
      error ||
      area !== "fwa-settings" ||
      !new URLSearchParams(window.location.search).has("points")
    )
      return;
    const section = sections.find(
      (item) => item.id === "fwa_points" && item.allowed !== false,
    );
    if (section) void open(section);
  }, [sections, selected, busy, error, area]);
  const townHallSection = sections.find(
    (section) => section.id === "town_halls" && section.allowed !== false,
  );
  useEffect(() => {
    if (
      !townHallPath ||
      !townHallSection ||
      busy ||
      error ||
      (selected && endpoint(selected) === townHallPath)
    )
      return;
    void open(
      { ...townHallSection, endpoint: townHallPath },
      false,
      false,
      true,
    );
  }, [townHallPath, townHallSection, busy, error]);
  const groupedTownHalls = documents.some((record) => !!record.list_group);
  const openTownHall = (path: string) => {
    const record = documents.find((item) => item.endpoint === path);
    const section = record || townHallSection;
    if (section) void open({ ...section, endpoint: path }, true);
  };
  const checkAction = async (url: string, wait = false) => {
    for (let attempt = 0; attempt < (wait ? 30 : 1); attempt++) {
      const result = await api<{
        status: string;
        message?: string;
        result?: ManagementResult;
      }>(apiPath(url));
      setNotice(
        ["done", "failed", "uncertain"].includes(result.status)
          ? ""
          : result.message || `Request ${result.status}.`,
      );
      if (["done", "failed", "uncertain"].includes(result.status)) {
        if (result.status === "done") {
          setActionResult({
            ...result.result,
            message:
              result.result?.message || result.message || "Request done.",
          });
          const key = pendingKeys.current.get(url);
          if (key) requestIds.current.complete(key);
          pendingKeys.current.delete(url);
        }
        setStatusUrl("");
        if (result.status !== "done")
          setError(
            result.message ||
              "The request could not be confirmed. Check Discord before trying again.",
          );
        return result.status;
      }
      setStatusUrl(url);
      if (wait)
        await new Promise((resolve) => window.setTimeout(resolve, 2000));
    }
    setNotice(
      "Still waiting for Discord. Use Check request status to see the result. Do not send the same request again.",
    );
  };
  const save = async (review = false) => {
    if (writing.current || !selected || !document) return;
    if (review && pendingPreview.current?.key === previewKey) return;
    const fields = document.fields.map((field) => ({
      ...field,
      error: fieldError(field, draft[field.key]) || undefined,
    }));
    const invalid = fields.find((field) => field.error);
    if (invalid) {
      if (invalid.type !== "textarea" || invalid.max_length === undefined) {
        setError(invalid.error || "");
        return;
      }
      if (review) {
        setPreviewStatus(
          (preview?.length
            ? "Showing the last valid preview. "
            : "Preview unavailable. ") + invalid.error,
        );
        return;
      }
      setError("");
      setDocument({
        ...document,
        fields: fields.map((field, index) =>
          field.type === "textarea" && field.max_length !== undefined
            ? field
            : document.fields[index],
        ),
      });
      setMobilePane("edit");
      const index = fields.indexOf(invalid);
      if (fields.length > 6 && !fields.some((field) => field.group))
        setFieldPage(Math.floor(index / 4));
      const currentSequence = sequence.current;
      window.requestAnimationFrame(() => {
        if (sequence.current !== currentSequence) return;
        const control = globalThis.document.getElementById(
          managementFieldId(invalid.key),
        );
        control?.focus({ preventScroll: true });
        control?.scrollIntoView({ block: "center" });
      });
      return;
    }
    if (review) explicitPreviewKey.current = previewKey;
    writing.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    setActionResult(null);
    let queued = false;
    const values =
      document.id === "town_halls" && !document.partial_save
        ? fieldValues(
            document.fields.map((field) => ({
              ...field,
              value: draft[field.key],
            })),
          )
        : changes;
    if (
      document.id === "town_halls" &&
      values.role ===
        document.fields.find((field) => field.key === "role")?.value
    ) {
      delete values.role;
    }
    const requestKey = requestIds.current.key(
      endpoint(selected),
      document.revision,
      values,
    );
    try {
      let result = await api<
        ManagementDocument & {
          status?: string;
          status_url?: string;
          message?: string;
        }
      >(
        endpoint(selected) + (review ? "/preview" : ""),
        review ? "POST" : "PATCH",
        {
          revision: document.revision,
          ...(document.id === "town_halls"
            ? { role_revision: document.role_revision }
            : {}),
          values,
          ...(document.partial_save
            ? {
                originals: Object.fromEntries(
                  Object.keys(values)
                    .filter((key) => key.startsWith("bases."))
                    .map((key) => [key, document.base_originals?.[key]]),
                ),
              }
            : {}),
          ...(review ? {} : { request_id: requestIds.current.get(requestKey) }),
        },
      );
      if (result.status_url) {
        queued = true;
        pendingKeys.current.set(result.status_url, requestKey);
        setNotice(result.message || "Waiting for Discord…");
        const status = await checkAction(result.status_url, true);
        if (status !== "done") return;
        result = await api<ManagementDocument>(endpoint(selected));
      }
      if (review) {
        setPreview(result.preview || []);
        setPreviewStatus(dirty ? "Draft preview · not saved" : "");
        setNotice("Preview only. Nothing has been sent.");
      } else {
        requestIds.current.complete(requestKey);
        setDocument({
          ...result,
          fields: (await hydrateDocumentFields(result, document)).map(
            (field) => ({
              ...field,
              ...(result.partial_result && field.key === "role"
                ? { error: result.partial_result.role_error }
                : {}),
            }),
          ),
        });
        setDraft({
          ...fieldValues(result.fields || []),
          ...(result.partial_result ? { role: draft.role } : {}),
        });
        if (result.partial_result) setError(result.partial_result.role_error);
        setConflict(result.partial_result?.role_outcome === "unknown");
        setPreview(result.preview || null);
        if (result.id === "town_halls") {
          const path = result.endpoint || endpoint(selected);
          setSelected({
            ...selected,
            label: result.label,
            endpoint: path,
            emoji_url: result.emoji_url,
          });
          setDocuments(
            (result.documents || []).map((record) => ({
              ...selected,
              ...record,
            })),
          );
          onTownHallNavigate?.(path);
          window.requestAnimationFrame(() => editorHeading.current?.focus());
        }
        setNotice("");
        if (!queued && !result.partial_result)
          setActionResult({ message: "Saved." });
      }
    } catch (error) {
      const roleValidation =
        (document.id === "town_halls" &&
          (message(error).includes("Select an unmanaged role") ||
            message(error) === "This role is already a server role.")) ||
        (document.id === "server_roles" &&
          message(error) === "This role is already used for a Town Hall.");
      if (roleValidation) {
        setDocument({
          ...document,
          fields: document.fields.map((field) =>
            (
              document.id === "server_roles"
                ? field.key === "roles"
                : field.key === "role"
            )
              ? { ...field, error: message(error) }
              : field,
          ),
        });
      }
      setConflict(error instanceof ApiError && error.status === 409);
      setError(
        roleValidation
          ? ""
          : error instanceof ApiError &&
              error.status === 409 &&
              !["town_halls", "server_roles"].includes(document.id)
            ? "Someone changed these settings. Your edits are still here. Keep a copy of your edits before refreshing."
            : message(error),
      );
    } finally {
      writing.current = false;
      setBusy(false);
    }
  };
  const pointsActionReloaded = (result: ManagementDocument) => {
    setPointsSettings(result);
    if (selected && endpoint(selected) === pointsSettingsEndpoint) {
      setDocument(result);
      setDraft(fieldValues(result.fields));
    }
  };
  const actionDocument = fwaPoints ? pointsSettings : document;
  const actionSection =
    fwaPoints && selected
      ? { ...selected, endpoint: pointsSettingsEndpoint }
      : selected;
  const managementActions =
    actionSection &&
    actionDocument &&
    (!fwaPoints || pointsMonitoringEnabled !== null) ? (
      <ManagementActions
        fwaPoints={!!fwaPoints}
        selected={actionSection}
        document={actionDocument}
        draft={fwaPoints ? fieldValues(actionDocument.fields) : draft}
        onReloaded={fwaPoints ? pointsActionReloaded : undefined}
        busy={busy}
        dirty={dirty}
        statusUrl={statusUrl}
        ask={ask}
        writing={writing}
        sequence={sequence}
        requestIds={requestIds}
        pendingKeys={pendingKeys}
        checkAction={checkAction}
        setBusy={setBusy}
        setError={setError}
        setNotice={setNotice}
        setActionResult={setActionResult}
        setDraft={setDraft}
        setPreview={setPreview}
        setSelected={setSelected}
        setDocument={setDocument}
        setDocuments={setDocuments}
      />
    ) : null;
  const returnClan = !!(
    selected &&
    document?.return_status &&
    /^\/manage\/return-reminders\/(FWA|MAIN)\/[^/]+$/.test(endpoint(selected))
  );
  const areaInfo = area ? managementAreas[area] : null;
  const pageTitle =
    (fwaPoints && "FWA points") ||
    (document?.id === "town_halls" && document.label) ||
    (selected?.id === directSection?.id && areaInfo?.title) ||
    selected?.label ||
    areaInfo?.title ||
    "Manage your server";
  return (
    <section
      className={`server-management ${area === "applications-settings" ? "applications-workspace" : ""} ${operationsWorkspace ? "server-operations-workspace" : ""}`}
    >
      {dialog}
      <CwlPageHeader
        title={
          <h1 ref={editorHeading} tabIndex={-1}>
            {document?.id === "town_halls" &&
              document.emoji_url &&
              failedTownHallIcon !== document.emoji_url && (
                <img
                  src={document.emoji_url}
                  width={36}
                  height={36}
                  alt=""
                  onError={() =>
                    setFailedTownHallIcon(document.emoji_url || null)
                  }
                />
              )}
            {returnClan ? <bdi>{pageTitle}</bdi> : pageTitle}
          </h1>
        }
        description={
          (fwaPoints && "Watches points for every family FWA clan.") ||
          document?.description ||
          selected?.description ||
          areaInfo?.description ||
          "Bot settings for this server."
        }
        help={
          area === "cwl-returns" && !selected ? (
            <span ref={setHelpSlot} className="page-help-slot" />
          ) : (
            <HelpButton title="About server settings">
              <p>
                <strong>Areas</strong> Select a settings area to review its
                saved controls.
              </p>
              <p>
                <strong>Changes</strong> Review destinations and values in the
                editor.
              </p>
              <p>
                <strong>Save</strong> Save deliberate edits from the current
                settings page.
              </p>
            </HelpButton>
          )
        }
      >
        {selected && (
          <div className="cwl-page-header-actions">
            {selected.id !== directSection?.id && (
              <button disabled={busy || !!statusUrl} onClick={home}>
                ← {areaInfo?.title || "All settings"}
              </button>
            )}
            <RefreshControl
              updatedAt={updatedAt}
              busy={busy}
              disabled={!!statusUrl}
              onRefresh={() => open(selected, true, true, false, !!fwaPoints)}
            />
          </div>
        )}
        {area === "cwl-returns" && !selected && returnRefreshControl && (
          <RefreshControl {...returnRefreshControl} />
        )}
        {area !== "cwl-returns" && !selected && (
          <RefreshControl
            updatedAt={updatedAt}
            busy={busy}
            disabled={!!statusUrl}
            onRefresh={() => setCatalogAttempt((value) => value + 1)}
            showRefresh={!error}
          />
        )}
      </CwlPageHeader>
      <LoadError
        message={error}
        disabled={busy || !!statusUrl}
        onRetry={() =>
          selected
            ? void open(selected, !!fwaPoints)
            : setCatalogAttempt((value) => value + 1)
        }
        retryLabel={
          conflict
            ? "Discard edits and load latest"
            : document
              ? "Refresh saved settings"
              : "Try again"
        }
      />
      {notice && (
        <p
          className={
            notice === "Preview only. Nothing has been sent."
              ? "manage-notice"
              : "manage-status"
          }
          role="status"
        >
          {notice === "Preview only. Nothing has been sent." && (
            <TriangleAlert size={16} aria-hidden="true" />
          )}
          <span>{notice}</span>
        </p>
      )}
      {actionResult && !returnClan && (
        <ManagementActionResult actionResult={actionResult} />
      )}
      {statusUrl && (
        <ManagementStatusCheck
          selected={actionSection}
          onReloaded={fwaPoints ? pointsActionReloaded : undefined}
          statusUrl={statusUrl}
          busy={busy}
          writing={writing}
          sequence={sequence}
          checkAction={checkAction}
          setBusy={setBusy}
          setError={setError}
          setConflict={setConflict}
          setDocument={setDocument}
          setDraft={setDraft}
          setPreview={setPreview}
        />
      )}
      {area === "cwl-returns" && (
        <div hidden={!!selected}>
          <ReturnReminderOverview
            active={!selected}
            onDirty={setReturnDirty}
            onOpen={(section) => void open(section)}
            helpSlot={helpSlot}
            onRefreshControl={setReturnRefreshControl}
          />
        </div>
      )}
      {area === "applications-settings" && (
        <div hidden={!!selected || busy || !!error}>
          <ApplicationSettingsIndex
            sections={sections}
            query={query}
            onQuery={setQuery}
            onOpen={(section, trigger) => {
              indexTrigger.current = trigger;
              void open(section);
            }}
          />
        </div>
      )}
      {!selected && area === "applications-settings" && busy && (
        <p role="status">Loading application settings…</p>
      )}
      {operationsWorkspace && (
        <div hidden={!!selected || busy || !!error}>
          <ServerSettingsIndex
            sections={area ? areaSections(sections, area) : sections}
            query={query}
            onQuery={setQuery}
            onOpen={(section, trigger) => {
              indexTrigger.current = trigger;
              void open(section);
            }}
          />
        </div>
      )}
      {!selected && operationsWorkspace && busy && (
        <p role="status">Loading settings…</p>
      )}
      {selected && groupedTownHalls && (
        <TownHallRecords
          records={documents}
          currentEndpoint={endpoint(selected)}
          editor={!!document}
          mayLeave={() => true}
          open={openTownHall}
        />
      )}
      {selected && documents.length > 0 && !groupedTownHalls && !fwaPoints && (
        <ManagementRecordNavigation
          documents={documents}
          selected={selected}
          busy={busy}
          pickerCopy={pickerCopy}
          onOpen={(record) => void open(record, true)}
        />
      )}
      {selected && busy && !document && (
        <p role="status">Loading {selected.label.toLowerCase()}…</p>
      )}
      {selected && document && (
        <>
          {document.return_status && !returnClan && (
            <ReturnStatusSummary status={document.return_status} />
          )}
          {document.hint && (
            <p className="manage-hint">
              <Info size={16} aria-hidden="true" />
              <span>{document.hint}</span>
            </p>
          )}
          {document.warning && !returnClan && (
            <p className="manage-notice">
              <TriangleAlert size={16} aria-hidden="true" />
              <span>
                {document.id === "band_monitor"
                  ? bandStatusWarning(document.warning)
                  : document.warning}
              </span>
            </p>
          )}
          {document.preview_supported && (
            <SectionTabs
              id="management-editor"
              className="manage-preview-toggle section-tabs--flow"
              label="Message editor view"
              items={[
                { id: "edit", label: <>Edit message</> },
                { id: "preview", label: <>Preview message</> },
              ]}
              value={mobilePane}
              onChange={(next) => {
                switch (next) {
                  case "edit":
                    {
                      setMobilePane("edit");
                    }
                    break;
                  case "preview":
                    {
                      setMobilePane("preview");
                    }
                    break;
                }
              }}
              revealSelection
            />
          )}
          {returnClan ? (
            <ReturnClanPanel
              selected={selected}
              document={document}
              draft={draft}
              busy={busy}
              dirty={dirty}
              statusUrl={statusUrl}
              ask={ask}
              writing={writing}
              sequence={sequence}
              requestIds={requestIds}
              pendingKeys={pendingKeys}
              checkAction={checkAction}
              setBusy={setBusy}
              setError={setError}
              setNotice={setNotice}
              setActionResult={setActionResult}
              setDraft={setDraft}
              setPreview={setPreview}
              setSelected={setSelected}
              setDocument={setDocument}
              setDocuments={setDocuments}
              actionResult={actionResult}
            />
          ) : fwaPoints ? (
            <FwaPointsPage
              document={document}
              currentEndpoint={endpoint(selected)}
              monitoringEnabled={pointsMonitoringEnabled}
              draft={draft}
              records={documents}
              busy={busy || !!statusUrl}
              dirty={dirty}
              actions={managementActions}
              onChange={(value) => {
                setDraft((current) => ({ ...current, auto_post: value }));
                setNotice("");
              }}
              onSave={() => void save()}
              onCancel={() => {
                setDraft(fieldValues(document.fields));
                setNotice("");
                setConflict(false);
                setError("");
                setActionResult(null);
              }}
              onOpen={(record) =>
                void open({ ...selected, ...record, id: "fwa_points" }, true)
              }
              onNavigate={onNavigate}
            />
          ) : (
            <SectionTabPanel
              id="management-editor"
              value={mobilePane}
              enabled={document.preview_supported}
              className={
                document.preview_supported
                  ? `manage-editor-layout mobile-${mobilePane}${document.fields.some((field) => field.type === "textarea" && field.required && field.max_length !== undefined) ? " manage-preview-save" : ""}`
                  : ""
              }
            >
              <ManagementEditorForm
                selected={selected}
                document={document}
                draft={draft}
                busy={busy}
                dirty={dirty}
                conflict={conflict}
                publishDirty={publishDirty}
                statusUrl={statusUrl}
                fieldPage={fieldPage}
                compactPreview={compactPreview}
                operationsWorkspace={operationsWorkspace}
                onSave={(review) => void save(review)}
                setFieldPage={setFieldPage}
                setMobilePane={setMobilePane}
                setDocument={setDocument}
                setDraft={setDraft}
                setNotice={setNotice}
                onOpenRecord={openTownHall}
                onOpenSharedRules={() =>
                  void open({
                    ...selected,
                    id: "gauntlet--family-rules",
                    label: "Family Rules",
                    endpoint: "/manage/content/gauntlet--family-rules",
                  })
                }
              />
              {document.preview_supported && previewVisible && (
                <DiscordPreview parts={preview || []} status={previewStatus} />
              )}
            </SectionTabPanel>
          )}
          {publishDirty && (
            <p className="manage-notice">
              <TriangleAlert size={16} aria-hidden="true" />
              <span>
                Save or cancel the posting channel change before saving the
                message.
              </span>
            </p>
          )}
          {document.publish_endpoint && (
            <MessagePublish
              onDirty={setPublishDirty}
              key={document.id + ":" + document.revision}
              endpoint={document.publish_endpoint}
              dirty={dirty}
              busy={busy}
              onBusy={(value) => {
                if (value) {
                  setActionResult(null);
                  setNotice("");
                }
                writing.current = value;
                setBusy(value);
              }}
            />
          )}
          {!fwaPoints && !returnClan && managementActions}{" "}
          {supportsHistory(endpoint(selected)) && !document.action_only && (
            <ChangeHistory
              onBusy={(value) => {
                if (value) {
                  setActionResult(null);
                  setNotice("");
                }
                writing.current = value;
                setBusy(value);
              }}
              key={endpoint(selected)}
              target={endpoint(selected)}
              revision={document.revision}
              roleRevision={document.role_revision}
              labels={{
                watch_list: "Extra clans (removed)",
                ...Object.fromEntries(
                  document.fields.map((field) => [
                    field.key,
                    field.key.startsWith("bases.")
                      ? `${field.group} · ${field.label}`
                      : field.label,
                  ]),
                ),
              }}
              disabled={busy || dirty || !!statusUrl}
              onRestored={async () => {
                const result = await api<ManagementDocument>(
                  endpoint(selected),
                );
                setDocument({
                  ...result,
                  fields: await hydrateDocumentFields(result),
                });
                setDraft(fieldValues(result.fields || []));
                setPreview(result.preview || null);
                setConflict(false);
              }}
            />
          )}{" "}
        </>
      )}
    </section>
  );
}
