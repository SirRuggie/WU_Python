// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikesImportPanel from "./StrikesImportPanel";
import useStrikeImport from "./useStrikeImport";
import type { ImportPreview } from "./types";

const transport = vi.hoisted(() => vi.fn());
vi.mock("../api", () => ({
  api: (...args: unknown[]) => transport(...args),
  ApiError: class extends Error {
    status = 500;
  },
}));
const preview: ImportPreview = {
  preview_id: "fixture352",
  wars_scanned: 4,
  complete_wars: 4,
  incomplete_wars: 0,
  coverage: [],
  wars: [
    {
      war_key: "win",
      war_type: "regular",
      clan_name: "Oak",
      opponent_name: "<Elm>",
      war_end: "2026-12-15T12:00:00Z",
      strikes: 2,
      exempt: 1,
      history_only: 3,
      duplicates: 1,
    },
    {
      war_key: "lose",
      war_type: "regular",
      clan_name: "Birch",
      opponent_name: "Pine",
      war_end: "2026-12-14T12:00:00Z",
      strikes: 0,
      exempt: 0,
      history_only: 4,
      duplicates: 0,
    },
    {
      war_key: "cwl",
      war_type: "cwl",
      clan_name: "Ash",
      opponent_name: "Fir",
      war_end: "2026-12-13T12:00:00Z",
      strikes: 0,
      exempt: 0,
      history_only: 1,
      duplicates: 0,
    },
    {
      war_key: "duplicate",
      war_type: "regular",
      clan_name: "Beech",
      opponent_name: "Cedar",
      war_end: "2026-12-12T12:00:00Z",
      strikes: 0,
      exempt: 0,
      history_only: 0,
      duplicates: 2,
    },
  ],
  entries: [
    {
      key: "strike1",
      war_key: "win",
      player_tag: "#P2Y",
      player_name: "Aspen",
      clan_name: "Oak",
      war_end: "2026-12-15T12:00:00Z",
      missed_attacks: 2,
      will_strike: true,
    },
    {
      key: "strike2",
      war_key: "win",
      player_tag: "#P2G",
      player_name: "Willow",
      clan_name: "Oak",
      war_end: "2026-12-15T12:00:00Z",
      missed_attacks: 2,
      will_strike: true,
    },
    {
      key: "exempt",
      war_key: "win",
      player_tag: "#P2L",
      player_name: "Maple",
      clan_name: "Oak",
      war_end: "2026-12-15T12:00:00Z",
      missed_attacks: 2,
      will_strike: false,
      exempt: true,
    },
    {
      key: "dupe",
      war_key: "win",
      player_tag: "#P2V",
      player_name: "Duplicate",
      clan_name: "Oak",
      war_end: "2026-12-15T12:00:00Z",
      missed_attacks: 2,
      will_strike: false,
      duplicate: true,
    },
    {
      key: "cwl1",
      war_key: "cwl",
      player_tag: "#P2R",
      player_name: "CWL member",
      clan_name: "Ash",
      war_end: "2026-12-13T12:00:00Z",
      missed_attacks: 0,
      will_strike: false,
      war_type: "cwl",
      kind: "cwl",
    },
  ],
};
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
const apply = vi.fn();
function Review({
  value = preview,
  pending = false,
}: {
  value?: ImportPreview;
  pending?: boolean;
}) {
  const [selectedWars, setSelectedWars] = useState<string[]>([]);
  const [excluded, setExcluded] = useState<string[]>([]);
  return (
    <StrikesImportPanel
      days={7}
      onDaysChange={() => {}}
      previewDays={7}
      open
      onToggle={() => {}}
      busy={false}
      importJob={pending ? { job_id: "apply", phase: "apply" } : null}
      preview={value}
      selectedWars={selectedWars}
      setSelectedWars={setSelectedWars}
      excluded={excluded}
      setExcluded={setExcluded}
      jobRetryPaused={false}
      discordProfiles={{ members: {}, loading: false, denied: false }}
      onPreview={() => {}}
      onApply={apply}
      onRetryStatus={() => {}}
    />
  );
}
const button = () =>
  host.querySelector<HTMLButtonElement>(".strikes-import-apply button")!;
const warBox = (key: string) => {
  const war = preview.wars!.find((row) => row.war_key === key)!;
  return [
    ...host.querySelectorAll<HTMLInputElement>(
      ".strikes-import-war-select input",
    ),
  ].find((input) =>
    input.closest("label")?.textContent?.includes(war.opponent_name),
  )!;
};
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  transport.mockReset();
  apply.mockReset();
  sessionStorage.clear();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
it("starts with no wars selected, including grouped-only and duplicate-only wars", async () => {
  await act(async () => root.render(<Review />));
  expect(button()).toBeNull();
  expect(
    [...host.querySelectorAll<HTMLInputElement>("input")].every(
      (input) => !input.checked,
    ),
  ).toBe(true);
  expect(warBox("duplicate")).toBeUndefined();
  expect(host.textContent).toContain("Incomplete check");
  expect(host.textContent).toContain("vs <Elm>");
  expect(host.querySelector("Elm")).toBeNull();
  expect(apply).not.toHaveBeenCalled();
});
it("selects a whole war, counts every grouped row and allows visible exclusions", async () => {
  await act(async () => root.render(<Review />));
  await act(async () => warBox("win").click());
  expect(button().textContent).toBe("Add 2 strikes");
  expect(host.textContent).toContain("1 war selected · 6 records");
  const war = warBox("win").closest(".strikes-import-war")!;
  expect(war.textContent).toContain("3 records · no missed attack · no strike");
  expect(war.querySelector(".strikes-import-grouped input")).toBeNull();
  const boxes = war.querySelectorAll<HTMLInputElement>(
    ".strikes-import-row input",
  );
  expect(boxes).toHaveLength(3);
  expect([...boxes].every((box) => box.checked)).toBe(true);
  await act(async () => boxes[0].click());
  expect(button().textContent).toBe("Add 1 strike");
  await act(async () => warBox("lose").click());
  expect(button().textContent).toBe("Add 1 strike");
  await act(async () => warBox("win").click());
  expect(button().textContent).toBe("Add 4 records");
  expect([...boxes].every((box) => !box.checked && box.disabled)).toBe(true);
  await act(async () => warBox("win").click());
  expect(button().textContent).toBe("Add 2 strikes");
  await act(async () => button().click());
  expect(apply).toHaveBeenCalledTimes(1);
});
it("blocks old previews and pending apply selections", async () => {
  await act(async () =>
    root.render(<Review value={{ ...preview, wars: undefined }} />),
  );
  expect(host.textContent).toContain("Create a new preview.");
  expect(button()).toBeNull();
  await act(async () => root.render(<Review pending />));
  expect(
    [...host.querySelectorAll<HTMLInputElement>("input")].every(
      (input) => input.disabled,
    ),
  ).toBe(true);
  expect(button()).toBeNull();
});
const mutation = { current: false };
function Workflow({
  initial = preview,
  job = false,
}: {
  initial?: ImportPreview;
  job?: boolean;
}) {
  const flow = useStrikeImport({
    userId: "352",
    initial: {
      preview: initial,
      excluded: ["strike2"],
      job: job ? { job_id: "resumed", phase: "preview" } : null,
    },
    mutation,
    setBusy: () => {},
    setError: () => {},
    setNotice: () => {},
    refreshHistory: async () => {},
  });
  return (
    <>
      <button onClick={() => flow.setSelectedWars(["win"])}>
        Select fixture war
      </button>
      <button onClick={() => void flow.startImportApply()}>
        Apply fixture
      </button>
      <button onClick={() => void flow.startImportPreview()}>
        New preview
      </button>
      <span data-selected>{flow.selectedWars.join(",")}</span>
    </>
  );
}
const click = async (text: string) =>
  act(async () => {
    [...host.querySelectorAll("button")]
      .find((item) => item.textContent === text)!
      .click();
    await Promise.resolve();
  });
it("sends selected war keys and visible exclusions only after explicit selection", async () => {
  transport.mockResolvedValue({ job_id: "job352", status: "running" });
  await act(async () => root.render(<Workflow />));
  await click("Apply fixture");
  expect(transport).not.toHaveBeenCalled();
  await click("Select fixture war");
  await click("Apply fixture");
  expect(transport).toHaveBeenCalledWith("/strikes/import/apply", "POST", {
    preview_id: "fixture352",
    war_keys: ["win"],
    excluded_keys: ["strike2"],
  });
});
it("does not save selections for reload and clears them when a new preview starts", async () => {
  transport.mockResolvedValue(preview);
  await act(async () => root.render(<Workflow />));
  await click("Select fixture war");
  expect(
    JSON.parse(sessionStorage.getItem("wu:strikes:import:352")!).selectedWars,
  ).toBeUndefined();
  await click("New preview");
  expect(host.querySelector("[data-selected]")?.textContent).toBe("");
  await act(async () => root.unmount());
  root = createRoot(host);
  await act(async () => root.render(<Workflow />));
  expect(host.querySelector("[data-selected]")?.textContent).toBe("");
});

it("resumes a preview job with no wars selected", async () => {
  transport.mockResolvedValue({
    job_id: "resumed",
    status: "complete",
    result: preview,
  });
  await act(async () => {
    root.render(<Workflow job />);
    await Promise.resolve();
  });
  expect(host.querySelector("[data-selected]")?.textContent).toBe("");
  expect(transport).toHaveBeenCalledWith("/strikes/import/jobs/resumed");
  await click("Apply fixture");
  expect(
    transport.mock.calls.filter(([path]) => path === "/strikes/import/apply"),
  ).toHaveLength(0);
});
