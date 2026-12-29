// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";
import ReminderDeliveryHistory from "./ReminderDeliveryHistory";

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("renders actual send time and plain late/deleted labels while escaping external errors", async () => {
  await act(async () =>
    root.render(
      <ReminderDeliveryHistory
        history={[
          {
            message_key: "signup",
            variant: "main",
            status: "sent",
            late: true,
            at: "2026-11-20T17:00:00Z",
            original_due_at: "2026-11-20T16:59:00Z",
          },
          {
            message_key: "roster",
            variant: "lazy",
            status: "deleted_confirmed",
            at: "2026-11-20T17:00:00Z",
          },
          {
            message_key: "reminder:1",
            variant: "lazy",
            status: "failed",
            reason: "<img src=external onerror=send()>",
          },
        ]}
      />,
    ),
  );
  expect(host.textContent).toContain("Main · Sent late");
  expect(host.textContent).not.toContain("Lazy · Post deleted");
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((button) => button.textContent === "Show all")!
      .click(),
  );
  expect(host.textContent).toContain("Lazy · Post deleted");
  expect(host.textContent).not.toContain("deleted_confirmed");
  expect(host.querySelector("time")?.dateTime).toBe("2026-11-20T17:00:00Z");
  expect(host.textContent).toContain("Scheduled");
  expect(host.querySelector("img")).toBeNull();
  expect(host.textContent).toContain("<img src=external onerror=send()>");
});

it("distinguishes unavailable history, empty history and malformed partial rows", async () => {
  await act(async () => root.render(<ReminderDeliveryHistory />));
  expect(host.textContent).toBe("Delivery history unavailable.");
  await act(async () => root.render(<ReminderDeliveryHistory history={[]} />));
  expect(host.textContent).toContain("No recorded delivery activity");
  await act(async () =>
    root.render(
      <ReminderDeliveryHistory
        history={[null] as unknown as Record<string, unknown>[]}
      />,
    ),
  );
  await act(async () =>
    [...host.querySelectorAll("button")]
      .find((button) => button.textContent === "Show all")!
      .click(),
  );
  expect(host.textContent).toContain("Status unavailable");
  expect(host.textContent).toContain("Time unavailable");
});

it("defaults to current signup results, combines equal pools and expands every other line", async () => {
  await act(async () =>
    root.render(
      <ReminderDeliveryHistory
        cycle="2027-01"
        history={[
          {
            occurrence_id: "2027-01|reminder:4|main",
            variant: "main",
            status: "sent",
            at: "2026-12-30T14:00:01Z",
          },
          {
            occurrence_id: "2027-01|reminder:4|lazy",
            variant: "lazy",
            status: "sent",
            at: "2026-12-30T14:00:59Z",
          },
          {
            occurrence_id: "2027-01|signup|main",
            variant: "main",
            status: "held",
            reason: "held: signups closed",
          },
          {
            occurrence_id: "2027-01|reminder:1|lazy",
            variant: "lazy",
            status: "failed",
            reason: "Post failed",
          },
          {
            occurrence_id: "2027-01|reminder:2|main",
            variant: "main",
            status: "uncertain",
          },
          {
            occurrence_id: "2026-12|signup|main",
            status: "sent",
            reason: "Prior month result",
          },
          { message_key: "roster", status: "sent" },
          { action: "new_action", text: "<script>Future text</script>" },
        ]}
      />,
    ),
  );
  expect(host.querySelectorAll(".reminder-history-row")).toHaveLength(4);
  expect(host.textContent).toContain("Main and Lazy · Sent");
  expect(host.textContent?.match(/signups closed/gi)).toHaveLength(1);
  expect(host.textContent).toContain("Post failed");
  expect(host.textContent).toContain("Check Discord");
  expect(host.textContent).not.toContain("Roster post");
  expect(host.textContent).not.toContain("Prior month result");
  expect(host.textContent).not.toContain("Future text");
  const toggle = host.querySelector("button")!;
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  await act(async () => toggle.click());
  expect(host.querySelectorAll(".reminder-history-row")).toHaveLength(7);
  expect(host.textContent).toContain("Roster post");
  expect(host.textContent).toContain("Prior month result");
  expect(host.textContent).toContain("<script>Future text</script>");
  expect(host.querySelector("script")).toBeNull();
  expect(toggle.textContent).toBe("Show fewer");
});
