// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanRulesFields from "./ClanRulesFields";
import type { ClanRulesDraft } from "./clanSettingsModel";
import type { RosterClan } from "./roster";

const clan: RosterClan = {
  tag: "#P2Y",
  name: "Fixture clan",
  pool: "main",
  capacity: 15,
  effective_capacity: 15,
  assigned_count: 0,
  min_weight: 150000,
  max_weight: 170000,
  archived: false,
  cwl_league: "Master League II",
};
let root: Root;
let host: HTMLDivElement;
const scroll = vi.fn();
const initial: ClanRulesDraft = {
  pool: "main",
  capacity: "15",
  min: "150",
  max: "170",
};

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLElement.prototype.scrollIntoView = scroll;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  scroll.mockClear();
});

async function render(draft: ClanRulesDraft) {
  await act(async () => {
    root.render(
      <ClanRulesFields
        clan={clan}
        clans={[clan]}
        draft={draft}
        onChange={() => {}}
        busy={false}
      />,
    );
  });
}

it("places range errors below both fields and links the maximum input to them", async () => {
  await render({ ...initial, min: "180" });
  const pair = host.querySelector(".clan-settings-weights")!;
  const inputs = pair.querySelectorAll("input");
  const errors = host.querySelector(".clan-settings-weight-errors")!;
  expect(pair.contains(errors)).toBe(false);
  expect(errors.previousElementSibling).toBe(pair);
  expect(inputs[0].getAttribute("aria-invalid")).toBe("false");
  expect(inputs[1].getAttribute("aria-invalid")).toBe("true");
  const described = inputs[1].getAttribute("aria-describedby")!.split(" ");
  expect(
    described.map((id) => document.getElementById(id)?.textContent),
  ).toContain("The maximum weight must be more than the minimum weight.");
  expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
});

it("keeps both validation descriptions when both inputs are invalid and clears them after correction", async () => {
  await render({ ...initial, min: "0", max: "0" });
  const inputs = host.querySelectorAll(".clan-settings-weights input");
  for (const input of inputs) {
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const ids = input.getAttribute("aria-describedby")!.split(" ");
    expect(ids).toHaveLength(2);
    expect(document.getElementById(ids[0])?.textContent).toContain("thousands");
    expect(document.getElementById(ids[1])?.textContent).toContain("above 0");
  }
  expect(host.querySelectorAll(".clan-settings-weight-errors p")).toHaveLength(
    2,
  );
  await render(initial);
  expect(host.querySelector(".clan-settings-weight-errors")).toBeNull();
  expect(host.querySelectorAll('[aria-invalid="true"]')).toHaveLength(0);
  expect(scroll).toHaveBeenCalledTimes(1);
});
