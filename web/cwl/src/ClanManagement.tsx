import RefreshControl, { type RefreshControlProps } from "./RefreshControl";
import HelpButton from "./HelpButton";
import { parsePageParam, replacePageParam } from "./pageUrlState";
import LoadError from "./LoadError";
import CwlPageHeader from "./CwlPageHeader";
import { ArrowLeft, ChevronLeft, ChevronRight, Check, X } from "lucide-react";
import SectionTabs, { SectionTabPanel } from "./SectionTabs";
import "./ChoiceGroupLayout.css";
import {
  clanTabs,
  clanTab,
  clanTabSections,
  clanSectionSlug,
  type ClanRoute,
  type ClanSection,
  type ClanLogsListState,
  clanPath,
  clanRoute,
  clanLogsPath,
  clanLogsOriginLabel,
  clanOriginScroll,
  clanDirectoryPath,
  parseClanDirectoryState,
  parseClanLogsState,
  validClanOrigin,
} from "./clanManagement/routes";
import { Button } from "./rosterUi/primitives";
import { useCallback, useEffect, useState, useRef } from "react";
import { api, apiUpload, type Season } from "./api";
import HomeRosterCard from "./clanManagement/HomeRosterCard";
import { useClanChoices } from "./useClanChoices";
import WarFeed from "./WarFeed";
import StrikeNotices from "./StrikeNotices";
import {
  AWAITING_CLAN_TYPE,
  clanCategory,
} from "./clanManagement/ClanCategories";
import { ThUpgradeHistoryEditor } from "./clanManagement/ThUpgradeHistory";
import ClanDirectory, {
  filterDirectoryClans,
} from "./clanManagement/ClanDirectory";
import ClanSettingsNavigation from "./clanManagement/ClanSettingsNavigation";
import ClanFields from "./clanManagement/ClanFields";
import type { Clan } from "./clanManagement/types";
import "./ClanManagement.css";
import ClanHistory from "./ClanHistory";
import AddClan from "./clanManagement/AddClan";
import UsageLinks from "./clanManagement/UsageLinks";
import WarReminders, { type ReminderEditor } from "./WarReminders";
import ConfirmDialog from "./ConfirmDialog";
import ClanLogs from "./clanLogs/ClanLogs";
import ClanLogsOverview from "./clanLogs/ClanLogsOverview";
type Directory = { clans: Clan[]; types: string[]; town_halls: string[] };
type Choice = { id: string; name: string; avatar_url?: string };
const path = (tag: string) => "/manage/clans/" + encodeURIComponent(tag);
export default function ClanManagement({
  onDirty,
  initialRoute,
  onWorking,
  onNavigate: navigate,
  seasons = [],
  currentSeasonId = null,
  canViewWarPlans = false,
  onOpenFwaPointsSettings,
}: {
  onDirty: (value: boolean) => void;
  initialRoute?: ClanRoute;
  seasons?: Season[];
  currentSeasonId?: number | null;
  canViewWarPlans?: boolean;
  onOpenFwaPointsSettings?: () => void;
  onWorking?: (busy: boolean) => void;
  onNavigate?: (route: ClanRoute, replace?: boolean) => void;
}) {
  const [view, setView] = useState<
    "overview" | "feed" | "upgrades" | "clans" | "history" | "logs"
  >(
    (initialRoute && ["overview", "feed", "upgrades"].includes(initialRoute.tab)
      ? "logs"
      : initialRoute?.tab) ||
      (parsePageParam("clan-management", "tab", location.search) as
        | "clans"
        | "overview"
        | "feed"
        | "upgrades"
        | "history"
        | "logs"),
  );
  const [listState, setListState] = useState<ClanLogsListState>(
    () =>
      initialRoute?.list ||
      parseClanLogsState(location.search, initialRoute?.tab),
  );
  const [logOrigin, setLogOrigin] = useState(() =>
    validClanOrigin(
      initialRoute?.from || new URLSearchParams(location.search).get("from"),
    ),
  );
  const [originClans, setOriginClans] = useState<Clan[]>([]);
  const [listVisit, setListVisit] = useState(0);
  const directoryOrigin =
    !!logOrigin &&
    new URL(logOrigin, "https://dashboard.invalid").pathname === "/clans";
  const [directoryOriginTags, setDirectoryOriginTags] = useState<
    string[] | null
  >(() => {
    const stored = window.history.state?.wuClanDirectory;
    if (!directoryOrigin || !stored || !Array.isArray(stored.tags)) return null;
    const originPath = clanDirectoryPath(
      parseClanDirectoryState(
        new URL(logOrigin!, "https://dashboard.invalid").search,
      ),
    );
    return stored.url === originPath &&
      stored.tags.every((tag: unknown) => typeof tag === "string")
      ? stored.tags
      : null;
  });
  const originListState =
    logOrigin && !directoryOrigin
      ? parseClanLogsState(
          new URL(logOrigin, "https://dashboard.invalid").search,
        )
      : undefined;
  const listScroll = useRef<number | null>(
    initialRoute?.tab === "logs" &&
      window.history.state?.wuClanLogs?.url ===
        clanLogsPath(initialRoute.list || parseClanLogsState(location.search))
      ? window.history.state.wuClanLogs.scroll
      : initialRoute?.tab === "clans" &&
          !initialRoute.tag &&
          window.history.state?.wuClanDirectory?.url ===
            clanDirectoryPath(
              initialRoute.directory ||
                parseClanDirectoryState(location.search),
            )
        ? window.history.state.wuClanDirectory.scroll
        : null,
  );
  function onNavigate(route: ClanRoute, replace?: boolean) {
    const next = route.tag && logOrigin ? { ...route, from: logOrigin } : route;
    if (replace === undefined) navigate?.(next);
    else navigate?.(next, replace);
  }
  const restoreListScroll = useCallback(() => {
    if (listScroll.current === null) return;
    const top = listScroll.current;
    listScroll.current = null;
    requestAnimationFrame(() =>
      requestAnimationFrame(() =>
        window.scrollTo({ top, behavior: "instant" }),
      ),
    );
  }, [view]);
  function changeListState(next: ClanLogsListState) {
    setListState(next);
    onNavigate({ tab: "logs", list: next }, true);
  }
  const feedEditor = useRef<ReminderEditor | null>(null);
  const [feedChanges, setFeedChanges] = useState(0);
  const [feedDirty, setFeedDirty] = useState(false);
  const [feedBusy, setFeedBusy] = useState(false);
  const receiveFeedEditor = useCallback((editor: ReminderEditor | null) => {
    feedEditor.current = editor;
    setFeedChanges(editor?.changes || 0);
  }, []);
  const feedChanged = useCallback((value: boolean) => {
    ++editGeneration.current;
    setFeedDirty(value);
  }, []);
  const feedActivityChanged = useCallback((value: boolean) => {
    ++editGeneration.current;
    setFeedBusy(value);
  }, []);
  const strikeNoticeEditor = useRef<ReminderEditor | null>(null);
  const [strikeNoticeChanges, setStrikeNoticeChanges] = useState(0);
  const [strikeNoticeDirty, setStrikeNoticeDirty] = useState(false);
  const [strikeNoticeBusy, setStrikeNoticeBusy] = useState(false);
  const receiveStrikeNoticeEditor = useCallback(
    (editor: ReminderEditor | null) => {
      strikeNoticeEditor.current = editor;
      setStrikeNoticeChanges(editor?.changes || 0);
    },
    [],
  );
  const strikeNoticeChanged = useCallback((value: boolean) => {
    ++editGeneration.current;
    setStrikeNoticeDirty(value);
  }, []);
  const strikeNoticeActivityChanged = useCallback((value: boolean) => {
    ++editGeneration.current;
    setStrikeNoticeBusy(value);
  }, []);
  const reminderEditor = useRef<ReminderEditor | null>(null);
  const initialClanPending = useRef(initialRoute?.tag);
  const [reminderChanges, setReminderChanges] = useState(0);
  const [reminderSummary, setReminderSummary] = useState("Loading…");

  const [setupTag, setSetupTag] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<{
    text: string;
    heading?: string;
    confirmLabel?: string;
    resolve: (ok: boolean) => void;
  } | null>(null);
  const receiveEditor = useCallback((editor: ReminderEditor | null) => {
    reminderEditor.current = editor;
    setReminderChanges(editor?.changes || 0);
    setReminderSummary(editor?.summary || "Loading…");
  }, []);
  function confirmAction(
    text: string,
    heading?: string,
    confirmLabel?: string,
  ): Promise<boolean> {
    return new Promise((resolve) =>
      setConfirmation((current) => {
        current?.resolve(false);
        return { text, heading, confirmLabel, resolve };
      }),
    );
  }
  const [overviewReturnTag, setOverviewReturnTag] = useState<string | null>(
    null,
  );
  const { channelsReady, choicesError, loadChoices, roles, channels } =
    useClanChoices();
  const editGeneration = useRef(0),
    loadGeneration = useRef(0);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const running = useRef(false);
  const [directoryLoading, setDirectoryLoading] = useState(true);
  const [directoryError, setDirectoryError] = useState("");
  const [reminderBusy, setReminderBusy] = useState(false);
  const reminderActivityChanged = useCallback((value: boolean) => {
    ++editGeneration.current;
    setReminderBusy(value);
  }, []);
  const reminderChanged = useCallback((value: boolean) => {
    ++editGeneration.current;
    setReminderDirty(value);
  }, []);
  const [data, setData] = useState<Directory>({
      clans: [],
      types: [],
      town_halls: [],
    }),
    [saved, setSaved] = useState<Clan | null>(null),
    [draft, setDraft] = useState<Clan | null>(null),
    [section, setSection] = useState<ClanSection>(
      initialRoute?.section || "Setup",
    ),
    [query, setQuery] = useState(
      () =>
        initialRoute?.directory?.query ||
        parseClanDirectoryState(
          directoryOrigin
            ? new URL(logOrigin!, "https://dashboard.invalid").search
            : location.search,
        ).query,
    ),
    [adding, setAdding] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [memberQuery, setMemberQuery] = useState(""),
    [members, setMembers] = useState<Choice[]>([]),
    [memberError, setMemberError] = useState(""),
    [statusUrl, setStatusUrl] = useState("");
  const [clanType, setClanType] = useState(
      () =>
        initialRoute?.directory?.category ||
        parseClanDirectoryState(
          directoryOrigin
            ? new URL(logOrigin!, "https://dashboard.invalid").search
            : location.search,
        ).category,
    ),
    [reminderDirty, setReminderDirty] = useState(false);
  const clanChanges = draft
    ? Object.keys(draft).filter(
        (key) =>
          !["tag", "revision", "name"].includes(key) &&
          draft[key] !== saved?.[key],
      ).length
    : 0;
  const clanDirty = clanChanges > 0;
  const changes =
    clanChanges + reminderChanges + feedChanges + strikeNoticeChanges;
  const dirtyClanSection: ClanSection = [
    "type",
    "th_requirements",
    "profile",
  ].some((key) => draft?.[key] !== saved?.[key])
    ? "Details"
    : ["logo", "banner", "emoji"].some((key) => draft?.[key] !== saved?.[key])
      ? "Artwork"
      : ["leader_id", "leader_role_id", "role_id"].some(
            (key) => draft?.[key] !== saved?.[key],
          )
        ? "Roles"
        : "Channels";
  const activeTab = clanTab(section);
  useEffect(() => {
    if (!draft || clanTabs.includes(section as (typeof clanTabs)[number]))
      return;
    requestAnimationFrame(() =>
      document
        .getElementById("clan-heading-" + clanSectionSlug(section))
        ?.scrollIntoView?.({ block: "start" }),
    );
  }, [section, draft?.tag]);
  const dirty = clanDirty || reminderDirty || feedDirty || strikeNoticeDirty;
  const [directoryUpdatedAt, setDirectoryUpdatedAt] = useState<number | null>(
    null,
  );
  const [historyRefreshControl, setHistoryRefreshControl] =
    useState<RefreshControlProps | null>(null);
  const [logsRefreshControl, setLogsRefreshControl] =
    useState<RefreshControlProps | null>(null);
  async function load(refresh = false) {
    const edit = editGeneration.current,
      turn = ++loadGeneration.current;
    try {
      const result = await api<Directory>("/manage/clans");
      if (turn !== loadGeneration.current || edit !== editGeneration.current)
        return;
      setData(result);
      if (directoryOrigin) {
        const availableTags = new Set(result.clans.map((clan) => clan.tag));
        const tags =
          directoryOriginTags === null
            ? filterDirectoryClans(result.clans, query, clanType).map(
                (clan) => clan.tag,
              )
            : directoryOriginTags.filter((tag) => availableTags.has(tag));
        setDirectoryOriginTags(tags);
        const routeTag = clanRoute(location.pathname)?.tag;
        const from = validClanOrigin(
          new URLSearchParams(location.search).get("from"),
        );
        if (
          routeTag === (saved?.tag || initialClanPending.current) &&
          from === logOrigin
        ) {
          window.history.replaceState(
            {
              ...window.history.state,
              wuClanDirectory: {
                url: directoryPath(),
                scroll: clanOriginScroll(logOrigin!),
                tags,
              },
            },
            "",
            location.href,
          );
        }
      }
      setDirectoryUpdatedAt(Date.now());
      setDirectoryError("");
      if (initialClanPending.current) {
        const target = result.clans.find(
          (clan) => clan.tag === initialClanPending.current,
        );
        initialClanPending.current = undefined;
        if (target) {
          setSaved(target);
          setDraft({ ...target });
        } else setError("This clan is no longer in the family directory.");
      }
      if (refresh && saved) {
        const current = result.clans.find((c) => c.tag === saved.tag) || null;
        setSaved(current);
        setDraft(current);
      }
    } catch (e) {
      if (turn === loadGeneration.current)
        setDirectoryError(
          e instanceof Error ? e.message : "Could not load clans.",
        );
    } finally {
      if (turn === loadGeneration.current) setDirectoryLoading(false);
    }
  }

  useEffect(() => {
    void load();
    void loadChoices();
    return () => {
      ++loadGeneration.current;
    };
  }, []);
  useEffect(() => {
    onDirty(dirty || busy || reminderBusy || feedBusy || strikeNoticeBusy);
    const guard = (e: BeforeUnloadEvent) => {
      if (dirty || busy || reminderBusy || feedBusy || strikeNoticeBusy) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", guard);
    return () => {
      onDirty(false);
      window.removeEventListener("beforeunload", guard);
    };
  }, [dirty, busy, reminderBusy, feedBusy, strikeNoticeBusy, onDirty]);
  useEffect(() => {
    if (
      view !== "clans" ||
      dirty ||
      busy ||
      reminderBusy ||
      feedBusy ||
      strikeNoticeBusy ||
      statusUrl
    )
      return;
    const timer = setInterval(() => {
      if (!document.hidden) void load(true);
    }, 30000);
    return () => clearInterval(timer);
  }, [
    view,
    dirty,
    busy,
    reminderBusy,
    feedBusy,
    strikeNoticeBusy,
    statusUrl,
    saved?.tag,
  ]);
  useEffect(() => {
    if (!draft || activeTab !== "Discord") return;
    let active = true;
    const timer = setTimeout(() => {
      api<{ members: Choice[] }>(
        "/manage/clan-members?q=" +
          encodeURIComponent(memberQuery) +
          "&selected=" +
          encodeURIComponent(draft.leader_id || ""),
      )
        .then((r) => {
          if (active) {
            setMembers(r.members);
            setMemberError("");
          }
        })
        .catch((e) => {
          if (active) setMemberError(e.message);
        });
    }, 250);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [memberQuery, activeTab, draft?.tag, draft?.leader_id]);
  useEffect(() => {
    if (!statusUrl) return;
    let active = true;
    const timer = setInterval(() => {
      api<{ status: string; message: string }>(statusUrl)
        .then((result) => {
          if (!active) return;
          if (["done", "failed", "uncertain"].includes(result.status)) {
            setStatusUrl("");
            setNotice(result.message);
            void load(true);
          }
        })
        .catch((e) => {
          if (active) {
            setError(e.message);
            setStatusUrl("");
          }
        });
    }, 2000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [statusUrl]);
  function directoryPath() {
    return clanDirectoryPath({ query, category: clanType });
  }
  function directoryOriginUrl() {
    const url = new URL(directoryPath(), "https://dashboard.invalid");
    url.searchParams.set(
      "scroll",
      String(Math.max(0, Math.round(window.scrollY))),
    );
    return url.pathname + url.search;
  }
  function changeDirectoryFilters(nextQuery: string, nextType: string) {
    setQuery(nextQuery);
    setClanType(nextType);
    onNavigate(
      { tab: "clans", directory: { query: nextQuery, category: nextType } },
      true,
    );
  }
  async function select(row: Clan | null) {
    if (disabled) return;
    if (!row && logOrigin) {
      await returnToLogs();
      return;
    }
    if (dirty && !(await confirmAction("Discard unsaved clan changes?")))
      return;
    if (row) {
      const scroll = Math.max(0, Math.round(window.scrollY));
      const tags = filterDirectoryClans(data.clans, query, clanType).map(
        (clan) => clan.tag,
      );
      window.history.replaceState(
        {
          ...window.history.state,
          wuClanDirectory: { url: directoryPath(), scroll, tags },
        },
        "",
        location.href,
      );
      setDirectoryOriginTags(tags);
      openReminderClan(row, "Details", directoryOriginUrl());
      return;
    }
    ++editGeneration.current;
    setSaved(null);
    setDraft(null);
    setView("clans");
    setLogOrigin(undefined);
    setOriginClans([]);
    setDirectoryOriginTags(null);
    setReminderDirty(false);
    setFeedDirty(false);
    setStrikeNoticeDirty(false);
    setSetupTag(null);
    setNotice("");
    setError("");
    navigate?.({ tab: "clans", directory: { query, category: clanType } });
  }
  function change(key: string, value: string) {
    ++editGeneration.current;
    setDraft((current) => (current ? { ...current, [key]: value } : null));
  }
  async function run(action: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    ++editGeneration.current;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update clan.");
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  async function save() {
    if (!draft || !saved || disabled) return;
    if (
      draft.type === AWAITING_CLAN_TYPE &&
      saved.type !== AWAITING_CLAN_TYPE
    ) {
      if (
        !(await confirmAction(
          "This clan is hidden from lists, auto-place, reminders and posts. Its history stays.",
          "Move to Awaiting?",
          "Move to Awaiting",
        ))
      )
        return;
    } else if (
      saved.type !== AWAITING_CLAN_TYPE &&
      draft.type !== saved.type &&
      (draft.type === "FWA" ||
        saved.type === "FWA" ||
        clanCategory(draft.type) === "CWL" ||
        clanCategory(saved.type) === "CWL")
    ) {
      const effects =
        saved.type === "FWA"
          ? "removes this clan from Clan weights and FWA strike rules"
          : draft.type === "FWA"
            ? "adds this clan to Clan weights and FWA strike rules; its members can only sign up for Lazy CWL"
            : "changes its CWL hosting classification; existing assignments are kept";
      if (
        !(await confirmAction(
          `Changing ${saved.type || "Not set"} → ${draft.type || "Not set"} ${effects}. Save this change?`,
        ))
      )
        return;
    }
    await run(async () => {
      const errors: string[] = [];
      if (clanDirty) {
        const values = Object.fromEntries(
          Object.entries(draft).filter(
            ([key, value]) =>
              !["tag", "revision", "name"].includes(key) &&
              value !== saved[key],
          ),
        );
        try {
          const result = await api<Clan>(path(saved.tag), "PATCH", {
            revision: saved.revision,
            values,
          });
          setSaved(result);
          setDraft(result);
          setData((current) => ({
            ...current,
            clans: current.clans.map((clan) =>
              clan.tag === result.tag ? result : clan,
            ),
          }));
        } catch (error) {
          errors.push(
            `Clan details: ${error instanceof Error ? error.message : "Could not save."} Refresh that section to resolve a conflict.`,
          );
        }
      }
      if (reminderDirty && !(await reminderEditor.current?.save()))
        errors.push(
          "War reminders changed or could not be saved. Refresh that section; other edits are kept.",
        );
      if (feedDirty && !(await feedEditor.current?.save()))
        errors.push(
          "War feed changed or could not be saved. Refresh that section; other edits are kept.",
        );
      if (strikeNoticeDirty && !(await strikeNoticeEditor.current?.save()))
        errors.push(
          "Strike notices changed or could not be saved. Refresh that section; other edits are kept.",
        );
      if (errors.length) setError(errors.join(" "));
      else setNotice("Clan settings saved.");
    });
  }
  function discard() {
    setDraft(saved);
    reminderEditor.current?.discard();
    feedEditor.current?.discard();
    strikeNoticeEditor.current?.discard();
    setError("");
    setNotice("");
  }
  async function action(kind: "emoji" | "thread") {
    if (
      !saved ||
      !(await confirmAction(
        kind === "emoji"
          ? "Create a clan emoji from the saved logo?"
          : "Find or create the clan thread?",
      ))
    )
      return;
    await run(async () => {
      const result = await api<{ status_url: string }>(
        path(saved.tag) + "/actions/" + kind,
        "POST",
        { revision: saved.revision, request_id: crypto.randomUUID() },
      );
      setStatusUrl(result.status_url);
      setNotice("Waiting for Discord…");
    });
  }
  async function upload(slot: string, file?: File) {
    if (!saved || !draft) return;
    if (
      file &&
      (!["image/png", "image/jpeg", "image/gif", "image/webp"].includes(
        file.type,
      ) ||
        file.size > 10 * 1024 * 1024)
    ) {
      setError("Select PNG, JPG, GIF or WEBP up to 10 MB.");
      return;
    }
    await run(async () => {
      const endpoint =
        path(saved.tag) +
        "/images/" +
        slot +
        "?revision=" +
        encodeURIComponent(saved.revision);
      const result = file
        ? await apiUpload<{ url: string }>(endpoint, file)
        : await api<{ url: string }>(endpoint, "POST", { url: draft[slot] });
      change(slot, result.url);
      setNotice("Image uploaded. Save changes to use it.");
    });
  }
  const disabled =
    busy || reminderBusy || feedBusy || strikeNoticeBusy || !!statusUrl;
  useEffect(() => {
    onWorking?.(disabled);
    return () => onWorking?.(false);
  }, [disabled, onWorking]);

  async function changeView(next: typeof view) {
    if (disabled) return;
    if (
      (next === "logs" && logOrigin && !directoryOrigin) ||
      (next === "clans" && directoryOrigin)
    ) {
      await returnToLogs();
      return;
    }
    if (next === "clans" && draft) {
      await select(null);
      return;
    }
    if (next === view) return;
    if (dirty && !(await confirmAction("Discard unsaved clan changes?")))
      return;
    if (dirty) setDraft(saved);
    setLogOrigin(undefined);
    setOriginClans([]);
    setDirectoryOriginTags(null);
    ++editGeneration.current;
    setReminderDirty(false);
    setFeedDirty(false);
    setStrikeNoticeDirty(false);
    if (navigate) onNavigate({ tab: next }, true);
    else replacePageParam("clan-management", "tab", next);
    setView(next);
    setAdding(false);
  }
  function openReminderClan(
    clan: Clan,
    target: ClanSection = "War reminders",
    origin?: string,
  ) {
    ++editGeneration.current;
    setOverviewReturnTag(clan.tag);
    const editable =
      target === "Channels"
        ? data?.clans.find((item) => item.tag === clan.tag) || null
        : clan;
    if (!editable) initialClanPending.current = clan.tag;
    setSaved(editable);
    setDraft(editable ? { ...editable } : null);
    setReminderDirty(false);
    setFeedDirty(false);
    setStrikeNoticeDirty(false);
    const from = origin || logOrigin;
    const route: ClanRoute = {
      tab: "clans",
      tag: clan.tag,
      section: target,
      ...(from ? { from } : {}),
    };
    navigate?.(route);
    if (origin) setLogOrigin(origin);
    setSection(target);

    setView("clans");
    setAdding(false);
    setError("");
    setNotice("");
    requestAnimationFrame(() => headingRef.current?.focus());
    void load();
  }
  function originForList() {
    const origin = new URL(
      clanLogsPath(listState),
      "https://dashboard.invalid",
    );
    origin.searchParams.set(
      "scroll",
      String(Math.max(0, Math.round(window.scrollY))),
    );
    return origin.pathname + origin.search;
  }
  function logEditorHref(clan: Clan, target: ClanSection) {
    return clanPath({
      tab: "clans",
      tag: clan.tag,
      section: target,
      from: originForList(),
    });
  }
  function openLog(clan: Clan, target: ClanSection, visibleTags: string[]) {
    const url = clanLogsPath(listState);
    const scroll = Math.max(0, Math.round(window.scrollY));
    window.history.replaceState(
      {
        ...window.history.state,
        wuClanLogs: { url, scroll, tags: visibleTags },
      },
      "",
      location.href,
    );
    openReminderClan(clan, target, originForList());
  }
  async function returnToLogs() {
    if (!logOrigin || disabled) return;
    if (dirty && !(await confirmAction("Discard unsaved clan changes?")))
      return;
    ++editGeneration.current;
    setSaved(null);
    setDraft(null);
    setReminderDirty(false);
    setFeedDirty(false);
    setStrikeNoticeDirty(false);
    setAdding(false);
    listScroll.current = clanOriginScroll(logOrigin);
    if (directoryOrigin) {
      const directory = parseClanDirectoryState(
        new URL(logOrigin, "https://dashboard.invalid").search,
      );
      setQuery(directory.query);
      setClanType(directory.category);
      setView("clans");
      navigate?.({ tab: "clans", directory }, false);
    } else {
      setView("logs");
      setListState(originListState!);
      navigate?.({ tab: "logs", list: originListState }, false);
    }
    setListVisit((value) => value + 1);
    setLogOrigin(undefined);
    setDirectoryOriginTags(null);
    void load();
  }
  const directoryClansByTag = new Map(
    data.clans.map((clan) => [clan.tag, clan]),
  );
  const navigationClans = directoryOrigin
    ? (directoryOriginTags || []).flatMap((tag) => {
        const clan = directoryClansByTag.get(tag);
        return clan ? [clan] : [];
      })
    : originClans;
  async function stepLog(offset: number) {
    if (!saved || !logOrigin || disabled) return;
    const index = navigationClans.findIndex((clan) => clan.tag === saved.tag);
    const next = index < 0 ? undefined : navigationClans[index + offset];
    if (!next) return;
    if (dirty && !(await confirmAction("Discard unsaved clan changes?")))
      return;
    openReminderClan(next, section);
  }
  const originIndex = navigationClans.findIndex(
    (clan) => clan.tag === saved?.tag,
  );
  return (
    <section className="clan-management page-wide">
      <CwlPageHeader
        help={
          <HelpButton title="About Family clans">
            <p>
              <strong>Clans</strong> Select a clan to review its saved settings.
            </p>
            <p>
              <strong>Features</strong> Review reminders, feeds and alerts for
              the clan.
            </p>
            <p>
              <strong>Save</strong> Review your edits, then save the clan.
            </p>
          </HelpButton>
        }
        title={<h1>Family clans</h1>}
        description="Set up each clan, its war reminders and live war feed."
      >
        {view === "logs" ? (
          logsRefreshControl && <RefreshControl {...logsRefreshControl} />
        ) : view === "history" ? (
          historyRefreshControl && <RefreshControl {...historyRefreshControl} />
        ) : view === "clans" ? (
          <RefreshControl
            updatedAt={directoryUpdatedAt}
            busy={directoryLoading}
            disabled={disabled}
            onRefresh={async () => {
              if (!saved) return load();
              if (
                !clanDirty ||
                (await confirmAction(
                  "Discard clan details and load current settings? Other section edits stay.",
                ))
              )
                return run(() => load(true));
            }}
            showRefresh={!directoryError}
          />
        ) : null}
      </CwlPageHeader>
      <SectionTabs
        id="family-clan-views"
        className="clan-tabs section-tabs--flow"
        label="Clan management views"
        items={[
          { id: "clans", label: "Clans" },
          { id: "logs", label: "Clan logs" },
          { id: "history", label: "History" },
        ]}
        value={view}
        disabled={disabled}
        onChange={(key) => void changeView(key)}
      />
      <SectionTabPanel id="family-clan-views" value={view}>
        {(view === "logs" || (!!logOrigin && !directoryOrigin)) && (
          <div hidden={view !== "logs"}>
            <ClanLogsOverview
              key={listVisit + ":" + (logOrigin || "list")}
              active
              clans={data.clans}
              channels={channels}
              channelsReady={channelsReady && !choicesError}
              choicesError={choicesError}
              onRetryChoices={() => void loadChoices()}
              onRefreshControl={setLogsRefreshControl}
              canViewWarPlans={canViewWarPlans}
              onOpenFwaPointsSettings={onOpenFwaPointsSettings}
              returnTag={overviewReturnTag}
              onAdd={() => {
                setView("clans");
                setAdding(true);
                onNavigate({ tab: "clans" });
              }}
              listState={logOrigin ? originListState : listState}
              onListStateChange={changeListState}
              onOpenLog={openLog}
              editorHref={logEditorHref}
              onVisibleClans={setOriginClans}
              onLoaded={restoreListScroll}
            />
          </div>
        )}
        {view === "overview" ||
        view === "feed" ||
        view === "upgrades" ||
        view === "logs" ? null : view === "history" ? (
          <ClanHistory
            onRestored={() => void load()}
            onRefreshControl={setHistoryRefreshControl}
          />
        ) : (
          <>
            <LoadError message={error} />
            <LoadError
              message={
                directoryError &&
                (draft || logOrigin || initialClanPending.current)
                  ? directoryError
                  : ""
              }
              disabled={disabled || directoryLoading}
              onRetry={() => {
                setDirectoryLoading(true);
                void load();
              }}
            />
            {!draft && initialClanPending.current && directoryLoading && (
              <p role="status">Loading clan…</p>
            )}
            {!draft && logOrigin && !directoryLoading && (
              <Button disabled={disabled} onClick={() => void returnToLogs()}>
                <ArrowLeft size={16} aria-hidden="true" />{" "}
                {directoryOrigin ? "All clans" : clanLogsOriginLabel(logOrigin)}
              </Button>
            )}
            <LoadError
              message={
                choicesError && !directoryError
                  ? `Roles and channels could not be loaded: ${choicesError}`
                  : ""
              }
              disabled={disabled}
              onRetry={() => void loadChoices()}
            />
            {notice && (
              <p className="notice" role="status">
                {notice}
              </p>
            )}
            {adding && (
              <AddClan
                disabled={disabled}
                onCancel={() => setAdding(false)}
                onBusy={setBusy}
                beforeAdd={async () =>
                  !dirty ||
                  (await confirmAction("Discard unsaved clan changes?"))
                }
                onOpen={(clan, warning) => {
                  void (async () => {
                    ++editGeneration.current;
                    setSetupTag(clan.tag);
                    setSaved(clan);
                    setDraft({ ...clan });
                    setReminderDirty(false);
                    setFeedDirty(false);
                    setStrikeNoticeDirty(false);
                    setAdding(false);
                    setSection("Setup");

                    setNotice(
                      warning || "Review the setup checklist for this clan.",
                    );
                    onNavigate?.({
                      tab: "clans",
                      tag: clan.tag,
                      section: "Details",
                    });
                    void load();
                    requestAnimationFrame(() => headingRef.current?.focus());
                  })();
                }}
              />
            )}
            <div className={`clan-layout ${draft ? "clan-detail-open" : ""}`}>
              {!draft && !logOrigin && !initialClanPending.current && (
                <ClanDirectory
                  onAdd={() => setAdding(true)}
                  clans={data.clans}
                  query={query}
                  onQuery={(value) => changeDirectoryFilters(value, clanType)}
                  clanType={clanType}
                  onType={(value) => changeDirectoryFilters(query, value)}
                  disabled={disabled}
                  loading={directoryLoading}
                  error={directoryError}
                  onRetry={() => {
                    setDirectoryLoading(true);
                    void load();
                    if (choicesError) void loadChoices();
                  }}
                  onSelect={select}
                  editorHref={(clan) =>
                    clanPath({
                      tab: "clans",
                      tag: clan.tag,
                      section: "Details",
                      from: directoryOriginUrl(),
                    })
                  }
                  canViewWarPlans={canViewWarPlans}
                  onLoaded={restoreListScroll}
                  onClear={() => changeDirectoryFilters("", "")}
                  returnTag={overviewReturnTag}
                />
              )}
              {draft ? (
                <section className="card clan-editor">
                  {logOrigin ? (
                    <nav aria-label="Clan log navigation" className="clan-tabs">
                      <Button
                        disabled={disabled}
                        onClick={() => void returnToLogs()}
                      >
                        <ArrowLeft size={16} aria-hidden="true" />{" "}
                        {directoryOrigin
                          ? "All clans"
                          : clanLogsOriginLabel(logOrigin)}
                      </Button>
                      <Button
                        disabled={disabled || originIndex <= 0}
                        onClick={() => void stepLog(-1)}
                      >
                        <ChevronLeft size={16} aria-hidden="true" /> Previous
                      </Button>
                      <Button
                        disabled={
                          disabled ||
                          originIndex < 0 ||
                          originIndex >= navigationClans.length - 1
                        }
                        onClick={() => void stepLog(1)}
                      >
                        Next <ChevronRight size={16} aria-hidden="true" />
                      </Button>
                    </nav>
                  ) : (
                    <Button
                      className="clan-all-link"
                      disabled={disabled}
                      onClick={() => void select(null)}
                    >
                      <ArrowLeft size={16} aria-hidden="true" /> All clans
                    </Button>
                  )}
                  {setupTag === draft.tag && (
                    <nav
                      aria-label="Clan setup checklist"
                      className="clan-tabs"
                    >
                      {(
                        [
                          ["Clan type", "Details", !!draft.type],
                          ["Leader role", "Roles", !!draft.leader_role_id],
                          ["Channels", "Channels", !!draft.chat_channel_id],
                          [
                            "War reminders",
                            "War reminders",
                            reminderSummary.startsWith("On"),
                          ],
                        ] as const
                      ).map(([label, target, complete]) => (
                        <Button
                          key={label}
                          disabled={disabled}
                          onClick={() => {
                            setSection(target);

                            onNavigate?.({
                              tab: "clans",
                              tag: draft.tag,
                              section: target,
                            });
                          }}
                        >
                          {complete ? (
                            <Check size={16} aria-hidden="true" />
                          ) : (
                            <X size={16} aria-hidden="true" />
                          )}
                          {label} <small>{complete ? "Done" : "To do"}</small>
                        </Button>
                      ))}
                    </nav>
                  )}
                  <CwlPageHeader
                    help={
                      <HelpButton title="About this clan">
                        <p>
                          <strong>Clans</strong> Select a clan to review its
                          saved settings.
                        </p>
                        <p>
                          <strong>Features</strong> Review reminders, feeds and
                          alerts for the clan.
                        </p>
                        <p>
                          <strong>Save</strong> Review your edits, then save the
                          clan.
                        </p>
                      </HelpButton>
                    }
                    title={
                      <h2 ref={headingRef} tabIndex={-1}>
                        {draft.name}
                      </h2>
                    }
                    description={draft.tag}
                  ></CwlPageHeader>
                  <ClanSettingsNavigation
                    sections={clanTabs}
                    value={activeTab}
                    disabled={disabled}
                    onChange={(next) => {
                      onNavigate?.({
                        tab: "clans",
                        tag: draft.tag,
                        section: next,
                      });
                      setSection(next);
                    }}
                  />
                  {clanTabs.map((tab, index) => (
                    <div
                      key={tab}
                      hidden={activeTab !== tab}
                      id={`clan-panel-${index}`}
                      role="tabpanel"
                      aria-labelledby={`clan-section-${index}`}
                      className="clan-tab-panel"
                    >
                      {clanTabSections[tab].map((item) => (
                        <section
                          key={item}
                          className="clan-section-card"
                          id={item === "Logs" ? "clan-heading-logs" : undefined}
                          aria-labelledby={
                            item === "Logs"
                              ? undefined
                              : "clan-heading-" + clanSectionSlug(item)
                          }
                        >
                          {item !== "Logs" && (
                            <h3 id={"clan-heading-" + clanSectionSlug(item)}>
                              {item}
                            </h3>
                          )}
                          {item === "TH upgrades" ? (
                            <ThUpgradeHistoryEditor
                              key={draft.tag}
                              clan={draft}
                              active={activeTab === "Alerts"}
                            />
                          ) : item === "Logs" ? (
                            <ClanLogs
                              active={activeTab === "Logs"}
                              clans={data.clans}
                              clanTag={draft.tag}
                              channels={channels}
                              channelsReady={channelsReady && !choicesError}
                              canViewWarPlans={canViewWarPlans}
                              onOpenFwaPointsSettings={onOpenFwaPointsSettings}
                              onNavigate={(route) => {
                                if (route.section) {
                                  setSection(route.section);

                                  onNavigate?.(route);
                                }
                              }}
                            />
                          ) : item === "War reminders" ? (
                            <WarReminders
                              paused={saved?.type === AWAITING_CLAN_TYPE}
                              embedded
                              active={activeTab === "Alerts"}
                              key={draft.tag}
                              tag={draft.tag}
                              channels={channels}
                              onDirty={reminderChanged}
                              onBusy={reminderActivityChanged}
                              onEditor={receiveEditor}
                              disabled={busy}
                            />
                          ) : item === "War feed" ? (
                            <WarFeed
                              embedded
                              paused={saved?.type === AWAITING_CLAN_TYPE}
                              key={draft.tag}
                              tag={draft.tag}
                              channels={channels}
                              active={activeTab === "Alerts"}
                              disabled={busy}
                              onDirty={feedChanged}
                              onBusy={feedActivityChanged}
                              onEditor={receiveFeedEditor}
                            />
                          ) : item === "Strike notices" ? (
                            <StrikeNotices
                              embedded
                              paused={saved?.type === AWAITING_CLAN_TYPE}
                              key={draft.tag}
                              tag={draft.tag}
                              channels={channels}
                              active={activeTab === "Alerts"}
                              disabled={busy}
                              onDirty={strikeNoticeChanged}
                              onBusy={strikeNoticeActivityChanged}
                              onEditor={receiveStrikeNoticeEditor}
                            />
                          ) : (
                            <>
                              {item === "Details" &&
                                saved?.type.toUpperCase() === "FWA" && (
                                  <HomeRosterCard
                                    key={saved.tag}
                                    clanTag={saved.tag}
                                    seasons={seasons}
                                    currentSeasonId={currentSeasonId}
                                    active={activeTab === "Setup"}
                                  />
                                )}
                              <ClanFields
                                section={item}
                                draft={draft}
                                saved={saved}
                                disabled={disabled}
                                dirty={clanDirty}
                                data={data}
                                channels={channels}
                                roles={roles}
                                memberQuery={memberQuery}
                                setMemberQuery={setMemberQuery}
                                members={members}
                                memberError={memberError}
                                change={change}
                                action={action}
                                upload={upload}
                              />
                            </>
                          )}
                        </section>
                      ))}
                      {tab === "Setup" && activeTab === "Setup" && (
                        <>
                          <UsageLinks
                            tag={draft.tag}
                            revision={saved?.revision || ""}
                          />
                          <section
                            className="clan-danger-zone"
                            aria-label="Remove clan"
                          >
                            <h3>Remove clan</h3>
                            <p>
                              Remove this family clan. You can restore its
                              settings from History.
                            </p>
                            <Button
                              variant="danger"
                              className="danger-link"
                              disabled={disabled}
                              onClick={async () => {
                                if (
                                  !saved ||
                                  !(await confirmAction(
                                    `Remove ${saved.name}? You can restore it from History.`,
                                  ))
                                )
                                  return;
                                void run(async () => {
                                  await api(path(saved.tag), "DELETE", {
                                    revision: saved.revision,
                                    confirm_tag: saved.tag,
                                  });
                                  setSaved(null);
                                  setDraft(null);
                                  setReminderDirty(false);
                                  setFeedDirty(false);
                                  setStrikeNoticeDirty(false);
                                  onNavigate?.({ tab: "clans" });
                                  await load();
                                  setNotice(
                                    "Clan removed from the family directory.",
                                  );
                                });
                              }}
                            >
                              Remove clan
                            </Button>
                          </section>
                        </>
                      )}
                    </div>
                  ))}
                  {activeTab === "Logs" && dirty && (
                    <div className="clan-actions" role="status">
                      <span>Unsaved changes in this clan’s editor.</span>
                      <Button
                        onClick={() => {
                          const target = reminderDirty
                            ? "War reminders"
                            : feedDirty
                              ? "War feed"
                              : strikeNoticeDirty
                                ? "Strike notices"
                                : dirtyClanSection;
                          setSection(target);
                          onNavigate?.({
                            tab: "clans",
                            tag: draft.tag,
                            section: target,
                          });
                        }}
                      >
                        Return to unsaved changes
                      </Button>
                    </div>
                  )}
                  {activeTab !== "Logs" && (
                    <>
                      {dirty && (
                        <div
                          className="clan-actions"
                          aria-label="Unsaved clan changes"
                        >
                          <span role="status">
                            {changes} {changes === 1 ? "change" : "changes"}
                          </span>
                          <Button
                            disabled={disabled}
                            onClick={async () => {
                              if (
                                await confirmAction(
                                  "Discard unsaved clan changes?",
                                )
                              )
                                discard();
                            }}
                          >
                            Discard
                          </Button>
                          <Button
                            variant="primary"
                            disabled={disabled}
                            onClick={() => void save()}
                          >
                            Save
                          </Button>
                        </div>
                      )}
                    </>
                  )}
                </section>
              ) : null}
            </div>
          </>
        )}
      </SectionTabPanel>
      {confirmation && (
        <ConfirmDialog
          text={confirmation.text}
          heading={confirmation.heading}
          confirmLabel={confirmation.confirmLabel}
          onCancel={() => {
            confirmation.resolve(false);
            setConfirmation(null);
          }}
          onConfirm={() => {
            confirmation.resolve(true);
            setConfirmation(null);
          }}
        />
      )}
    </section>
  );
}
