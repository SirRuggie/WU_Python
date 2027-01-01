// @vitest-environment happy-dom
import { act, type ComponentProps } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it } from "vitest";
import DeclarationClan from "./DeclarationClan";

const roots: ReturnType<typeof createRoot>[] = [];
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.innerHTML = "";
});

function render(search = "", open = true, ageMinutes?: number) {
  const host = document.createElement("div");
  document.body.append(host);
  const account = (tag: string, name: string, didnt_join = false) => ({
    tag,
    player_name: name,
    pool: "main",
    assigned_clan_tag: "#CLAN",
    town_hall: 18,
    effective_weight: 120000,
    didnt_join,
  });
  const group = {
    key: "#CLAN",
    tag: "#CLAN",
    name: "Warriors United",
    pool: "main",
    capacity: 15,
    checkedAt:
      ageMinutes === undefined
        ? undefined
        : Date.parse("2027-01-01T06:00:00Z") - ageMinutes * 60_000,
    accounts: [account("#AMBER", "Amber"), account("#BLAZE", "Blaze", true)],
    late: [],
    arrivedTags: [],
    departedExtraTags: [],
    missingCount: 1,
    fillerCount: 0,
    readiness: {
      ready: false,
      arrivedCount: 0,
      needed: 15,
      refreshToConfirm: false,
    },
  } as unknown as ComponentProps<typeof DeclarationClan>["group"];
  const root = createRoot(host);
  roots.push(root);
  act(() => {
    root.render(
      <DeclarationClan
        group={group}
        open={open}
        onToggle={() => {}}
        records={{}}
        now={Date.parse("2027-01-01T06:00:00Z")}
        request={{ seasonId: "1" }}
        search={search}
      />,
    );
  });
  return host;
}

it("keeps the full clan name and state in distinct row fields", () => {
  const host = render("", false);
  const toggle = host.querySelector(".declaration-clan-toggle")!;
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(toggle.getAttribute("aria-label")).toBe(
    "Warriors United, Needs 15, 1 missing · 0/15 in clan",
  );
  expect(toggle.querySelector(".declaration-clan-name")?.textContent).toBe(
    "Warriors United",
  );
  expect(
    toggle.querySelector(".declaration-clan-detail")?.textContent,
  ).toContain("0/15 in clan");
  expect(host.querySelector(".declaration-clan-open")?.textContent).toContain(
    "Open in game",
  );
  expect(host.querySelector(".declaration-clan-open-mobile")).toBeNull();
});

it("places the mobile game link beside the mention action in the open clan", () => {
  const host = render();
  const actions = host.querySelector(".declaration-copy")!;
  const link = actions.querySelector(".declaration-clan-open-mobile")!;
  expect(link.getAttribute("href")).toContain("%23CLAN");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  expect(actions.textContent).toContain("Copy mentions");
});

it("shows a matching Didnt join player and retains the full clan totals", () => {
  const host = render("blaze");
  expect(host.textContent).toContain("Blaze");
  expect(host.textContent).not.toContain("Amber");
  expect(
    host
      .querySelector(".declaration-didnt-join button")
      ?.getAttribute("aria-expanded"),
  ).toBe("true");
  expect(host.querySelector(".declaration-clan-detail")?.textContent).toContain(
    "1 missing",
  );
});

it("shows every category when a clan match supplies an empty player query", () => {
  const host = render();
  expect(host.textContent).toContain("Amber");
  expect(host.textContent).toContain("Didn't join");
});

it("shows the clan check time only after five minutes", () => {
  expect(
    render("", false, 5).querySelector(".declaration-clan-detail")?.textContent,
  ).not.toContain("checked");
  expect(
    render("", false, 6).querySelector(".declaration-clan-detail")?.textContent,
  ).toContain("checked 6m ago");
});
