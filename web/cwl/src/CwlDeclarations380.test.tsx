// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import DeclarationMisses from "./DeclarationMisses";
import DeclarationMissHistory from "./DeclarationMissHistory";
import useDeclarationMisses from "./useDeclarationMisses";
import InfractionFields from "./InfractionFields";
import CwlReturnStatus from "./CwlReturnStatus";
import MyStrikesCard from "./MyStrikesCard";
import { seasonMonth } from "./seasonLabels";
import { cwlStrikeLabel } from "./cwlStrikeLabel";
import { useInfractionDraft } from "./InfractionFields";
import type { RaffleAccount } from "./bonusRaffle";

const request = vi.hoisted(() => vi.fn());
vi.mock("./api", async (load) => ({ ...(await load<object>()), api: request }));
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  request.mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("shows amber declaration count and descending unique months without a zero chip", () => {
  expect(
    renderToStaticMarkup(
      <DeclarationMisses data={{ count: 0, months: [] }} chip />,
    ),
  ).toBe("");
  expect(
    renderToStaticMarkup(
      <DeclarationMisses
        data={{ count: 12, months: ["2026-11", "2027-01", "2026-11"] }}
        chip
      />,
    ),
  ).toContain("is-warning");
  const text = renderToStaticMarkup(
    <DeclarationMisses data={{ count: 2, months: ["2026-11", "2027-01"] }} />,
  );
  expect(text).toContain("Jan 2027, Nov 2026");
});

it("batches all roster tags and ignores an abandoned season response", async () => {
  let resolveOld!: (data: unknown) => void;
  request
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveOld = resolve;
        }),
    )
    .mockResolvedValue({
      accounts: [{ tag: "#B", count: 1, months: ["2027-01"] }],
    });
  let current: ReturnType<typeof useDeclarationMisses>;
  function Probe({ cycle }: { cycle: string }) {
    current = useDeclarationMisses(["#B", "#A", "#B"], cycle);
    return <span>{Object.keys(current.accounts).join(",")}</span>;
  }
  await act(async () => root.render(<Probe cycle="2027-01" />));
  expect(request).toHaveBeenCalledTimes(1);
  expect(String(request.mock.calls[0][0])).toContain("tags=%23A%2C%23B");
  await act(async () => root.render(<Probe cycle="2027-02" />));
  await act(async () =>
    resolveOld({ accounts: [{ tag: "#A", count: 4, months: [] }] }),
  );
  expect(host.textContent).toBe("#B");
});

it("hides FWA-only flags and omits unknown return status", () => {
  const props = {
    flags: [],
    reason: "",
    disabled: false,
    onFlags: vi.fn(),
    onReason: vi.fn(),
  };
  const other = renderToStaticMarkup(
    <InfractionFields {...props} fwaMember={false} />,
  );
  expect(other).toContain("Left family");
  expect(other).not.toContain("Missed sync");
  expect(other).not.toContain("Lingering");
  const fwa = renderToStaticMarkup(<InfractionFields {...props} fwaMember />);
  expect(fwa).toContain("Missed sync");
  expect(fwa).toContain("Lingering");
  expect(
    renderToStaticMarkup(
      <CwlReturnStatus
        account={
          {
            return_status: { state: "unknown", away_days: null },
          } as RaffleAccount
        }
      />,
    ),
  ).toBe("");
  expect(
    renderToStaticMarkup(
      <CwlReturnStatus
        account={
          { return_status: { state: "away", away_days: null } } as RaffleAccount
        }
      />,
    ),
  ).toContain("Still away");
});

it("keeps a declaration-only owned account visible without expanding zero-strike accounts", async () => {
  request.mockResolvedValue({
    accounts: [
      {
        tag: "#OWN",
        name: "FifteenCharName",
        link_status: "linked",
        active_strikes: 0,
        active: [],
        streak: { wars_played: 0, next_milestone: 5, wars_remaining: 5 },
        declaration_misses: { count: 1, months: ["2027-01"] },
      },
    ],
    disputed_accounts: [],
    links_partial: false,
  });
  await act(async () => root.render(<MyStrikesCard userKey="member" />));
  expect(host.textContent).toContain("Missed declaration ×1");
  expect(host.textContent).toContain("Jan 2027");
  expect(host.textContent).toContain("FifteenCharName");
});

it("shows removed history and submits only an explicit reason with its saved revision", async () => {
  request.mockResolvedValue({
    count: 1,
    months: ["2027-01"],
    items: [
      { cycle: "2027-01", revision: 3, removed_at: null },
      {
        cycle: "2026-11",
        revision: 4,
        removed_at: "2026-12-22",
        remove_reason: "<reason>",
      },
    ],
  });
  const action = vi.fn(async (work: () => Promise<unknown>) => {
    await work();
  });
  const props = {
    tag: "#OWN",
    canRemove: true,
    busy: false,
    removeId: "",
    removeReason: "",
    setRemoveId: vi.fn(),
    setRemoveReason: vi.fn(),
    leaveDraft: (work: () => void) => work(),
    run: action,
  };
  await act(async () => root.render(<DeclarationMissHistory {...props} />));
  expect(host.textContent).toContain("Nov 2026 · Removed");
  expect(host.querySelector("reason")).toBeNull();
  expect(request).toHaveBeenCalledTimes(1);
  await act(async () =>
    root.render(
      <DeclarationMissHistory
        {...props}
        removeId="declaration:#OWN:2027-01"
        removeReason="Staff correction"
      />,
    ),
  );
  await act(async () =>
    host
      .querySelector("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  expect(request).toHaveBeenLastCalledWith(
    "/strikes/declaration-misses/remove",
    "POST",
    {
      tag: "#OWN",
      cycle: "2027-01",
      revision: 3,
      reason: "Staff correction",
    },
  );
});

it("reads Return status only for an open account and ignores a late closed-panel reply", async () => {
  let resolve!: (value: unknown) => void;
  request.mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const account = {
    tag: "#FWA",
    fwa_member: true,
    fwa_membership_known: true,
    return_status: { state: "unknown", away_days: null },
  } as RaffleAccount;
  await act(async () =>
    root.render(
      <CwlReturnStatus account={account} seasonId="1" open={false} />,
    ),
  );
  expect(request).not.toHaveBeenCalled();
  await act(async () =>
    root.render(<CwlReturnStatus account={account} seasonId="1" open />),
  );
  expect(request).toHaveBeenCalledTimes(1);
  expect(request.mock.calls[0][0]).toContain("/return-status?tag=%23FWA");
  await act(async () =>
    root.render(
      <CwlReturnStatus account={account} seasonId="1" open={false} />,
    ),
  );
  await act(async () =>
    resolve({ tag: "#FWA", return_status: { state: "away", away_days: null } }),
  );
  expect(host.textContent).not.toContain("Still away");
});

it("keeps declaration removal hidden without its grant", async () => {
  request.mockResolvedValue({
    count: 1,
    months: ["2027-01"],
    items: [{ cycle: "2027-01", revision: 1 }],
  });
  await act(async () =>
    root.render(
      <DeclarationMissHistory
        tag="#OWN"
        canRemove={false}
        busy={false}
        removeId=""
        removeReason=""
        setRemoveId={vi.fn()}
        setRemoveReason={vi.fn()}
        leaveDraft={(work) => work()}
        run={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("Jan 2027");
  expect(host.querySelector("form")).toBeNull();
  expect(
    [...host.querySelectorAll("button")].some((button) =>
      button.textContent?.includes("Remove"),
    ),
  ).toBe(false);
});

it("uses the existing season month fallback and marks an unknown cycle unavailable without reading", async () => {
  request.mockResolvedValue({ accounts: [] });
  function Probe({ label }: { label: string }) {
    const data = useDeclarationMisses(["#A"], seasonMonth({ label }));
    return <span>{data.cycleMissing ? "Month unavailable" : "Resolved"}</span>;
  }
  await act(async () => root.render(<Probe label="January 2027" />));
  expect(request.mock.calls[0][0]).toContain("before_cycle=2027-01");
  request.mockClear();
  await act(async () => root.render(<Probe label="Draft month" />));
  expect(host.textContent).toBe("Month unavailable");
  expect(request).not.toHaveBeenCalled();
});

it("submits only visible Left family flags for a non-FWA legacy review", async () => {
  let current: ReturnType<typeof useInfractionDraft>;
  function Probe() {
    current = useInfractionDraft(
      {
        flags: ["missed_sync", "lingering", "left_family"],
        override_reason: "Reviewed",
      },
      false,
    );
    return null;
  }
  await act(async () => root.render(<Probe />));
  expect(current!.flags).toEqual(["left_family"]);
  expect(current!.dirty).toBe(false);
});

it("labels CWL war strikes with proven cycle and day fields", () => {
  expect(
    cwlStrikeLabel({
      source: "cwl",
      reason: "CWL attack missed",
      cwl_cycle: "2027-01",
      cwl_day: 3,
    }),
  ).toBe("CWL · Missed attack · Jan 2027 · Day 3");
  expect(cwlStrikeLabel({ source: "cwl", cwl_day: 99 })).toBe(
    "CWL · Missed attack",
  );
});

it("recovers the saved-strike warning on open and rejects a stale revision", async () => {
  const account = {
    tag: "#FWA",
    fwa_member: true,
    fwa_membership_known: true,
    return_status: { state: "unknown", away_days: null },
  } as RaffleAccount;
  const warn = vi.fn();
  request.mockResolvedValue({
    tag: "#FWA",
    revision: 4,
    return_status: { state: "away", away_days: null },
    strike_warning: "Strike not saved",
    strike_warning_tag: "#FWA",
  });
  await act(async () =>
    root.render(
      <CwlReturnStatus
        account={account}
        seasonId="1"
        revision={4}
        onStrikeWarning={warn}
      />,
    ),
  );
  expect(warn).toHaveBeenLastCalledWith("Strike not saved");
  expect(host.textContent).toBe("Still away");
  warn.mockClear();
  await act(async () =>
    root.render(
      <CwlReturnStatus
        account={account}
        seasonId="1"
        revision={5}
        onStrikeWarning={warn}
      />,
    ),
  );
  expect(warn).not.toHaveBeenCalledWith("Strike not saved");
  expect(host.textContent).toBe("");
});

it("reads pending strike metadata for an open account after its FWA list entry is removed", async () => {
  request.mockResolvedValue({
    tag: "#PYY",
    revision: 4,
    return_status: { state: "unknown", away_days: null },
    strike_warning: "Strike not saved",
    strike_warning_tag: "#PYY",
  });
  const warn = vi.fn();
  await act(async () =>
    root.render(
      <CwlReturnStatus
        account={{ tag: "#PYY", fwa_member: false } as RaffleAccount}
        seasonId="1"
        revision={4}
        onStrikeWarning={warn}
      />,
    ),
  );
  expect(request).toHaveBeenCalledTimes(1);
  expect(warn).toHaveBeenLastCalledWith("Strike not saved");
  expect(host.textContent).toBe("");
});

it("enables an explicit retry after recovering a saved review whose strike is absent", async () => {
  const { default: BonusCandidateReview } =
    await import("./BonusCandidateReview");
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  request.mockResolvedValue({
    tag: "#FWA",
    revision: 4,
    return_status: { state: "away", away_days: null },
    strike_warning: "Strike not saved",
    strike_warning_tag: "#FWA",
  });
  const save = vi.fn().mockResolvedValue(true);
  const account = {
    tag: "#FWA",
    player_name: "FifteenCharName",
    fwa_member: true,
    fwa_membership_known: true,
    bonus_review: { flags: ["lingering"], override_reason: "" },
  } as RaffleAccount;
  await act(async () =>
    root.render(
      <BonusCandidateReview
        account={account}
        seasonId="1"
        revision={4}
        trigger={null}
        busy={false}
        error=""
        onCancel={vi.fn()}
        onDirty={vi.fn()}
        onSave={save}
      />,
    ),
  );
  expect(save).not.toHaveBeenCalled();
  const retry = [
    ...document.querySelectorAll<HTMLButtonElement>("button"),
  ].find((button) => button.textContent === "Retry strike")!;
  expect(retry).toBeTruthy();
  expect(retry.disabled).toBe(false);
  await act(async () => retry.click());
  expect(save).toHaveBeenCalledWith(["lingering"], "", [], true);
});

it.each([true, false])(
  "preserves visible drafts through membership transition from known=%s",
  async (known) => {
    let current: ReturnType<typeof useInfractionDraft>;
    const review = {
      flags: ["missed_sync", "lingering", "left_family"],
      override_reason: "Saved",
    };
    function Probe({ member, ready }: { member: boolean; ready: boolean }) {
      current = useInfractionDraft(review, member, ready);
      return null;
    }
    await act(async () => root.render(<Probe member={true} ready={known} />));
    await act(async () => current!.setReason("Typed reason"));
    if (known)
      await act(async () => current!.setFlags(["lingering", "left_family"]));
    await act(async () => root.render(<Probe member={false} ready={true} />));
    expect(current!.flags).toEqual(["left_family"]);
    expect(current!.clearFlags).toEqual([]);
    expect(current!.reason).toBe("Typed reason");
    await act(async () => current!.setFlags([]));
    expect(current!.flags).toEqual([]);
    expect(current!.clearFlags).toEqual(["left_family"]);
    expect(review.flags).toEqual(["missed_sync", "lingering", "left_family"]);
  },
);
