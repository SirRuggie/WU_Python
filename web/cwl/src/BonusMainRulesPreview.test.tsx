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
async function render(
  seasonId = "1",
  clanTag = "#PQQ",
  revision = 1,
  savedMinimum: number | null = 4,
  onCheckClash?: () => void,
) {
  await act(async () =>
    root.render(
      <BonusMainRulesPreview
        key={`${seasonId}:${clanTag}`}
        seasonId={seasonId}
        clanTag={clanTag}
        revision={revision}
        savedMinimum={savedMinimum}
        onCheckClash={onCheckClash}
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
    "Results are incomplete for one war",
    "#WARY · War data no longer available",
    "Top 3 is pending the checks above",
    "Draw pool is pending the checks above",
    "Missed an attack",
    "Below minimum attacks",
    "Not available",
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

async function editMinimum(value: string) {
  await act(async () => {
    const input = host.querySelector<HTMLInputElement>('input[type="number"]')!;
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!;
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
it("changes only the preview GET and treats empty input as an explicit empty minimum", async () => {
  await render();
  await toggle(true);
  expect(
    host.querySelector<HTMLInputElement>('input[type="number"]')!.value,
  ).toBe("4");
  await editMinimum("7");
  expect(api.mock.lastCall?.[0]).toContain("minimum=7");
  await editMinimum("");
  expect(api.mock.lastCall?.[0]).toContain("minimum=");
  expect(api.mock.calls.every((call) => call[1] === "GET")).toBe(true);
  expect(host.textContent).toContain(
    "Preview only. The saved minimum does not change.",
  );
  await toggle(false);
  await toggle(true);
  expect(api.mock.lastCall?.[0]).not.toContain("minimum=");
});
it("rejects invalid preview input locally", async () => {
  await render();
  await toggle(true);
  await editMinimum("8");
  expect(api).toHaveBeenCalledTimes(1);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain("0 to 7");
});
it("reloads open preview on revision and saved-minimum updates while preserving a typed override", async () => {
  await render();
  await toggle(true);
  await render("1", "#PQQ", 2, 5);
  expect(api).toHaveBeenCalledTimes(2);
  expect(
    host.querySelector<HTMLInputElement>('input[type="number"]')!.value,
  ).toBe("5");
  await editMinimum("2");
  await render("1", "#PQQ", 3, 6);
  expect(api.mock.lastCall?.[0]).toContain("minimum=2");
  expect(
    host.querySelector<HTMLInputElement>('input[type="number"]')!.value,
  ).toBe("2");
  await toggle(false);
  const prior = api.mock.calls.length;
  await render("1", "#PQQ", 4, 7);
  expect(api).toHaveBeenCalledTimes(prior);
});
it("shows partial rankings and named causes in neutral blocker styling", async () => {
  const data = fixture();
  data.complete = false;
  data.partial = true;
  data.incomplete_accounts = [
    {
      ...account("#QQY", "Unknown player"),
      reasons: [
        {
          code: "missing_war",
          message: "War 3 results were not captured",
          war_number: 3,
        },
      ],
    },
  ];
  data.refresh_warning = "1 clan could not refresh";
  const refresh = vi.fn();
  api.mockResolvedValue(data);
  await render("1", "#PQQ", 1, 4, refresh);
  await toggle(true);
  for (const text of [
    "Partial: 1 accounts not ranked",
    "Unknown player",
    "#QQY",
    "War 3 results were not captured",
    "First",
    "Draw account",
    "1 clan could not refresh",
  ])
    expect(host.textContent).toContain(text);
  expect(host.querySelector(".notice.error")).toBeNull();
  await act(async () =>
    Array.from(host.querySelectorAll("button"))
      .find((button) => button.textContent === "Check Clash now")!
      .click(),
  );
  expect(refresh).toHaveBeenCalledTimes(1);
});
it("keeps a preview edit independent from a late response for the previous minimum", async () => {
  let finish!: (value: MainRulesPreview) => void;
  api.mockImplementationOnce(
    () => new Promise<MainRulesPreview>((resolve) => (finish = resolve)),
  );
  await render();
  await toggle(true);
  const signal = api.mock.calls[0][3].signal as AbortSignal;
  const current = fixture();
  current.top_three[0].player_name = "Current minimum result";
  api.mockResolvedValue(current);
  await editMinimum("2");
  expect(signal.aborted).toBe(true);
  await act(async () => finish(fixture()));
  expect(host.textContent).toContain("Current minimum result");
  expect(host.textContent).not.toContain("First");
});
it("starts empty when no minimum is saved and names the entry needed", async () => {
  const data = fixture();
  data.minimum = null;
  data.complete = false;
  data.blocking_reasons = [
    "Enter a minimum attacks number above to see the result.",
  ];
  api.mockResolvedValue(data);
  await render("1", "#PQQ", 1, null);
  await toggle(true);
  expect(
    host.querySelector<HTMLInputElement>('input[type="number"]')!.value,
  ).toBe("");
  expect(host.textContent).toContain(
    "Enter a minimum attacks number above to see the result.",
  );
  expect(host.querySelectorAll(".bonus-blockers")).toHaveLength(1);
});
