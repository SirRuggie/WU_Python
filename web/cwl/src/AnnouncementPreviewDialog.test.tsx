// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import AnnouncementPreviewDialog from "./AnnouncementPreviewDialog";

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

it.each(["close button", "Escape", "removed opener"])(
  "moves focus into the preview and restores focus after %s",
  (dismissal) => {
    const closed = vi.fn();
    function Page({ showOpener }: { showOpener: boolean }) {
      const [opener, setOpener] = useState<HTMLButtonElement | null>(null);
      return (
        <main id="dashboard-main">
          <h1>Announcements</h1>
          {showOpener && (
            <button onClick={(event) => setOpener(event.currentTarget)}>
              Preview
            </button>
          )}
          {opener && (
            <AnnouncementPreviewDialog
              title="Main announcement"
              opener={opener}
              onClose={() => {
                closed();
                setOpener(null);
              }}
            >
              Read-only fixture preview
            </AnnouncementPreviewDialog>
          )}
        </main>
      );
    }
    act(() => root.render(<Page showOpener />));
    const opener = host.querySelector("button")!;
    act(() => opener.click());
    const dialog = document.querySelector("dialog")!;
    const close = dialog.querySelector("button")!;
    expect(document.activeElement).toBe(close);
    expect(dialog.open).toBe(true);
    if (dismissal === "removed opener") {
      act(() => root.render(<Page showOpener={false} />));
      expect(opener.isConnected).toBe(false);
    }
    if (dismissal === "Escape") {
      const cancel = new Event("cancel", { bubbles: true, cancelable: true });
      act(() => void dialog.dispatchEvent(cancel));
      expect(cancel.defaultPrevented).toBe(true);
    } else {
      act(() => close.click());
    }
    expect(dialog.isConnected).toBe(false);
    expect(closed).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(
      dismissal === "removed opener" ? host.querySelector("h1") : opener,
    );
  },
);
