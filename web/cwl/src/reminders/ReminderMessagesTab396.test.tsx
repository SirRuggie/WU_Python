// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import initial from "../../tests/fixtures/signup-reminders-data.json";
import type { Campaign, Occurrence } from "../reminderCampaign";
import ReminderMessagesTab from "./ReminderMessagesTab";
vi.mock("../useCompactPreview", () => ({ default: () => false }));
vi.mock("./ReminderMessageEditor", () => ({
  default: ({ messageId }: { messageId: string }) => (
    <div data-editor={messageId} />
  ),
}));
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
it("396 selects the next message and discloses only clean unused rows", async () => {
  const draft = structuredClone(initial) as Campaign;
  const saved = structuredClone(draft);
  draft.messages["reminder:1"].label = "Unsaved reminder";
  draft.messages["reminder:3"].variants.main.title = "";
  const channels = {
    items: [
      { id: "channel-main", name: "Main", type: 0 },
      { id: "channel-lazy", name: "Lazy", type: 0 },
    ],
    loading: false,
    error: "",
    retry: () => {},
  };
  const roles = {
    items: [
      { id: "role-main", name: "Main" },
      { id: "role-lazy", name: "Lazy" },
    ],
    loading: false,
    error: "",
    retry: () => {},
  };
  const schedule: Occurrence[] = [
    {
      id: "signup",
      message_id: "signup",
      variant: "main",
      status: "sent",
      run_at: "2026-12-22T06:00:00Z",
    },
    {
      id: "next",
      message_id: "reminder:2",
      variant: "main",
      status: "scheduled",
      run_at: "2090-01-01T00:00:00Z",
    },
  ];
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () =>
      root.render(
        <ReminderMessagesTab
          draft={draft}
          saved={saved}
          schedule={schedule}
          history={[
            {
              occurrence_id: "signup",
              status: "sent",
              at: "2026-12-22T14:13:00Z",
            },
          ]}
          activated
          seasonId="42"
          active
          busy={false}
          disabled={false}
          channelLookup={channels}
          roleLookup={roles}
          edit={() => {}}
        />,
      ),
    );
    expect(
      host.querySelector("[data-editor]")?.getAttribute("data-editor"),
    ).toBe("reminder:2");
    expect(
      host.querySelector('[data-reminder-message="signup"]')?.textContent,
    ).toContain("Sent");
    expect(
      host.querySelector('[data-reminder-message="reminder:2"]')?.textContent,
    ).toContain("Next:");
    const disclosure = host.querySelector("details")!;
    expect(disclosure.open).toBe(false);
    expect(
      host
        .querySelector('[data-reminder-message="reminder:1"]')
        ?.closest("details"),
    ).toBeNull();
    expect(
      host
        .querySelector('[data-reminder-message="reminder:3"]')
        ?.closest("details"),
    ).toBeNull();
    expect(disclosure.querySelectorAll("[data-reminder-message]")).toHaveLength(
      2,
    );
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
