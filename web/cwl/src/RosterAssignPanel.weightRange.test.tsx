// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { readFileSync } from "node:fs";
import { afterEach, expect, it, vi } from "vitest";
import RosterAssignPanel from "./RosterAssignPanel";
import type { RosterAccount, RosterClan, RosterSnapshot } from "./roster";

vi.mock("./ActionPanel", () => ({
  default: ({ children }: { children: ReactNode }) => (
    <section>{children}</section>
  ),
}));

const clans = [
  { tag: "#X", name: "Alpha", min_weight: 172000, max_weight: 179000 },
  { tag: "#Y", name: "Bravo", min_weight: null, max_weight: null },
  { tag: "#Z", name: "Charlie", min_weight: 150000, max_weight: null },
  { tag: "#W", name: "Delta", min_weight: null, max_weight: 170000 },
].map((clan) => ({
  ...clan,
  pool: "main",
  capacity: 30,
  effective_capacity: 30,
  assigned_count: 0,
  archived: false,
})) as RosterClan[];

const account = (
  weight: number | null,
  tag = "#A",
  assigned: string | null = null,
): RosterAccount =>
  ({
    tag,
    player_name: `Player ${tag}`,
    pool: "main",
    assigned_clan_tag: assigned,
    effective_weight: weight,
    kept: false,
  }) as RosterAccount;

let root: Root | undefined;
let host: HTMLDivElement;
const onAssign = vi.fn(async () => true);

async function render(
  selected: RosterAccount[],
  hiddenTags: string[] = [],
  extra: Partial<RosterSnapshot> = {},
  onKeepPool?: (pool: "main" | "lazy") => void,
) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  const roster = {
    revision: 7,
    accounts: selected,
    clans,
    undo: null,
    ...extra,
  } as RosterSnapshot;
  await act(async () => {
    root!.render(
      <RosterAssignPanel
        roster={roster}
        selectedAccounts={selected}
        hiddenTags={hiddenTags}
        busy={false}
        trigger={null}
        onClose={() => {}}
        onAssign={onAssign}
        onKeepPool={onKeepPool}
      />,
    );
  });
}
const card = (name: string) =>
  [...host.querySelectorAll<HTMLButtonElement>(".roster-assign-clan")].find(
    (button) => button.querySelector("strong")?.textContent === name,
  )!;
const intro = () => host.querySelector(".roster-assign-intro")!.textContent;

afterEach(async () => {
  if (root) await act(async () => root!.unmount());
  root = undefined;
  host?.remove();
  onAssign.mockClear();
});

it("places bounded, unrestricted and one-sided ranges before totals with readable separators", async () => {
  await render([account(176000)]);
  for (const [name, range] of [
    ["Alpha", "172k–179k"],
    ["Bravo", "Any weight"],
    ["Charlie", "150k+"],
    ["Delta", "up to 170k"],
  ]) {
    const meta = card(name).querySelector(".roster-assign-clan-meta")!;
    expect(meta.firstElementChild!.textContent).toBe(`Range: ${range}`);
    expect(meta.textContent).toContain(`Range: ${range}, Current total`);
  }
  expect(host.querySelector("input")!.placeholder).toBe("Name or clan tag…");
});

it.each([
  [[176000], "Assign Player #0 · 176k"],
  [[null], "Assign Player #0 · no weight"],
  [[150000, 176000, 179000], "Assign 3 accounts · 150k–179k"],
  [[176000, 176000], "Assign 2 accounts · 176k"],
  [[150000, null, 179000], "Assign 3 accounts · 150k–179k · 1 no weight"],
  [[176000, null, null], "Assign 3 accounts · 176k · 2 no weight"],
  [[null, null], "Assign 2 accounts · no weights"],
] as [Array<number | null>, string][])(
  "summarizes selected weights %j",
  async (weights, expected) => {
    await render(
      weights.map((weight, index) => account(weight, `#${index}`)),
      ["#0"],
    );
    expect(intro()).toBe(`${expected} · manual assignment locks placement`);
    expect(
      host.querySelector(".roster-assign-intro")!.hasAttribute("aria-live"),
    ).toBe(false);
  },
);

it("marks out-of-range weight without disabling manual assignment or changing clan order", async () => {
  await render([account(180000)]);
  expect(card("Alpha").textContent).toContain("Outside weight range");
  expect(card("Bravo").textContent).not.toContain("Outside weight range");
  expect(card("Alpha").disabled).toBe(false);
  expect(
    [...host.querySelectorAll(".roster-assign-clan-name strong")].map(
      (node) => node.textContent,
    ),
  ).toEqual(["Alpha", "Bravo", "Charlie", "Delta"]);
  await act(async () => card("Alpha").click());
  expect(onAssign).toHaveBeenCalledExactlyOnceWith("#X");
});

it.each([172000, 179000, null])(
  "does not flag inclusive boundary or unknown weight %s",
  async (weight) => {
    await render([account(weight)]);
    expect(card("Alpha").textContent).not.toContain("Outside weight range");
  },
);

it("counts only incoming accounts in the multi-selection warning", async () => {
  await render([account(150000), account(180000, "#B"), account(176000, "#C")]);
  expect(card("Alpha").textContent).toContain("2 of 3 outside range");
});

it("excludes accounts already at the destination from both warning counts", async () => {
  await render([
    account(150000, "#A", "#X"),
    account(180000, "#B"),
    account(176000, "#C"),
  ]);
  expect(card("Alpha").textContent).toContain("1 of 2 outside range");
  expect(card("Alpha").textContent).not.toContain("2 of 3 outside range");
});

it("omits range warning for an already assigned selection", async () => {
  await render([account(180000, "#A", "#X")]);
  expect(card("Alpha").textContent).toContain("Already assigned");
  expect(card("Alpha").textContent).not.toContain("Outside weight range");
  expect(card("Alpha").disabled).toBe(true);
});

it("uses amber tokens for all three warning selectors and keeps numerical summaries tabular", () => {
  const css = readFileSync("src/RosterAssignPanel.css", "utf8");
  for (const selector of [
    ".roster-assign-warning",
    ".roster-assign-clan-meta .roster-assign-warning",
    ".roster-assign-accounts .roster-assign-hidden",
  ]) {
    const rule = css.split(`${selector} {`)[1]?.split("}")[0];
    expect(rule).toContain("color: var(--roster-warning)");
    expect(rule).not.toContain("--wu-accent-hover");
    if (selector === ".roster-assign-clan-meta .roster-assign-warning") {
      expect(rule).toContain("-webkit-text-fill-color: currentColor");
    }
  }
  for (const selector of [
    ".roster-assign-intro",
    ".roster-assign-clan-meta",
    ".roster-assign-clan-count",
  ]) {
    expect(css.split(`${selector} {`).at(-1)?.split("}")[0]).toContain(
      "font-variant-numeric: tabular-nums",
    );
  }
});

it("allows a full destination with a red regular-overflow count and one pending request", async () => {
  const selected = [account(176000)];
  const occupants = Array.from({ length: 30 }, (_, index) =>
    account(176000, `#OLD${index}`, "#X"),
  );
  let release!: (value: boolean) => void;
  onAssign.mockImplementationOnce(
    () =>
      new Promise<boolean>((resolve) => {
        release = resolve;
      }),
  );
  await render(selected);
  await act(async () =>
    root!.render(
      <RosterAssignPanel
        roster={{
          revision: 7,
          accounts: [...occupants, ...selected],
          clans: clans.map((clan) => ({
            ...clan,
            assigned_count: clan.tag === "#X" ? 30 : 0,
          })),
          undo: null,
        }}
        selectedAccounts={selected}
        hiddenTags={[]}
        busy={false}
        trigger={null}
        onClose={() => {}}
        onAssign={onAssign}
      />,
    ),
  );
  expect(card("Alpha").disabled).toBe(false);
  expect(card("Alpha").textContent).toContain("30 → 31 / 30 (+1 over)");
  expect(
    card("Alpha").querySelector(".roster-assign-clan-count.is-over"),
  ).not.toBeNull();
  expect(card("Alpha").textContent).toContain("1 over clan size");
  await act(async () => {
    card("Alpha").click();
    card("Alpha").click();
  });
  expect(onAssign).toHaveBeenCalledTimes(1);
  await act(async () => release(true));
  const css = readFileSync("src/RosterAssignPanel.css", "utf8");
  expect(
    css.split(".roster-assign-clan-count.is-over {")[1].split("}")[0],
  ).toContain("var(--wu-danger)");
});

it("retains selected assigned accounts and safe Unassign while unknown eligibility hides destinations", async () => {
  await render([account(170000, "#A", "#X")], [], {
    clan_eligibility_unavailable: true,
  });
  expect(host.textContent).toContain("Hosting clans are unavailable");
  expect(
    host.querySelectorAll(".roster-assign-clan:not(.roster-assign-unassign)"),
  ).toHaveLength(0);
  const unassign = host.querySelector<HTMLButtonElement>(
    ".roster-assign-unassign",
  )!;
  expect(unassign.disabled).toBe(false);
  await act(async () => unassign.click());
  expect(onAssign).toHaveBeenCalledWith(null);
});

it("lists the accounts leaving each mixed-pool selection before keeping one pool", async () => {
  const main = account(150000, "#MAIN");
  const lazy = { ...account(140000, "#LAZY"), pool: "lazy" as const };
  const keep = vi.fn();
  await render([main, lazy], ["#LAZY"], {}, keep);
  const choices = [...host.querySelectorAll(".roster-assign-keep-pool")];
  expect(choices).toHaveLength(2);
  expect(choices[0].textContent).toContain("Keep Main only · 1 leave");
  expect(choices[1].textContent).toContain("Keep Lazy only · 1 leave");
  const names = host.querySelector(
    ".roster-assign-leave-list",
  ) as HTMLDetailsElement;
  expect(names.open).toBe(false);
  expect(names.textContent).toContain("Player #LAZY (#LAZY)");
  expect(names.textContent).toContain("Player #MAIN (#MAIN)");
  expect(
    choices[1].compareDocumentPosition(names) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  await act(async () => (choices[0] as HTMLButtonElement).click());
  expect(keep).toHaveBeenCalledExactlyOnceWith("main");
  expect(onAssign).not.toHaveBeenCalled();
});

it("shows a null capacity before the backend fallback in Assign", async () => {
  const unset = {
    ...clans[0],
    capacity: null,
    effective_capacity: 50,
    assigned_count: 51,
  };
  await render([account(175000)], [], { clans: [unset] });
  const target = card("Alpha");
  expect(target.textContent).toContain("Not set up");
  expect(target.textContent).not.toMatch(
    /\/\s*50|Default clan size|over clan size/,
  );
  expect(target.querySelector('[role="progressbar"]')).toBeNull();
  expect(onAssign).not.toHaveBeenCalled();
});
