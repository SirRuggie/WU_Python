// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikesImportPanel from "./StrikesImportPanel";
import type { ActiveImportJob, ImportPreview } from "./types";

const keys = ["oak-old", "oak-new", "birch", "ash", "recorded"];
const preview: ImportPreview = {
  preview_id: "bulk378",
  wars_scanned: 5,
  complete_wars: 5,
  incomplete_wars: 0,
  coverage: [],
  entries: [],
  wars: keys.map((key, index) => ({
    war_key: key,
    clan_name: ["Oak", "Oak", "Birch", "Ash", "Recorded"][index],
    opponent_name: "Synthetic opponent",
    war_end: "2026-12-15T12:00:00Z",
    war_type: "regular",
    strikes: key === "recorded" ? 0 : 1,
    exempt: 0,
    history_only: 0,
    duplicates: key === "recorded" ? 1 : 0,
  })),
};
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
const request = vi.fn();
const excludedChanged = vi.fn();

function Review({
  busy = false,
  job = null,
}: {
  busy?: boolean;
  job?: ActiveImportJob | null;
}) {
  const [selectedWars, setSelectedWars] = useState<string[]>([]);
  return (
    <>
      <output>{JSON.stringify(selectedWars)}</output>
      <StrikesImportPanel
        open
        onToggle={() => {}}
        busy={busy}
        importJob={job}
        preview={preview}
        selectedWars={selectedWars}
        setSelectedWars={setSelectedWars}
        excluded={["previous-exclusion"]}
        setExcluded={excludedChanged}
        jobRetryPaused={false}
        discordProfiles={{ members: {}, loading: false, denied: false }}
        days={60}
        onDaysChange={request}
        previewDays={60}
        onPreview={request}
        onApply={request}
        onRetryStatus={request}
      />
    </>
  );
}

beforeEach(async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  request.mockReset();
  excludedChanged.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(<Review />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
const selected = () =>
  JSON.parse(host.querySelector("output")!.textContent!) as string[];
const clan = (name: string) =>
  host.querySelector<HTMLInputElement>(
    `input[aria-label="Select all wars in ${name}"]`,
  )!;
const button = (label: string) =>
  [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) => node.textContent === label,
  )!;
const click = (element: HTMLElement) => act(async () => element.click());

it("selects every preview key and clears only local war selection", async () => {
  await click(button("Select all"));
  expect(selected()).toEqual(keys);
  expect(clan("Oak").checked).toBe(true);
  expect(clan("Birch").checked).toBe(true);
  expect(clan("Ash").checked).toBe(true);
  await click(button("Clear"));
  expect(selected()).toEqual([]);
  expect(clan("Oak").checked).toBe(false);
  expect(request).not.toHaveBeenCalled();
  expect(excludedChanged).not.toHaveBeenCalled();
});

it("shows mixed clan state and changes only that clan's wars", async () => {
  const oak = clan("Oak");
  const details = oak.closest("details")!;
  expect(oak.checked).toBe(false);
  expect(oak.indeterminate).toBe(false);
  const first = details.querySelector<HTMLInputElement>(
    ".strikes-import-war-select input",
  )!;
  await click(first);
  expect(oak.checked).toBe(false);
  expect(oak.indeterminate).toBe(true);
  await click(clan("Birch"));
  const unrelated = selected().filter((key) => !key.startsWith("oak"));
  await click(oak);
  expect(oak.checked).toBe(true);
  expect(oak.indeterminate).toBe(false);
  expect(selected()).toEqual(expect.arrayContaining(["oak-old", "oak-new"]));
  expect(selected().filter((key) => !key.startsWith("oak"))).toEqual(unrelated);
  await click(oak);
  expect(selected()).toEqual(unrelated);
  expect(oak.checked).toBe(false);
  expect(oak.indeterminate).toBe(false);
});

it("keeps checkbox activation out of the summary disclosure event path", async () => {
  const oak = clan("Oak");
  const details = oak.closest("details")!;
  const summary = details.querySelector("summary")!;
  const clicked = vi.fn();
  const keyed = vi.fn();
  document.body.addEventListener("click", clicked);
  document.body.addEventListener("keydown", keyed);
  expect(details.open).toBe(false);
  await click(oak);
  expect(clicked).not.toHaveBeenCalled();
  expect(details.open).toBe(false);
  details.open = true;
  await click(oak);
  expect(details.open).toBe(true);
  for (const key of [" ", "Enter"]) {
    const event = new KeyboardEvent("keydown", {
      key,
      bubbles: true,
      cancelable: true,
    });
    await act(async () => {
      oak.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(false);
  }
  expect(keyed).not.toHaveBeenCalled();
  const summaryEnter = new KeyboardEvent("keydown", {
    key: "Enter",
    bubbles: true,
    cancelable: true,
  });
  summary.dispatchEvent(summaryEnter);
  expect(keyed).toHaveBeenCalledTimes(1);
  expect(summaryEnter.defaultPrevented).toBe(false);
  document.body.removeEventListener("click", clicked);
  document.body.removeEventListener("keydown", keyed);
});

it("selects from the clan target padding without toggling the disclosure", async () => {
  const oak = clan("Oak");
  const details = oak.closest("details")!;
  const target = oak.closest("label")!;
  await click(target);
  expect(selected()).toEqual(["oak-old", "oak-new"]);
  expect(oak.checked).toBe(true);
  expect(document.activeElement).toBe(oak);
  expect(details.open).toBe(false);
  details.open = true;
  await click(target);
  expect(selected()).toEqual([]);
  expect(oak.checked).toBe(false);
  expect(details.open).toBe(true);
  expect(request).not.toHaveBeenCalled();
  expect(excludedChanged).not.toHaveBeenCalled();
});

it.each([
  { busy: true, job: null },
  { busy: false, job: { job_id: "apply", phase: "apply" as const } },
  { busy: false, job: { job_id: "preview", phase: "preview" as const } },
])("disables bulk controls while busy or a job runs", async (props) => {
  await act(async () => root.render(<Review {...props} />));
  expect(button("Select all").disabled).toBe(true);
  expect(button("Clear").disabled).toBe(true);
  expect(clan("Oak").disabled).toBe(true);
  await click(button("Select all"));
  await click(clan("Oak"));
  await click(clan("Oak").closest("label")!);
  expect(selected()).toEqual([]);
  expect(request).not.toHaveBeenCalled();
});
