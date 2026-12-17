// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import BonusDrawStep from "./BonusDrawStep";
import type { RaffleAccount, RafflePreview, SavedDraw } from "./bonusRaffle";

let host: HTMLDivElement;
let root: Root;
const account = (name: string, rank?: number): RaffleAccount =>
  ({
    tag: `#${name}`,
    player_name: name,
    pool: "main",
    assigned_clan_tag: "#PQQ",
    assigned_clan_name: "Family",
    attacks: 7,
    stars: 21,
    destruction: 680,
    rank,
    award_type: rank ? "top" : undefined,
  }) as RaffleAccount;
const preview = (
  top_three: RaffleAccount[],
  top_ties: NonNullable<RafflePreview["top_ties"]>,
): RafflePreview => ({
  pool: "main",
  cycle: "2027-01",
  clan_tag: "#PQQ",
  clan_name: "Family",
  minimum: 4,
  rules_version: 2,
  slots: 3,
  available: 3,
  confirmed: 0,
  eligible: [...top_three, ...top_ties.flatMap((tie) => tie.accounts)],
  excluded: [],
  blocking_reasons: [],
  fingerprint: "fixture",
  top_three,
  top_ties,
  draw_pool: [],
});
const config = {
  pool: "main" as const,
  gate: "",
  blocker: "",
  draw: undefined,
  busy: false,
  minimum: 4,
  canSave: true,
  reasonFix: () => null,
  onDraw: vi.fn(),
};

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("shows the rank 1–2 tie before the definite rank 3", async () => {
  const tie = {
    first_rank: 1,
    spots: 2,
    accounts: [account("TiedFirst"), account("TiedSecond")],
  };
  const data = preview([account("Third", 3)], [tie]);
  const before = JSON.stringify(data);
  await act(async () =>
    root.render(<BonusDrawStep {...config} preview={data} />),
  );
  const tieSection = host.querySelector('[aria-label="Tie for top places"]')!;
  const third = [...host.querySelectorAll(".bonus-account-card")].find((node) =>
    node.textContent?.includes("Third"),
  )!;
  expect(
    tieSection.compareDocumentPosition(third) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(third.textContent).toContain("Top 3");
  expect(tieSection.textContent).not.toMatch(/Top [12]/);
  expect(JSON.stringify(data)).toBe(before);
});

it("shows a definite rank 1 before the rank 2–3 tie", async () => {
  const tie = {
    first_rank: 2,
    spots: 2,
    accounts: [account("TiedSecond"), account("TiedThird")],
  };
  await act(async () =>
    root.render(
      <BonusDrawStep
        {...config}
        preview={preview([account("First", 1)], [tie])}
      />,
    ),
  );
  const first = [...host.querySelectorAll(".bonus-account-card")].find((node) =>
    node.textContent?.includes("First"),
  )!;
  const tieSection = host.querySelector('[aria-label="Tie for top places"]')!;
  expect(
    first.compareDocumentPosition(tieSection) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(first.textContent).toContain("Top 1");
});

it("orders untied preview cards by their actual ranks", async () => {
  await act(async () =>
    root.render(
      <BonusDrawStep
        {...config}
        preview={preview(
          [account("Third", 3), account("First", 1), account("Second", 2)],
          [],
        )}
      />,
    ),
  );
  const cards = [...host.querySelectorAll(".bonus-account-card")];
  expect(
    cards.map((node) => node.textContent?.match(/Top [123]/)?.[0]),
  ).toEqual(["Top 1", "Top 2", "Top 3"]);
});

it("keeps saved top-winner order and legacy and empty rendering intact", async () => {
  const data = preview([], []);
  await act(async () =>
    root.render(<BonusDrawStep {...config} preview={data} />),
  );
  expect(host.textContent).toContain("No accounts in this group.");
  await act(async () =>
    root.render(
      <BonusDrawStep
        {...config}
        preview={{ ...data, rules_version: 1, eligible: [account("Legacy")] }}
      />,
    ),
  );
  expect(host.textContent).toContain("In the draw");
  expect(host.querySelector('[aria-label="Tie for top places"]')).toBeNull();
  const draw = {
    id: 1,
    pool: "main",
    clan_tag: "#PQQ",
    cycle: "2027-01",
    created_at: "2027-01-10",
    approved_at: null,
    cancelled_at: null,
    cancel_reason: null,
    snapshot: { ...data, winners: [account("Second", 2), account("First", 1)] },
    messages: [],
    delivery: null,
  } as SavedDraw;
  await act(async () =>
    root.render(<BonusDrawStep {...config} preview={null} draw={draw} />),
  );
  const cards = [...host.querySelectorAll(".bonus-account-card")];
  expect(cards.map((node) => node.textContent?.match(/Top [12]/)?.[0])).toEqual(
    ["Top 2", "Top 1"],
  );
});
