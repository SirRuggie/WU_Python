// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StrikesImportPanel from "./StrikesImportPanel";
import type { ImportPreview } from "./types";

const preview: ImportPreview = {
  preview_id: "review-token",
  wars_scanned: 1,
  complete_wars: 1,
  incomplete_wars: 0,
  coverage: [],
  entries: [
    {
      key: "completed-conflict",
      player_tag: "#P2Y",
      player_name: "Completed player",
      clan_name: "Fixture clan",
      war_end: "2026-12-15T12:00:00Z",
      missed_attacks: 0,
      kind: "completed",
      will_strike: false,
      discord_id: "123456789123456789",
      link_status: "resolved_conflict",
      link_owner_name: '<img src=x onerror="bad()">',
    },
  ],
};
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
const apply = vi.fn();
const requestPreview = vi.fn();

function Review() {
  const [excluded, setExcluded] = useState<string[]>([]);
  return (
    <StrikesImportPanel
      open
      onToggle={() => {}}
      busy={false}
      importJob={null}
      preview={preview}
      excluded={excluded}
      setExcluded={setExcluded}
      jobRetryPaused={false}
      discordProfiles={{ members: {}, loading: false, denied: false }}
      onPreview={requestPreview}
      onApply={apply}
      onRetryStatus={() => {}}
    />
  );
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  apply.mockReset();
  requestPreview.mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("reviews a resolved completed account as history only and excludes it before explicit apply", async () => {
  await act(async () => root.render(<Review />));
  expect(host.textContent).toContain(
    "0 strikes to 0 accounts · 1 history-only record",
  );
  const row = host.querySelector(".strikes-import-row")!;
  expect(row.textContent).toContain("Completed player");
  expect(row.textContent).toContain("#P2Y");
  expect(row.textContent).toContain(
    'Link conflict · used <img src=x onerror="bad()">',
  );
  expect(row.textContent).toContain("0 missed · Record only");
  expect(row.querySelector("img")).toBeNull();
  expect(row.querySelector("input")?.checked).toBe(true);
  expect(apply).not.toHaveBeenCalled();
  expect(requestPreview).not.toHaveBeenCalled();
  const submit = host.querySelector<HTMLButtonElement>(
    ".strikes-import-apply button",
  )!;
  expect(submit.disabled).toBe(false);
  await act(async () => row.querySelector<HTMLInputElement>("input")!.click());
  expect(host.textContent).toContain("0 records selected");
  expect(submit.disabled).toBe(true);
  expect(apply).not.toHaveBeenCalled();
  await act(async () => row.querySelector<HTMLInputElement>("input")!.click());
  expect(submit.disabled).toBe(false);
  await act(async () => submit.click());
  expect(apply).toHaveBeenCalledTimes(1);
});
