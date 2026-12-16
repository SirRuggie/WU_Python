// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const api = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));
import BonusMainRulesPreview, {
  type MainRulesPreview,
  type MainRulesPreviewAccount,
} from "./BonusMainRulesPreview";
let host: HTMLDivElement;
let root: Root;
const account = (
  tag: string,
  player_name: string,
): MainRulesPreviewAccount => ({
  tag,
  player_name,
  attacks: 7,
  stars: 21,
  destruction: 689.5,
  eligible: true,
  failures: [],
});
const fixture = (): MainRulesPreview => ({
  season_id: 1,
  cycle: "2026-12",
  clan_tag: "#PQQ",
  clan_name: "Main clan",
  label: "Preview · new rules from January 2027",
  minimum: 4,
  bonus_count: 5,
  bonus_count_source: "automatic",
  complete: true,
  top_three: [{ ...account("#PYY", "First"), rank: 1 }],
  top_ties: [{ spots: 2, accounts: [account("#PQP", "Tied")] }],
  draw_pool: [account("#PPQ", "Draw account")],
  failed_accounts: [
    {
      ...account("#QYY", "Failed account"),
      eligible: false,
      failures: [
        {
          code: "out_of_range",
          message: "Attack was out of range",
          war_tag: "#WARY",
          attacker_position: 8,
          defender_position: 12,
        },
        { code: "missed_attack", message: "Missed an attack" },
        { code: "minimum", message: "Below minimum attacks" },
      ],
    },
  ],
  unavailable_wars: [],
  blocking_reasons: [],
});
async function render(seasonId = "1", clanTag = "#PQQ") {
  await act(async () =>
    root.render(
      <BonusMainRulesPreview
        key={`${seasonId}:${clanTag}`}
        seasonId={seasonId}
        clanTag={clanTag}
      />,
    ),
  );
}
async function toggle(open: boolean) {
  await act(async () => {
    const details = host.querySelector("details")!;
    details.open = open;
    details.dispatchEvent(new Event("toggle"));
  });
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  api.mockReset().mockResolvedValue(fixture());
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
it("reads only on open and shows count, Top 3, ties, draw pool and failed rules", async () => {
  await render();
  expect(api).not.toHaveBeenCalled();
  await toggle(true);
  expect(api).toHaveBeenCalledTimes(1);
  expect(api.mock.calls[0].slice(0, 3)).toEqual([
    "/seasons/1/bonus-raffle/main-rules-preview?clan_tag=%23PQQ",
    "GET",
    undefined,
  ]);
  for (const value of [
    "Preview · new rules from January 2027",
    "Bonuses5",
    "First",
    "#1",
    "Full tie for 2 places",
    "Tied",
    "Draw account",
    "Missed an attack",
    "Attack was out of range",
    "War #WARY",
    "Attacker #8",
    "Defender #12",
    "Below minimum attacks",
    "689.5% total destruction",
  ])
    expect(host.textContent).toContain(value);
  expect(host.querySelectorAll("button")).toHaveLength(0);
});
it("cancels a closed read and ignores its late response, then rereads on reopen", async () => {
  let finish!: (value: MainRulesPreview) => void;
  api.mockImplementationOnce(
    () => new Promise<MainRulesPreview>((resolve) => (finish = resolve)),
  );
  await render();
  await toggle(true);
  const signal = api.mock.calls[0][3].signal as AbortSignal;
  expect(host.textContent).toContain("Loading new-rules preview");
  await toggle(false);
  expect(signal.aborted).toBe(true);
  await act(async () => finish(fixture()));
  expect(host.textContent).not.toContain("First");
  await toggle(true);
  expect(api).toHaveBeenCalledTimes(2);
  expect(host.textContent).toContain("First");
});
it("clears the old clan and ignores a late response after the context changes", async () => {
  let finish!: (value: MainRulesPreview) => void;
  api.mockImplementationOnce(
    () => new Promise<MainRulesPreview>((resolve) => (finish = resolve)),
  );
  await render();
  await toggle(true);
  const signal = api.mock.calls[0][3].signal as AbortSignal;
  await render("2", "#QYY");
  expect(signal.aborted).toBe(true);
  expect(host.querySelector("details")!.open).toBe(false);
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => finish(fixture()));
  expect(host.textContent).not.toContain("First");
  await toggle(true);
  expect(api.mock.calls[1][0]).toBe(
    "/seasons/2/bonus-raffle/main-rules-preview?clan_tag=%23QYY",
  );
});
it("shows a failed read and retries only the read", async () => {
  api.mockRejectedValueOnce(new Error("Service unavailable"));
  await render();
  await toggle(true);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "Service unavailable",
  );
  await act(async () =>
    host.querySelector<HTMLButtonElement>("button")!.click(),
  );
  expect(api).toHaveBeenCalledTimes(2);
  expect(api.mock.calls.every((call) => call[1] === "GET")).toBe(true);
  expect(host.textContent).toContain("First");
});
it("keeps known failed checks visible while war data and rankings are incomplete", async () => {
  const data = fixture();
  Object.assign(data, {
    complete: false,
    bonus_count: null,
    bonus_count_source: "unavailable",
    minimum: null,
    top_three: [],
    top_ties: [],
    draw_pool: [],
    blocking_reasons: ["Results are incomplete for one war"],
    unavailable_wars: [
      { war_tag: "#WARY", message: "War data no longer available" },
    ],
  });
  api.mockResolvedValue(data);
  await render();
  await toggle(true);
  for (const value of [
    "Results are not complete",
    "Results are incomplete for one war",
    "#WARY · War data no longer available",
    "Top 3 is pending complete results",
    "Draw pool is pending complete results",
    "Missed an attack",
    "Below minimum attacks",
    "Not available",
    "Not set",
  ])
    expect(host.textContent).toContain(value);
});
it("renders external names as plain text", async () => {
  const data = fixture();
  data.top_three[0].player_name = '<img src=x onerror="alert(1)">';
  api.mockResolvedValue(data);
  await render();
  await toggle(true);
  expect(host.textContent).toContain(data.top_three[0].player_name);
  expect(host.querySelector("img")).toBeNull();
});
it("aborts the read on unmount", async () => {
  api.mockReturnValue(new Promise(() => {}));
  await render();
  await toggle(true);
  const signal = api.mock.calls[0][3].signal as AbortSignal;
  await act(async () => root.render(null));
  expect(signal.aborted).toBe(true);
});
it("keeps the draw pool pending when Top 3 has an unresolved boundary tie", async () => {
  const data = fixture();
  data.draw_pool = [];
  api.mockResolvedValue(data);
  await render();
  await toggle(true);
  expect(host.textContent).toContain(
    "Draw pool is pending the Top 3 tie draw.",
  );
  expect(host.textContent).not.toContain(
    "No accounts in the remaining draw pool.",
  );
});
it.each([0, 1, 2, 3])(
  "uses the full retrospective count of %s bonuses without a random draw",
  async (count) => {
    const data = fixture();
    data.bonus_count = count;
    data.draw_pool = [];
    data.top_ties = [];
    if (count === 0) data.top_three = [];
    api.mockResolvedValue(data);
    await render();
    await toggle(true);
    expect(host.textContent).toContain(
      "There is no random draw with 3 or fewer bonuses.",
    );
    expect(host.textContent).toContain(`Bonuses${count}`);
    expect(host.textContent).toContain(
      "Existing December awards do not affect this comparison.",
    );
    expect(host.textContent).not.toContain("Remaining bonuses");
    expect(host.textContent).not.toContain("Results are not complete");
    if (count === 0)
      expect(host.textContent).toContain("No Top 3 places with zero bonuses.");
  },
);
it("uses the full bonus count for the retrospective draw even if December already has awards", async () => {
  const data = fixture();
  data.bonus_count = 7;
  data.top_ties = [];
  api.mockResolvedValue(data);
  await render();
  await toggle(true);
  expect(host.textContent).toContain("Bonuses7");
  expect(host.textContent).toContain("Draw account");
  expect(host.textContent).not.toContain("Remaining bonuses");
  expect(host.textContent).not.toContain("There is no random draw");
});
