// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import RosterBalance from "./RosterBalance";
import type { RosterSnapshot } from "./roster";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  api: apiMock,
}));
vi.mock("./ActionPanel", () => ({
  default: ({
    children,
    footer,
  }: {
    children: ReactNode;
    footer: ReactNode;
  }) => (
    <section>
      {children}
      {footer}
    </section>
  ),
}));

it("shows leader moves, full skips, unavailable clan names and notes and submits exact leader placement", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const preview = {
    revision: 7,
    placements: [{ tag: "#A", assigned_clan_tag: "#X", leader: true }],
    unassigned: [{ tag: "#B", reason: "leader_clan_full" }],
    leader_unavailable: ["#Y"],
    leader_notes: [
      { tag: "#C", leader_clan_tag: "#X", assigned_clan_tag: "#Y" },
      { tag: "#D", leader_clan_tag: "#X", assigned_clan_tag: null },
    ],
  };
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication")
      ? { published: null }
      : path.endsWith("auto-preview")
        ? preview
        : { applied: 1 },
  );
  const roster = {
    revision: 7,
    accounts: ["A", "B", "C", "D"].map((v) => ({
      tag: `#${v}`,
      player_name: `Player ${v}`,
      assigned_clan_tag: v === "C" ? "#Y" : null,
      effective_weight: 170000,
      pool: "main",
      kept: v === "D",
    })),
    clans: [
      {
        tag: "#X",
        name: "Alpha",
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        archived: false,
      },
      {
        tag: "#Y",
        name: "Bravo",
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        archived: false,
      },
    ],
    undo: null,
  } as RosterSnapshot;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () =>
      root.render(
        <RosterBalance
          roster={roster}
          seasonId="1"
          tags={[]}
          trigger={null}
          automatic
          pool="main"
          onClose={() => {}}
          onSaved={async () => {}}
          onBusy={() => {}}
        />,
      ),
    );
    const button = (label: string) =>
      [...host.querySelectorAll<HTMLButtonElement>("button")].find((b) =>
        b.textContent?.includes(label),
      )!;
    await act(async () => button("Preview placements").click());
    expect(host.textContent).toContain("Leader check unavailable for Bravo");
    expect(host.textContent).toContain("Leader of Alpha · assigned to Bravo");
    expect(host.textContent).toContain("Leader of Alpha · held unassigned");
    expect(host.textContent).toContain("Leader's clan is full");
    expect(
      [...host.querySelectorAll("span")].some(
        (node) => node.textContent === "Leader",
      ),
    ).toBe(true);
    await act(async () => new Promise((resolve) => setTimeout(resolve, 1010)));
    await act(async () => button("Apply 1 move").click());
    expect(apiMock).toHaveBeenLastCalledWith(
      "/seasons/1/roster/auto-apply",
      "POST",
      { revision: 7, pool: "main", placements: preview.placements },
    );
  } finally {
    await act(async () => root.unmount());
    host.remove();
    apiMock.mockReset();
  }
});

it("previews assigned leader notes with zero candidates and keeps Apply disabled for zero moves", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const preview = {
    revision: 7,
    placements: [],
    unassigned: [],
    leader_notes: [
      { tag: "#A", leader_clan_tag: "#X", assigned_clan_tag: "#Y" },
    ],
  };
  apiMock.mockImplementation(async (path: string) =>
    path.endsWith("/publication") ? { published: null } : preview,
  );
  const roster = {
    revision: 7,
    accounts: [
      {
        tag: "#A",
        player_name: "Assigned leader",
        assigned_clan_tag: "#Y",
        effective_weight: 170000,
        pool: "main",
        kept: false,
      },
    ],
    clans: [
      {
        tag: "#X",
        name: "Alpha",
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        archived: false,
      },
      {
        tag: "#Y",
        name: "Bravo",
        pool: "main",
        capacity: 15,
        effective_capacity: 15,
        archived: false,
      },
    ],
    undo: null,
  } as RosterSnapshot;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const button = (label: string) =>
    [...host.querySelectorAll<HTMLButtonElement>("button")].find((node) =>
      node.textContent?.includes(label),
    )!;
  const view = (automatic: boolean) => (
    <RosterBalance
      roster={roster}
      seasonId="1"
      tags={[]}
      trigger={null}
      automatic={automatic}
      pool="main"
      onClose={() => {}}
      onSaved={async () => {}}
      onBusy={() => {}}
    />
  );
  try {
    await act(async () => root.render(view(false)));
    expect(button("Preview placements").disabled).toBe(true);
    await act(async () => root.render(view(true)));
    expect(button("Preview placements").disabled).toBe(false);
    await act(async () => button("Preview placements").click());
    expect(host.textContent).toContain(
      "Assigned leader · Leader of Alpha · assigned to Bravo",
    );
    expect(button("Apply 0 moves").disabled).toBe(true);
    await act(async () => new Promise((resolve) => setTimeout(resolve, 1010)));
    await act(async () => button("Apply 0 moves").click());
    expect(
      apiMock.mock.calls.filter(([path]) =>
        String(path).endsWith("auto-apply"),
      ),
    ).toHaveLength(0);
  } finally {
    await act(async () => root.unmount());
    host.remove();
    apiMock.mockReset();
  }
});

it("disables new automatic placements while host eligibility is unknown", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  apiMock.mockReset().mockResolvedValue({ published: null });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const roster = {
    revision: 7,
    undo: null,
    clan_eligibility_unavailable: true,
    accounts: [
      {
        tag: "#A",
        player_name: "Saved account",
        pool: "main",
        assigned_clan_tag: "#X",
        effective_weight: 170000,
        kept: false,
      },
    ],
    clans: [
      {
        tag: "#X",
        name: "Saved host",
        pool: "main",
        archived: false,
        capacity: 15,
        effective_capacity: 15,
        eligibility_unavailable: true,
      },
    ],
  } as RosterSnapshot;
  try {
    await act(async () =>
      root.render(
        <RosterBalance
          roster={roster}
          seasonId="1"
          tags={["#A"]}
          trigger={null}
          automatic
          pool="main"
          onClose={() => {}}
          onSaved={async () => {}}
          onBusy={() => {}}
        />,
      ),
    );
    expect(host.textContent).toContain("Hosting clans are unavailable");
    const preview = [
      ...host.querySelectorAll<HTMLButtonElement>("button"),
    ].find((b) => b.textContent?.trim() === "Preview placements")!;
    expect(preview.disabled).toBe(true);
    await act(async () => preview.click());
    expect(apiMock.mock.calls.every(([, method]) => !method)).toBe(true);
    expect(roster.accounts[0].assigned_clan_tag).toBe("#X");
  } finally {
    await act(async () => root.unmount());
    host.remove();
    apiMock.mockReset();
  }
});
