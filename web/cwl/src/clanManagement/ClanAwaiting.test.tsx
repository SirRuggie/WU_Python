import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import ClanCategories from "./ClanCategories";
import { filterDirectoryClans } from "./ClanDirectory";
const clans = [
  { tag: "#A", name: "Active", type: "CWL", logo: "" },
  { tag: "#B", name: "Waiting", type: "Awaiting", logo: "" },
];
it("excludes Awaiting from All and exposes it only under its own filter", () => {
  expect(filterDirectoryClans(clans, "", "").map((c) => c.tag)).toEqual(["#A"]);
  expect(filterDirectoryClans(clans, "", "Awaiting").map((c) => c.tag)).toEqual(
    ["#B"],
  );
});
it("shows correct All and Awaiting counts with Awaiting last and hides zero", () => {
  const html = renderToStaticMarkup(
    <ClanCategories clans={clans} value="" onChange={() => {}} />,
  );
  expect(html).toMatch(/All clans[\s\S]*?>1</);
  expect(html.lastIndexOf("Awaiting")).toBeGreaterThan(html.lastIndexOf("CWL"));
  expect(html).toMatch(/Awaiting[\s\S]*?>1</);
  expect(
    renderToStaticMarkup(
      <ClanCategories clans={clans.slice(0, 1)} value="" onChange={() => {}} />,
    ),
  ).not.toContain("Awaiting");
});
