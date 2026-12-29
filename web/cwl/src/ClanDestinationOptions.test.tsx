import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import ClanDestinationOptions, {
  rosterDestinationMenuOptions,
} from "./ClanDestinationOptions";
import type { RosterClan } from "./roster";
const host = (
  tag: string,
  pool: RosterClan["pool"],
  archived = false,
): RosterClan => ({
  tag,
  name: tag,
  pool,
  archived,
  capacity: 15,
  effective_capacity: 15,
  assigned_count: 0,
  min_weight: null,
  max_weight: null,
});
const clans = [
  host("Main host", "main"),
  host("Lazy host", "lazy"),
  host("Uncategorized", null),
  host("Archived", "lazy", true),
];
describe("Lazy hosting destinations", () => {
  it("shows only active Lazy hosts", () => {
    const html = renderToStaticMarkup(
      <select>
        <ClanDestinationOptions clans={clans} pool="lazy" />
      </select>,
    );
    expect(html).toContain("Lazy host");
    for (const name of [
      "Main host",
      "Uncategorized",
      "Archived",
      "Main CWL",
      "Group not set",
    ])
      expect(html).not.toContain(name);
  });
  it("preserves an existing out-of-group placement without offering it as a destination", () => {
    const html = renderToStaticMarkup(
      <select>
        <ClanDestinationOptions clans={clans} pool="lazy" current="Main host" />
      </select>,
    );
    expect(html).toContain('disabled="">Current placement (not a Lazy host)');
    expect(html).not.toContain("Main CWL");
  });
  it("keeps Main behavior and full-clan protection", () => {
    const html = renderToStaticMarkup(
      <select>
        <ClanDestinationOptions
          clans={[
            ...clans,
            { ...host("Full Lazy", "lazy"), assigned_count: 15 },
          ]}
          pool="main"
        />
      </select>,
    );
    expect(html).toContain("Main CWL");
    expect(html).toContain("Lazy CWL");
    expect(html).toContain('value="Full Lazy" disabled=""');
  });
});

it("labels null capacity without Full or the fallback while retaining the business limit", () => {
  const clan = {
    ...host("Unset", "main"),
    capacity: null,
    effective_capacity: 50,
    assigned_count: 51,
  };
  const html = renderToStaticMarkup(
    <select>
      <ClanDestinationOptions clans={[clan]} pool="main" />
    </select>,
  );
  expect(html).toContain("51 · Not set up");
  expect(html).not.toContain("/50");
  expect(html).not.toContain("Full");
  expect(html).toContain('disabled=""');
});

it("uses Not set up in the shared Details clan-menu data", () => {
  const clan = {
    ...host("Unset", "main"),
    capacity: null,
    effective_capacity: 50,
    assigned_count: 1,
  };
  const options = rosterDestinationMenuOptions([clan], "main");
  expect(options).toEqual([
    { value: "Unset", label: "Unset · 1 · Not set up", disabled: false },
  ]);
  expect(
    rosterDestinationMenuOptions([{ ...clan, assigned_count: 51 }], "main")[0],
  ).toEqual({
    value: "Unset",
    label: "Unset · 51 · Not set up",
    disabled: true,
  });
});
