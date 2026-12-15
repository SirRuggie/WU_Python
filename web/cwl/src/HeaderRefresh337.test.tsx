// @vitest-environment happy-dom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import ModerationWorkspace from "./ModerationWorkspace";
import ReminderWorkspace from "./ReminderWorkspace";
import CwlPageHeader from "./CwlPageHeader";
import RefreshControl, { type RefreshControlProps } from "./RefreshControl";
import reminderFixture from "../tests/fixtures/signup-reminders-data.json";
import { api } from "./api";

vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: vi.fn(),
}));
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
afterEach(() => {
  vi.mocked(api).mockReset();
});

function SignupReminderPage() {
  const [control, setControl] = useState<RefreshControlProps | null>(null);
  return (
    <>
      <CwlPageHeader title={<h1>Signup reminders</h1>}>
        {control && <RefreshControl {...control} />}
      </CwlPageHeader>
      <ReminderWorkspace
        seasonId="42"
        archived={false}
        onDirty={() => {}}
        onRefreshControl={setControl}
      />
    </>
  );
}

it.each(["moderation", "member timeline", "signup reminders"] as const)(
  "%s owns one header Refresh that rereads once and blocks duplicate requests",
  async (kind) => {
    const path =
      kind === "moderation"
        ? "/manage/member-events?limit=50"
        : kind === "member timeline"
          ? "/manage/member-events/members/123?limit=50"
          : "/seasons/42/manage-reminders";
    const value =
      kind === "moderation"
        ? { events: [], next_cursor: null }
        : kind === "member timeline"
          ? {
              member: { user_id: "123", username: "Fixture" },
              events: [],
              next_before: null,
            }
          : {
              cycle: "2026-11",
              generation: "1:0",
              activated: true,
              worker_ready: true,
              schedule_synced: true,
              campaign: structuredClone(reminderFixture),
              schedule: [],
              history: [],
              signup_open: true,
            };
    let pending = false;
    let complete: (() => void) | undefined;
    vi.mocked(api).mockImplementation(async (request) => {
      if (request === path) {
        if (pending)
          await new Promise<void>((resolve) => {
            complete = resolve;
          });
        return value as never;
      }
      return { channels: [], roles: [] } as never;
    });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const reads = () =>
      vi.mocked(api).mock.calls.filter(([request]) => request === path).length;
    try {
      await act(async () =>
        root.render(
          kind === "moderation" ? (
            <ModerationWorkspace />
          ) : kind === "member timeline" ? (
            <ModerationWorkspace memberId="123" />
          ) : (
            <SignupReminderPage />
          ),
        ),
      );
      const name =
        kind === "signup reminders" ? "Refresh reminders" : "Refresh";
      const refresh = host.querySelector<HTMLButtonElement>(
        `.cwl-page-header [aria-label="${name}"]`,
      )!;
      expect(refresh).toBeTruthy();
      expect(
        host.querySelectorAll(`button[aria-label="${name}"]`),
      ).toHaveLength(1);
      expect(
        host.querySelector(".reminder-list-toolbar .refresh-icon-button"),
      ).toBeNull();
      const before = reads();
      pending = true;
      await act(async () => {
        refresh.click();
        refresh.click();
      });
      expect(reads()).toBe(before + 1);
      expect(refresh.disabled).toBe(true);
      expect(
        vi
          .mocked(api)
          .mock.calls.filter(([, method]) => method && method !== "GET"),
      ).toEqual([]);
      await act(async () => {
        complete?.();
      });
      expect(refresh.disabled).toBe(false);
      expect(refresh.closest(".refresh-control")?.textContent).toContain(
        "Updated",
      );
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
