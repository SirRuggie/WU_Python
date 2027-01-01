import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import RosterMenu from "./Menu";
it("retains the full selected month in the accessible name with compact display", () => {
  const html = renderToStaticMarkup(
    <RosterMenu
      label="Season"
      aria-label="Season"
      value="1"
      onValueChange={() => {}}
      options={[
        { value: "1", label: "January 2027", compactLabel: "Jan 2027" },
      ]}
    />,
  );
  expect(html).toContain('aria-label="Season: January 2027"');
  expect(html).toContain('class="roster-menu-full-current">January 2027');
  expect(html).toContain(
    'class="roster-menu-compact-current" aria-hidden="true">Jan 2027',
  );
});
