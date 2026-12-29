import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import RosterListCount from "./RosterListCount";
it.each([0, 1, 125])(
  "Z3 keeps matching and %s selected accessible while shortening the phone count",
  (selected) => {
    const html = renderToStaticMarkup(
      <RosterListCount matching={125} selected={selected} />,
    );
    expect(html).toContain(
      `<span class="roster-list-count-phone" aria-hidden="true">${selected ? `${selected} selected` : "125 matching"}</span>`,
    );
    expect(html).toContain(
      `<span class="roster-list-count-wide" aria-hidden="true">125 matching${selected ? ` · ${selected} selected` : ""}</span>`,
    );
    expect(html).toContain(
      `<span class="sr-only">125 matching${selected ? `, ${selected} selected` : ""}</span>`,
    );
  },
);
