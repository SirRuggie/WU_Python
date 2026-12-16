// @vitest-environment happy-dom
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import StrikeHistoryRow from "./StrikeHistoryRow";
import type { Entry } from "./StrikesWorkspace";

it("shows the disputed link label with the account name and tag in history", () => {
  const item: Entry = {
    id: "fixture",
    player_tag: "#P2Y",
    player_name: "<img onerror=bad()>",
    link_status: "disputed",
    kind: "strike",
    status: "active",
    source: "war",
    war_end: "2026-12-15T12:00:00Z",
    discord_id: "123456789123456789",
  };
  const markup = renderToStaticMarkup(
    <StrikeHistoryRow
      item={item}
      showIdentity
      canRemove={false}
      removing={false}
      onRemove={() => {}}
    />,
  );
  const host = document.createElement("div");
  host.innerHTML = markup;
  expect(host.textContent).toContain("Disputed link · no ping");
  expect(host.textContent).toContain("#P2Y");
  expect(host.textContent).toContain("<img onerror=bad()>");
  expect(host.querySelector("img")).toBeNull();
  expect(host.textContent).not.toContain("123456789123456789");
});

it("labels a resolved conflict with the chosen human owner and keeps the account facts", () => {
  const item: Entry = {
    id: "resolved",
    player_tag: "#P2Y",
    player_name: "Fixture player",
    link_status: "resolved_conflict",
    link_owner_name: "Fixture owner",
    kind: "strike",
    status: "active",
    source: "war",
    war_end: "2026-12-15T12:00:00Z",
    discord_id: "123456789123456789",
  };
  const markup = renderToStaticMarkup(
    <StrikeHistoryRow
      item={item}
      showIdentity
      canRemove={false}
      removing={false}
      onRemove={() => {}}
    />,
  );
  const host = document.createElement("div");
  host.innerHTML = markup;
  expect(host.textContent).toContain("Fixture player · #P2Y");
  expect(host.textContent).toContain("Link conflict · used Fixture owner");
  expect(host.textContent).not.toContain("123456789123456789");
  expect(host.textContent).not.toContain("Disputed link");
});
