// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: vi.fn(),
}));
import { api } from "./api";
import MainBonusRules from "./MainBonusRules";
import MemberAssignments from "./MemberAssignments";
let host: HTMLDivElement, root: Root;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.mocked(api).mockReset();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
it.each([
  [0, "Use all your attacks."],
  [1, "Use all your attacks. Make 1 attack or more."],
  [5, "Use all your attacks. Make 5 attacks or more."],
  [7, "Attack in all 7 wars."],
  [null, "Use all your attacks. Make the clan's minimum number of attacks."],
  [
    undefined,
    "Use all your attacks. Make the clan's minimum number of attacks.",
  ],
])("renders the approved minimum variant %s", async (minimumAttacks, text) => {
  await act(async () =>
    root.render(<MainBonusRules minimumAttacks={minimumAttacks} />),
  );
  expect(host.querySelector("li")?.textContent).toBe(text);
  expect(host.textContent).toContain("80% lower in the next 2 CWL draws");
  expect(host.textContent).toContain("each account counts separately");
  expect(host.textContent).toContain(
    "If there are enough bonuses for everyone, there is no draw.",
  );
  expect(host.textContent?.includes("if you are not in one of the wars")).toBe(
    minimumAttacks === 7,
  );
  expect(
    host.textContent?.includes(
      "If you are not in a war, it is not a missed attack.",
    ),
  ).toBe(minimumAttacks !== 7);
  expect(vi.mocked(api)).not.toHaveBeenCalled();
});
it.each([
  ["2027-01", "main", true, false],
  ["2027-02", "main", true, true],
  ["2026-12", "main", false, false],
  ["2027-01", "lazy", false, false],
  [null, "main", false, false],
])(
  "shows member rules only for Main from January 2027 (%s %s)",
  async (month, pool, visible, ended) => {
    vi.mocked(api).mockResolvedValue({
      published: {
        version: 1,
        published_at: "2027-01-01",
        joining_instructions: "",
      },
      accounts: [
        {
          tag: "#P",
          player_name: "Player",
          pool,
          town_hall: 17,
          assigned_clan_tag: "#C",
          assigned_clan_name: "Clan",
        },
      ],
      main_minimum_attacks: 7,
    });
    await act(async () =>
      root.render(
        <MemberAssignments
          seasonId="1"
          seasons={[
            {
              id: 1,
              label: "Fixture",
              status: "published",
              signup_open: false,
              cwl_month: month,
              cwl_ended: ended,
            },
          ]}
        />,
      ),
    );
    const disclosure = host.querySelector<HTMLDetailsElement>(
      ".member-main-bonus-rules",
    );
    expect(!!disclosure).toBe(visible);
    if (visible) {
      expect(disclosure?.open).toBe(false);
      expect(disclosure?.querySelector("summary h2")?.textContent).toBe(
        "How Main bonuses work",
      );
      expect(disclosure?.textContent).toContain("Attack in all 7 wars.");
      expect(
        host
          .querySelector(".member-clan-list")
          ?.compareDocumentPosition(disclosure!),
      ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
      disclosure!.open = true;
      disclosure!.dispatchEvent(new Event("toggle"));
    }
    expect(vi.mocked(api)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api).mock.calls[0][0]).toBe("/seasons/1/my-assignments");
  },
);
