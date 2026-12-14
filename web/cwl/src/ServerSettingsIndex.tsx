import ListToolbar from "./rosterUi/ListToolbar";
import { countLabel } from "./countLabel";
import { searchInputProps } from "./inputProps";
import type { ManagementSection } from "./serverManagement";
import { filterSections } from "./serverManagement";
import "./ServerSettingsIndex.css";

type Props = {
  sections: ManagementSection[];
  query: string;
  onQuery: (value: string) => void;
  onOpen: (section: ManagementSection, trigger: HTMLButtonElement) => void;
};

export function settingsCategory(section: ManagementSection) {
  if (section.id === "band_monitor") return "Connections";
  if (section.id === "fwa_sync" || section.id === "fwa_points")
    return "Monitoring & reminders";
  if (
    section.id === "fwa_bases" ||
    section.id === "fwa_weight" ||
    section.id === "fwa_blacklist"
  )
    return "Clan resources";
  if (section.id.startsWith("war--") || section.id === "fwa_war_messages")
    return "War messages";
  return section.group;
}

export default function ServerSettingsIndex({
  sections,
  query,
  onQuery,
  onOpen,
}: Props) {
  const visible = filterSections(sections, query);
  const categories = [...new Set(visible.map(settingsCategory))];
  return (
    <div className="server-settings-index">
      <ListToolbar
        search={
          <div className="roster-ui roster-ui-input">
            <div className="roster-ui-input-control">
              <input
                aria-label="Find a setting"
                {...searchInputProps}
                type="search"
                value={query}
                placeholder="Search tools and settings"
                onChange={(event) => onQuery(event.target.value)}
              />
            </div>
          </div>
        }
      />
      {categories.map((category) => {
        const items = visible.filter(
          (item) => settingsCategory(item) === category,
        );
        const list = (
          <div className="server-settings-list">
            {items.map((item) => (
              <button
                key={item.id}
                onClick={(event) => onOpen(item, event.currentTarget)}
              >
                <span>
                  <strong>{item.label}</strong>
                  <small>{item.description}</small>
                </span>
                <span aria-hidden="true">→</span>
              </button>
            ))}
          </div>
        );
        return (
          <section key={category}>
            {items.length > 4 ? (
              <details
                key={query ? "search" : "browse"}
                open={query ? true : undefined}
              >
                <summary>
                  <strong>{category}</strong>
                  <span>{countLabel(items.length, "setting")}</span>
                </summary>
                {list}
              </details>
            ) : (
              <>
                <h2>{category}</h2>
                {list}
              </>
            )}
          </section>
        );
      })}
      {!visible.length && (
        <div className="empty">
          <p>
            {query
              ? "No settings match this search."
              : "No settings are available for your access."}
          </p>
          {query && <button onClick={() => onQuery("")}>Clear search</button>}
        </div>
      )}
    </div>
  );
}
