// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import AnnouncementSendReview from "./AnnouncementSendReview";

let root: Root;
let host: HTMLDivElement;
const confirm = vi.fn();
const cancel = vi.fn();
const pools = [
  {
    key: "main",
    label: "Main CWL",
    destination: "main-clans",
    roleNames: ["Main players"],
    firstLine: "Main players, your clans are ready.",
    postCount: 4,
    preview: <p>Full Main preview</p>,
    clans: [{ tag: "#P2Y", name: "First Main clan", pages: 2 }],
  },
  {
    key: "lazy",
    label: "Lazy CWL",
    destination: "lazy-clans",
    roleNames: [],
    firstLine: "Lazy players, join your clans.",
    postCount: 3,
    preview: <p>Full Lazy preview</p>,
    clans: [{ tag: "#Q2Y", name: "First Lazy clan", pages: 1 }],
  },
];

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  confirm.mockReset();
  cancel.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

async function render(
  selectedPools: ((typeof pools)[number] & { resend?: boolean })[] = pools,
) {
  await act(async () => {
    root.render(
      <AnnouncementSendReview
        cycle="2027-01"
        version={4}
        pools={selectedPools}
        onConfirm={confirm}
        onCancel={cancel}
      />,
    );
  });
}

function button(label: string) {
  const match = Array.from(document.querySelectorAll("dialog button")).find(
    (node) => node.textContent === label,
  );
  expect(match, `Button ${label}`).toBeTruthy();
  return match as HTMLButtonElement;
}

async function toggle(key: string) {
  const checkbox = document.querySelector<HTMLInputElement>(
    `dialog input[value="${key}"]`,
  );
  expect(checkbox).not.toBeNull();
  await act(async () => checkbox!.click());
}

it("selects both pools initially and confirms only the selected pool once", async () => {
  await render();
  const boxes = Array.from(
    document.querySelectorAll<HTMLInputElement>("dialog input[type=checkbox]"),
  );
  expect(boxes.map((box) => [box.value, box.checked])).toEqual([
    ["main", true],
    ["lazy", true],
  ]);
  expect(button("Send Main and Lazy").disabled).toBe(false);
  expect(confirm).not.toHaveBeenCalled();
  await toggle("main");
  const send = button("Send Lazy");
  await act(async () => {
    send.click();
    send.click();
  });
  expect(confirm.mock.calls).toEqual([[["lazy"]]]);
});

it("keeps zero selected pools disabled with a visible reason", async () => {
  await render();
  await toggle("main");
  await toggle("lazy");
  expect(button("Send").disabled).toBe(true);
  expect(document.querySelector("dialog")!.textContent).toContain(
    "Select at least one pool to send.",
  );
  await act(async () => button("Send").click());
  expect(confirm).not.toHaveBeenCalled();
});

it("keeps previews and image order closed with the first line beside Preview", async () => {
  await render();
  const dialog = document.querySelector("dialog")!;
  const details = Array.from(dialog.querySelectorAll("details"));
  expect(details).toHaveLength(4);
  expect(details.every((node) => !node.open)).toBe(true);
  const previews = details.filter((node) =>
    node.querySelector("summary")?.textContent?.startsWith("Preview"),
  );
  expect(
    previews.map((node) => node.querySelector("summary")!.textContent),
  ).toEqual([
    "PreviewMain players, your clans are ready.",
    "PreviewLazy players, join your clans.",
  ]);
  expect(dialog.textContent).toContain("#main-clans");
  expect(dialog.textContent).toContain("Main players");
  expect(dialog.textContent).toContain("4 posts");
  expect(dialog.textContent).toContain("3 posts");
  expect(dialog.textContent).not.toContain("Full Main preview");
  await act(async () => {
    previews[0].open = true;
    previews[0].dispatchEvent(new Event("toggle"));
  });
  expect(dialog.textContent).toContain("Full Main preview");
  expect(dialog.textContent).not.toContain("Full Lazy preview");
});

it("keeps Cancel and the send action together in the footer", async () => {
  await render([pools[0]]);
  const dialog = document.querySelector("dialog")!;
  const footer = dialog.querySelector("footer")!;
  expect(footer.contains(button("Cancel"))).toBe(true);
  expect(footer.contains(button("Send Main"))).toBe(true);
  await act(async () => button("Cancel").click());
  expect(cancel).toHaveBeenCalledOnce();
  expect(confirm).not.toHaveBeenCalled();
});

it("removes a no-longer-ready pool from the confirmed selection", async () => {
  await render();
  await render([pools[0]]);
  await act(async () => button("Send Main").click());
  expect(confirm.mock.calls).toEqual([[["main"]]]);
});

it("keeps the repost warning and explicit single-pool send label", async () => {
  await render([{ ...pools[0], resend: true }]);
  expect(document.querySelector("dialog [role=alert]")!.textContent).toContain(
    "roles are pinged again",
  );
  await act(async () => button("Send Main").click());
  expect(confirm.mock.calls).toEqual([[["main"]]]);
});

it("traps keyboard focus on selectable pools and restores the opener", async () => {
  const opener = document.createElement("button");
  document.body.append(opener);
  opener.focus();
  await render();
  const first = document.querySelector<HTMLInputElement>(
    "dialog input[value=main]",
  )!;
  const send = button("Send Main and Lazy");
  first.focus();
  await act(async () => {
    first.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: "Tab",
        shiftKey: true,
        bubbles: true,
      }),
    );
  });
  expect(document.activeElement).toBe(send);
  await act(async () => {
    send.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Tab", bubbles: true }),
    );
  });
  expect(document.activeElement).toBe(first);
  await act(async () => root.render(null));
  expect(document.activeElement).toBe(opener);
  opener.remove();
});

it("focuses Cancel when the modal opens", async () => {
  await render();
  expect(document.activeElement).toBe(button("Cancel"));
});

it("retains a 2,000-character first line in its bounded preview summary", async () => {
  const firstLine = "Message ".repeat(250);
  expect(firstLine).toHaveLength(2000);
  await render([{ ...pools[0], firstLine, resend: true }]);
  const summary = document.querySelector(
    ".announcement-review-preview summary",
  )!;
  expect(
    summary.querySelector(".announcement-review-first-line")!.textContent,
  ).toBe(firstLine);
  expect(summary.closest("details")!.open).toBe(false);
  expect(button("Send Main").disabled).toBe(false);
  expect(
    document.querySelector(".announcement-review-pool-choice strong")!
      .textContent,
  ).toBe("Main CWL");
  expect(confirm).not.toHaveBeenCalled();
});
