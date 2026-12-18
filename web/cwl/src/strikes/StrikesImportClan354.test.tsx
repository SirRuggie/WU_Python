// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikesImportPanel from "./StrikesImportPanel";
import type { ImportPreview } from "./types";
const preview: ImportPreview = {
  preview_id: "354",
  wars_scanned: 3,
  complete_wars: 3,
  incomplete_wars: 0,
  entries: [],
  coverage: [
    { clan_name: "Zed", clan_tag: "#ZZ", wars: 0 },
    { clan_name: "Beta", clan_tag: "#BB", wars: 2 },
    { clan_name: "Alpha", clan_tag: "#AA", wars: 1 },
    { clan_name: "Failed", clan_tag: "#FF", wars: 0, error: "Unavailable" },
  ],
  wars: [
    {
      war_key: "#BB:#OPP:old",
      clan_name: "Beta",
      opponent_name: "Old opponent",
      war_end: "2026-12-12",
      war_type: "regular",
      strikes: 2,
      exempt: 0,
      history_only: 3,
      duplicates: 0,
    },
    {
      war_key: "cwl:#AA:#WAR:new",
      clan_name: "Alpha",
      opponent_name: "CWL opponent",
      war_end: "2026-12-14",
      war_type: "cwl",
      strikes: 0,
      exempt: 0,
      history_only: 3,
      duplicates: 0,
    },
    {
      war_key: "#BB:#OPP:new",
      clan_name: "Beta",
      opponent_name: "New opponent",
      war_end: "2026-12-15",
      war_type: "regular",
      strikes: 2,
      exempt: 0,
      history_only: 3,
      duplicates: 0,
    },
  ],
};
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
const check = vi.fn(),
  apply = vi.fn(),
  daysChange = vi.fn();
function Review({
  value = preview,
  initialExcluded = [],
}: {
  value?: ImportPreview;
  initialExcluded?: string[];
}) {
  const [selectedWars, setSelectedWars] = useState<string[]>([]);
  const [excluded, setExcluded] = useState(initialExcluded);
  return (
    <StrikesImportPanel
      open
      onToggle={() => {}}
      busy={false}
      importJob={null}
      preview={value}
      selectedWars={selectedWars}
      setSelectedWars={setSelectedWars}
      excluded={excluded}
      setExcluded={setExcluded}
      days={7}
      previewDays={7}
      onDaysChange={daysChange}
      jobRetryPaused={false}
      discordProfiles={{ members: {}, loading: false, denied: false }}
      onPreview={check}
      onApply={apply}
      onRetryStatus={() => {}}
    />
  );
}
beforeEach(async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  check.mockReset();
  apply.mockReset();
  daysChange.mockReset();
  await act(async () => root.render(<Review />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
const clickText = async (text: string) =>
  act(async () => {
    [...host.querySelectorAll("button")]
      .find((b) => b.textContent === text)!
      .click();
  });
it("groups API war keys, sorts clans and wars, and keeps unavailable distinct from recorded", () => {
  const rows = [...host.querySelectorAll(".strikes-import-clans > *")];
  expect(
    rows.map(
      (row) =>
        row.querySelector(".strikes-import-clan-name")?.textContent ||
        row.querySelector("strong")?.textContent,
    ),
  ).toEqual(["Alpha", "Beta", "Failed", "Zed"]);
  expect(
    [
      ...host.querySelectorAll<HTMLDetailsElement>(".strikes-import-clan"),
    ].every((row) => !row.open),
  ).toBe(true);
  expect(
    rows[1].querySelector(".strikes-import-war-select")?.textContent,
  ).toContain("New opponent");
  expect(rows[0].textContent).toContain("CWL");
  expect(rows[0].textContent).toContain("Records only · no strikes");
  expect(rows[2].textContent).toContain("Unavailable");
  expect(rows[2].textContent).not.toContain("All recorded");
  expect(rows[3].tagName).toBe("DIV");
  expect(rows[3].textContent).toContain("All recorded");
  expect(host.querySelector(".strikes-import-apply")).toBeNull();
});
it("shows clan selections and exact grouped record totals only after selecting", async () => {
  await act(async () =>
    host
      .querySelector<HTMLInputElement>(".strikes-import-war-select input")!
      .click(),
  );
  expect(host.querySelector(".strikes-import-selected")?.textContent).toBe(
    "1 selected",
  );
  expect(host.querySelector(".strikes-import-apply")?.textContent).toContain(
    "1 war selected · 3 records",
  );
  expect(host.querySelector(".strikes-import-apply button")?.textContent).toBe(
    "Add 3 records",
  );
  expect(apply).not.toHaveBeenCalled();
  const body = host.querySelector(".strikes-import-review-body")!;
  const footer = host.querySelector(".strikes-import-apply")!;
  expect(body.contains(footer)).toBe(false);
  expect(body.nextElementSibling).toBe(footer);
});
it("confirms selected-war clearing and cancel preserves selection", async () => {
  await clickText("Check again");
  expect(check).toHaveBeenCalledTimes(1);
  check.mockClear();
  await act(async () =>
    host
      .querySelector<HTMLInputElement>(".strikes-import-war-select input")!
      .click(),
  );
  await clickText("Check again");
  expect(check).not.toHaveBeenCalled();
  expect(host.textContent).toContain("Clear your 1 selected wars?");
  expect(document.activeElement).toBe(
    host.querySelector(".strikes-import-confirm button:last-child"),
  );
  expect(
    host.querySelector<HTMLButtonElement>(".strikes-import-toolbar button")
      ?.disabled,
  ).toBe(true);
  const cancel = document.activeElement!;
  const question = cancel.getAttribute("aria-describedby");
  expect(document.getElementById(question!)?.textContent).toBe(
    "Clear your 1 selected wars?",
  );
  await act(async () =>
    cancel.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
    ),
  );
  expect(document.activeElement).toBe(
    host.querySelector(".strikes-import-toolbar button"),
  );
  expect(
    host.querySelector<HTMLInputElement>(".strikes-import-war-select input")
      ?.checked,
  ).toBe(true);
  await clickText("Check again");
  await act(async () =>
    host
      .querySelector<HTMLButtonElement>(".strikes-import-confirm button")!
      .click(),
  );
  expect(check).toHaveBeenCalledTimes(1);
});
it("emits range changes and names the range that made the preview", async () => {
  const select = host.querySelector<HTMLSelectElement>("select")!;
  expect(select.value).toBe("7");
  expect(host.querySelector(".strikes-import-summary")?.textContent).toContain(
    "Last 7 days",
  );
  await act(async () => {
    select.value = "14";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(daysChange).toHaveBeenCalledWith(14);
});

it("keeps incomplete and review-only empty clans distinct from fully recorded clans", async () => {
  const value: ImportPreview = {
    ...preview,
    coverage: [
      { clan_name: "Skipped", clan_tag: "#SKIP", wars: 0, skipped: 1 },
      {
        clan_name: "Processing",
        clan_tag: "#PROCESS",
        wars: 0,
        processing_skipped_wars: 1,
      },
      {
        clan_name: "Deferred",
        clan_tag: "#DEFER",
        wars: 0,
        deferred_accounts: 1,
      },
      { clan_name: "Recorded", clan_tag: "#DONE", wars: 0 },
    ],
    wars: [
      {
        ...preview.wars![0],
        clan_name: "Legacy",
        war_key: "legacy",
        strikes: 0,
        history_only: 0,
      },
    ],
  };
  await act(async () => root.render(<Review value={value} />));
  const rows = [...host.querySelectorAll(".strikes-import-clans > *")];
  expect(rows.map((row) => row.textContent)).toEqual([
    "DeferredNeeds review",
    "LegacyIncomplete check",
    "ProcessingIncomplete check",
    "SkippedIncomplete check",
    "RecordedAll recorded",
  ]);
  expect(rows.every((row) => row.tagName === "DIV")).toBe(true);
  expect(host.querySelector(".strikes-import-apply")).toBeNull();
});

it("shows full war totals before selecting despite restored exclusions", async () => {
  const [war] = preview.wars!;
  const value = {
    ...preview,
    entries: [
      {
        key: "restored-exclusion",
        war_key: war.war_key,
        player_tag: "#SAMPLE",
        player_name: "Fixture account",
        clan_name: war.clan_name,
        war_end: war.war_end,
        missed_attacks: 2,
        will_strike: true,
      },
    ],
  };
  await act(async () =>
    root.render(
      <Review
        key="restored"
        value={value}
        initialExcluded={["restored-exclusion"]}
      />,
    ),
  );
  const warRow = [...host.querySelectorAll(".strikes-import-war-select")].find(
    (element) => element.textContent?.includes("Old opponent"),
  )!;
  expect(warRow.textContent).toContain("2 strikes · 5 records");
  expect(host.querySelector(".strikes-import-apply")).toBeNull();
  await act(async () => warRow.querySelector("input")!.click());
  expect(host.querySelector(".strikes-import-apply")?.textContent).toContain(
    "1 war selected · 5 records",
  );
});

it.each(["ClashPerk rate limit", "ClashPerk unavailable"])(
  "keeps %s coverage unavailable",
  async (reason) => {
    const value: ImportPreview = {
      ...preview,
      coverage: [
        { clan_name: "Failed", clan_tag: "#FF", wars: 0, error: reason },
      ],
      wars: [],
    };
    await act(async () => root.render(<Review value={value} />));
    const clan = host.querySelector(".strikes-import-clans > *")!;
    expect(clan.textContent).toContain("Unavailable");
    expect(clan.textContent).not.toContain("All recorded");
    expect(host.querySelector(".strikes-import-apply")).toBeNull();
    const coverage = host.querySelector(".strikes-coverage")!;
    expect(coverage.textContent).toContain("Unavailable");
  },
);
