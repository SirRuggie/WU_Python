// @vitest-environment happy-dom
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import ApplicationSettingsIndex from "./ApplicationSettingsIndex";
import ServerSettingsIndex from "./ServerSettingsIndex";

it.each(["applications", "server settings"] as const)(
  "%s keeps its accessible query first in the shared toolbar",
  async (page) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    const query = vi.fn();
    const open = vi.fn();
    const content: ReactNode =
      page === "applications" ? (
        <ApplicationSettingsIndex
          sections={[]}
          query=""
          onQuery={query}
          onOpen={open}
        />
      ) : (
        <ServerSettingsIndex
          sections={[]}
          query=""
          onQuery={query}
          onOpen={open}
        />
      );
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () => root.render(content));
      const toolbar = host.querySelector(".list-toolbar")!;
      const input = toolbar.querySelector<HTMLInputElement>(
        'input[type="search"]',
      )!;
      expect(toolbar.firstElementChild?.contains(input)).toBe(true);
      expect(input.getAttribute("aria-label")).toBe(
        page === "applications"
          ? "Find an application setting"
          : "Find a setting",
      );
      expect(input.placeholder).toBeTruthy();
      expect(input.closest("label")).toBeNull();
      await act(async () => {
        Object.getOwnPropertyDescriptor(
          HTMLInputElement.prototype,
          "value",
        )!.set!.call(input, "Fixture search");
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      expect(query).toHaveBeenCalledWith("Fixture search");
      expect(open).not.toHaveBeenCalled();
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
