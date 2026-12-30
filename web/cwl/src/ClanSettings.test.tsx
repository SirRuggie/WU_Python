// @vitest-environment happy-dom
import { readFileSync } from "node:fs";
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanSettings, { ClanSettingsEditor } from "./ClanSettings";
import { poolChangeReason, settingsClans } from "./clanSettingsModel";
import { ApiError } from "./api";
import type { RosterClan } from "./roster";
const clan: RosterClan = {
  tag: "#P2Y",
  name: "Amber Knights",
  pool: "main",
  capacity: 15,
  effective_capacity: 15,
  assigned_count: 16,
  min_weight: 150000,
  max_weight: 170000,
  archived: false,

  cwl_league: "Master League II",
};
let root: Root, host: HTMLDivElement;
const button = (text: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find((e) =>
    e.textContent?.includes(text),
  )!;
const type = async (label: string, value: string) => {
  const input = [...document.querySelectorAll<HTMLInputElement>("input")].find(
    (e) =>
      document.querySelector(`label[for="${e.id}"]`)?.textContent === label,
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  HTMLElement.prototype.scrollIntoView = vi.fn();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
it("shows no-pool clans in both tabs, excludes archived and other-pool clans", () => {
  const unset = { ...clan, tag: "unset", pool: null },
    lazy = { ...clan, tag: "lazy", pool: "lazy" as const };
  const list = [clan, unset, lazy, { ...clan, tag: "old", archived: true }];
  expect(settingsClans(list, "main").map((c) => c.tag)).toEqual([
    clan.tag,
    "unset",
  ]);
  expect(settingsClans(list, "lazy").map((c) => c.tag)).toEqual([
    "unset",
    "lazy",
  ]);
  expect(poolChangeReason(clan, "lazy")).toContain(
    "16 players are assigned here",
  );
  expect(poolChangeReason({ ...clan, assigned_count: 0 }, "lazy")).toBe("");
  expect(poolChangeReason(unset, "lazy")).toBe("");
});
it("opens on row tap, focuses Close, respects dirty close guard and writes only on Save without lower_league", async () => {
  let dirty = false;
  const leave = vi.fn(() => !dirty),
    save = vi.fn().mockResolvedValue(true);
  await act(async () =>
    root.render(
      <ClanSettings
        clans={[clan]}
        pool="main"
        archived={false}
        busy={false}
        onPoolChange={() => {}}
        onDirty={(v) => {
          dirty = v;
        }}
        onLeave={leave}
        onSave={save}
      />,
    ),
  );
  await act(async () => button("Amber Knights").click());
  expect(document.activeElement?.getAttribute("aria-label")).toBe(
    "Close panel",
  );
  for (const label of ["Main CWL", "15v15"]) {
    await act(async () =>
      [...document.querySelectorAll<HTMLButtonElement>(".roster-menu-trigger")]
        .find((item) => item.textContent?.includes(label))!
        .click(),
    );
    const options = [...document.querySelectorAll('[role="menuitem"]')];
    expect(options.length).toBe(2);
    expect(options.map((item) => item.textContent).join(" ")).not.toContain(
      "Not set",
    );
    await act(async () =>
      [
        ...document.querySelectorAll<HTMLButtonElement>(
          '[aria-label="Close panel"]',
        ),
      ]
        .at(-1)!
        .click(),
    );
  }
  expect(document.querySelector("button [role=progressbar]")).toBeNull();
  expect(document.querySelector("button div")).toBeNull();
  for (const input of document.querySelectorAll("input")) {
    expect(
      document.getElementById(input.getAttribute("aria-describedby")!)
        ?.textContent,
    ).toContain("full weight or thousands");
  }
  await type("Minimum weight", "151");
  await act(async () => button("Close").click());
  expect(leave).toHaveBeenCalled();
  expect(document.querySelector("dialog")).not.toBeNull();
  expect(save).not.toHaveBeenCalled();
  await act(async () => button("Save settings").click());
  expect(save).toHaveBeenCalledWith(clan, {
    pool: "main",
    capacity: 15,
    min_weight: 151000,
    max_weight: 170000,
  });
});
it("archived settings are view-only with no save or inputs", async () => {
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        archived
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={vi.fn()}
      />,
    ),
  );
  expect(document.body.textContent).toContain(
    "Archived season · settings are read-only.",
  );
  expect(document.querySelectorAll("input")).toHaveLength(0);
  expect(button("Save settings")).toBeUndefined();
});
it("shows inclusive wording and a non-blocking same-pool shared-boundary note", async () => {
  const peer = {
    ...clan,
    tag: "#PEER",
    name: "Lazy.128",
    min_weight: 170000,
    max_weight: 179000,
  };
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={{ ...clan, name: "Lazy.127" }}
        clans={[clan, peer, { ...peer, tag: "#OTHER", pool: "lazy" }]}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={vi.fn()}
      />,
    ),
  );
  expect(document.body.textContent).toContain("Range: 150k–170k");
  expect(document.body.textContent).not.toContain("Includes 150k");
  expect(document.body.textContent).toContain(
    "170k fits both Lazy.127 and Lazy.128.",
  );
  expect(button("Save settings").disabled).toBe(true);
  await type("Maximum weight", "171");
  expect(document.body.textContent).not.toContain("fits both");
  expect(button("Save settings").disabled).toBe(false);
});
it("requires both setup fields and preserves stale edits", async () => {
  const props = {
    busy: false,
    archived: false,
    trigger: null,
    onClose: () => true,
    onDirty: vi.fn(),
    onSave: vi.fn(),
  };
  await act(async () =>
    root.render(
      <ClanSettingsEditor {...props} clan={{ ...clan, pool: null }} />,
    ),
  );
  expect(button("Set up clan").disabled).toBe(true);
  await type("Minimum weight", "152");
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        {...props}
        clan={{ ...clan, pool: null, min_weight: 153000 }}
      />,
    ),
  );
  expect(document.body.textContent).toContain(
    "Hosting clans changed elsewhere",
  );
  const conflict = document.querySelector(".clan-settings-panel [role=alert]");
  expect(document.activeElement).toBe(conflict);
  expect(button("Set up clan").disabled).toBe(true);
  await act(async () => button("Use latest settings").click());
  expect(document.activeElement).toBe(
    document.querySelector(".clan-settings-panel h2"),
  );
});
it("explains disabled pool choices and never submits via a disabled option", async () => {
  const save = vi.fn();
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={save}
      />,
    ),
  );
  await act(async () => button("Main CWL").click());
  const option = [
    ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
  ].find((e) => e.textContent?.includes("Lazy CWL"))!;
  expect(option.getAttribute("aria-disabled")).toBe("true");
  expect(option.textContent).toContain(
    "Cannot move to Lazy CWL: 16 players are assigned here. Assign them elsewhere first.",
  );
  await act(async () => option.click());
  expect(save).not.toHaveBeenCalled();
});
it("shows save failures inside the panel and blocks duplicate submissions", async () => {
  let finish!: (reason: Error) => void;
  const save = vi.fn(
    () =>
      new Promise<boolean>((_resolve, reject) => {
        finish = reject;
      }),
  );
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={save}
      />,
    ),
  );
  await type("Minimum weight", "152");
  await act(async () => {
    button("Save settings").click();
    button("Save settings").click();
  });
  expect(save).toHaveBeenCalledTimes(1);
  await act(async () =>
    finish(new Error("Another staff member changed this roster.")),
  );
  expect(document.querySelector("dialog")!.textContent).toContain(
    "Another staff member changed this roster.",
  );
  expect(button("Save settings").disabled).toBe(false);
});
it("zero shows an inline error and disables Save; blank is allowed; e and negatives are rejected", async () => {
  const save = vi.fn().mockResolvedValue(true);
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={save}
      />,
    ),
  );
  await type("Minimum weight", "0");
  expect(document.body.textContent).toContain(
    "Enter a weight above 0, or leave blank for no limit.",
  );
  expect(button("Save settings").disabled).toBe(true);
  await type("Minimum weight", "");
  await type("Maximum weight", "");
  expect(button("Save settings").disabled).toBe(false);
  expect(document.body.textContent).toContain("Range: Any weight");
  await type("Minimum weight", "1e3");
  await type("Maximum weight", "-1");
  expect([...document.querySelectorAll("input")].map((e) => e.value)).toEqual([
    "",
    "",
  ]);
  await act(async () => button("Save settings").click());
  expect(save).toHaveBeenCalledWith({
    pool: "main",
    capacity: 15,
    min_weight: null,
    max_weight: null,
  });
});
it("validates ranges live and shows changed-only impact with missing weights excluded", async () => {
  const accounts = [149000, 150000, 168000, 169000, 170000, null].map(
    (effective_weight, index) => ({
      tag: String(index),
      player_name: `Player ${index}`,
      assigned_clan_tag: clan.tag,
      effective_weight,
    }),
  ) as import("./roster").RosterAccount[];
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        accounts={accounts}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={vi.fn()}
      />,
    ),
  );
  expect(document.querySelector(".clan-settings-impact")).toBeNull();
  await type("Maximum weight", "150");
  expect(button("Save settings").disabled).toBe(true);
  expect(document.body.textContent).toContain(
    "The maximum weight must be more than",
  );
  await type("Maximum weight", "169");
  expect(document.body.textContent).toContain(
    "1 more assigned player would be outside the range",
  );
  expect(button("Save settings").disabled).toBe(false);
  await type("Maximum weight", "168");
  expect(
    document.querySelector(".clan-settings-impact summary")?.textContent,
  ).toBe("2 more assigned players would be outside the range");
  await type("Minimum weight", "148");
  expect(
    document.querySelector(".clan-settings-impact summary")?.textContent,
  ).toBe(
    "2 more assigned players would be outside the range · 1 would move inside",
  );
  expect(document.querySelectorAll(".clan-settings-impact li")).toHaveLength(3);
  await type("Maximum weight", "170");
  expect(
    document.querySelector(".clan-settings-impact summary")?.textContent,
  ).toBe("1 would move inside");
  await type("Minimum weight", "150");
  expect(document.querySelector(".clan-settings-impact")).toBeNull();
  await act(async () => button("15v15").click());
  await act(async () =>
    [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
      .find((item) => item.textContent === "30v30")!
      .click(),
  );
  expect(document.querySelector(".clan-settings-impact")).toBeNull();
});

it("saving an empty clan in another pool offers View and switches to its highlighted row", async () => {
  function Harness() {
    const [pool, setPool] = useState<"main" | "lazy">("main");
    const [current, setClan] = useState({ ...clan, assigned_count: 0 });
    return (
      <ClanSettings
        clans={[current]}
        pool={pool}
        archived={false}
        busy={false}
        onPoolChange={setPool}
        onDirty={() => {}}
        onLeave={() => true}
        onSave={async (_, rules) => {
          setClan({ ...current, ...rules });
          return true;
        }}
      />
    );
  }
  await act(async () => root.render(<Harness />));
  await act(async () => button("Amber Knights").click());
  await act(async () => button("Main CWL").click());
  const lazy = [
    ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
  ].find((e) => e.textContent === "Lazy CWL")!;
  await act(async () => lazy.click());
  await act(async () => button("Save settings").click());
  expect(document.body.textContent).toContain(
    "Amber Knights moved to Lazy CWL",
  );
  expect(document.querySelector(".clan-settings-row")).toBeNull();
  await act(async () => button("View").click());
  expect(
    document.querySelector(".clan-settings-row.is-selected")?.textContent,
  ).toContain("Amber Knights");
  const css = readFileSync("src/ClanSettings.css", "utf8");
  expect(css).toMatch(
    /\.clan-settings-row\.is-selected\s*\{\s*border-color: var\(--roster-gold\)/,
  );
  expect(document.querySelector(".clan-settings-moved")).toBeNull();
  await act(async () => button("Amber Knights").click());
  expect(document.querySelector(".clan-settings-row.is-selected")).toBeNull();
  expect(document.querySelector(".clan-settings-impact")).toBeNull();
});
it("blocks a previously chosen pool if assigned players arrive during editing", async () => {
  const props = {
    busy: false,
    archived: false,
    trigger: null,
    onClose: () => true,
    onDirty: vi.fn(),
    onSave: vi.fn(),
  };
  await act(async () =>
    root.render(
      <ClanSettingsEditor {...props} clan={{ ...clan, assigned_count: 0 }} />,
    ),
  );
  await act(async () => button("Main CWL").click());
  const lazy = [
    ...document.querySelectorAll<HTMLElement>('[role="menuitem"]'),
  ].find((e) => e.textContent === "Lazy CWL")!;
  await act(async () => lazy.click());
  await act(async () =>
    root.render(<ClanSettingsEditor {...props} clan={clan} />),
  );
  expect(button("Save settings").disabled).toBe(true);
  expect(
    document.querySelector(".clan-settings-panel > .action-panel-content")
      ?.textContent,
  ).toContain("Cannot move to Lazy CWL: 16 players are assigned here.");
  expect(props.onSave).not.toHaveBeenCalled();
});

it("puts the archived notice first in the list at muted 12px", async () => {
  await act(async () =>
    root.render(
      <ClanSettings
        clans={[clan]}
        pool="main"
        archived
        busy={false}
        onPoolChange={() => {}}
        onDirty={() => {}}
        onLeave={() => true}
        onSave={vi.fn()}
      />,
    ),
  );
  expect(
    document.querySelector(".clan-settings-list")?.firstElementChild
      ?.textContent,
  ).toBe("Archived season · settings are read-only.");
  const css = readFileSync("src/ClanSettings.css", "utf8");
  expect(css).toMatch(
    /\.clan-settings-panel \.clan-settings-archived\s*\{\s*font-size: var\(--wu-text-xs\);\s*color: var\(--roster-text-muted\)/,
  );
  const tokens = readFileSync("src/tokens.css", "utf8");
  expect(tokens).toMatch(/--wu-text-xs:\s*12px\s*;/);
  expect(
    readFileSync("src/main.tsx", "utf8").match(
      /^import\s+["']([^"']+)["'];?/m,
    )?.[1],
  ).toBe("./tokens.css");
});

it("hides the weight-unit description using always-imported roster CSS, without the Bonus chunk", async () => {
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={vi.fn()}
      />,
    ),
  );
  const unit = document.querySelector(".clan-settings-panel .sr-only")!;
  expect(unit.textContent).toBe(
    "Enter full weight or thousands, for example 155k.",
  );
  const css = readFileSync("src/rosterUi/primitives.css", "utf8");
  const rule = css.match(/\.roster-ui \.sr-only\s*\{([^}]+)\}/)?.[1];
  expect(rule).toBeDefined();
  for (const declaration of [
    "position: absolute",
    "width: 1px",
    "height: 1px",
    "margin: -1px",
    "overflow: hidden",
    "clip-path: inset(50%)",
    "white-space: nowrap",
  ])
    expect(rule).toContain(declaration);
  expect(readFileSync("src/rosterUi/primitives.tsx", "utf8")).toContain(
    'import "./primitives.css"',
  );
  expect(readFileSync("src/ClanSettings.tsx", "utf8")).toContain(
    'from "./rosterUi/primitives"',
  );
});

it("keeps highlighted hosting feedback below the shared top bar", () => {
  const css = readFileSync("src/ClanSettings.css", "utf8");
  const rule = css.match(
    /\.clan-settings-notice\.is-highlighted\s*\{([^}]+)\}/,
  )?.[1];
  expect(rule).toContain("position: sticky");
  expect(rule).toContain("var(--wu-topbar-h, 0px)");
  expect(rule).toContain("background: var(--wu-surface)");
});

it.each(["155", "155k", "155K", "155000", "155,000"])(
  "normalizes Hosting range %s to the same explicit-save payload",
  async (input) => {
    const save = vi.fn().mockResolvedValue(true),
      dirty = vi.fn();
    await act(async () =>
      root.render(
        <ClanSettingsEditor
          clan={clan}
          archived={false}
          busy={false}
          trigger={null}
          onClose={() => true}
          onDirty={dirty}
          onSave={save}
        />,
      ),
    );
    await type("Minimum weight", input);
    expect(dirty).toHaveBeenLastCalledWith(true);
    expect(save).not.toHaveBeenCalled();
    expect(document.body.textContent).toContain("Range: 155k–170k");
    await act(async () => button("Save settings").click());
    expect(save).toHaveBeenCalledExactlyOnceWith({
      pool: "main",
      capacity: 15,
      min_weight: 155000,
      max_weight: 170000,
    });
  },
);

it("renders saved Hosting limits with k while keeping typed drafts editable and reloaded values exact", async () => {
  const save = vi.fn().mockResolvedValue(true);
  const render = (min_weight: number, max_weight: number) =>
    root.render(
      <ClanSettingsEditor
        clan={{ ...clan, min_weight, max_weight }}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={save}
      />,
    );
  await act(async () => render(155000, 174001));
  const inputs = () =>
    [
      ...document.querySelectorAll<HTMLInputElement>(
        ".clan-settings-weight-input input",
      ),
    ].map((input) => input.value);
  expect(inputs()).toEqual(["155k", "174.001k"]);
  expect(button("Save settings").disabled).toBe(true);
  await type("Minimum weight", "156000");
  expect(inputs()).toEqual(["156000", "174.001k"]);
  await act(async () => button("Save settings").click());
  expect(save).toHaveBeenCalledExactlyOnceWith({
    pool: "main",
    capacity: 15,
    min_weight: 156000,
    max_weight: 174001,
  });
  await act(async () => root.unmount());
  root = createRoot(host);
  await act(async () => render(156000, 174001));
  expect(inputs()).toEqual(["156k", "174.001k"]);
});

it("shows the approved 409 text inside the open editor and retains typed settings for an explicit retry", async () => {
  const save = vi
    .fn()
    .mockRejectedValueOnce(
      new ApiError("The roster changed. Refresh before you edit.", 409),
    )
    .mockResolvedValueOnce(true);
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        archived={false}
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={save}
      />,
    ),
  );
  await type("Minimum weight", "155000");
  await act(async () => button("Save settings").click());
  const panel = document.querySelector("dialog")!;
  expect(panel.querySelector('[role="alert"]')?.textContent).toBe(
    "Another person changed the roster. Check your settings and save again.",
  );
  expect(document.activeElement).toBe(panel.querySelector('[role="alert"]'));
  expect(panel.textContent).not.toContain("Refresh before you edit");
  expect(
    panel.querySelector<HTMLInputElement>(".clan-settings-weight-input input")
      ?.value,
  ).toBe("155000");
  expect(save).toHaveBeenCalledTimes(1);
  await act(async () => button("Save settings").click());
  expect(save).toHaveBeenCalledTimes(2);
  expect(save.mock.calls[1][0].min_weight).toBe(155000);
});

it("stacks compound panel notices without changing LoadError's row flex direction", () => {
  const css = readFileSync("src/ClanSettings.css", "utf8");
  expect(css).not.toMatch(/\.clan-settings-panel \.notice\s*\{/);
  expect(css).toMatch(
    /\.clan-settings-panel \.notice:not\(\.load-error\)\s*\{[^}]*flex-direction: column/,
  );
  const loadError = readFileSync("src/LoadError.css", "utf8");
  expect(loadError).toContain("flex: 1 1 220px");
});

it("keeps the archived-clan notice focused inside the read-only editor", async () => {
  const save = vi.fn();
  await act(async () =>
    root.render(
      <ClanSettingsEditor
        clan={clan}
        onArchiveChanged={async () => {}}
        onArchiveBusy={() => {}}
        archived={false}
        clanUnavailable
        busy={false}
        trigger={null}
        onClose={() => true}
        onDirty={() => {}}
        onSave={save}
      />,
    ),
  );
  const alert = document.querySelector(".clan-settings-panel [role=alert]");
  expect(alert?.textContent).toContain("archived or removed by another person");
  expect(document.activeElement).toBe(alert);
  expect(button("Save settings")).toBeUndefined();
  expect(button("Archive hosting clan")).toBeUndefined();
  expect(document.body.textContent).not.toContain(
    "Assign them elsewhere first",
  );
  expect(save).not.toHaveBeenCalled();
});

it("focuses one settings conflict when a failed save is followed by a background refresh", async () => {
  const save = vi.fn().mockRejectedValue(new ApiError("Conflict", 409));
  const props = {
    archived: false,
    busy: false,
    trigger: null,
    onClose: () => true,
    onDirty: () => {},
    onSave: save,
  };
  await act(async () =>
    root.render(<ClanSettingsEditor {...props} clan={clan} />),
  );
  await type("Minimum weight", "155");
  await act(async () => button("Save settings").click());
  expect(
    document.querySelectorAll(".clan-settings-panel [role=alert]"),
  ).toHaveLength(1);
  await act(async () =>
    root.render(
      <ClanSettingsEditor {...props} clan={{ ...clan, min_weight: 153000 }} />,
    ),
  );
  const alerts = document.querySelectorAll(".clan-settings-panel [role=alert]");
  expect(alerts).toHaveLength(1);
  expect(alerts[0].textContent).toContain("Hosting clans changed elsewhere");
  expect(document.activeElement).toBe(alerts[0]);
  expect(button("Save settings").disabled).toBe(true);
});

it("retains a dirty editor and focused explanation when its clan disappears during refresh", async () => {
  const render = (clans: RosterClan[]) =>
    act(async () =>
      root.render(
        <ClanSettings
          clans={clans}
          pool="main"
          archived={false}
          busy={false}
          onPoolChange={() => {}}
          onDirty={() => {}}
          onLeave={() => true}
          onSave={async () => true}
        />,
      ),
    );
  await render([clan]);
  await act(async () =>
    host.querySelector<HTMLButtonElement>("[data-clan]")!.click(),
  );
  await type("Minimum weight", "155");
  await render([]);
  const panel = document.querySelector(".clan-settings-panel");
  expect(panel).not.toBeNull();
  const alert = panel!.querySelector("[role=alert]");
  expect(alert?.textContent).toContain("archived or removed by another person");
  expect(document.activeElement).toBe(alert);
});

it("retains an invalidated pending save when its draft is reverted before a 409 refresh", async () => {
  let reject!: (error: Error) => void;
  const save = vi.fn(
    () =>
      new Promise<boolean>((_resolve, fail) => {
        reject = fail;
      }),
  );
  const render = (clans: RosterClan[]) =>
    act(async () =>
      root.render(
        <ClanSettings
          clans={clans}
          pool="main"
          archived={false}
          busy={false}
          onPoolChange={() => {}}
          onDirty={() => {}}
          onLeave={() => true}
          onSave={save}
        />,
      ),
    );
  await render([clan]);
  await act(async () =>
    host.querySelector<HTMLButtonElement>("[data-clan]")!.click(),
  );
  await type("Minimum weight", "155");
  await act(async () => button("Save settings").click());
  expect(save).toHaveBeenCalledTimes(1);
  await type("Minimum weight", "150");
  await render([]);
  const notice = document.querySelector(".clan-settings-panel [role=alert]");
  expect(notice?.textContent).toContain(
    "archived or removed by another person",
  );
  await act(async () => reject(new ApiError("Clan unavailable", 409)));
  await render([]);
  const retained = document.querySelector(".clan-settings-panel [role=alert]");
  expect(retained).not.toBeNull();
  expect(document.activeElement).toBe(retained);
  expect(
    document.querySelectorAll(".clan-settings-panel [role=alert]"),
  ).toHaveLength(1);
});

it("closes an invalidated read-only editor without the unsaved settings guard", async () => {
  const leave = vi.fn(() => true);
  const render = (clans: RosterClan[]) =>
    act(async () =>
      root.render(
        <ClanSettings
          clans={clans}
          pool="main"
          archived={false}
          busy={false}
          onPoolChange={() => {}}
          onDirty={() => {}}
          onLeave={leave}
          onSave={async () => true}
        />,
      ),
    );
  await render([clan]);
  await act(async () =>
    host.querySelector<HTMLButtonElement>("[data-clan]")!.click(),
  );
  await type("Minimum weight", "155");
  await render([]);
  leave.mockReturnValue(false);
  leave.mockClear();
  const dialog = document.querySelector(".clan-settings-panel")!;
  await act(async () =>
    dialog.dispatchEvent(new Event("cancel", { cancelable: true })),
  );
  expect(document.querySelector(".clan-settings-panel")).toBeNull();
  expect(leave).not.toHaveBeenCalled();
});
