import { expect, it } from "vitest";
import { applicationSteps } from "./applicationSteps";
import type { ManagementSection } from "./serverManagement";
const row = (
  id: string,
  extra: Partial<ManagementSection> = {},
): ManagementSection => ({
  id,
  label: id,
  description: "",
  group: "Recruitment",
  allowed: true,
  ...extra,
});
it("keeps the applicant journey in order and testing last without unrelated or denied editors", () => {
  const groups = applicationSteps(
    [
      row("ticket_testing"),
      row("staff--main"),
      row("ticket_settings"),
      row("question--fwa"),
      row("gauntlet--apply"),
      row("roles"),
      row("publish--apply", { allowed: false }),
    ],
    "",
  );
  expect(groups.map((group) => group.title)).toEqual([
    "Application entry",
    "Applicant questions",
    "Staff responses",
    "Channels, roles & timing",
    "Testing",
  ]);
  expect(
    groups.flatMap((group) => group.items.map((item) => item.id)),
  ).toHaveLength(6);
});
it("searches visible descriptions and group names while retaining exact editor endpoints", () => {
  const item = row("question--main", {
    label: "Main",
    description: "Ask their player tag",
    endpoint: "/manage/questions/main",
  });
  expect(applicationSteps([item], "PLAYER TAG")[0].items).toEqual([
    { ...item, group: "Questions" },
  ]);
  expect(
    applicationSteps([item], "Applicant questions")[0].items[0].endpoint,
  ).toBe(item.endpoint);
  expect(applicationSteps([item], "unmatched")).toEqual([]);
});

it("lists Warrior Desk directly in channels and roles with the existing editor endpoint", () => {
  const groups = applicationSteps([row("ticket_settings")], "");
  const channels = groups.find(
    (group) => group.title === "Channels, roles & timing",
  )!;
  expect(channels.items.map((item) => item.label)).toEqual([
    "ticket_settings",
    "Warrior Desk",
  ]);
  expect(channels.items[1].endpoint).toBe("/manage/ticket-settings/desk");
  expect(
    applicationSteps([row("ticket_settings", { allowed: false })], ""),
  ).toEqual([]);
});

it.each(["approval", "denial"])(
  "398 searches %s decision messages in Staff responses",
  (kind) => {
    const decision = row(`decision--${kind}`, {
      label: `${kind === "approval" ? "Approval" : "Denial"} messages`,
      endpoint: `/manage/content/decision--${kind}`,
    });
    const groups = applicationSteps(
      [decision, row(`decision--${kind}`, { allowed: false })],
      kind,
    );
    expect(groups).toHaveLength(1);
    expect(groups[0].title).toBe("Staff responses");
    expect(groups[0].items).toEqual([{ ...decision, group: "Staff messages" }]);
  },
);
