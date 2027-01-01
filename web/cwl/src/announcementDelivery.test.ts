import { expect, it } from "vitest";
import {
  announcementPoolComplete,
  announcementPoolStatus,
  announcementPublicationStatus,
} from "./announcementDelivery";
import type { ManageDelivery, ManagePool } from "./manageBridge";
import { publicationDate } from "./publicationStatus";
it("shares the never-published, hidden and publication wording", () => {
  expect(announcementPublicationStatus(undefined)).toBe(
    "Checking publication status…",
  );
  expect(
    announcementPublicationStatus({ published: null, last_publication: null }),
  ).toBe("Publish the roster before announcing");
  const last = {
    version: 1,
    published_at: "2026-10-27T13:10:00Z",
    withdrawn_at: "2026-10-28T13:10:00Z",
    joining_instructions: "",
  };
  expect(
    announcementPublicationStatus({ published: null, last_publication: last }),
  ).toBe(
    `Hidden from members · last published version 1 on ${publicationDate(last.published_at)}`,
  );
  expect(publicationDate(last.published_at)).not.toMatch(/\d+:\d+:\d+/);
});

const completePool = (): ManagePool => ({
  channel_id: "123456789012345678",
  title: "Roster",
  body: "Ready",
  media_url: null,
  buttons: [],
  role_ids: [],
  enabled: true,
  roster_url: null,
  delivery: { status: "sent" },
  sequence: {
    sequence_id: "seq",
    status: "complete",
    announcement_confirmed: true,
    version: 2,
    channel_id: "123456789012345678",
    error: null,
    clans: [{ tag: "#P2Y", name: "Main", pages: 1, status: "posted" }],
    closing: { request_id: "closing", status: "posted", error: null },
  },
});
it("only completes a pool after its announcement, every image and closing note", () => {
  const pool = completePool();
  expect(announcementPoolComplete(pool)).toBe(true);
  expect(announcementPoolComplete(pool, true)).toBe(false);
  expect(
    announcementPoolComplete({ ...pool, delivery: { status: "uncertain" } }),
  ).toBe(false);
  expect(
    announcementPoolComplete({
      ...pool,
      sequence: { ...pool.sequence!, closing: null },
    }),
  ).toBe(false);
  expect(
    announcementPoolComplete({
      ...pool,
      sequence: {
        ...pool.sequence!,
        clans: [{ ...pool.sequence!.clans[0], status: "uncertain" }],
      },
    }),
  ).toBe(false);
  expect(
    announcementPoolComplete({
      ...pool,
      image_update: {
        state: "stopped",
        target_version: 2,
        step: 0,
        total: 2,
        current_clan: null,
        error: "",
      },
    }),
  ).toBe(false);
});
it("summarizes stopped and uncertain progress without dumping the reason into the label", () => {
  const pool = completePool();
  pool.sequence = {
    ...pool.sequence!,
    status: "stopped",
    error: "x".repeat(200),
    clans: [{ tag: "#P2Y", name: "Lazy.131", pages: 1, status: "failed" }],
  };
  expect(announcementPoolStatus(pool)).toEqual({
    label: "Stopped at Lazy.131",
    tone: "danger",
    reason: "x".repeat(200),
  });
  pool.sequence.clans[0].status = "uncertain";
  expect(announcementPoolStatus(pool)).toMatchObject({
    label: "Check Discord",
    tone: "warning",
  });
});

it.each([
  [null, "Not sent", "neutral"],
  [{ status: "pending" }, "Posting…", "info"],
  [{ status: "sending" }, "Posting…", "info"],
  [{ status: "failed", error: "Channel missing" }, "Failed", "danger"],
  [{ status: "stale" }, "Failed", "danger"],
  [{ status: "uncertain" }, "Check Discord", "warning"],
] as [ManageDelivery | null, string, string][])(
  "reports a single truthful announcement state %j",
  (delivery, label, tone) => {
    const entry = { ...completePool(), sequence: undefined, delivery };
    expect(announcementPoolStatus(entry)).toMatchObject({ label, tone });
  },
);
it("reports live image progress and requires the current version for aggregate completion", () => {
  const entry = completePool();
  entry.image_update = {
    state: "running",
    target_version: 4,
    step: 3,
    total: 7,
    current_clan: "Lazy.131",
    error: null,
  };
  expect(announcementPoolStatus(entry)).toEqual({
    label: "Posting 3 of 7",
    tone: "info",
  });
  expect(announcementPoolComplete(entry, false, 4)).toBe(false);
  entry.image_update.state = "complete";
  expect(announcementPoolComplete(entry, false, 3)).toBe(false);
  expect(announcementPoolComplete(entry, false, 4)).toBe(true);
  delete entry.image_update;
  expect(announcementPoolComplete(entry, false, 4)).toBe(false);
  expect(announcementPoolComplete(entry, false, 2)).toBe(true);
});

it.each(["stopped", "awaiting_announcement"])(
  "prioritizes unconfirmed announcement failures over %s",
  (sequenceState) => {
    for (const state of ["failed", "stale", "uncertain"] as const) {
      const entry = completePool();
      entry.sequence!.status = sequenceState as "stopped";
      entry.sequence!.announcement_confirmed = false;
      entry.delivery = { status: state, error: "Delivery failed" };
      expect(announcementPoolStatus(entry)).toEqual(
        state === "uncertain"
          ? {
              label: "Check Discord",
              tone: "warning",
              reason: "The announcement may already have posted.",
            }
          : { label: "Failed", tone: "danger", reason: "Delivery failed" },
      );
    }
  },
);
