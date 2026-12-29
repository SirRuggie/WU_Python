// @vitest-environment happy-dom
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import CwlRoleWorkWarning, { type RoleWorkState } from "./CwlRoleWorkWarning";

it.each(["paused", "unavailable"] as RoleWorkState[])(
  "shows one persistent red role warning for %s",
  (state) => {
    const html = renderToStaticMarkup(
      createElement(CwlRoleWorkWarning, { status: { state, waiting: 3 } }),
    );
    expect(html).toContain('role="alert"');
    expect(html).toContain("attention-summary is-danger");
    expect(html).toContain(
      state === "paused"
        ? "CWL role updates are stopped"
        : "CWL role updates are not running",
    );
    expect(html).toContain(
      "New signups do not get their role. Signups are safe.",
    );
    expect(html).toContain("3 updates wait.");
    expect(html).not.toContain("<button");
  },
);

it.each([0, null])("omits an empty or unknown waiting count", (waiting) => {
  const html = renderToStaticMarkup(
    createElement(CwlRoleWorkWarning, { status: { state: "paused", waiting } }),
  );
  expect(html).not.toContain("updates wait");
});

it("removes the warning only after a healthy read", () => {
  expect(
    renderToStaticMarkup(
      createElement(CwlRoleWorkWarning, {
        status: { state: "ok", waiting: 3 },
      }),
    ),
  ).toBe("");
});

it("keeps the restart count outcome at the header after work becomes healthy", () => {
  const notice =
    "Role work restarted. 2 members were not checked. Check their roles in Discord.";
  const html = renderToStaticMarkup(
    createElement(CwlRoleWorkWarning, {
      status: { state: "ok", waiting: 0, notice },
    }),
  );
  expect(html).toContain(notice);
  expect(html).toContain('role="status"');
  expect(html).not.toContain("Needs attention");
});

it.each([0, 1, 2])("formats waiting count %s", (waiting) => {
  const html = renderToStaticMarkup(
    createElement(CwlRoleWorkWarning, {
      status: { state: "paused", waiting },
    }),
  );
  if (waiting === 0) expect(html).not.toContain("wait");
  else
    expect(html).toContain(
      waiting === 1 ? "1 update waits." : "2 updates wait.",
    );
});

it.each([0, 2])("styles restart notice for %s unknown members", (count) => {
  const html = renderToStaticMarkup(
    createElement(CwlRoleWorkWarning, {
      status: {
        state: "ok",
        waiting: 0,
        notice: count
          ? "Role work restarted. 2 members were not checked."
          : "Role work restarted.",
      },
    }),
  );
  expect(html).toContain(count ? 'class="notice"' : 'class="notice success"');
});
