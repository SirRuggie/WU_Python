// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import MyStrikesCard from "./MyStrikesCard";

const apiMock = vi.hoisted(() => vi.fn());
vi.mock("./api", () => ({
  api: apiMock,
  ApiError: class ApiError extends Error {},
}));

const host = document.createElement("div");
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  document.body.append(host);
  root = createRoot(host);
  apiMock.mockReset();
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

async function renderResult(result: unknown) {
  apiMock.mockResolvedValue(result);
  await act(async () => {
    root.render(<MyStrikesCard userKey="member:session" />);
  });
  await act(async () => Promise.resolve());
}

describe("My strikes card", () => {
  it("shows confirmed empty accounts only after a complete link read", async () => {
    await renderResult({
      accounts: [],
      disputed_accounts: [],
      links_partial: false,
    });
    expect(host.textContent).toContain("No linked Clash accounts were found");
    expect(host.textContent).not.toContain("0 active strikes");
  });

  it("does not turn incomplete account-link reads into an empty state", async () => {
    await renderResult({
      accounts: [],
      disputed_accounts: [],
      links_partial: true,
      link_warning: "Some account links could not be verified.",
    });
    expect(host.textContent).toContain("could not be fully checked");
    expect(host.textContent).not.toContain("Link an account in Discord");
    expect(host.textContent).not.toContain("0 active strikes");
  });

  it("shows only the disputed-link warning without strike details", async () => {
    await renderResult({
      accounts: [],
      disputed_accounts: [{ tag: "#PRIVATE", link_status: "disputed" }],
      links_partial: false,
    });
    expect(host.textContent).toContain("under review");
    expect(host.textContent).toContain("details are hidden");
    expect(host.textContent).not.toContain("#PRIVATE");
    expect(host.textContent).not.toContain("0 active strikes");
  });

  it("renders confirmed strikes and expiry dates from a successful read", async () => {
    await renderResult({
      accounts: [
        {
          tag: "#OWNED",
          name: "Owned account",
          town_hall: 16,
          current_clan_name: "North",
          link_status: "linked",
          active_strikes: 1,
          active: [
            {
              occurred_at: "2026-12-10T12:00:00+00:00",
              clan_tag: "#NORTH",
              clan_name: "North",
              reason: "Missed both attacks",
              expires_at: "2027-02-08T12:00:00+00:00",
            },
          ],
          streak: { wars_played: 1, next_milestone: 2, wars_remaining: 1 },
        },
      ],
      disputed_accounts: [],
      links_partial: false,
    });
    expect(host.textContent).toContain("Owned account");
    expect(host.textContent).toContain("1active strike");
    expect(host.textContent).toContain("Missed both attacks");
    expect(host.textContent).toContain("expires");
    expect(host.textContent).toContain(
      "Each strike is removed automatically after 60 days.",
    );
  });

  const account = {
    tag: "#OWNED",
    name: "Owned account",
    link_status: "linked",
    active_strikes: 0,
    active: [],
    streak: { wars_played: 0, next_milestone: 2, wars_remaining: 2 },
  };

  it.each([0, 1, 2])(
    "uses the correct war noun for a streak of %i",
    async (wars) => {
      await renderResult({
        accounts: [
          { ...account, streak: { ...account.streak, wars_played: wars } },
        ],
        disputed_accounts: [],
        links_partial: false,
      });
      await act(async () =>
        host
          .querySelector<HTMLButtonElement>('[aria-expanded="false"]')!
          .click(),
      );
      expect(host.textContent).toContain(
        `${wars}${wars === 1 ? "war" : "wars"} in a row`,
      );
    },
  );

  it.each([
    null,
    {},
    { accounts: [], links_partial: false },
    { accounts: {}, disputed_accounts: [], links_partial: false },
    { accounts: [null], disputed_accounts: [], links_partial: false },
    {
      accounts: [{ tag: "#OWNED", name: "Incomplete", active_strikes: 0 }],
      disputed_accounts: [],
      links_partial: false,
    },
    {
      accounts: [{ ...account, active_strikes: 1, active: [null] }],
      disputed_accounts: [],
      links_partial: false,
    },
    {
      accounts: [{ ...account, streak: null }],
      disputed_accounts: [],
      links_partial: false,
    },
    {
      accounts: [
        { ...account, streak: { ...account.streak, wars_played: "0" } },
      ],
      disputed_accounts: [],
      links_partial: false,
    },
    {
      accounts: [],
      disputed_accounts: [{ tag: "#PRIVATE", link_status: "linked" }],
      links_partial: false,
    },
  ])("contains malformed responses within the card (%j)", async (response) => {
    await renderResult(response);
    expect(host.querySelector('[role="alert"]')?.textContent).toContain(
      "Your strike status could not be checked",
    );
    expect(host.textContent).toContain("Retry My strikes");
    expect(host.textContent).not.toContain("No linked Clash accounts");
    expect(host.textContent).not.toContain("No active strikes");
    expect(host.textContent).not.toContain("0 active strikes");
  });

  it("recovers a failed strike read through its own retry action", async () => {
    apiMock.mockRejectedValueOnce(new Error("Unavailable"));
    await act(async () =>
      root.render(<MyStrikesCard userKey="member:session" />),
    );
    apiMock.mockResolvedValue({
      accounts: [account],
      disputed_accounts: [],
      links_partial: false,
    });
    await act(async () =>
      host.querySelector<HTMLButtonElement>("button")!.click(),
    );
    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(host.textContent).toContain("No strikes.");
    expect(host.textContent).not.toContain("Owned account");
    expect(apiMock.mock.calls.every((call) => call[1] === "GET")).toBe(true);
  });

  it("orders active strikes first and discloses zero-strike accounts", async () => {
    const struck = (tag: string, name: string, count: number) => ({
      ...account,
      tag,
      name,
      active_strikes: count,
      active: Array.from({ length: count }, () => ({
        occurred_at: null,
        clan_tag: null,
        clan_name: null,
        reason: null,
        expires_at: null,
      })),
    });
    await renderResult({
      accounts: [
        account,
        struck("#B", "Beta", 1),
        struck("#C", "Charlie", 3),
        struck("#A", "Alpha", 3),
      ],
      disputed_accounts: [],
      links_partial: false,
    });
    const names = () =>
      [...host.querySelectorAll("h3")].map((node) => node.textContent);
    expect(names()).toEqual(["Alpha", "Charlie", "Beta"]);
    expect(host.querySelector(".my-strikes-eyebrow")).toBeNull();
    const toggle = host.querySelector<HTMLButtonElement>("[aria-expanded]")!;
    expect(toggle.textContent).toBe("Show");
    expect(host.textContent).toContain("1 account with no strikes");
    await act(async () => toggle.click());
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(names()).toEqual(["Alpha", "Charlie", "Beta", "Owned account"]);
    expect(host.querySelector(".my-strikes-zero")?.textContent).toBe("0");
    await act(async () => toggle.click());
    expect(names()).toEqual(["Alpha", "Charlie", "Beta"]);
  });

  it.each([1, 2])(
    "labels %i zero-strike accounts with the correct noun",
    async (count) => {
      await renderResult({
        accounts: Array.from({ length: count }, (_, index) => ({
          ...account,
          tag: `${account.tag}${index}`,
        })),
        disputed_accounts: [],
        links_partial: false,
      });
      expect(host.textContent).toContain("No strikes.");
      expect(host.textContent).toContain(
        `${count} ${count === 1 ? "account" : "accounts"} with no strikes`,
      );
      expect(host.querySelector("h3")).toBeNull();
      expect(host.querySelector('[aria-expanded="false"]')?.textContent).toBe(
        "Show",
      );
      expect(apiMock).toHaveBeenCalledTimes(1);
    },
  );

  it("shows an unavailable error instead of a false zero", async () => {
    apiMock.mockRejectedValue(new Error("Unavailable"));
    await act(async () => {
      root.render(<MyStrikesCard userKey="member:session" />);
    });
    await act(async () => Promise.resolve());
    expect(host.textContent).toContain("could not be checked");
    expect(host.textContent).toContain("Retry My strikes");
    expect(host.textContent).not.toContain("0 active strikes");
  });
});

it("opens the signed-in card heading after Home mounts for a notice link", async () => {
  const previous = location.pathname + location.search + location.hash;
  const scroll = vi
    .spyOn(HTMLElement.prototype, "scrollIntoView")
    .mockImplementation(() => {});
  try {
    history.replaceState(null, "", "/#my-strikes-title");
    await renderResult({
      accounts: [],
      disputed_accounts: [],
      links_partial: false,
    });
    const heading = host.querySelector("#my-strikes-title");
    expect(scroll).toHaveBeenCalledWith({ block: "start", behavior: "auto" });
    expect(document.activeElement).toBe(heading);
  } finally {
    history.replaceState(null, "", previous);
    scroll.mockRestore();
  }
});
