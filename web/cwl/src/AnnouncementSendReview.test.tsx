// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import AnnouncementSendReview from "./AnnouncementSendReview";
it.each([1, 2])(
  "uses a readable month and correct clan image count for %s images",
  async (count) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
    const host = document.createElement("div"),
      root = createRoot(host),
      confirm = vi.fn();
    document.body.append(host);
    try {
      await act(async () =>
        root.render(
          <AnnouncementSendReview
            cycle="2026-12"
            version={3}
            pools={[
              {
                key: "main",
                label: "Main CWL",
                destination: "main",
                roleNames: [],
                preview: <p>Preview</p>,
                clans: Array.from({ length: count }, (_, i) => ({
                  tag: `#${i}`,
                  name: `Clan ${i}`,
                  pages: 1,
                })),
              },
            ]}
            onConfirm={confirm}
            onCancel={() => {}}
          />,
        ),
      );
      const dialog = document.querySelector("dialog")!;
      expect(dialog.textContent).toContain(
        "December 2026 · Published version 3",
      );
      expect(dialog.textContent).toContain(
        `${count} clan ${count === 1 ? "image" : "images"} in order`,
      );
      expect(confirm).not.toHaveBeenCalled();
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
