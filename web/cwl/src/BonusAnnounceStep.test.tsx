// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import BonusAnnounceStep from "./BonusAnnounceStep";
import type { SavedDraw } from "./bonusRaffle";

it("shows a current all-clan post instead of a second send control", () => {
  const element = document.createElement("div");
  const root = createRoot(element);
  const send = vi.fn();
  act(() =>
    root.render(
      <BonusAnnounceStep
        gate=""
        draw={{ id: 7 } as SavedDraw}
        disabled={false}
        postedWithAll
        onSend={send}
      />,
    ),
  );
  expect(element.textContent).toBe("Posted with all clans");
  expect(element.querySelector("button")).toBeNull();
  expect(send).not.toHaveBeenCalled();
  act(() => root.unmount());
});
