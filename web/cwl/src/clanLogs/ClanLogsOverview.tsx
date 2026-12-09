import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import SectionTabs from "../SectionTabs";
import DashboardLink from "../DashboardLink";
import ClanFeatureOverview, {
  type OverviewListState,
  type OverviewProps,
} from "../clanManagement/ClanFeatureOverview";
import type { OverviewFilter } from "../clanManagement/reminderOverview";
import type { ClanSection } from "../clanManagement/routes";
import type { Clan } from "../clanManagement/types";
import {
  availableLogTypes,
  logOverviewFeature,
  logTypes,
  type LogType,
} from "./logTypes";

export type ClanLogsListState = OverviewListState & { type: string };
const statuses: OverviewFilter[] = [
  "all",
  "enabled",
  "off",
  "not_set_up",
  "attention",
];
export function readClanLogsListState(search: string): ClanLogsListState {
  const params = new URLSearchParams(search);
  const status = params.get("status") || params.get("reminder-status");
  return {
    type: params.get("type") || "war-reminders",
    status: statuses.includes(status as OverviewFilter)
      ? (status as OverviewFilter)
      : "all",
    query: params.get("q") || "",
    category: params.get("category") || "",
  };
}
export type ClanLogsOverviewProps = Omit<
  OverviewProps,
  "onOpen" | "listState" | "onListStateChange" | "editorHref"
> & {
  clans: Clan[];
  canViewWarPlans?: boolean;
  onOpenFwaPointsSettings?: () => void;
  registry?: readonly LogType[];
  listState?: ClanLogsListState;
  onListStateChange?: (state: ClanLogsListState) => void;
  editorHref?: (
    clan: Clan,
    section: ClanSection,
    visibleTags: string[],
  ) => string;
  onOpenLog: (clan: Clan, section: ClanSection, visibleTags: string[]) => void;
};
export default function ClanLogsOverview({
  clans,
  canViewWarPlans = false,
  registry = logTypes,
  listState,
  onListStateChange,
  onOpenLog,
  editorHref,
  onVisibleClans,
  onOpenFwaPointsSettings,
  ...props
}: ClanLogsOverviewProps) {
  const [local, setLocal] = useState(() =>
    readClanLogsListState(location.search),
  );
  const context = useMemo(
    () => ({ clans, canViewWarPlans }),
    [clans, canViewWarPlans],
  );
  const types = availableLogTypes(context, registry);
  const selected = listState || local;
  const type = types.find((item) => item.id === selected.type) || types[0];
  const openFwaSettings = useRef(onOpenFwaPointsSettings);
  openFwaSettings.current = onOpenFwaPointsSettings;
  const visible = useRef<Clan[]>([]);
  const visibleCallback = useRef(onVisibleClans);
  visibleCallback.current = onVisibleClans;
  const recordVisible = useCallback((items: Clan[]) => {
    visible.current = items;
    visibleCallback.current?.(items);
  }, []);
  const feature = useMemo(() => {
    if (!type) return null;
    const feature = logOverviewFeature(type, context);
    if (type.id === "fwa-war-plans")
      feature.renderSummary = (data) =>
        data.familyAutoPost === false ? (
          <p className="overview-last-sent">
            Auto-post is off for all FWA clans ·{" "}
            {openFwaSettings.current ? (
              <DashboardLink
                className="overview-edit-link"
                href="/server/fwa?points=settings"
                onNavigate={() => openFwaSettings.current?.()}
              >
                FWA points settings
              </DashboardLink>
            ) : (
              <a
                className="overview-edit-link"
                href="/server/fwa?points=settings"
              >
                FWA points settings
              </a>
            )}
          </p>
        ) : null;
    return feature;
  }, [type, context, props.active]);
  useEffect(() => {
    if (listState) return;
    const restore = () => setLocal(readClanLogsListState(location.search));
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, [!!listState]);
  function change(next: ClanLogsListState) {
    if (onListStateChange) {
      onListStateChange(next);
      return;
    }
    setLocal(next);
    const params = new URLSearchParams(location.search);
    params.delete("reminder-status");
    params.set("type", next.type);
    for (const [key, value] of [
      ["status", next.status === "all" ? "" : next.status],
      ["q", next.query],
      ["category", next.category],
    ]) {
      if (value) params.set(key, value);
      else params.delete(key);
    }
    history.replaceState(history.state, "", "/clans/logs?" + params.toString());
  }
  if (!type || !feature)
    return <p>No log types are available for your access.</p>;
  return (
    <section aria-label="Family clan logs">
      <SectionTabs
        id="clan-log-type"
        mode="segmented"
        label="Log type"
        className="section-tabs--flow"
        items={types.map((item) => ({
          id: item.id,
          label: item.overview?.label || item.name,
        }))}
        value={type.id}
        onChange={(id) => change({ ...selected, type: id })}
      />
      <ClanFeatureOverview
        {...props}
        key={type.id}
        feature={feature}
        listState={{
          status: selected.status,
          query: selected.query,
          category: selected.category,
        }}
        onListStateChange={(state) => change({ ...state, type: type.id })}
        onVisibleClans={recordVisible}
        editorHref={
          editorHref
            ? (clan, setUp) =>
                editorHref(
                  clan,
                  type.id === "th-upgrades" && setUp === false
                    ? "Channels"
                    : type.overview?.section || "Channels",
                  visible.current.map((item) => item.tag),
                )
            : undefined
        }
        onOpen={(clan, setUp) =>
          onOpenLog(
            clan,
            type.id === "th-upgrades" && setUp === false
              ? "Channels"
              : type.overview?.section || "Channels",
            visible.current.map((item) => item.tag),
          )
        }
      />
    </section>
  );
}
