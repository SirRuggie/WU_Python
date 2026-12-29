// @vitest-environment happy-dom
import { act, useEffect, useState, type ComponentProps } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import RosterWorkspace from "./RosterWorkspace";
import DetailsFrame from "./DetailsFrame";
import { DashboardPermissions } from "./DashboardPermissions";
import { parsePageParam } from "./pageUrlState";
import {
  staffDetailsPageEvent,
  type StaffDetailsPage,
} from "./useStaffDetailsPage";

const state = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: state.api,
}));
vi.mock("./StaffSignupControls", () => ({ default: () => null }));
vi.mock("./SignupActivity", () => ({ default: () => null }));
vi.mock("./RosterHeader", () => ({
  default: ({
    onAutoPlace,
    onCapacitySettings,
    onSignupDetails,
    onFillSignupSpot,
  }: {
    onAutoPlace: (trigger: HTMLElement) => void;
    onCapacitySettings: (tag: string) => void;
    onSignupDetails: (tag: string) => void;
    onFillSignupSpot: (value: {
      from_pool: string;
      assigned_clan_tag: string;
    }) => void;
  }) => (
    <>
      <button onClick={(event) => onAutoPlace(event.currentTarget)}>
        Auto-place action
      </button>
      <button onClick={() => onCapacitySettings("#FUN")}>
        Capacity action
      </button>
      <button onClick={() => onSignupDetails("#P2Y")}>Signup Details</button>
      <button
        onClick={() =>
          onFillSignupSpot({ from_pool: "main", assigned_clan_tag: "#FUN" })
        }
      >
        Compare jump
      </button>
    </>
  ),
}));
vi.mock("./WeightQueue", () => ({
  default: ({
    onEdit,
    onDirty,
    onDirtyCount,
    resetToken,
  }: {
    onEdit: (tag: string) => void;
    onDirty: (dirty: boolean) => void;
    onDirtyCount: (count: number) => void;
    resetToken: number;
  }) => {
    const [value, setValue] = useState("");
    useEffect(() => setValue(""), [resetToken]);
    useEffect(() => {
      onDirty(!!value);
      onDirtyCount(value ? 1 : 0);
    }, [value, onDirty, onDirtyCount]);
    return (
      <section>
        <h2>Needs weight</h2>
        <button onClick={() => onEdit("#P2Y")}>Queue Details</button>
        <input
          aria-label="Queue weight draft"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
      </section>
    );
  },
}));
vi.mock("./CompareClans", () => ({
  default: ({ onEdit }: { onEdit: (tag: string) => void }) => (
    <section>
      <h2>Comparison list</h2>
      <button onClick={() => onEdit("#P2Y")}>Compare Details</button>
    </section>
  ),
}));
vi.mock("./ClanSettings", () => ({
  default: ({ onHostingBusy }: { onHostingBusy: (busy: boolean) => void }) => (
    <>
      <h2>Hosting list</h2>
      <button onClick={() => onHostingBusy(true)}>Begin hosting save</button>
    </>
  ),
}));
vi.mock("./RosterPlayerDialog", () => ({
  default: ({
    account,
    backLabel,
    onClose,
    onDirty,
    busy,
  }: ComponentProps<typeof import("./RosterPlayerDialog").default>) => {
    const [value, setValue] = useState("");
    useEffect(() => {
      onDirty?.(!!value);
      return () => onDirty?.(false);
    }, [value, onDirty]);
    return (
      <DetailsFrame
        tag={account.tag}
        name={account.player_name}
        backLabel={backLabel}
        onClose={onClose}
        dirty={!!value}
        busy={busy}
      >
        <input
          aria-label="Details weight draft"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
      </DetailsFrame>
    );
  },
}));

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
let frames: FrameRequestCallback[];
let previousUrl: string;
let pendingBacks: Array<() => void>;
let errors: ReturnType<typeof vi.spyOn>;
const button = (label: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => item.textContent?.trim() === label,
  )!;
const tab = (prefix: string) =>
  [
    ...host.querySelectorAll<HTMLButtonElement>(".roster-workflow-nav button"),
  ].find((item) => item.textContent?.startsWith(prefix))!;
const details = () =>
  document.querySelector<HTMLDialogElement>(".details-frame");
const prompt = () =>
  document.querySelector<HTMLDialogElement>(".confirm-dialog");
async function click(target: HTMLElement) {
  await act(async () => target.click());
}
async function input(label: string, value: string) {
  const field = document.querySelector<HTMLInputElement>(
    `input[aria-label="${label}"]`,
  )!;
  await act(async () => {
    field.focus();
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  return field;
}
async function flushFrames() {
  const backs = pendingBacks;
  pendingBacks = [];
  await act(async () => backs.forEach((back) => back()));
  for (let pass = 0; pass < 4 && frames.length; pass++) {
    const pending = frames;
    frames = [];
    await act(async () => pending.forEach((callback) => callback(0)));
  }
}
async function render(
  mode = "weights",
  initialReadiness?: ComponentProps<typeof RosterWorkspace>["initialReadiness"],
) {
  sessionStorage.setItem("wu-roster-1-mode", JSON.stringify(mode));
  await act(async () =>
    root.render(
      <DashboardPermissions.Provider value={{ owner: true, permissions: [] }}>
        <RosterWorkspace
          seasonId="1"
          seasons={[]}
          initialReadiness={initialReadiness}
          onSeasonChange={() => {}}
        />
      </DashboardPermissions.Provider>,
    ),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  sessionStorage.clear();
  localStorage.clear();
  history.replaceState({}, "", "/cwl/roster?season=1");
  const pushState = history.pushState.bind(history);
  previousUrl = location.href;
  vi.spyOn(history, "pushState").mockImplementation((state, unused, url) => {
    previousUrl = location.href;
    pushState(state, unused, url);
  });
  pendingBacks = [];
  vi.spyOn(history, "back").mockImplementation(() => {
    const destination = previousUrl;
    pendingBacks.push(() => {
      history.replaceState({}, "", destination);
      window.dispatchEvent(new PopStateEvent("popstate", { state: {} }));
    });
  });
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        addEventListener() {},
        removeEventListener() {},
      }) as unknown as MediaQueryList,
  );
  HTMLDialogElement.prototype.show = HTMLDialogElement.prototype.showModal =
    function () {
      this.open = true;
    };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  frames = [];
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    frames.push(callback);
    return frames.length;
  });
  errors = vi.spyOn(console, "error").mockImplementation(() => {});
  state.api.mockResolvedValue({
    revision: 1,
    clans: [{ tag: "#FUN", name: "Funnies", pool: "main", archived: false }],
    accounts: [
      {
        tag: "#P2Y",
        user_id: "1",
        player_name: "Amber",
        pool: "main",
        town_hall: 18,
        assigned_clan_tag: null,
        effective_weight: null,
        source_weight: null,
        source_status: "missing",
        manual_weight: null,
        kept: false,
      },
    ],
    metadata_updating: false,
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  expect(
    errors.mock.calls.filter((call: unknown[]) =>
      String(call[0]).includes("same key"),
    ),
  ).toEqual([]);
  expect(
    state.api.mock.calls.every(
      (call: unknown[]) => !call[1] || call[1] === "GET",
    ),
  ).toBe(true);
  await act(async () => {
    root.unmount();
    pendingBacks.forEach((back) => back());
    pendingBacks = [];
  });
  window.dispatchEvent(new PopStateEvent("popstate", { state: {} }));
  host.remove();
  vi.restoreAllMocks();
});

it("closes Missing weights Details before selecting Accounts and gives the tab final focus", async () => {
  await render();
  await click(button("Queue Details"));
  const push = vi.mocked(history.pushState);
  push.mockClear();
  expect(new URLSearchParams(location.search).get("account")).toBe("#P2Y");
  await click(tab("Accounts & signups"));
  await flushFrames();
  expect(details()).toBeNull();
  expect(host.textContent).not.toContain("Needs weight");
  expect(
    host.querySelector('[aria-label="Select Amber for bulk actions"]'),
  ).not.toBeNull();
  expect(new URLSearchParams(location.search).has("account")).toBe(false);
  expect(parsePageParam("roster", "tab", location.search)).toBe("assign");
  expect(document.activeElement).toBe(tab("Accounts & signups"));
  expect(push).not.toHaveBeenCalled();
  await act(async () => history.back());
  expect(details()).toBeNull();
});
it("shows the named Details prompt first and keeps its tab and text on Cancel", async () => {
  await render();
  await click(button("Queue Details"));
  const field = await input("Details weight draft", "123");
  await click(tab("Accounts & signups"));
  expect(prompt()?.textContent).toContain("Discard unsaved weight?");
  expect(prompt()?.textContent).toContain("Amber");
  expect(document.querySelectorAll(".confirm-dialog")).toHaveLength(1);
  await click(button("Cancel"));
  expect(details()).not.toBeNull();
  expect(field.value).toBe("123");
  expect(tab("Missing weights").getAttribute("aria-selected")).toBe("true");
  await click(tab("Accounts & signups"));
  await click(button("Discard"));
  await flushFrames();
  expect(details()).toBeNull();
  expect(prompt()).toBeNull();
  expect(document.activeElement).toBe(tab("Accounts & signups"));
});
it("keeps both drafts unchanged if the page prompt is cancelled after Details discard", async () => {
  await render();
  const queueField = await input("Queue weight draft", "200");
  await click(button("Queue Details"));
  const detailsField = await input("Details weight draft", "123");
  await click(tab("Accounts & signups"));
  expect(prompt()?.textContent).toContain("Discard unsaved weight?");
  await click(button("Discard"));
  expect(prompt()?.textContent).toContain("Unsaved changes");
  await click(button("Keep editing"));
  expect(details()).not.toBeNull();
  expect(queueField.value).toBe("200");
  expect(detailsField.value).toBe("123");
  expect(tab("Missing weights").getAttribute("aria-selected")).toBe("true");
  await click(tab("Accounts & signups"));
  await click(button("Discard"));
  await click(button("Discard"));
  await flushFrames();
  expect(details()).toBeNull();
  expect(tab("Accounts & signups").getAttribute("aria-selected")).toBe("true");
});
it.each(["Auto-place action", "Capacity action", "Compare jump"])(
  "closes Details through %s navigation",
  async (label) => {
    await render();
    await click(button("Queue Details"));
    await click(button(label));
    await flushFrames();
    expect(details()).toBeNull();
    expect(new URLSearchParams(location.search).has("account")).toBe(false);
  },
);
it.each([
  ["assign", "Signup Details", "‹ Accounts & signups"],
  ["compare", "Compare Details", "‹ Compare clans"],
  ["weights", "Queue Details", "‹ Missing weights"],
  ["rules", "Signup Details", "‹ Build roster"],
])("names the %s opener in the Back button", async (mode, opener, label) => {
  await render(mode);
  await click(button(opener));
  expect(
    details()?.querySelector(".details-frame-navigation button")?.textContent,
  ).toBe(label);
});

it("keeps Details open when a save starts during its discard prompt", async () => {
  await render("rules");
  await click(button("Signup Details"));
  const field = await input("Details weight draft", "123");
  await click(tab("Accounts & signups"));
  expect(prompt()?.textContent).toContain("Discard unsaved weight?");
  await click(button("Begin hosting save"));
  await click(button("Discard"));
  expect(prompt()?.textContent).toContain("Save in progress");
  expect(details()).not.toBeNull();
  expect(field.value).toBe("123");
  expect(tab("Hosting clans").getAttribute("aria-selected")).toBe("true");
  await click(button("OK"));
  await click(tab("Accounts & signups"));
  expect(prompt()?.textContent).toContain("Save in progress");
  expect(details()).not.toBeNull();
});

it("keeps the accepted tab change while the Details history entry is closing", async () => {
  await render();
  await click(button("Queue Details"));
  await click(tab("Accounts & signups"));
  await click(tab("Compare clans"));
  await flushFrames();
  expect(tab("Accounts & signups").getAttribute("aria-selected")).toBe("true");
  expect(details()).toBeNull();
  expect(new URLSearchParams(location.search).has("account")).toBe(false);
  expect(parsePageParam("roster", "tab", location.search)).toBe("assign");
});

it("names the URL opener when direct Details registers before mode restoration", async () => {
  history.replaceState(
    {},
    "",
    "/cwl/roster?season=1&tab=weights&account=%23P2Y",
  );
  const openInitial = (event: Event) => {
    (event as CustomEvent<StaffDetailsPage>).detail.openDirect?.("#P2Y");
  };
  window.addEventListener(staffDetailsPageEvent, openInitial, { once: true });
  try {
    await render("assign");
    expect(tab("Missing weights").getAttribute("aria-selected")).toBe("true");
    expect(
      details()?.querySelector(".details-frame-navigation button")?.textContent,
    ).toBe("‹ Missing weights");
  } finally {
    window.removeEventListener(staffDetailsPageEvent, openInitial);
  }
});

it("names the readiness opener when Details registers before readiness restoration", async () => {
  history.replaceState({}, "", "/cwl/roster?season=1&account=%23P2Y");
  const openInitial = (event: Event) => {
    (event as CustomEvent<StaffDetailsPage>).detail.openDirect?.("#P2Y");
  };
  window.addEventListener(staffDetailsPageEvent, openInitial, { once: true });
  try {
    await render("assign", "missing_weight");
    expect(tab("Missing weights").getAttribute("aria-selected")).toBe("true");
    expect(
      details()?.querySelector(".details-frame-navigation button")?.textContent,
    ).toBe("‹ Missing weights");
  } finally {
    window.removeEventListener(staffDetailsPageEvent, openInitial);
  }
});

it("closes Details when returning to Accounts and keeps the real Filters route available", async () => {
  await render();
  await click(button("Queue Details"));
  await click(tab("Accounts & signups"));
  await flushFrames();
  expect(details()).toBeNull();
  expect(new URLSearchParams(location.search).has("account")).toBe(false);
  const filter = document.querySelector<HTMLButtonElement>(
    'button[aria-label^="Filters"]',
  )!;
  expect(filter).not.toBeNull();
  await click(filter);
  expect(document.body.textContent).toContain("Filter roster");
  await click(button("Reset"));
  await click(button("Show 1 account"));
  expect(details()).toBeNull();
});
