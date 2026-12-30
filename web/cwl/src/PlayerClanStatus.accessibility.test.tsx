// @vitest-environment happy-dom
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import PlayerClanStatus, { playerClanStatus } from "./PlayerClanStatus";

it("gives the spoken Now in clan description one named, accessible note", () => {
  const status = playerClanStatus(
    "#HOME",
    "Home",
    {
      current_clan_tag: "#OTHER",
      current_clan_name: "Other clan",
      current_clan_checked_at: "2026-10-28T12:00:00Z",
    },
    Date.parse("2026-10-28T12:04:00Z"),
  );
  const host = document.createElement("div");
  host.innerHTML = renderToStaticMarkup(<PlayerClanStatus status={status} />);
  const namedNotes = [...host.querySelectorAll('[role="note"]')].filter(
    (note) => note.getAttribute("aria-label")?.includes("Now in Other clan"),
  );
  expect(namedNotes).toHaveLength(1);
  expect(namedNotes[0].getAttribute("aria-label")).toBe(status.description);
  expect(namedNotes[0].classList.contains("sr-only")).toBe(true);
  expect(namedNotes[0].textContent).toBe("");
  expect(
    host.querySelector('.player-location-pin[aria-hidden="true"]'),
  ).not.toBeNull();
  expect(
    host.querySelector('.player-location-pin[aria-label="Now in"]'),
  ).toBeNull();
});

it("uses full words for neutral location age and keeps the pin while checking", () => {
  const checked = playerClanStatus(
    null,
    "",
    {
      current_clan_name: "Family",
      current_clan_tag: "#FAMILY",
      current_clan_checked_at: "2026-10-28T12:00:00Z",
    },
    Date.parse("2026-10-28T13:04:00Z"),
  );
  const host = document.createElement("div");
  host.innerHTML = renderToStaticMarkup(
    <PlayerClanStatus
      status={checked}
      neutral
      currentOnly
      showAssigned={false}
    />,
  );
  expect(
    host.querySelector('[role="note"]')?.getAttribute("aria-label"),
  ).toContain("1 hour 4 minutes ago");
  const unknown = playerClanStatus(null, "", {}, Date.now(), true);
  host.innerHTML = renderToStaticMarkup(
    <PlayerClanStatus
      status={unknown}
      neutral
      currentOnly
      showAssigned={false}
    />,
  );
  expect(host.querySelector(".player-location-pin")).not.toBeNull();
  expect(host.querySelector(".is-location-unknown")?.textContent).toBe(
    "Checking…",
  );
});

it("396F unknown location never starts with a loose separator", () => {
  const status = playerClanStatus(null, "Unplaced", {}, Date.now());
  const host = document.createElement("div");
  host.innerHTML = renderToStaticMarkup(
    <PlayerClanStatus status={status} showAssigned={false} />,
  );
  expect(host.querySelector(".roster-player-current")?.textContent).toBe(
    "location not checked yet",
  );
});
