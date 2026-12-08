// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import DashboardIssues from "./DashboardIssues";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (original) => ({ ...(await original<object>()), api }));

it("copies an issue row reference and announces it outside the list", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const write = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    value: { writeText: write },
    configurable: true,
  });
  api.mockResolvedValue({
    items: [
      {
        id: "abc123",
        at: 1,
        member: null,
        kind: "server_error",
        status: 500,
        action: "/api/cwl/roster",
        method: "GET",
      },
    ],
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () => root.render(<DashboardIssues />));
    const copy = host.querySelector<HTMLButtonElement>(
      ".issue-reference button",
    )!;
    expect(copy.textContent).toBe("Copy");
    expect(host.querySelector(".issue-group-summary")?.textContent).toContain(
      "0 signed-in users",
    );
    await act(async () => copy.click());
    expect(write).toHaveBeenCalledWith("abc123");
    expect(copy.textContent).toBe("Copied");
    expect(
      host.querySelector('[role="status"].load-error-status')?.textContent,
    ).toBe("Reference copied");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

it("groups reports, counts unique signed-in users and opens search matches", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  api.mockResolvedValue({
    items: [
      {
        id: "third",
        at: 1200,
        member: "123456789012345678",
        kind: "service_unavailable",
        status: 503,
        error_type: "TimeoutError",
        action: "/api/cwl/roster",
        method: "GET",
      },
      {
        id: "second",
        at: 900,
        member: "123456789012345678",
        kind: "service_unavailable",
        status: 503,
        error_type: "TimeoutError",
        action: "/api/cwl/weights",
        method: "GET",
      },
      {
        id: "first",
        at: 600,
        member: null,
        kind: "service_unavailable",
        status: 503,
        error_type: "TimeoutError",
        action: "/api/cwl/clans",
        method: "GET",
      },
    ],
    members: {
      "123456789012345678": {
        id: "123456789012345678",
        value: "123456789012345678",
        label: "Tester",
        display_name: "Tester",
        username: "discord_name",
        role_ids: [],
      },
    },
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () => root.render(<DashboardIssues />));
    expect(host.querySelectorAll(".issue-group")).toHaveLength(1);
    const summary = host.querySelector(".issue-group-summary")!;
    expect(summary.textContent).toContain("3 reports");
    expect(summary.textContent).toContain("1 signed-in user");
    expect(host.querySelectorAll(".issue-row")).toHaveLength(3);
    expect(host.querySelectorAll(".issue-details summary")).toHaveLength(3);
    expect(host.querySelector(".issue-group")!.hasAttribute("open")).toBe(
      false,
    );
    const input = host.querySelector<HTMLInputElement>('input[type="search"]')!;
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!;
    await act(async () => {
      setter.call(input, "second");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(host.querySelectorAll(".issue-row")).toHaveLength(1);
    expect(host.querySelector(".issue-reference")?.textContent).toContain(
      "second",
    );
    expect(host.querySelector(".issue-group")!.hasAttribute("open")).toBe(true);
    expect(api).toHaveBeenCalledWith("/issues");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
