// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { dashboardPath, dashboardTarget } from "../dashboardHistory";
import { loginPath } from "../memberLinks";
import CardEventWorkspace from "./CardEventWorkspace";
import CardEventLink from "./CardEventLink";
import { cardState, changeCard, type CardsMe, type Collection } from "./types";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", async (original) => ({ ...(await original<object>()), api }));
let host: HTMLDivElement, root: ReturnType<typeof createRoot>, data: CardsMe;
const dirty = vi.fn(),
  back = vi.fn();
const access = {
  enabled: true,
  can_open: true,
  is_owner: false,
  season: "2027-01",
};
const blank = (): Collection => ({
  tag: "#PYY",
  groups: {},
  visible: true,
  visibility_revision: 0,
  updated_at: null,
});
const button = (name: string) =>
  [...document.querySelectorAll("button")].find(
    (element) =>
      element.textContent === name ||
      (name === "Save" &&
        ["Save Pets", "Saving…"].includes(element.textContent || "")) ||
      element.getAttribute("aria-label") === name,
  )!;
async function click(name: string) {
  await act(async () => button(name).click());
}
async function mount(link = false) {
  await act(async () =>
    root.render(
      link ? (
        <CardEventLink onOpen={back} />
      ) : (
        <CardEventWorkspace onBack={back} onDirty={dirty} />
      ),
    ),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  window.history.replaceState({}, "", "/events/cards");
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  dirty.mockReset();
  back.mockReset();
  api.mockReset();
  data = {
    season: "2027-01",
    accounts: [
      {
        tag: "#PYY",
        name: "Fixture warrior",
        clan_tag: "#QYY",
        clan_name: "Fixture clan",
        in_family: true,
      },
    ],
    groups: [
      {
        id: "pets",
        name: "Pets",
        cards: [
          {
            id: "phoenix",
            name: "Phoenix",
            group_id: "pets",
            icon_url: "/assets/card-events/2027-01/phoenix.webp",
          },
        ],
      },
      {
        id: "heroes",
        name: "Heroes",
        cards: [{ id: "king", name: "Barbarian King", group_id: "heroes" }],
      },
    ],
    collections: [blank()],
  };
  api.mockImplementation(async (path: string, method = "GET", body?: any) => {
    if (path.endsWith("/access")) return access;
    if (path.endsWith("/me")) return structuredClone(data);
    if (path.includes("/groups/")) {
      const group = path.split("/").at(-1)!;
      const collection = data.collections[0];
      collection.groups[group] = {
        missing: body.missing,
        spare: body.spare,
        revision: body.revision + 1,
        saved_at: "2027-01-01T00:00:00Z",
      };
      return { collection: structuredClone(collection) };
    }
    if (path.endsWith("/visibility"))
      return {
        collection: {
          ...blank(),
          visible: body.visible,
          visibility_revision: 1,
        },
      };
    if (path.includes("/matches?"))
      return {
        have: [],
        need: [],
        have_total: 0,
        need_total: 0,
        offset: 0,
        limit: 50,
      };
    if (path.includes("/everyone?"))
      return {
        accounts: [],
        card_results: [],
        has_more: false,
        offset: 0,
        limit: 25,
      };
    throw new Error(`Unexpected fixture request ${method} ${path}`);
  });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
it("uses the card route and restores its view through sign-in", () => {
  expect(dashboardTarget("?tab=trades", "/events/cards")).toMatchObject({
    view: "card-event",
    pageState: "tab=trades",
  });
  expect(
    dashboardPath({
      view: "card-event",
      season: "",
      pageState: "tab=everyone",
    }),
  ).toBe("/events/cards?tab=everyone");
  expect(loginPath("?tab=everyone", false, "/events/cards")).toBe(
    "/api/cwl/auth/discord?view=card-event&tab=everyone",
  );
});
it("cycles missing, have and spare without losing the other list", () => {
  let group = { missing: ["phoenix"], spare: ["king"] };
  group = changeCard(group, "phoenix");
  expect(cardState(group, "phoenix")).toBe("have");
  group = changeCard(group, "phoenix");
  expect(cardState(group, "phoenix")).toBe("spare");
  group = changeCard(group, "phoenix");
  expect(cardState(group, "phoenix")).toBe("missing");
  expect(group.spare).toEqual(["king"]);
});
it("starts a never-entered group missing and permits a first save without changes", async () => {
  await mount();
  expect(button("Phoenix, missing")).toBeTruthy();
  expect(button("Save").disabled).toBe(false);
  await click("Save");
  expect(api).toHaveBeenCalledWith(
    "/event-cards/accounts/%23PYY/groups/pets",
    "PATCH",
    { revision: 0, missing: ["phoenix"], spare: [] },
  );
  expect(host.textContent).toContain("Pets saved");
});
it("retains a draft while switching groups and reports unsaved work", async () => {
  await mount();
  await click("Phoenix, missing");
  expect(dirty).toHaveBeenLastCalledWith(true);
  await click("Heroes");
  expect(button("Barbarian King, missing")).toBeTruthy();
  await click("Pets · Unsaved");
  expect(button("Phoenix, have")).toBeTruthy();
  expect(host.querySelector("dialog")).toBeNull();
});
it("blocks duplicate saves until the first response returns", async () => {
  let release: (value: unknown) => void = () => {};
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.includes("/groups/")
      ? new Promise((resolve) => {
          release = resolve;
        })
      : previous(path, method, body),
  );
  await mount();
  await click("Save");
  await act(async () => button("Save").click());
  expect(
    api.mock.calls.filter(([path]) => path.includes("/groups/")).length,
  ).toBe(1);
  await act(async () => release({ collection: blank() }));
});
it("keeps the draft on a conflict and offers Load latest", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.includes("/groups/")
      ? Promise.reject(new ApiError("These cards changed somewhere else.", 409))
      : previous(path, method, body),
  );
  await mount();
  await click("Phoenix, missing");
  await click("Save");
  expect(host.textContent).toContain("These cards changed somewhere else.");
  expect(button("Phoenix, have")).toBeTruthy();
  expect(button("Load latest")).toBeTruthy();
  expect(button("Save").disabled).toBe(true);
});
it("confirms before discarding a draft on page exit", async () => {
  await mount();
  await click("Phoenix, missing");
  const events = host.querySelector('a[href="/events"]')!;
  await act(async () =>
    events.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 })),
  );
  expect(back).not.toHaveBeenCalled();
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Discard unsaved cards?",
  );
  await click("Discard");
  expect(back).toHaveBeenCalledOnce();
});
it("clears protected data when access is revoked", async () => {
  await mount();
  await act(async () =>
    window.dispatchEvent(new Event("dashboard-access-changed")),
  );
  expect(host.textContent).not.toContain("Fixture warrior");
  expect(button("Phoenix, missing")).toBeUndefined();
});
it("shows the ended state separately from a service failure", async () => {
  api.mockResolvedValue({ ...access, enabled: false, can_open: false });
  await mount();
  expect(host.textContent).toContain("Clash of Cards has ended");
  expect(api.mock.calls.some(([path]) => path.endsWith("/me"))).toBe(false);
});
it("shows no Home or Events link when the feature is off", async () => {
  api.mockResolvedValue({ ...access, enabled: false, can_open: false });
  await mount(true);
  expect(host.querySelector('a[href="/events/cards"]')).toBeNull();
});
it("keeps the view in the URL while draft groups stay available", async () => {
  await mount();
  await click("Phoenix, missing");
  await click("Find trades");
  expect(window.location.search).toBe("?tab=trades");
  await click("My cards");
  expect(button("Phoenix, have")).toBeTruthy();
});

it("finishes loading and clears the grid when the account read loses permission", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.endsWith("/me")
      ? Promise.reject(new ApiError("Clash of Cards has ended.", 403))
      : previous(path, method, body),
  );
  await mount();
  expect(host.textContent).toContain("Clash of Cards has ended.");
  expect(host.textContent).not.toContain("Loading Clash of Cards");
  expect(host.querySelector(".card-event-grid")).toBeNull();
});
it("keeps a conflict within its group and allows another group to save", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.endsWith("/groups/pets")
      ? Promise.reject(new ApiError("These cards changed somewhere else.", 409))
      : previous(path, method, body),
  );
  await mount();
  await click("Phoenix, missing");
  await click("Save");
  await click("Heroes");
  expect(button("Save Heroes").disabled).toBe(false);
  await click("Save Heroes");
  expect(api).toHaveBeenCalledWith(
    "/event-cards/accounts/%23PYY/groups/heroes",
    "PATCH",
    { revision: 0, missing: ["king"], spare: [] },
  );
  expect(dirty).toHaveBeenLastCalledWith(true);
  await click("Pets · Unsaved");
  expect(button("Save").disabled).toBe(true);
  expect(button("Phoenix, have")).toBeTruthy();
});
it("uses the visibility revision independently of group revisions", async () => {
  data.collections[0].visibility_revision = 7;
  data.collections[0].groups.pets = {
    missing: ["phoenix"],
    spare: [],
    revision: 3,
    saved_at: "2027-01-01T00:00:00Z",
  };
  await mount();
  await act(async () =>
    host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
  );
  expect(api).toHaveBeenCalledWith(
    "/event-cards/accounts/%23PYY/visibility",
    "PATCH",
    { revision: 7, visible: false },
  );
});
it("saves only the open group while another group retains a draft", async () => {
  await mount();
  await click("Phoenix, missing");
  await click("Heroes");
  expect(button("Save Pets")).toBeUndefined();
  await click("Save Heroes");
  expect(
    api.mock.calls
      .filter(([, method]) => method === "PATCH")
      .map(([path]) => path),
  ).toEqual(["/event-cards/accounts/%23PYY/groups/heroes"]);
  await click("Pets · Unsaved");
  expect(button("Phoenix, have")).toBeTruthy();
});
it("review: hides the save bar on Find trades", async () => {
  await mount();
  await click("Phoenix, missing");
  await click("Find trades");
  expect(host.querySelector(".card-event-save")).toBeNull();
});
it("review: loading a conflicted group preserves the other draft", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.endsWith("/groups/pets")
      ? Promise.reject(new ApiError("These cards changed somewhere else.", 409))
      : previous(path, method, body),
  );
  await mount();
  await click("Phoenix, missing");
  await click("Heroes");
  await click("Barbarian King, missing");
  await click("Pets · Unsaved");
  await click("Save Pets");
  await click("Load latest");
  if (document.querySelector("dialog")) await click("Discard");
  await click("Heroes · Unsaved");
  expect(button("Barbarian King, have")).toBeTruthy();
});
it("review: preserves the original revision of another group's draft after a save response", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation(async (path, method, body) => {
    const result = await previous(path, method, body);
    if (path.endsWith("/groups/pets"))
      result.collection.groups.heroes = {
        missing: [],
        spare: ["king"],
        revision: 9,
        saved_at: "2027-01-01T01:00:00Z",
      };
    return result;
  });
  await mount();
  await click("Phoenix, missing");
  await click("Heroes");
  await click("Barbarian King, missing");
  await click("Pets · Unsaved");
  await click("Save Pets");
  await click("Heroes 1/1 · Unsaved");
  await click("Save Heroes");
  expect(api).toHaveBeenCalledWith(
    "/event-cards/accounts/%23PYY/groups/heroes",
    "PATCH",
    { revision: 0, missing: [], spare: [] },
  );
});
it("review: an inline first-save conflict remains bound to that group after switching", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.endsWith("/groups/heroes")
      ? Promise.reject(new ApiError("These cards changed somewhere else.", 409))
      : previous(path, method, body),
  );
  await mount();
  await click("Heroes");
  await click("Save Heroes");
  await click("Pets");
  expect(
    document.querySelector('[aria-label="Save cards"]')?.textContent,
  ).toContain("Load latest");
  await click("Load latest");
  expect(
    api.mock.calls
      .filter(([, method]) => method === "PATCH")
      .map(([path]) => path),
  ).toEqual(["/event-cards/accounts/%23PYY/groups/heroes"]);
});

for (const status of [409, 500]) {
  it(`review: a first-save ${status} stays targeted ahead of an unrelated dirty group`, async () => {
    const previous = api.getMockImplementation()!;
    api.mockImplementation((path, method, body) =>
      path.endsWith("/groups/heroes")
        ? Promise.reject(
            new ApiError(
              status === 409
                ? "These cards changed somewhere else."
                : "Could not save Heroes.",
              status,
            ),
          )
        : previous(path, method, body),
    );
    await mount();
    await click("Phoenix, missing");
    await click("Heroes");
    await click("Save Heroes");
    const bar = host.querySelector('[aria-label="Save cards"]')!;
    expect(bar.textContent).toContain("Save Heroes");
    expect(bar.textContent).not.toContain("Save Pets");
    if (status === 409) {
      expect(bar.textContent).toContain("Load latest");
      await click("Load latest");
      expect(
        host.querySelector('[aria-label="Save cards"]')?.textContent,
      ).toContain("Save Heroes");
    } else {
      await act(async () =>
        [...bar.querySelectorAll("button")]
          .find((item) => item.textContent === "Save Heroes")!
          .click(),
      );
      expect(
        api.mock.calls.filter(([path]) => path.endsWith("/groups/heroes")),
      ).toHaveLength(2);
    }
    await click("Pets · Unsaved");
    expect(button("Phoenix, have")).toBeTruthy();
    expect(
      api.mock.calls.some(
        ([path, method]) => path.endsWith("/groups/pets") && method === "PATCH",
      ),
    ).toBe(false);
  });
}

for (const status of [401, 403, 404]) {
  it(`shows a save denial ${status} after clearing protected drafts`, async () => {
    const previous = api.getMockImplementation()!;
    api.mockImplementation((path, method, body) =>
      path.includes("/groups/")
        ? Promise.reject(new ApiError("Your card access expired.", status))
        : previous(path, method, body),
    );
    await mount();
    await click("Phoenix, missing");
    await click("Save Pets");
    expect(host.textContent).toContain("Your card access expired.");
    expect(host.querySelector(".card-event-grid")).toBeNull();
    expect(host.querySelector('[aria-label="Save cards"]')).toBeNull();
    expect(dirty).toHaveBeenLastCalledWith(false);
    expect(button("Try again")).toBeTruthy();
  });
}
it("shows a visibility denial after an earlier successful group save", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.endsWith("/visibility")
      ? Promise.reject(new ApiError("Your card access expired.", 403))
      : previous(path, method, body),
  );
  await mount();
  await click("Save Pets");
  await act(async () =>
    host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
  );
  expect(host.textContent).toContain("Your card access expired.");
  expect(host.querySelector(".card-event-grid")).toBeNull();
  expect(host.querySelector('[aria-label="Save cards"]')).toBeNull();
  expect(button("Try again")).toBeTruthy();
});

for (const edited of [false, true]) {
  it(`clears a failed save when changing accounts with draft=${edited}`, async () => {
    data.accounts.push({
      tag: "#QYY",
      name: "Second warrior",
      clan_tag: "#QYY",
      clan_name: "Fixture clan",
      in_family: true,
    });
    data.collections.push({ ...blank(), tag: "#QYY" });
    const previous = api.getMockImplementation()!;
    api.mockImplementation((path, method, body) =>
      path.includes("/groups/")
        ? Promise.reject(new ApiError("Save failed.", 500))
        : previous(path, method, body),
    );
    await mount();
    if (edited) await click("Phoenix, missing");
    await click("Save Pets");
    await click("Account: Fixture warrior, Town Hall unknown, Fixture clan");
    await act(async () => {
      document
        .querySelector<HTMLElement>('[role="menuitem"][data-key="#QYY"]')!
        .click();
    });
    if (edited) await click("Discard");
    expect(host.textContent).not.toContain("Save failed.");
    expect(button("Save Pets").disabled).toBe(false);
    expect(
      host.querySelector('[aria-label="Save cards"]')?.textContent,
    ).not.toContain("Save failed.");
    expect(button("Phoenix, missing")).toBeTruthy();
  });
}
it("clears failed-save state when discarding on exit", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.includes("/groups/")
      ? Promise.reject(new ApiError("Save failed.", 500))
      : previous(path, method, body),
  );
  await mount();
  await click("Phoenix, missing");
  await click("Save Pets");
  await act(async () =>
    host
      .querySelector('a[href="/events"]')!
      .dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 })),
  );
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Your card changes have not been saved.",
  );
  await click("Discard");
  expect(host.textContent).not.toContain("Save failed.");
  expect(button("Save Pets").disabled).toBe(false);
});
it("shows the first-save bar after switching to an unentered group", async () => {
  await mount();
  await click("Save Pets");
  expect(host.textContent).toContain("Pets saved");
  await click("Heroes");
  expect(button("Save Heroes").disabled).toBe(false);
  expect(host.textContent).not.toContain("Pets saved");
});

for (const status of [409, 500]) {
  it(`keeps two drafts and group-save recovery on My cards after ${status}`, async () => {
    const previous = api.getMockImplementation()!;
    api.mockImplementation((path, method, body) =>
      path.endsWith("/groups/pets")
        ? Promise.reject(new ApiError("Group save failed.", status))
        : previous(path, method, body),
    );
    await mount();
    await click("Phoenix, missing");
    await click("Heroes");
    await click("Barbarian King, missing");
    await click("Pets · Unsaved");
    await click("Save Pets");
    await click("Heroes · Unsaved");
    await click("Find trades");
    expect(host.textContent).not.toContain("Group save failed.");
    expect(host.textContent).not.toContain(
      "These cards changed somewhere else.",
    );
    expect(button("Load latest")).toBeUndefined();
    expect(button("Try again")).toBeUndefined();
    expect(host.querySelector('[aria-label="Save cards"]')).toBeNull();
    await click("My cards");
    expect(button("Barbarian King, have")).toBeTruthy();
    await click("Pets · Unsaved");
    expect(button("Phoenix, have")).toBeTruthy();
    if (status === 409) {
      await click("Load latest");
      await click("Heroes · Unsaved");
      expect(button("Barbarian King, have")).toBeTruthy();
    }
  });
}
it("resyncs the visible tab on browser Back from a member entry after switching tabs", async () => {
  await mount();
  await click("Everyone");
  window.history.pushState(
    { ...window.history.state, cardMember: "#QYY" },
    "",
    "/events/cards?tab=everyone",
  );
  await click("My cards");
  window.history.replaceState({}, "", "/events/cards?tab=everyone");
  await act(async () =>
    window.dispatchEvent(new PopStateEvent("popstate", { state: {} })),
  );
  expect(button("Everyone").getAttribute("aria-pressed")).toBe("true");
  expect(button("My cards").getAttribute("aria-pressed")).toBe("false");
});

it("shows a failed Refresh on another tab after a successful group save", async () => {
  const previous = api.getMockImplementation()!;
  await mount();
  await click("Save Pets");
  await click("Find trades");
  api.mockImplementation((path, method, body) =>
    path.endsWith("/me")
      ? Promise.reject(new ApiError("Refresh failed.", 500))
      : previous(path, method, body),
  );
  await click("Refresh");
  expect(host.textContent).toContain("Refresh failed.");
  expect(button("Try again")).toBeTruthy();
  expect(host.querySelector('[aria-label="Save cards"]')).toBeNull();
});
it("retains directory state across tabs and explicitly refreshes it", async () => {
  await mount();
  await click("Everyone");
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 10));
  });
  const input = host.querySelector<HTMLInputElement>('input[type="search"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "warrior");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await new Promise((resolve) => setTimeout(resolve, 280));
  });
  expect(input.value).toBe("warrior");
  await click("My cards");
  await click("Everyone");
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 280));
  });
  expect(host.querySelector('input[type="search"]')).toBe(input);
  expect(input.value).toBe("warrior");
  const before = api.mock.calls.filter(([path]) =>
    path.includes("/everyone?"),
  ).length;
  await click("Refresh");
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 280));
  });
  expect(input.value).toBe("warrior");
  expect(
    api.mock.calls.filter(([path]) => path.includes("/everyone?")).length,
  ).toBeGreaterThan(before);
});

for (const status of [409, 500]) {
  it(`keeps failed draft recovery separate from Refresh error and Retry (${status})`, async () => {
    const previous = api.getMockImplementation()!;
    let failRead = false;
    api.mockImplementation((path, method, body) => {
      if (path.endsWith("/groups/pets"))
        return Promise.reject(new ApiError("Draft save failed.", status));
      if (path.endsWith("/me") && failRead)
        return Promise.reject(new ApiError("Page refresh failed.", 500));
      return previous(path, method, body);
    });
    await mount();
    await click("Phoenix, missing");
    await click("Save Pets");
    failRead = true;
    await click("Refresh");
    expect(document.querySelector("dialog")).toBeNull();
    expect(host.textContent).toContain("Page refresh failed.");
    expect(button("Try again")).toBeTruthy();
    const feedback =
      status === 409
        ? "These cards changed somewhere else."
        : "Draft save failed.";
    expect(
      host.querySelector('[aria-label="Save cards"]')?.textContent,
    ).toContain(feedback);
    expect(button("Phoenix, have")).toBeTruthy();
    await click("Find trades");
    expect(host.textContent).toContain("Page refresh failed.");
    expect(host.textContent).not.toContain(feedback);
    failRead = false;
    await click("Try again");
    expect(document.querySelector("dialog")).toBeNull();
    expect(host.textContent).not.toContain("Page refresh failed.");
    await click("My cards");
    expect(button("Phoenix, have")).toBeTruthy();
    expect(
      host.querySelector('[aria-label="Save cards"]')?.textContent,
    ).toContain(feedback);
    if (status === 409) expect(button("Load latest")).toBeTruthy();
    else expect(button("Save Pets").disabled).toBe(false);
  });
}

it("keeps the initial save bar and instruction through two selections of the same card", async () => {
  data.collections[0].updated_at = "2027-01-01T12:00:00Z";
  await mount();
  const instruction =
    "Not entered yet. Select a card once for Have, twice for x2+.";
  const grid = host.querySelector(".card-event-grid");
  const bar = host.querySelector('[aria-label="Save cards"]');
  expect(bar?.textContent).toContain("Save Pets");
  expect(
    host.querySelector(".card-event-editor-status")?.textContent,
  ).toContain(instruction);
  expect(
    host
      .querySelector(".card-event-visibility-toolbar small")
      ?.getAttribute("aria-hidden"),
  ).toBe("true");
  expect(host.querySelectorAll("button")).not.toHaveLength(0);
  expect(
    host.querySelectorAll('[aria-label="Save cards"] button'),
  ).toHaveLength(1);
  await click("Phoenix, missing");
  expect(host.querySelector(".card-event-grid")).toBe(grid);
  expect(host.querySelector('[aria-label="Save cards"]')).toBe(bar);
  expect(
    host.querySelector(".card-event-editor-status")?.textContent,
  ).toContain(instruction);
  await click("Phoenix, have");
  expect(button("Phoenix, x2+")).toBeTruthy();
  await click("Save Pets");
  expect(
    host
      .querySelector(".card-event-editor-status p")
      ?.getAttribute("aria-hidden"),
  ).toBe("true");
});

it("retains selected account and unsaved cards when Refresh only reads a different account", async () => {
  await mount();
  await click("Phoenix, missing");
  data.accounts = [
    {
      tag: "#QYY",
      name: "Other",
      clan_tag: "#QYY",
      clan_name: "Other clan",
      in_family: true,
      town_hall: 18,
    },
  ];
  data.accounts_incomplete = true;
  data.collections = [{ ...blank(), tag: "#QYY" }];
  await click("Refresh");
  expect(host.textContent).toContain(
    "Linked accounts could not be checked. Try again.",
  );
  expect(host.textContent).toContain("Fixture warrior");
  expect(button("Phoenix, have")).toBeTruthy();
  expect(dirty).toHaveBeenLastCalledWith(true);
  expect(
    api.mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(0);
});

it("shows account Town Halls, clan details, duplicate tags and confirms account changes", async () => {
  data.accounts = [
    {
      tag: "#PYY",
      name: "Warrior",
      town_hall: 18,
      clan_tag: "#QYY",
      clan_name: "Family",
      in_family: true,
    },
    {
      tag: "#QYY",
      name: "Warrior",
      town_hall: 18,
      clan_tag: "#QYY",
      clan_name: "Family",
      in_family: true,
    },
    {
      tag: "#PQQ",
      name: "Unknown",
      town_hall: null,
      clan_tag: null,
      clan_name: null,
      in_family: true,
    },
  ];
  const scroll = vi
    .spyOn(HTMLElement.prototype, "scrollIntoView")
    .mockImplementation(() => {});
  await mount();
  await click("Phoenix, missing");
  await click("Account: Warrior, Town Hall 18, Family, #PYY");
  const options = [...document.querySelectorAll('[role="menuitem"]')];
  expect(options.map((option) => option.getAttribute("aria-label"))).toEqual([
    "Warrior, Town Hall 18, Family, #PYY, selected",
    "Warrior, Town Hall 18, Family, #QYY",
    "Unknown, Town Hall unknown, No clan",
  ]);
  expect(options[0].textContent).toContain("Family · #PYY");
  expect(
    options[0]
      .querySelector(".roster-menu-leading")
      ?.getAttribute("aria-hidden"),
  ).toBe("true");
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 30));
  });
  expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
  await act(async () => (options[1] as HTMLElement).click());
  await click("Cancel");
  expect(button("Phoenix, have")).toBeTruthy();
  expect(button("Account: Warrior, Town Hall 18, Family, #PYY")).toBeTruthy();
  await click("Account: Warrior, Town Hall 18, Family, #PYY");
  await act(async () =>
    document
      .querySelector<HTMLElement>('[role="menuitem"][data-key="#QYY"]')!
      .click(),
  );
  await click("Discard");
  expect(button("Account: Warrior, Town Hall 18, Family, #QYY")).toBeTruthy();
  expect(button("Phoenix, missing")).toBeTruthy();
});

it("keeps conflict and draft when Load latest cannot read the selected account", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.endsWith("/groups/pets")
      ? Promise.reject(new ApiError("Conflict", 409))
      : previous(path, method, body),
  );
  await mount();
  await click("Phoenix, missing");
  await click("Save Pets");
  data.accounts = [
    {
      tag: "#QYY",
      name: "Other",
      clan_tag: null,
      clan_name: null,
      in_family: false,
    },
  ];
  data.accounts_incomplete = true;
  data.collections = [];
  await click("Load latest");
  expect(host.textContent).toContain(
    "Linked accounts could not be checked. Try again.",
  );
  expect(button("Phoenix, have")).toBeTruthy();
  expect(button("Save Pets").disabled).toBe(true);
  expect(button("Load latest")).toBeTruthy();
  expect(dirty).toHaveBeenLastCalledWith(true);
});

for (const missing of ["account", "collection"]) {
  it(`keeps conflict and draft when Load latest omits the ${missing} from a complete response`, async () => {
    const previous = api.getMockImplementation()!;
    api.mockImplementation((path, method, body) =>
      path.endsWith("/groups/pets")
        ? Promise.reject(new ApiError("Conflict", 409))
        : previous(path, method, body),
    );
    await mount();
    await click("Phoenix, missing");
    await click("Save Pets");
    if (missing === "account") data.accounts = [];
    else data.collections = [];
    data.accounts_incomplete = false;
    await click("Load latest");
    expect(host.textContent).toContain(
      "Linked accounts could not be checked. Try again.",
    );
    expect(button("Phoenix, have")).toBeTruthy();
    expect(button("Save Pets").disabled).toBe(true);
    expect(button("Load latest")).toBeTruthy();
    expect(dirty).toHaveBeenLastCalledWith(true);
  });
}

it("clears the linked-account error after Load latest succeeds on retry", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.endsWith("/groups/pets")
      ? Promise.reject(new ApiError("Conflict", 409))
      : previous(path, method, body),
  );
  await mount();
  await click("Phoenix, missing");
  await click("Save Pets");
  const accounts = data.accounts;
  data.accounts = [];
  data.accounts_incomplete = true;
  await click("Load latest");
  expect(host.textContent).toContain(
    "Linked accounts could not be checked. Try again.",
  );
  data.accounts = accounts;
  data.accounts_incomplete = false;
  data.collections[0].groups.pets = {
    missing: ["phoenix"],
    spare: [],
    revision: 3,
    saved_at: "2027-01-01T12:00:00Z",
  };
  await click("Load latest");
  expect(host.textContent).not.toContain(
    "Linked accounts could not be checked. Try again.",
  );
  expect(host.textContent).not.toContain("These cards changed somewhere else.");
  expect(button("Load latest")).toBeUndefined();
  expect(button("Phoenix, missing")).toBeTruthy();
  expect(dirty).toHaveBeenLastCalledWith(false);
});

it("keeps an unrelated visibility error after a successful Load latest", async () => {
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) => {
    if (path.endsWith("/groups/pets"))
      return Promise.reject(new ApiError("Conflict", 409));
    if (path.endsWith("/visibility"))
      return Promise.reject(new ApiError("Visibility update failed.", 500));
    return previous(path, method, body);
  });
  await mount();
  await click("Phoenix, missing");
  await click("Save Pets");
  await click("Heroes");
  await act(async () =>
    host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
  );
  expect(host.textContent).toContain("Visibility update failed.");
  await click("Load latest");
  expect(host.textContent).toContain("Visibility update failed.");
  expect(button("Load latest")).toBeUndefined();
  expect(dirty).toHaveBeenLastCalledWith(false);
});

for (const clan of ["other", "none"]) {
  it(`lets the member save ${clan}-clan cards and blocks Find trades locally`, async () => {
    data.accounts[0] = {
      ...data.accounts[0],
      in_family: false,
      clan_tag: clan === "other" ? "#QYY" : null,
      clan_name: clan === "other" ? "Other clan" : null,
    };
    await mount();
    expect(host.textContent).toContain(
      "Members can see these cards when this account is in a family clan.",
    );
    await click("Phoenix, missing");
    await click("Save Pets");
    expect(api).toHaveBeenCalledWith(
      "/event-cards/accounts/%23PYY/groups/pets",
      "PATCH",
      { revision: 0, missing: [], spare: [] },
    );
    await act(async () =>
      host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
    );
    expect(
      api.mock.calls.filter(([path]) => path.endsWith("/visibility")),
    ).toHaveLength(1);
    await click("Find trades");
    expect(host.textContent).toContain("This account is not in a family clan");
    expect(host.textContent).toContain(
      "Find trades works when it joins a family clan.",
    );
    expect(host.textContent).not.toContain("Enter your cards first");
    expect(api.mock.calls.some(([path]) => path.includes("/matches?"))).toBe(
      false,
    );
  });
}
it("uses clan and family status in all 48 options and scrolls to the selected account", async () => {
  data.accounts = Array.from({ length: 48 }, (_, i) => ({
    tag: `#ACCOUNT${i}`,
    name: `Warrior ${i}`,
    town_hall: 18,
    clan_tag: i % 3 === 2 ? null : "#QYY",
    clan_name: i % 3 === 2 ? null : i % 3 === 1 ? "Other clan" : "Family",
    in_family: i % 3 === 0,
  }));
  const scroll = vi
    .spyOn(HTMLElement.prototype, "scrollIntoView")
    .mockImplementation(() => {});
  await mount();
  await click("Account: Warrior 0, Town Hall 18, Family");
  expect(document.querySelectorAll('[role="menuitem"]')).toHaveLength(48);
  expect(
    document
      .querySelector('[role="menuitem"][data-key="#ACCOUNT1"]')
      ?.getAttribute("aria-label"),
  ).toBe("Warrior 1, Town Hall 18, Other clan · Not a family clan");
  expect(
    document
      .querySelector('[role="menuitem"][data-key="#ACCOUNT2"]')
      ?.getAttribute("aria-label"),
  ).toBe("Warrior 2, Town Hall 18, No clan");
  await act(async () =>
    document
      .querySelector<HTMLElement>('[role="menuitem"][data-key="#ACCOUNT47"]')!
      .click(),
  );
  await click("Account: Warrior 47, Town Hall 18, No clan");
  await act(async () => new Promise((resolve) => setTimeout(resolve, 30)));
  expect(
    document
      .querySelector('[data-roster-menu-selected="true"]')
      ?.getAttribute("data-key"),
  ).toBe("#ACCOUNT47");
  expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
  const dialog = document.querySelector(".card-event-account-panel")!;
  expect(
    dialog.querySelector(".action-panel-heading .action-panel-close"),
  ).toBeTruthy();
  expect(
    dialog.querySelector(".action-panel-content .action-panel-heading"),
  ).toBeNull();
});
it.each([false, true])(
  "distinguishes truly empty accounts from incomplete=%s",
  async (incomplete) => {
    data.accounts = [];
    data.accounts_incomplete = incomplete;
    await mount();
    expect(host.textContent).toContain(
      incomplete
        ? "Linked accounts could not be checked"
        : "No linked accounts",
    );
    if (incomplete)
      expect(host.textContent).not.toContain("No linked accounts");
    else expect(host.textContent).toContain("Link an account, then refresh.");
  },
);
it("retains the page and shows the family message if a selected account leaves before Find trades", async () => {
  data.collections[0].groups.pets = {
    missing: ["phoenix"],
    spare: [],
    revision: 1,
    saved_at: null,
  };
  const previous = api.getMockImplementation()!;
  api.mockImplementation((path, method, body) =>
    path.includes("/matches?")
      ? Promise.reject(
          new ApiError("This account is not in a family clan", 403),
        )
      : previous(path, method, body),
  );
  await mount();
  await click("Find trades");
  expect(host.textContent).toContain("This account is not in a family clan");
  expect(host.textContent).toContain(
    "Find trades works when it joins a family clan.",
  );
  await click("My cards");
  expect(button("Phoenix, missing")).toBeTruthy();
});
it("shows only the open group's save button with two drafts and saves each separately", async () => {
  await mount();
  await click("Phoenix, missing");
  await click("Heroes");
  await click("Barbarian King, missing");
  expect(button("Save Pets")).toBeUndefined();
  await click("Save Heroes");
  expect(
    api.mock.calls
      .filter(([, method]) => method === "PATCH")
      .map(([path]) => path),
  ).toEqual(["/event-cards/accounts/%23PYY/groups/heroes"]);
  await click("Pets · Unsaved");
  expect(button("Phoenix, have")).toBeTruthy();
  await click("Save Pets");
  expect(
    api.mock.calls
      .filter(([, method]) => method === "PATCH")
      .map(([path]) => path),
  ).toEqual([
    "/event-cards/accounts/%23PYY/groups/heroes",
    "/event-cards/accounts/%23PYY/groups/pets",
  ]);
});

it("clears previously loaded trades when the account leaves before the next page", async () => {
  data.collections[0].groups.pets = {
    missing: ["phoenix"],
    spare: [],
    revision: 1,
    saved_at: null,
  };
  const previous = api.getMockImplementation()!;
  let matchReads = 0;
  api.mockImplementation((path, method, body) => {
    if (!path.includes("/matches?")) return previous(path, method, body);
    matchReads += 1;
    return matchReads === 1
      ? Promise.resolve({
          have: [],
          need: [],
          offset: 0,
          limit: 50,
          has_more: true,
        })
      : Promise.reject(
          new ApiError("This account is not in a family clan", 403),
        );
  });
  await mount();
  await click("Find trades");
  expect(button("Load more")).toBeTruthy();
  await click("Load more");
  expect(host.textContent).toContain("This account is not in a family clan");
  expect(button("Load more")).toBeUndefined();
  expect(host.textContent).not.toContain("Members who have a card you need");
});

it.each([
  {
    clan_tag: "#QYY",
    clan_name: "Other clan",
    line: "Other clan · Not a family clan",
  },
  { clan_tag: null, clan_name: null, line: "No clan" },
])(
  "shows the single account's $line without opening an account menu",
  async ({ clan_tag, clan_name, line }) => {
    data.accounts[0] = {
      ...data.accounts[0],
      clan_tag,
      clan_name,
      in_family: false,
    };
    await mount();
    const identity = host.querySelector(".card-event-single-account")!;
    expect(identity.querySelector("h2")?.textContent).toBe("Fixture warrior");
    expect(identity.querySelector("p")?.textContent).toBe(line);
    expect(host.querySelector('[aria-haspopup="menu"]')).toBeNull();
    await click("Find trades");
    expect(
      host.querySelector(".card-event-single-account p")?.textContent,
    ).toBe(line);
    expect(host.textContent).toContain("This account is not in a family clan");
  },
);

it("exposes loaded accounts after a partial refresh while keeping the unavailable selection read-only", async () => {
  await mount();
  await click("Phoenix, missing");
  data.accounts = [
    {
      tag: "#QYY",
      name: "Straße",
      clan_tag: "#QYY",
      clan_name: "Family",
      in_family: true,
    },
    {
      tag: "#RRR",
      name: "Strasse z",
      clan_tag: null,
      clan_name: null,
      in_family: false,
    },
  ];
  data.accounts_incomplete = true;
  data.collections = [{ ...blank(), tag: "#QYY" }];
  await click("Refresh");
  expect(button("Phoenix, have").disabled).toBe(true);
  expect(button("Save Pets").disabled).toBe(true);
  expect(
    host.querySelector<HTMLInputElement>('[role="switch"]')!.disabled,
  ).toBe(true);
  await click("Find trades");
  expect(api.mock.calls.some(([path]) => path.includes("/matches?"))).toBe(
    false,
  );
  await click("My cards");
  await click("Account: Select an account");
  expect(document.querySelector('[data-key="#PYY"]')).toBeNull();
  expect(
    host.querySelector(".card-event-unavailable-account")?.textContent,
  ).toContain("Fixture warriorFixture clan · Could not load account");
  expect(
    [...document.querySelectorAll('[role="menuitem"]')].map((row) =>
      row.getAttribute("data-key"),
    ),
  ).toEqual(["#QYY", "#RRR"]);
  await act(async () =>
    document.querySelector<HTMLElement>('[data-key="#QYY"]')!.click(),
  );
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Discard unsaved cards?",
  );
  await click("Cancel");
  expect(button("Phoenix, have").disabled).toBe(true);
  await click("Account: Select an account");
  await act(async () =>
    document.querySelector<HTMLElement>('[data-key="#QYY"]')!.click(),
  );
  await click("Discard");
  expect(button("Phoenix, missing").disabled).toBe(false);
  expect(button("Save Pets").disabled).toBe(false);
  expect(button("Account: Straße, Town Hall unknown, Family")).toBeTruthy();
  expect(
    api.mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(0);
});

it("shows a retry notice for initial partial accounts while keeping loaded accounts usable", async () => {
  data.accounts_incomplete = true;
  await mount();
  expect(host.textContent).toContain(
    "Some linked accounts could not be checked. Try again.",
  );
  expect(button("Phoenix, missing").disabled).toBe(false);
  expect(button("Save Pets").disabled).toBe(false);
  expect(
    host.querySelector<HTMLInputElement>('[role="switch"]')!.disabled,
  ).toBe(false);
  expect(host.textContent).not.toContain("No linked accounts");
  data.accounts_incomplete = false;
  await click("Try again");
  expect(host.textContent).not.toContain(
    "Some linked accounts could not be checked. Try again.",
  );
  await click("Save Pets");
  expect(
    api.mock.calls.filter(([, method]) => method === "PATCH"),
  ).toHaveLength(1);
});

it("reserves inaccessible update text until the first save without moving its element", async () => {
  data.collections[0].updated_at = new Date().toISOString();
  await mount();
  const stamp = host.querySelector(".card-event-visibility-toolbar small")!;
  expect(stamp.classList.contains("is-reserved")).toBe(true);
  expect(stamp.getAttribute("aria-hidden")).toBe("true");
  expect(stamp.textContent).toBe("Updated just now");
  await click("Phoenix, missing");
  await click("Heroes");
  await click("Barbarian King, missing");
  await click("Save Heroes");
  expect(host.querySelector(".card-event-visibility-toolbar small")).toBe(
    stamp,
  );
  expect(stamp.classList.contains("is-reserved")).toBe(false);
  expect(stamp.hasAttribute("aria-hidden")).toBe(false);
  expect(stamp.textContent).toContain("Updated");
});
