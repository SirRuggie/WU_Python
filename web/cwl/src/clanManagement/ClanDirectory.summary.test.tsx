// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClanDirectory, { filterDirectoryClans } from "./ClanDirectory";
import type { LogRow } from "../clanLogs/logTypes";
const summary = vi.hoisted(() => ({
  rows: [] as LogRow[],
  failures: [] as string[],
  loading: false,
  refresh: vi.fn(),
}));
vi.mock("../clanLogs/useClanLogs", () => ({ useClanLogs: () => summary }));
const clan = {
  tag: "#AAA",
  name: "Amber Vale",
  type: "FWA",
  revision: "r1",
  logo: "",
  banner: "",
};
const rows = [
  "war-reminders",
  "war-feed",
  "strike-notices",
  "fwa-war-plans",
  "th-upgrades",
].map((id, index) => ({
  id,
  clan,
  name: id,
  group: "War",
  enabled: index !== 1 && id !== "strike-notices",
  cadence: "",
  channelId: "1",
  needsChannel: true,
  postedAt: null,
  editor: "/clans",
}));
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  summary.rows = rows;
  summary.loading = false;
  summary.failures = [];
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});
async function render() {
  await act(async () =>
    root.render(
      <ClanDirectory
        clans={[clan]}
        query=""
        onQuery={() => {}}
        clanType=""
        onType={() => {}}
        disabled={false}
        loading={false}
        error=""
        onRetry={() => {}}
        onSelect={() => {}}
        canViewWarPlans
        editorHref={() => "/clans/%23AAA?from=%2Fclans"}
      />,
    ),
  );
}
it("counts known states from the applicable registry rows", async () => {
  await render();
  expect(host.textContent).toContain("3 of 5 logs on");
  expect(
    host.querySelector("a.clan-directory-card")?.getAttribute("href"),
  ).toContain("from=");
  expect(host.querySelector("aside")).toBeNull();
});
it.each(["loading", "failure", "missing", "unknown", "partial"])(
  "omits guessed totals while %s",
  async (mode) => {
    if (mode === "loading") summary.loading = true;
    if (mode === "failure") summary.failures = ["Unavailable"];
    if (mode === "missing") summary.rows = rows.slice(1);
    if (mode === "unknown")
      summary.rows = rows.map((row, i) =>
        i ? row : { ...row, enabledKnown: false },
      );
    if (mode === "partial")
      summary.rows = rows.map((row, i) =>
        i
          ? row
          : {
              ...row,
              health: {
                category: "pending",
                label: "Summary unavailable",
                detail: "",
              },
            },
      );
    await render();
    expect(host.textContent).not.toContain("logs on");
  },
);
it("uses the same whitespace, case and category filter for navigation", () => {
  const extra = { ...clan, tag: "#BBB", name: "Other", type: "CWL" };
  expect(filterDirectoryClans([clan, extra], "  AMBER ", "FWA")).toEqual([
    clan,
  ]);
  expect(filterDirectoryClans([clan, extra], "#bbb", "")).toEqual([extra]);
});
