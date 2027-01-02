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

for (const scope of ["one", "all"] as const) {
  for (const status of ["sent", "uncertain", "sending"] as const) {
    it(`blocks normal clan send for ${status} shared ${scope} coverage`, () => {
      const element = document.createElement("div");
      const root = createRoot(element);
      const send = vi.fn();
      act(() =>
        root.render(
          <BonusAnnounceStep
            gate=""
            draw={{ id: 7 } as SavedDraw}
            disabled={false}
            onSend={send}
            sharedPost={{
              request_id: "a".repeat(24),
              status,
              scope,
              at: "2027-01-11T19:02:00Z",
              clans: ["#2YQ"],
              channel_id: "2",
              urls: ["https://discord.com/channels/1/2/3"],
              message_ids: ["3"],
              failure: null,
            }}
          />,
        ),
      );
      expect(element.textContent).toContain(
        status === "sending"
          ? "Another post is being sent. Check Discord."
          : status === "uncertain"
            ? "Check Discord first. The post can be there."
            : scope === "all"
              ? "Posted with all clans"
              : "Already posted",
      );
      expect(element.textContent).toContain("2027");
      expect(element.querySelector("a")?.textContent).toBe("View post");
      expect(element.querySelector("button")).toBeNull();
      expect(send).not.toHaveBeenCalled();
      act(() => root.unmount());
    });
  }
}
