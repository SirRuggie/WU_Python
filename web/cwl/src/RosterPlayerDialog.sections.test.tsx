// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, it, expect, vi } from "vitest";
import RosterPlayerDialog from "./RosterPlayerDialog";
import { DashboardPermissions } from "./DashboardPermissions";
import type { RosterAccount, RosterSnapshot } from "./roster";
const account = {
  tag: "#P028YU9Q",
  player_name: "Amber",
  town_hall: 18,
  pool: "main",
  user_id: "",
  kept: true,
  assigned_clan_tag: "#CLAN",
  manual_weight: 125000,
  effective_weight: 125000,
  source_weight: 120000,
  source_status: "current",
  source_name: null,
  source_checked_at: null,
  source_modified_at: null,
  prefer_crystal_1_or_lower: false,
} as RosterAccount;
const roster = {
  revision: 1,
  undo: null,
  accounts: [account],
  clans: [
    {
      tag: "#CLAN",
      name: "Amber Knights",
      pool: "main",
      archived: false,
      assigned_count: 1,
      effective_capacity: 15,
    },
  ],
} as RosterSnapshot;
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const save = vi.fn(async () => true),
  remove = vi.fn(async () => true),
  close = vi.fn(),
  poolChange = vi.fn(async () => true);
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  history.replaceState({}, "", "/cwl/roster?season=1");
  vi.spyOn(history, "back").mockImplementation(() => {});
  HTMLDialogElement.prototype.show = HTMLDialogElement.prototype.showModal =
    function () {
      this.open = true;
    };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  save.mockClear();
  remove.mockClear();
  close.mockClear();
  poolChange.mockClear();
});
afterEach(async () => {
  await act(async () => root.unmount());
  window.dispatchEvent(new PopStateEvent("popstate", { state: {} }));
  host.remove();
  vi.restoreAllMocks();
});
async function render(
  overrides: Partial<RosterAccount> = {},
  permissions = ["cwl_roster", "cwl_signups", "clan_weights"],
  extra: { archived?: boolean; viewOnly?: "declaration" } = {},
) {
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: false, permissions }}>
        <RosterPlayerDialog
          {...extra}
          account={{ ...account, ...overrides }}
          clans={roster.clans}
          roster={roster}
          busy={false}
          onClose={close}
          onSave={save}
          onRemove={remove}
          onPoolChange={poolChange}
        />
      </DashboardPermissions.Provider>,
    ),
  );
}
async function click(text: string) {
  const button = Array.from(document.querySelectorAll("button")).find(
    (b) => b.textContent?.trim() === text,
  )!;
  expect(button).toBeTruthy();
  await act(async () => button.click());
}
it("keeps the section order and saves a lock immediately without closing", async () => {
  await render();
  expect(
    Array.from(document.querySelectorAll("h3")).map((n) => n.textContent),
  ).toEqual(["Summary", "Placement", "Weight", "Signup", "Danger area"]);
  expect(save).not.toHaveBeenCalled();
  await act(async () =>
    document.querySelector<HTMLInputElement>(".details-lock input")!.click(),
  );
  expect(save).toHaveBeenCalledExactlyOnceWith({ kept: false });
  expect(close).not.toHaveBeenCalled();
});
it("uses the shared Now in pin for a checked location", async () => {
  await render({
    current_clan_tag: "#OTHER",
    current_clan_name: "Other clan",
    current_clan_checked_at: "2026-10-28T12:00:00Z",
  });
  expect(
    document.querySelector(
      '.player-clan-status .player-location-pin[aria-hidden="true"]',
    ),
  ).not.toBeNull();
  expect(
    document.querySelector(".player-clan-status")?.textContent,
  ).not.toContain("→");
});
it("unassign and remove require their own confirmation; cancel sends nothing", async () => {
  await render();
  await click("Unassign from clan");
  expect(save).not.toHaveBeenCalled();
  await click("Cancel");
  expect(save).not.toHaveBeenCalled();
  await click("Remove signup");
  expect(remove).not.toHaveBeenCalled();
  await click("Cancel");
  expect(remove).not.toHaveBeenCalled();
});
it("unassign confirms its exact existing placement body and stays open", async () => {
  await render();
  await click("Unassign from clan");
  const buttons = Array.from(
    document.querySelectorAll<HTMLButtonElement>("button"),
  ).filter((b) => b.textContent?.trim() === "Unassign from clan");
  await act(async () => buttons.at(-1)!.click());
  expect(save).toHaveBeenCalledExactlyOnceWith({
    assigned_clan_tag: null,
    kept: false,
  });
  expect(close).not.toHaveBeenCalled();
});

it("Loot shows the linked value and blank saves Not Available", async () => {
  await render();
  const input = document.querySelector<HTMLInputElement>(
    'input[aria-label="Loot for Amber"]',
  )!;
  expect(input.value).toBe("25000");
  expect(input.getAttribute("aria-label")).toBe("Loot for Amber");
  expect(document.body.textContent).toContain(
    "Loot × storages = full weight. Blank means Not Available.",
  );
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!;
    setter.call(input, "");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("Save");
  expect(save).toHaveBeenCalledExactlyOnceWith({
    manual_weight: null,
    weight_revision: 0,
    weight_storages: 5,
  });
  expect(close).not.toHaveBeenCalled();
});
it("keeps the last known location with age rather than an unavailable placeholder", async () => {
  await render({
    current_clan_tag: "#OTHER",
    current_clan_name: "Other clan",
    current_clan_checked_at: new Date(Date.now() - 720000).toISOString(),
    current_clan_status: "stale",
  });
  expect(document.body.textContent).toContain("Other clan");
  expect(document.body.textContent).toContain("12m ago");
  expect(document.body.textContent).not.toContain("Unavailable");
  await render({ current_clan_status: "unavailable" });
  expect(document.body.textContent).toContain("Other clan");
  expect(document.body.textContent).toContain("12m ago");
});

it.each([
  ["Archived season · view only", { archived: true }],
  [
    "View only here · change placements in Build roster ›",
    { viewOnly: "declaration" as const },
  ],
])("view-only hides every editing section: %s", async (reason, extra) => {
  await render({}, undefined, extra);
  expect(document.body.textContent).toContain(reason);
  for (const label of ["Placement", "Weight", "Signup", "Danger area"])
    expect(document.querySelector(`section[aria-label="${label}"]`)).toBeNull();
  expect(document.body.textContent).toContain("Source & history");
  expect(save).not.toHaveBeenCalled();
});
it("signup-only staff can edit Signup, but cannot edit placements or weights", async () => {
  await render({}, ["cwl_signups"]);
  expect(document.body.textContent).toContain(
    "View only · you do not have roster editing access",
  );
  expect(document.querySelector('section[aria-label="Signup"]')).not.toBeNull();
  expect(document.querySelector('section[aria-label="Placement"]')).toBeNull();
  expect(document.querySelector(".compact-weight-controls")).toBeNull();
});
it("staff without roster or signup access see no editing actions", async () => {
  await render({}, []);
  expect(document.querySelector('section[aria-label="Signup"]')).toBeNull();
  expect(
    document.querySelector('section[aria-label="Danger area"]'),
  ).toBeNull();
  expect(document.body.textContent).toContain(
    "View only · you do not have roster editing access",
  );
});

it("a concurrent refresh does not erase unsaved weight text", async () => {
  await render();
  const input = document.querySelector<HTMLInputElement>(
    'input[aria-label="Loot for Amber"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "31000");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await render({
    manual_weight: 130000,
    effective_weight: 130000,
    weight_revision: 2,
  });
  expect(input.value).toBe("31000");
  expect(save).not.toHaveBeenCalled();
});

it("blocks a second tap before the first lock save settles", async () => {
  let resolve!: (value: boolean) => void;
  save.mockImplementationOnce(
    () =>
      new Promise<boolean>((done) => {
        resolve = done;
      }),
  );
  await render();
  const lock = document.querySelector<HTMLInputElement>(
    'input[type="checkbox"]',
  )!;
  await act(async () => {
    lock.click();
    lock.click();
  });
  expect(save).toHaveBeenCalledTimes(1);
  await act(async () => resolve(true));
});
it("rechecks permission at confirmation after access is revoked", async () => {
  await render();
  await click("Remove signup");
  await render({}, []);
  await act(async () =>
    document
      .querySelector<HTMLButtonElement>(".confirm-dialog .confirm-danger")!
      .click(),
  );
  expect(remove).not.toHaveBeenCalled();
});
it("rechecks dirty weight at confirmation", async () => {
  await render();
  await click("Remove signup");
  const input = document.querySelector<HTMLInputElement>(
    'input[aria-label="Loot for Amber"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "31000");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () =>
    document
      .querySelector<HTMLButtonElement>(".confirm-dialog .confirm-danger")!
      .click(),
  );
  expect(remove).not.toHaveBeenCalled();
});
it("disables an unchanged weight Save and exposes a real Declaration link", async () => {
  await render();
  expect(
    Array.from(document.querySelectorAll("button")).find(
      (b) => b.textContent === "Save",
    )?.disabled,
  ).toBe(true);
  await render({}, undefined, { viewOnly: "declaration" });
  expect(
    document
      .querySelector<HTMLAnchorElement>(".details-view-only a")
      ?.getAttribute("href"),
  ).toBe("/cwl/roster?season=1&account=%23P028YU9Q");
});

it("Change clan immediately sends the exact manual placement body", async () => {
  await render({ assigned_clan_tag: null, kept: false });
  await click("Change clan");
  const target = document.querySelector<HTMLButtonElement>(
    ".roster-assign-clan",
  )!;
  expect(target).toBeTruthy();
  await act(async () => target.click());
  expect(save).toHaveBeenCalledExactlyOnceWith({
    assigned_clan_tag: "#CLAN",
    kept: true,
  });
});

it("keeps Save disabled for an equivalent full-weight value", async () => {
  await render();
  expect(
    document.querySelector<HTMLInputElement>(
      'input[aria-label="Full weight for Amber"]',
    )?.value,
  ).toBe("125k");
  const input = document.querySelector<HTMLInputElement>(
    'input[aria-label="Full weight for Amber"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "125000");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(
    Array.from(document.querySelectorAll("button")).find(
      (b) => b.textContent === "Save",
    )?.disabled,
  ).toBe(true);
});

it("routes an FWA member without a saved weight to Clan weights consistently", async () => {
  await render(
    {
      clan_weight_managed: false,
      current_fwa_clan_tag: "#FWA",
      effective_weight: null,
      manual_weight: null,
    },
    ["cwl_roster", "clan_weights"],
  );
  const section = document.querySelector('[aria-label="Weight"]')!;
  expect(section.textContent).toContain("Also on Clan weights ›");
  expect(section.querySelector("input")).not.toBeNull();
  expect(save).not.toHaveBeenCalled();
});

it.each(["179", "179000", "179,000", "179k"])(
  "FWA popup saves %s through the linked revision",
  async (text) => {
    await render({
      clan_weight_managed: true,
      current_fwa_clan_tag: "#FWA",
      weight_revision: 7,
    });
    const input = document.querySelector<HTMLInputElement>(
      'input[aria-label="Full weight for Amber"]',
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, text);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await click("Save");
    expect(save).toHaveBeenCalledExactlyOnceWith({
      manual_weight: 179000,
      weight_revision: 7,
      weight_storages: 5,
    });
  },
);

it("a weight conflict preserves typed text and Clear waits for Save", async () => {
  await render({ clan_weight_managed: true, weight_revision: 4 });
  const input = document.querySelector<HTMLInputElement>(
    'input[aria-label="Full weight for Amber"]',
  )!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "179k");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  save.mockRejectedValueOnce(new Error("Changed by someone else · Refresh"));
  await click("Save");
  expect(input.value).toBe("179k");
  expect(document.body.textContent).toContain(
    "Changed by someone else · Refresh",
  );
  await click("Clear weight");
  expect(input.value).toBe("");
  expect(save).toHaveBeenCalledTimes(1);
  await click("Save");
  expect(save).toHaveBeenLastCalledWith({
    manual_weight: null,
    weight_revision: 4,
    weight_storages: 5,
  });
});

it("opens a historical fractional-thousand weight clean and closes without a discard prompt", async () => {
  await render({ effective_weight: 151500 });
  expect(document.body.textContent).toContain(
    "Saved value is not a whole thousand. Enter a new one to change it.",
  );
  expect(
    document.querySelector<HTMLInputElement>(
      'input[aria-label="Full weight for Amber"]',
    )!.value,
  ).toBe("");
  await click("‹ Build roster");
  expect(close).toHaveBeenCalledOnce();
  expect(document.body.textContent).not.toContain("Discard the unsaved weight");
  expect(save).not.toHaveBeenCalled();
});
it("roster-only staff can place players but cannot edit linked weights", async () => {
  await render({ current_fwa_clan_tag: "#R2Y", clan_weight_managed: true }, [
    "cwl_roster",
  ]);
  const section = document.querySelector('[aria-label="Weight"]')!;
  expect(section.querySelector("input")).toBeNull();
  expect(section.textContent).toContain("125,000");
  expect(section.textContent).toContain("Clan weights access required");
  expect(save).not.toHaveBeenCalled();
});

it("allows clearing a historical fractional-thousand value only after explicit Save", async () => {
  await render({ effective_weight: 151500, weight_revision: 4 });
  expect(document.body.textContent).not.toContain("Will clear on Save");
  await click("Clear weight");
  expect(document.body.textContent).toContain("Will clear on Save");
  expect(save).not.toHaveBeenCalled();
  await click("Save");
  expect(save).toHaveBeenLastCalledWith({
    manual_weight: null,
    weight_revision: 4,
    weight_storages: 5,
  });
});

it.each(["Loot", "Full weight"])(
  "keyboard replacement in Details %s keeps selection and requires explicit Save",
  async (field) => {
    await render({
      manual_weight: 173000,
      effective_weight: 173000,
      weight_revision: 8,
    });
    const input = document.querySelector<HTMLInputElement>(
      `input[aria-label="${field} for Amber"]`,
    )!;
    const displayed = input.value;
    if (field === "Full weight") expect(displayed).toBe("173k");
    await act(async () => {
      input.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Tab", bubbles: true }),
      );
      input.focus();
    });
    expect(input.value).toBe(displayed);
    expect(input.selectionStart).toBe(0);
    expect(input.selectionEnd).toBe(displayed.length);
    // Model keyboard replacement using the selection the real field exposes.
    await act(async () => {
      const next =
        input.value.slice(0, input.selectionStart!) +
        "155" +
        input.value.slice(input.selectionEnd!);
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, next);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(input.value).toBe("155");
    expect(save).not.toHaveBeenCalled();
    const saveButton = Array.from(document.querySelectorAll("button")).find(
      (b) => b.textContent === "Save",
    )!;
    if (field === "Full weight") {
      expect(saveButton.disabled).toBe(false);
      await click("Save");
      expect(save).toHaveBeenCalledWith(
        expect.objectContaining({
          manual_weight: 155000,
          weight_revision: 8,
          weight_storages: 5,
        }),
      );
    } else {
      // Loot remains literal: 155 × 5 is not a whole thousand.
      expect(saveButton.disabled).toBe(true);
      expect(save).not.toHaveBeenCalled();
      await act(async () => {
        input.blur();
        input.focus();
      });
      expect(input.selectionStart).toBe(0);
      expect(input.selectionEnd).toBe(3);
      await act(async () => {
        Object.getOwnPropertyDescriptor(
          HTMLInputElement.prototype,
          "value",
        )!.set!.call(input, "31000");
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      expect(save).not.toHaveBeenCalled();
      await click("Save");
      expect(save).toHaveBeenCalledWith(
        expect.objectContaining({
          manual_weight: 155000,
          weight_revision: 8,
          weight_storages: 5,
        }),
      );
    }
  },
);

it.each(["Loot", "Full weight"])(
  "keyboard zero and empty in %s never save without an action",
  async (field) => {
    await render({
      manual_weight: 173000,
      effective_weight: 173000,
      weight_revision: 8,
    });
    const input = document.querySelector<HTMLInputElement>(
      `input[aria-label="${field} for Amber"]`,
    )!;
    await act(async () => input.focus());
    for (const text of ["0", ""]) {
      await act(async () => {
        Object.getOwnPropertyDescriptor(
          HTMLInputElement.prototype,
          "value",
        )!.set!.call(input, text);
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      expect(save).not.toHaveBeenCalled();
      const saveButton = Array.from(document.querySelectorAll("button")).find(
        (b) => b.textContent === "Save",
      )!;
      expect(saveButton.disabled).toBe(text === "0");
    }
    await click("Save");
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ manual_weight: null, weight_revision: 8 }),
    );
  },
);

it("shows the 155k example for invalid Full weight in real Details without saving", async () => {
  await render();
  const input = document.querySelector<HTMLInputElement>(
    'input[aria-label="Full weight for Amber"]',
  )!;
  await act(async () => {
    input.focus();
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "invalid");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const feedback = document.getElementById(
    input.getAttribute("aria-describedby")!,
  )!;
  expect(feedback.textContent).toBe(
    "Enter a whole number from 1 to 999,999, such as 155k.",
  );
  expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(save).not.toHaveBeenCalled();
});

it("restores focus to the real Details switch after confirmation and lets Escape close Details", async () => {
  await render();
  const opener = [
    ...document.querySelectorAll<HTMLButtonElement>("button"),
  ].find((node) => node.textContent?.trim() === "Switch to Lazy CWL")!;
  await act(async () => opener.focus());
  await click("Switch to Lazy CWL");
  const confirm = [
    ...document.querySelectorAll<HTMLButtonElement>("button"),
  ].find((node) => node.textContent?.trim() === "Confirm signup change")!;
  await act(async () => confirm.focus());
  await click("Confirm signup change");
  expect(poolChange).toHaveBeenCalledExactlyOnceWith("lazy");
  expect(document.activeElement).toBe(opener);
  expect(document.querySelector(".confirm-dialog")).toBeNull();
  const dialog = opener.closest("dialog")!;
  await act(async () =>
    dialog.dispatchEvent(new Event("cancel", { cancelable: true })),
  );
  expect(close).toHaveBeenCalledOnce();
});

it.each([
  ["Switch to Lazy CWL", "Confirm signup change", "pool"],
  ["Remove signup", "Remove signup", "remove"],
  ["Unassign from clan", "Unassign from clan", "save"],
])(
  "395 keeps %s failure inside the confirm step and enables an explicit second try",
  async (open, label, target) => {
    const action =
      target === "pool" ? poolChange : target === "remove" ? remove : save;
    action
      .mockRejectedValueOnce(
        new Error("Service unavailable, save not confirmed"),
      )
      .mockResolvedValueOnce(true);
    await render();
    await click(open);
    const confirm = () =>
      [
        ...document.querySelectorAll<HTMLButtonElement>(
          "dialog.confirm-dialog button",
        ),
      ].find((button) => button.textContent?.trim() === label)!;
    await act(async () => {
      confirm().click();
      confirm().click();
    });
    expect(action).toHaveBeenCalledTimes(1);
    expect(
      document.querySelector("dialog.confirm-dialog [role=alert]")?.textContent,
    ).toBe("Service unavailable, save not confirmed");
    expect(document.querySelectorAll('[role="alert"]')).toHaveLength(1);
    await act(async () => confirm().click());
    expect(action).toHaveBeenCalledTimes(2);
    expect(document.querySelector("dialog.confirm-dialog")).toBeNull();
  },
);

it("395 closes the nested Assign sheet after Check saved assignment confirms it", async () => {
  const check = vi.fn(async () => true);
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <RosterPlayerDialog
          account={account}
          clans={roster.clans}
          roster={roster}
          busy={false}
          error="The save is not confirmed."
          assignmentRecoveryRequired
          onCheckAssignment={check}
          onClose={close}
          onSave={save}
          onRemove={remove}
        />
      </DashboardPermissions.Provider>,
    ),
  );
  await click("Change clan");
  expect(document.querySelector(".roster-assign-panel")).not.toBeNull();
  await click("Check saved assignment");
  expect(check).toHaveBeenCalledTimes(1);
  expect(document.querySelector(".roster-assign-panel")).toBeNull();
});

async function renderParentRefusal(reason: string) {
  const refresh = vi.fn(async () => {});
  const refused = vi.fn<() => Promise<boolean>>();
  function Parent() {
    const [error, setError] = useState("");
    refused.mockImplementation(async () => {
      setError(reason);
      return false;
    });
    return (
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <RosterPlayerDialog
          account={{
            ...account,
            clan_weight_managed: true,
            weight_revision: 4,
          }}
          clans={roster.clans}
          roster={roster}
          busy={false}
          error={error}
          onClose={close}
          onSave={refused}
          onRemove={refused}
          onPoolChange={refused}
          onReload={refresh}
        />
      </DashboardPermissions.Provider>
    );
  }
  await act(async () => root.render(<Parent />));
  return { refused, refresh };
}

it.each([
  [409, "Changed by someone else · Refresh"],
  [503, "Storage unavailable"],
])(
  "shows the parent weight refusal reason for %s after a false return",
  async (status, reason) => {
    const { refused, refresh } = await renderParentRefusal(reason);
    const input = document.querySelector<HTMLInputElement>(
      'input[aria-label="Full weight for Amber"]',
    )!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, "179k");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await click("Save");
    expect(refused).toHaveBeenCalledTimes(1);
    expect(input.value).toBe("179k");
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(reason);
    expect(document.body.textContent).not.toContain(
      "The save is not confirmed. Review the error",
    );
    if (status === 409) {
      await click("Refresh");
      expect(refresh).toHaveBeenCalledTimes(1);
      expect(refused).toHaveBeenCalledTimes(1);
    } else {
      expect(
        [...document.querySelectorAll("button")].some(
          (node) => node.textContent?.trim() === "Refresh",
        ),
      ).toBe(false);
    }
  },
);

it("shows the parent lock 503 reason after a false return", async () => {
  const { refused } = await renderParentRefusal("Storage unavailable");
  await act(async () =>
    document.querySelector<HTMLInputElement>(".details-lock input")!.click(),
  );
  expect(refused).toHaveBeenCalledTimes(1);
  expect(document.querySelector('[role="alert"]')?.textContent).toBe(
    "Storage unavailable",
  );
});

it.each([
  ["Switch to Lazy CWL", "Confirm signup change"],
  ["Remove signup", "Remove signup"],
  ["Unassign from clan", "Unassign from clan"],
])(
  "keeps the parent refusal reason after Escape from %s",
  async (open, label) => {
    const { refused } = await renderParentRefusal("Storage unavailable");
    await click(open);
    const confirm = [
      ...document.querySelectorAll<HTMLButtonElement>(
        "dialog.confirm-dialog button",
      ),
    ].find((node) => node.textContent?.trim() === label)!;
    await act(async () => confirm.click());
    expect(refused).toHaveBeenCalledTimes(1);
    const dialog = document.querySelector<HTMLDialogElement>(
      "dialog.confirm-dialog",
    )!;
    expect(dialog.querySelector('[role="alert"]')?.textContent).toBe(
      "Storage unavailable",
    );
    await act(async () =>
      dialog.dispatchEvent(new Event("cancel", { cancelable: true })),
    );
    expect(document.querySelector("dialog.confirm-dialog")).toBeNull();
    expect(document.querySelectorAll('[role="alert"]')).toHaveLength(1);
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(
      "Storage unavailable",
    );
    expect(refused).toHaveBeenCalledTimes(1);
    expect(close).not.toHaveBeenCalled();
  },
);

it("uses the generic fallback only when a false save has no parent reason", async () => {
  const { refused } = await renderParentRefusal("");
  await act(async () =>
    document.querySelector<HTMLInputElement>(".details-lock input")!.click(),
  );
  expect(refused).toHaveBeenCalledTimes(1);
  expect(document.querySelector('[role="alert"]')?.textContent).toBe(
    "The save is not confirmed. Review the error and try again.",
  );
});
