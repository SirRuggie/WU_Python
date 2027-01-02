import generatedStatuses from "../../tests/fixtures/return-status421.json";
import type { ReturnStatus } from "../serverManagement";
const statuses = generatedStatuses as {
  cases: { id: string; status: ReturnStatus }[];
};
// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ReturnBatch from "./ReturnBatch";
import ReturnReminderStatus from "./ReturnReminderStatus";
import { api } from "../api";
import type { ReturnClan, ReturnSendReview } from "./model";

vi.mock("../api", () => ({ api: vi.fn() }));
const clan = (name = "Funnies"): ReturnClan => ({
  id: `FWA#${name}`,
  clan_name: name,
  clan_tag: `#${name}`,
  label: name,
  group: "War",
  description: "Fixture",
  return_section: "FWA",
  return_status: {
    state: "scheduled",
    label: "Running",
    players: 12,
    expires_at: "2099-01-16T00:00:00Z",
    list_expires_at: "2099-01-16T00:00:00Z",
    last_sent_at: null,
    every_minutes: 60,
  },
});
const options = (capable = true) => ({
  revision: "review-421",
  return_recipient_review_available: capable,
  fields: [
    {
      key: "clans",
      options: ["Funnies", "Other"].map((name) => ({ value: `FWA:#${name}` })),
    },
  ],
});
const preview = (): ReturnSendReview => ({
  revision: "review-421",
  clans: [
    {
      key: "FWA:#Funnies",
      clan_name: "Funnies",
      destination: "123",
      away_count: 7,
      recipient_revision: "recipient-proof",
      review_token: "scope-proof",
    },
  ],
});
let host: HTMLDivElement, root: Root;
const button = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => item.textContent?.trim() === name,
  )!;
const click = async (name: string) => {
  await act(async () => button(name).click());
};
const renderBatch = async (
  clans = [clan()],
  action: "send" | "resume" = "send",
) => {
  await act(async () =>
    root.render(
      <ReturnBatch
        action={action}
        clans={clans}
        channelNames={{ "123": "return-home" }}
        onClose={vi.fn()}
        onDone={vi.fn()}
      />,
    ),
  );
};
const sends = () =>
  vi.mocked(api).mock.calls.filter(([path]) => path.endsWith("/send/run"));
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.mocked(api)
    .mockReset()
    .mockImplementation(async (path) =>
      path.endsWith("/preview")
        ? preview()
        : path.endsWith("/run")
          ? { status: "done", message: "Sent" }
          : options(),
    );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("reviews actual recipients and destination before the only send write", async () => {
  await renderBatch();
  await click("Review action");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Send to 7 players of Funnies in #return-home?",
  );
  expect(sends()).toHaveLength(0);
  await click("Send now for 1 clan");
  expect(sends()).toHaveLength(1);
  expect(sends()[0][2]).toMatchObject({
    revision: "review-421",
    values: {
      clans: ["FWA:#Funnies"],
      send_preview: { "FWA:#Funnies": preview().clans[0] },
    },
  });
});
it("cancels the recipient review without a send", async () => {
  await renderBatch();
  await click("Review action");
  const cancel = [
    ...document.querySelectorAll<HTMLButtonElement>("dialog button"),
  ].find((item) => item.textContent === "Cancel")!;
  await act(async () => cancel.click());
  expect(sends()).toHaveLength(0);
});
it("keeps a preview failure visible and queues no send", async () => {
  vi.mocked(api).mockImplementation(async (path) => {
    if (path.endsWith("/preview")) throw new Error("Clash unavailable");
    return options();
  });
  await renderBatch();
  await click("Review action");
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "Clash unavailable",
  );
  expect(document.querySelector("dialog")).toBeNull();
  expect(sends()).toHaveLength(0);
});
it("rejects a stale preview revision", async () => {
  vi.mocked(api).mockImplementation(async (path) =>
    path.endsWith("/preview") ? { ...preview(), revision: "newer" } : options(),
  );
  await renderBatch();
  await click("Review action");
  expect(host.textContent).toContain("Refresh and review Send now again");
  expect(document.querySelector("dialog")).toBeNull();
  expect(sends()).toHaveLength(0);
});
it("rejects a late preview after the selected clans change", async () => {
  let finish!: (value: ReturnSendReview) => void;
  vi.mocked(api).mockImplementation(async (path) =>
    path.endsWith("/preview")
      ? new Promise<ReturnSendReview>((resolve) => {
          finish = resolve;
        })
      : options(),
  );
  await renderBatch();
  await click("Review action");
  await renderBatch([clan("Other")]);
  await act(async () => finish(preview()));
  expect(host.textContent).toContain("The selected clans changed");
  expect(document.querySelector("dialog")).toBeNull();
  expect(sends()).toHaveLength(0);
});
it("supports the old worker with the generic live-recheck confirmation", async () => {
  vi.mocked(api).mockImplementation(async (path) =>
    path.endsWith("/run")
      ? { status: "done", message: "Nobody away. Nothing sent." }
      : options(false),
  );
  await renderBatch();
  await click("Review action");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Away players and account links are checked again when sent.",
  );
  expect(
    vi.mocked(api).mock.calls.some(([path]) => path.endsWith("/preview")),
  ).toBe(false);
  await click("Send now for 1 clan");
  expect(sends()[0][2]).toMatchObject({ values: { clans: ["FWA:#Funnies"] } });
  expect(
    (sends()[0][2] as { values: Record<string, unknown> }).values.send_preview,
  ).toBeUndefined();
  expect(host.textContent).toContain("Nobody away. Nothing sent.");
});
it("marks a clan that was paused before the group pause", async () => {
  vi.mocked(api).mockResolvedValue({
    ...options(),
    fields: [
      {
        key: "clans",
        options: [{ value: "FWA:#Funnies", paused_before_group_pause: true }],
      },
    ],
  } as never);
  const paused = clan();
  paused.return_status = {
    ...paused.return_status!,
    state: "paused",
    label: "Paused",
  };
  await renderBatch([paused], "resume");
  expect(host.textContent).toContain("Paused before the last group pause");
});
it("counts resume clans and keeps failed automatic runs out of the running count", async () => {
  const rows = [clan(), clan("Other")];
  for (const row of rows)
    row.return_status = {
      ...row.return_status!,
      state: "paused",
      label: "Paused",
    };
  await act(async () =>
    root.render(
      <ReturnReminderStatus
        clans={rows}
        loading={false}
        error=""
        busy={false}
        onAction={vi.fn()}
      />,
    ),
  );
  expect(button("Resume 2 clans")).toBeTruthy();
  rows[0].return_status = statuses.cases.find(
    (item) => item.id === "running_failure",
  )!.status;
  await act(async () =>
    root.render(
      <ReturnReminderStatus
        clans={rows}
        loading={false}
        error=""
        busy={false}
        onAction={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("1 needs attention");
  expect(host.textContent).toContain("1 on");
});

it("rejects changed selection after the confirmation is already open", async () => {
  await renderBatch();
  await click("Review action");
  await renderBatch([clan("Other")]);
  await click("Send now for 1 clan");
  expect(host.textContent).toContain(
    "The selected clans changed. Review the action again.",
  );
  expect(sends()).toHaveLength(0);
});

it.each(["start", "schedule"] as const)(
  "blocks expiry-window %s for the old worker",
  async (action) => {
    vi.mocked(api).mockResolvedValue({
      ...options(),
      return_expiry_window_available: false,
    } as never);
    await act(async () =>
      root.render(
        <ReturnBatch
          action={action}
          clans={[clan()]}
          onClose={vi.fn()}
          onDone={vi.fn()}
        />,
      ),
    );
    expect(host.textContent).toContain(
      "temporarily unavailable while WU Wizard is being updated",
    );
    expect(host.querySelector("fieldset")?.disabled).toBe(true);
    expect(
      vi.mocked(api).mock.calls.some(([, method]) => method === "POST"),
    ).toBe(false);
  },
);
it("blocks an already open Start confirmation when worker capability changes", async () => {
  const config = { ...options(), return_expiry_window_available: true };
  vi.mocked(api).mockResolvedValue(config as never);
  const view = () => (
    <ReturnBatch
      action="start"
      clans={[clan()]}
      onClose={vi.fn()}
      onDone={vi.fn()}
    />
  );
  await act(async () => root.render(view()));
  await click("Review action");
  expect(button("Start return reminders for 1 clan")).toBeTruthy();
  config.return_expiry_window_available = false;
  await act(async () => root.render(view()));
  await click("Start return reminders for 1 clan");
  expect(host.textContent).toContain("The selected clans changed");
  expect(
    vi.mocked(api).mock.calls.some(([, method]) => method === "POST"),
  ).toBe(false);
});

it.each([51, 53])(
  "reviews and submits %s away players without a client cap",
  async (count) => {
    const review = preview();
    review.clans[0].away_count = count;
    vi.mocked(api).mockImplementation(async (path) =>
      path.endsWith("/preview")
        ? review
        : path.endsWith("/run")
          ? { status: "done", message: "Sent" }
          : options(),
    );
    await renderBatch();
    await click("Review action");
    expect(document.querySelector("dialog")?.textContent).toContain(
      `Send to ${count} players`,
    );
    await click("Send now for 1 clan");
    expect(sends()[0][2]).toMatchObject({
      values: { send_preview: { "FWA:#Funnies": { away_count: count } } },
    });
  },
);
it("shows all clans home without offering Send or queuing", async () => {
  const review = preview();
  review.clans[0].away_count = 0;
  vi.mocked(api).mockImplementation(async (path) =>
    path.endsWith("/preview") ? review : options(),
  );
  await renderBatch();
  await click("Review action");
  expect(host.textContent).toContain("Funnies: nobody away");
  expect(host.textContent).toContain("Nothing sent");
  expect(document.querySelector("dialog")).toBeNull();
  expect(button("Send now for 1 clan")).toBeUndefined();
  expect(sends()).toHaveLength(0);
});
it("keeps mixed review counts and zero-clan feedback without showing a raw channel ID", async () => {
  const review = preview();
  review.clans.push({
    ...review.clans[0],
    key: "FWA:#Other",
    clan_name: "Other",
    away_count: 0,
  });
  vi.mocked(api).mockImplementation(async (path) =>
    path.endsWith("/preview")
      ? review
      : path.endsWith("/run")
        ? { status: "done", message: "Funnies: sent. Other: nobody away." }
        : options(),
  );
  await act(async () =>
    root.render(
      <ReturnBatch
        action="send"
        clans={[clan(), clan("Other")]}
        channelNames={{ "123": "123" }}
        onClose={vi.fn()}
        onDone={vi.fn()}
      />,
    ),
  );
  await click("Review action");
  const text = document.querySelector("dialog")?.textContent;
  expect(text).toContain("Send to 7 players of Funnies in the return channel?");
  expect(text).toContain("Other: nobody away");
  expect(text).not.toContain("123");
  await click("Send now for 1 clan");
  expect(sends()[0][2]).toMatchObject({
    values: {
      clans: ["FWA:#Funnies", "FWA:#Other"],
      send_preview: { "FWA:#Other": { away_count: 0 } },
    },
  });
  expect(host.textContent).toContain("Other: nobody away");
});

it("keeps each frequency by default when resuming several clans", async () => {
  const rows = [clan(), clan("Other")];
  rows.forEach((row, index) => {
    row.return_status = {
      ...row.return_status!,
      state: "paused",
      label: "Paused",
      every_minutes: index ? 30 : 120,
    };
  });
  await renderBatch(rows, "resume");
  expect(host.querySelector("select")?.value).toBe("keep");
  await click("Review action");
  expect(document.querySelector("dialog")?.textContent).toContain(
    "Keep each clan’s frequency",
  );
  await click("Resume for 2 clans");
  expect(
    vi
      .mocked(api)
      .mock.calls.find(([path]) => path.endsWith("/resume/run"))?.[2],
  ).toMatchObject({ values: { every_minutes: "keep" } });
});
it("prefills a shared list expiry for a multi-clan schedule", async () => {
  vi.mocked(api).mockResolvedValue({
    ...options(),
    return_expiry_window_available: true,
  } as never);
  await act(async () =>
    root.render(
      <ReturnBatch
        action="schedule"
        clans={[clan(), clan("Other")]}
        onClose={vi.fn()}
        onDone={vi.fn()}
      />,
    ),
  );
  const inputs = host.querySelectorAll<HTMLInputElement>(
    'input[type="datetime-local"]',
  );
  expect(inputs[1].value).not.toBe("");
  expect(new Date(inputs[1].value).toISOString()).toBe(
    "2099-01-16T00:00:00.000Z",
  );
});

it("uses real future and failed status outputs for header grammar and on count", async () => {
  const make = (id: string) => ({
    ...clan(id),
    return_status: statuses.cases.find((item) => item.id === id)!.status,
  });
  const rows = [
    make("running_failure"),
    make("running_failure_other"),
    make("future_start"),
  ];
  await act(async () =>
    root.render(
      <ReturnReminderStatus
        clans={rows}
        loading={false}
        error=""
        busy={false}
        onAction={vi.fn()}
      />,
    ),
  );
  expect(host.textContent).toContain("2 need attention");
  expect(host.textContent).toContain("3 on");
  expect(host.textContent).not.toContain("running");
});
