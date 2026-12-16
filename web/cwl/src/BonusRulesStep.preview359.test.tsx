// @vitest-environment happy-dom
import { act, createRef, type ComponentProps } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import BonusRulesStep from "./BonusRulesStep";
let host: HTMLDivElement;
let root: Root;
function props(ready = true): ComponentProps<typeof BonusRulesStep> {
  return {
    pool: "main",
    sitOutMonths: 0,
    lines: [],
    fix: () => null,
    locked: false,
    minimum: "4",
    minimumSource: "2026-11",
    minimumInput: createRef(),
    minimumPreview: false,
    canSaveMinimum: false,
    onMinimum: vi.fn(),
    onSaveMinimum: vi.fn(),
    allowance: {
      status: ready ? "ready" : "pending",
      total: ready ? 5 : null,
      base: 2,
      wins: 3,
      completed_wars: 5,
      rounds: 5,
      league: "Gold League I",
      team_size: 15,
      rules_version: "fixture",
      reason: "Fixture allowance",
    },
    leagueMissing: false,
    slots: "",
    manualCount: false,
    countReady: ready,
    countInput: createRef(),
    countDetails: createRef(),
    onSlots: vi.fn(),
    onManualCount: vi.fn(),
    accounts: [],
    chipMinimum: 4,
    meetsRule: 0,
    listBusy: false,
    addCandidate: null,
  };
}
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
it.each([true, false])(
  "defaults source disclosure from automatic readiness (%s)",
  async (ready) => {
    const config = props(ready);
    await act(async () => root.render(<BonusRulesStep {...config} />));
    expect(host.querySelector("details")!.open).toBe(!ready);
    expect(host.textContent).toContain("Enter the count by hand");
    expect(host.textContent).toContain(
      "Only if the count above did not load or is wrong.",
    );
    expect(
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked,
    ).toBe(false);
    expect(host.textContent).toContain(
      "Applies to all Main clans, this season and later.",
    );
    expect(host.textContent).toMatch(/From Nov 2026/);
    expect(config.onManualCount).not.toHaveBeenCalled();
  },
);
it("explicit manual selection changes only the existing count control", async () => {
  const config = props();
  await act(async () => root.render(<BonusRulesStep {...config} />));
  await act(async () =>
    host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click(),
  );
  expect(config.onManualCount).toHaveBeenCalledWith(true);
  expect(config.onSaveMinimum).not.toHaveBeenCalled();
});
