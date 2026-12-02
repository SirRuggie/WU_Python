// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DashboardPermissions } from "./DashboardPermissions";
import { FillerMarkQueue } from "./fillerMarkQueue";
import RosterPlayerDialog from "./RosterPlayerDialog";
import type { RosterAccount, RosterSnapshot } from "./roster";
const fixture = vi.hoisted(() => ({ value: null as any }));
const transport = vi.hoisted(() => vi.fn());
vi.mock("./useDeclarationData", () => ({ default: () => fixture.value }));
vi.mock("./useDeclarationExtras", () => ({
  default: () => ({
    data: { clans: [], revision: 1 },
    loading: false,
    error: "",
    refresh: vi.fn(),
  }),
}));
vi.mock("./DeclarationPingPanel", () => ({
  default: ({ missing }: { missing: number }) => (
    <span data-ping-count={missing}>Ping {missing}</span>
  ),
}));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: transport,
}));
vi.mock("./TownHallIcon", () => ({ default: () => <span /> }));
import ArrivalCheck from "./ArrivalCheck";
import { ApiError } from "./api";
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Element.prototype.scrollIntoView = vi.fn();
  vi.spyOn(window, "matchMedia").mockImplementation(
    () =>
      ({
        matches: true,
        addEventListener() {},
        removeEventListener() {},
      }) as any,
  );
  localStorage.clear();
  const now = Date.now();
  const accounts = Array.from({ length: 16 }, (_, i) => ({
    tag: `#P${i}`,
    player_name: `Player ${i}`,
    town_hall: 18,
    pool: "main",
    hosting_pool: "main",
    assigned_clan_tag: "#CLAN",
    assigned_clan_name: "Amber",
    user_id: "505227988229554179",
    current_clan_tag: i ? "#CLAN" : "#ELSE",
    current_clan_checked_at: new Date(now).toISOString(),
    didnt_join: false,
    didnt_join_revision: 0,
  }));
  fixture.value = {
    data: {
      arrival: {
        source: "published",
        publication_available: true,
        publication_outdated: false,
        version: 1,
        accounts,
      },
      roster: {
        revision: 1,
        accounts: [],
        clans: [{ tag: "#CLAN", name: "Amber", pool: "main", capacity: 15 }],
      },
      publication: { published: { version: 1 }, last_publication: null },
    },
    records: Object.fromEntries(accounts.map((a) => [a.tag, a])),
    now,
    checkedAt: now,
    refresh: vi.fn(),
    error: "",
    checking: false,
  };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  transport.mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
async function render(permissions = ["cwl_roster"], seasonId = "5") {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: false, permissions }}>
        <ArrivalCheck seasonId={seasonId} />
      </DashboardPermissions.Provider>,
    ),
  );
}
async function openClan() {
  const button = host.querySelector<HTMLButtonElement>(
    ".declaration-clan-toggle",
  )!;
  if (button.getAttribute("aria-expanded") === "false")
    await act(async () => button.click());
}
it("marks only after selection, removes missing and ping counts, then offers clear and guarded Undo", async () => {
  transport.mockResolvedValue({ didnt_join: true, mark_revision: 1 });
  await render();
  await openClan();
  expect(transport).not.toHaveBeenCalled();
  expect(host.querySelector(".declaration-clan-toggle")?.textContent).toContain(
    "Needs 1",
  );
  const checkbox = host.querySelector<HTMLInputElement>(
    'input[aria-label="Didn\'t join: Player 0"]',
  )!;
  expect(checkbox).toBeTruthy();
  await act(async () => checkbox.click());
  expect(transport.mock.calls[0].slice(0, 3)).toEqual([
    "/seasons/5/declaration-absence/%23P0",
    "PATCH",
    { didnt_join: true, mark_revision: 0 },
  ]);
  expect(transport).toHaveBeenCalledTimes(1);
  expect(host.querySelector(".declaration-clan-toggle")?.textContent).toContain(
    "Ready",
  );
  expect(
    host.querySelector("[data-ping-count]")?.getAttribute("data-ping-count"),
  ).toBe("0");
  const disclosure = host.querySelector<HTMLButtonElement>(
    ".declaration-didnt-join button",
  )!;
  expect(disclosure.textContent).toContain("Didn't join · 1");
  expect(disclosure.getAttribute("aria-expanded")).toBe("false");
  await act(async () => disclosure.click());
  expect(
    host.querySelector<HTMLInputElement>(
      'input[aria-label="Didn\'t join: Player 0"]',
    )?.checked,
  ).toBe(true);
  expect(transport).toHaveBeenCalledTimes(1);
  transport.mockResolvedValue({ didnt_join: false, mark_revision: 2 });
  await act(async () =>
    host
      .querySelector<HTMLInputElement>(
        'input[aria-label="Didn\'t join: Player 0"]',
      )!
      .click(),
  );
  expect(transport.mock.calls[1][2]).toEqual({
    didnt_join: false,
    mark_revision: 1,
  });
  expect(host.querySelector(".declaration-clan-toggle")?.textContent).toContain(
    "Needs 1",
  );
  transport.mockResolvedValue({ didnt_join: true, mark_revision: 3 });
  const undo = host.querySelector<HTMLButtonElement>(
    ".roster-undo-toast button",
  )!;
  await act(async () => undo.click());
  expect(transport.mock.calls[2][2]).toEqual({
    didnt_join: true,
    mark_revision: 2,
  });
  await render(["cwl_roster"], "6");
  expect(host.querySelector(".declaration-didnt-join")).toBeNull();
  expect(host.querySelector(".declaration-clan-toggle")?.textContent).toContain(
    "Needs 1",
  );
  expect(transport).toHaveBeenCalledTimes(3);
});
it("hides absence controls without editor permission and leaves a conflicted row at saved state", async () => {
  await render([]);
  await openClan();
  expect(host.querySelector('input[aria-label^="Didn\'t join:"]')).toBeNull();
  transport.mockRejectedValue(new ApiError("stale", 409));
  await render();
  await openClan();
  const box = host.querySelector<HTMLInputElement>(
    'input[aria-label="Didn\'t join: Player 0"]',
  )!;
  await act(async () => box.click());
  expect(box.checked).toBe(false);
  expect(host.textContent).toContain("Changed by someone else. Refresh.");
  expect(host.querySelector(".declaration-didnt-join")).toBeNull();
});
it("limits profile control to the Declaration context and requires editor access", async () => {
  const account = {
    ...fixture.value.data.arrival.accounts[0],
    kept: false,
    user_id: "",
    effective_weight: null,
    manual_weight: null,
    source_weight: null,
    source_status: "missing",
  } as RosterAccount;
  const roster = {
    ...fixture.value.data.roster,
    accounts: [account],
  } as RosterSnapshot;
  const absenceQueue = new FillerMarkQueue(
    "5",
    0,
    undefined,
    "declaration-absence",
  );
  async function popup(viewOnly?: "declaration", permissions = ["cwl_roster"]) {
    await act(async () =>
      root.render(
        <DashboardPermissions.Provider value={{ owner: false, permissions }}>
          <RosterPlayerDialog
            account={account}
            clans={roster.clans}
            roster={roster}
            seasonId="5"
            absenceQueue={absenceQueue}
            viewOnly={viewOnly}
            busy={false}
            onClose={vi.fn()}
            onSave={async () => true}
            onRemove={async () => true}
            onPoolChange={vi.fn()}
          />
        </DashboardPermissions.Provider>,
      ),
    );
  }
  await popup("declaration");
  expect(
    document.querySelector('input[aria-label="Didn\'t join: Player 0"]'),
  ).toBeTruthy();
  expect(transport).not.toHaveBeenCalled();
  await popup();
  expect(
    document.querySelector('input[aria-label="Didn\'t join: Player 0"]'),
  ).toBeNull();
  await popup("declaration", []);
  expect(
    document.querySelector('input[aria-label="Didn\'t join: Player 0"]'),
  ).toBeNull();
});
