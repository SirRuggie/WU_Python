// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import BonusDrawStep from "./BonusDrawStep";
import type { RaffleAccount, RafflePreview, SavedDraw } from "./bonusRaffle";

let host: HTMLDivElement;
let root: Root;
const accounts = Array.from({ length: 5 }, (_, index) => ({
  tag: `#PLAYER${index}`,
  player_name: `Player ${index + 1}`,
  pool: "main",
  attacks: 7,
  stars: 21 - index,
  destruction: 690 - index,
  main_draw_chance: { tickets: 5, prior_winner_cycle: null },
})) as RaffleAccount[];
const preview = {
  pool: "main",
  cycle: "2027-02",
  clan_tag: "#CLAN",
  clan_name: "Family",
  minimum: 7,
  rules_version: 5,
  slots: 6,
  available: 6,
  confirmed: 0,
  eligible: accounts,
  excluded: [],
  blocking_reasons: [],
  fingerprint: "fixture",
  top_three: [],
  top_ties: [],
  draw_pool: [],
} as RafflePreview;
const config = {
  pool: "main" as const,
  gate: "",
  blocker: "",
  draw: undefined,
  preview,
  busy: false,
  minimum: 7,
  canSave: true,
  reasonFix: () => null,
  onDraw: vi.fn(),
};

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  config.onDraw.mockClear();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("lists every eligible account before saving when all receive a bonus", async () => {
  const before = JSON.stringify(preview);
  await act(async () => root.render(<BonusDrawStep {...config} />));
  expect(host.querySelectorAll(".bonus-account-card")).toHaveLength(5);
  for (const account of accounts)
    expect(host.textContent).toContain(account.player_name);
  expect(
    [...host.querySelectorAll("h4")].map((heading) => heading.textContent),
  ).toContain("Bonus · enough for everyone");
  expect(host.textContent).not.toContain("Remaining draw pool");
  expect(host.textContent).not.toContain("80% lower chance");
  expect(config.onDraw).not.toHaveBeenCalled();
  expect(JSON.stringify(preview)).toBe(before);
  await act(async () =>
    host.querySelector<HTMLButtonElement>(".bonus-action-bar button")!.click(),
  );
  expect(config.onDraw).toHaveBeenCalledTimes(1);
});

it("does not claim everyone receives a bonus when there are no eligible accounts", async () => {
  await act(async () =>
    root.render(
      <BonusDrawStep
        {...config}
        canSave={false}
        preview={{ ...preview, eligible: [] }}
      />,
    ),
  );
  expect(host.textContent).not.toContain("Bonus · enough for everyone");
  expect(host.textContent).not.toContain("Every eligible account");
  expect(
    host.querySelector<HTMLButtonElement>(".bonus-action-bar button")!.disabled,
  ).toBe(true);
});

it.each([
  ["top", ["Top players"]],
  ["draw", ["Draw winners"]],
  ["everyone", ["Bonus · enough for everyone"]],
] as const)(
  "shows only the populated saved %s award group",
  async (awardType, headings) => {
    const winner = { ...accounts[0], award_type: awardType, rank: 1 };
    const draw = {
      id: 411,
      snapshot: { ...preview, winners: [winner] },
    } as SavedDraw;
    await act(async () =>
      root.render(<BonusDrawStep {...config} preview={null} draw={draw} />),
    );
    expect(
      [...host.querySelectorAll("h3")].map((heading) => heading.textContent),
    ).toEqual(headings);
  },
);

it("renders a recent Main draw win in a neutral shared chip", async () => {
  const winner = {
    ...accounts[0],
    award_type: "draw" as const,
    main_draw_chance: { tickets: 1, prior_winner_cycle: "2027-01" },
  };
  const draw = {
    id: 411,
    snapshot: { ...preview, winners: [winner] },
  } as SavedDraw;
  await act(async () =>
    root.render(<BonusDrawStep {...config} preview={null} draw={draw} />),
  );
  const chips = [...host.querySelectorAll(".roster-ui-chip.is-neutral")];
  expect(
    chips.some(
      (chip) => chip.textContent === "80% lower chance · won Jan 2027",
    ),
  ).toBe(true);
});
