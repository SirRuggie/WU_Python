// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import ConfirmDialog from "./ConfirmDialog";
it.each([false, true])(
  "describes supplemental warnings only on opt-in (%s)",
  async (describeChildren) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () =>
        root.render(
          <ConfirmDialog
            text="Base description"
            onCancel={vi.fn()}
            onConfirm={vi.fn()}
            describeChildren={describeChildren}
          >
            <ul>
              <li>Warning</li>
            </ul>
          </ConfirmDialog>,
        ),
      );
      const dialog = document.querySelector("dialog")!;
      const descriptions = dialog
        .getAttribute("aria-describedby")!
        .split(" ")
        .map((id) => document.getElementById(id)?.textContent);
      expect(descriptions).toEqual(
        describeChildren
          ? ["Base description", "Warning"]
          : ["Base description"],
      );
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
