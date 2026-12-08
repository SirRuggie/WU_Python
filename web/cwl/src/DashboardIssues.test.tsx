import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import DashboardIssues, {
  groupIssues,
  issueTimeRange,
  matchesIssue,
  type Issue,
} from "./DashboardIssues";
import DiscordIdentity from "./DiscordIdentity";
import { formatDateTime } from "./format";
import type { MemberOption } from "./MemberPicker";
const issue: Issue = {
  id: "abc123",
  at: 1,
  member: "123456789012345678",
  kind: "server_error",
  status: 500,
  action: "/api/cwl/roster",
  method: "GET",
};
const profile: MemberOption = {
  id: issue.member!,
  value: issue.member!,
  label: "Tester",
  display_name: "<Tester>",
  username: "discord_name",
  avatar_url: "https://cdn.discordapp.com/avatars/test.png",
  role_ids: [],
};
describe("readable issue history", () => {
  it("finds names, usernames, IDs and references without case sensitivity", () => {
    for (const search of [
      "<TESTER>",
      "DISCORD_NAME",
      issue.member!,
      "ABC123",
      "roster",
    ]) {
      expect(matchesIssue(issue, { [profile.id]: profile }, search, "")).toBe(
        true,
      );
    }
    expect(matchesIssue(issue, {}, "abc", "network_error")).toBe(false);
    expect(matchesIssue(issue, {}, issue.member!, "")).toBe(true);
  });
  it("renders supplied Discord identity safely without an additional lookup", () => {
    const html = renderToStaticMarkup(
      <DiscordIdentity userId={profile.id} resolvedMember={profile} />,
    );
    expect(html).toContain("&lt;Tester&gt;");
    expect(html).toContain("@discord_name");
    expect(html).not.toContain("Discord ID:");
    expect(html).toContain("cdn.discordapp.com/avatars/test.png");
    expect(html).not.toContain("Loading Discord");
  });
  it("provides labeled search, filters, loading and secondary history", () => {
    const html = renderToStaticMarkup(<DashboardIssues />);
    expect(html).toContain("Find an issue");
    expect(html).toContain("Issue type");
    expect(html).toContain("Loading reports…");
    expect(html).toContain("About this history");
  });
});

describe("issue report runs", () => {
  const report = (
    id: string,
    at: number,
    extra: Partial<Issue> = {},
  ): Issue => ({ ...issue, id, at, ...extra });

  it("joins exactly ten-minute gaps and starts a new run above the boundary", () => {
    const groups = groupIssues([
      report("newest", 2401),
      report("edge", 1801),
      report("older", 1200),
    ]);
    expect(groups.map((group) => group.items.map((item) => item.id))).toEqual([
      ["newest", "edge"],
      ["older"],
    ]);
    expect(groups[0]).toMatchObject({ newestAt: 2401, oldestAt: 1801 });
  });

  it("chains nearby reports and sorts an unsorted input without changing it", () => {
    const input = [
      report("oldest", 0),
      report("newest", 1080),
      report("middle", 540),
    ];
    const original = [...input];
    const groups = groupIssues(input);
    expect(groups).toHaveLength(1);
    expect(groups[0].items.map((item) => item.id)).toEqual([
      "newest",
      "middle",
      "oldest",
    ]);
    expect(input).toEqual(original);
  });

  it("keeps kind, response and error types separate while allowing interleaved reports", () => {
    const groups = groupIssues([
      report("a1", 1200, { error_type: "UpstreamUnavailable" }),
      report("b", 1100, { error_type: "TimeoutError" }),
      report("c", 1000, { status: 503, error_type: "UpstreamUnavailable" }),
      report("d", 900, {
        kind: "service_unavailable",
        error_type: "UpstreamUnavailable",
      }),
      report("a2", 800, { error_type: "UpstreamUnavailable" }),
    ]);
    expect(groups.map((group) => group.items.map((item) => item.id))).toEqual([
      ["a1", "a2"],
      ["b"],
      ["c"],
      ["d"],
    ]);
  });

  it("groups old receipts with absent or null error types and handles empty history", () => {
    expect(groupIssues([])).toEqual([]);
    expect(
      groupIssues([report("one", 600), report("two", 0, { error_type: null })]),
    ).toHaveLength(1);
  });

  it("searches individual error types and names before grouping", () => {
    const rows = [
      report("named", 600, { error_type: "TimeoutError" }),
      report("anonymous", 500, { member: null }),
    ];
    const matching = rows.filter((item) =>
      matchesIssue(item, { [profile.id]: profile }, "DISCORD_NAME", ""),
    );
    expect(groupIssues(matching)[0].items.map((item) => item.id)).toEqual([
      "named",
    ]);
    expect(matchesIssue(rows[0], {}, "timeouterror", "")).toBe(true);
  });

  it("includes dates when a run crosses midnight", () => {
    const newestAt = new Date(2026, 11, 8, 0, 1).getTime() / 1000;
    const group = groupIssues([
      report("late", newestAt),
      report("early", newestAt - 120),
    ])[0];
    expect(issueTimeRange(group)).toContain("–");
    expect(issueTimeRange(group)).toContain(
      formatDateTime(new Date(group.oldestAt * 1000)),
    );
    expect(issueTimeRange(group)).toContain(
      formatDateTime(new Date(group.newestAt * 1000)),
    );
  });
});
