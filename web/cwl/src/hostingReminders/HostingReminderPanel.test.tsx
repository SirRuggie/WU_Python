// @vitest-environment happy-dom
import { act } from "react";
import { readFileSync } from "node:fs";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import HostingReminderPanel, {
  type HostingReminderTarget,
} from "./HostingReminderPanel";
import { DashboardPermissions } from "../DashboardPermissions";
import { ApiError } from "../api";
import { pickOption } from "../searchPickerTestUtils";
import { managementTarget } from "../managementLinks";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", async (original) => ({ ...(await original<object>()), api }));
vi.mock("../ActionPanel", () => ({
  default: ({ children, footer, onClose, busy }: any) => (
    <div role="dialog">
      <button disabled={busy} onClick={onClose}>
        Close
      </button>
      {children}
      {footer}
    </div>
  ),
}));
vi.mock("../ConfirmDialog", () => ({
  default: ({ onConfirm, onCancel }: any) => (
    <div role="alertdialog">
      <button onClick={onConfirm}>Discard</button>
      <button onClick={onCancel}>Keep editing</button>
    </div>
  ),
}));
const settings = {
  enabled: true,
  channel_id: "123456789012345678",
  war_started: true,
  minutes: [720, 480, 60],
  audience: "remaining" as const,
};
const target: HostingReminderTarget = {
  kind: "clan",
  mode: "edit",
  clan: { tag: "#P2Y", name: "FifteenCharClan!", type: "CWL", revision: "a" },
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const close = vi.fn(),
  saved = vi.fn();
const buttons = () => [...host.querySelectorAll<HTMLButtonElement>("button")];
const button = (text: string) =>
  buttons().find((x) => x.textContent?.trim() === text)!;
async function render(
  value = target,
  permission = true,
  extras: Record<string, unknown> = {},
  permissions: string[] = [],
) {
  await act(async () =>
    root.render(
      <DashboardPermissions value={{ owner: permission, permissions }}>
        <HostingReminderPanel
          target={value}
          channels={[{ id: settings.channel_id, name: "war", type: 0 }]}
          channelsComplete
          trigger={null}
          writable
          onClose={close}
          onSaved={saved}
          {...extras}
        />
      </DashboardPermissions>,
    ),
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api.mockReset();
  close.mockReset();
  saved.mockReset();
  api.mockResolvedValue({ settings, revision: "r1", history: [] });
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});
it("opening an editor reads once and exposes only schedule controls", async () => {
  await render();
  expect(api).toHaveBeenCalledTimes(1);
  expect(api.mock.calls[0][1]).toBeUndefined();
  expect(host.textContent).toContain("Save schedule");
  expect(host.textContent).not.toContain("Send test");
});
it("permission denial makes no requests", async () => {
  await render(target, false);
  expect(api).not.toHaveBeenCalled();
  expect(host.querySelector("[role=dialog]")).toBeNull();
});
it("review is read-only and has no save footer", async () => {
  await render({ ...target, mode: "review" });
  expect(api).not.toHaveBeenCalled();
  expect(host.textContent).toContain("The war log is public in Clash.");
  expect(button("Save schedule")).toBeUndefined();
});
it("first setup requires type and channel and offers no Awaiting type", async () => {
  await render({
    ...target,
    mode: "setup",
    missingFamily: true,
    clan: { tag: "#P2Y", name: "New" },
  });
  expect(api).not.toHaveBeenCalled();
  expect(button("Add clan and turn on reminders").disabled).toBe(true);
  expect(host.textContent).not.toContain("Awaiting");
});
it("double save is guarded and Close stays locked while pending", async () => {
  await render();
  let resolve: (v: any) => void = () => {};
  api.mockImplementationOnce(() => new Promise((r) => (resolve = r)));
  await act(async () => {
    button("Save schedule").click();
    button("Save schedule").click();
  });
  expect(api.mock.calls.filter((c) => c[1] === "PUT")).toHaveLength(1);
  expect(button("Close").disabled).toBe(true);
  expect(button("Saving…").disabled).toBe(true);
  await act(async () => resolve({ settings, revision: "r2", history: [] }));
  expect(saved).toHaveBeenCalledOnce();
  expect(close).toHaveBeenCalledOnce();
});
it("switch saves the existing schedule immediately", async () => {
  await render();
  const toggle = host.querySelector<HTMLButtonElement>("[role=switch]")!;
  await act(async () => toggle.click());
  expect(api.mock.calls.find((c) => c[1] === "PUT")?.[2]).toEqual({
    revision: "r1",
    settings: { ...settings, enabled: false },
  });
  expect(close).not.toHaveBeenCalled();
});

it("Lazy review opens with only the Lazy reminder grant and performs no clan reads", async () => {
  await render({ ...target, mode: "review", scope: "lazy" }, false, {}, [
    "cwl_reminders",
  ]);
  expect(host.textContent).toContain("Reminders need attention");
  expect(api).not.toHaveBeenCalled();
});
it("the Lazy grant cannot open a Main schedule editor", async () => {
  await render(target, false, {}, ["cwl_reminders"]);
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(api).not.toHaveBeenCalled();
});
it("channel loading is explicit and locks saving and the switch", async () => {
  await render(target, true, { channelsLoading: true });
  expect(host.textContent).toContain("Loading reminder channels…");
  expect(button("Save schedule").disabled).toBe(true);
  expect(
    host.querySelector<HTMLButtonElement>('[role="switch"]')!.disabled,
  ).toBe(true);
});
it("channel failure shows LoadError retry without fetching channels itself", async () => {
  const retry = vi.fn();
  await render(target, true, {
    channelsError: "Unavailable",
    onRetryChannels: retry,
  });
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "Reminder channels unavailable",
  );
  expect(button("Save schedule").disabled).toBe(true);
  await act(async () => button("Try again").click());
  expect(retry).toHaveBeenCalledOnce();
  expect(api).toHaveBeenCalledTimes(1);
});

it("refreshes behind the editor after a switch without losing typed schedule edits", async () => {
  const updated = vi.fn();
  await render(target, true, { onUpdated: updated });
  const warStart = host.querySelector<HTMLInputElement>(".war-toggle input")!;
  await act(async () => warStart.click());
  expect(warStart.checked).toBe(false);
  api.mockResolvedValueOnce({
    settings: { ...settings, enabled: false },
    revision: "r2",
    history: [],
  });
  await act(async () =>
    host.querySelector<HTMLButtonElement>("[role=switch]")!.click(),
  );
  expect(updated).toHaveBeenCalledOnce();
  expect(close).not.toHaveBeenCalled();
  expect(
    host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
  ).toBe(false);
  expect(api.mock.calls.find((call) => call[1] === "PUT")?.[2]).toMatchObject({
    settings: { enabled: false, war_started: true },
  });
});

it("a conflict refresh keeps typed fields and retries the current revision", async () => {
  await render();
  await act(async () =>
    host.querySelector<HTMLInputElement>(".war-toggle input")!.click(),
  );
  api
    .mockRejectedValueOnce(new Error("conflict"))
    .mockResolvedValueOnce({ settings, revision: "new", history: [] });
  await act(async () => button("Save schedule").click());
  expect(
    host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
  ).toBe(false);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "Reminders changed elsewhere.",
  );
  await act(async () =>
    button("Discard edits and use latest settings").click(),
  );
  await act(async () =>
    host.querySelector<HTMLInputElement>(".war-toggle input")!.click(),
  );
  api.mockResolvedValueOnce({
    settings: { ...settings, war_started: false },
    revision: "saved",
    history: [],
  });
  await act(async () => button("Save schedule").click());
  expect(
    api.mock.calls.filter((call) => call[1] === "PUT").at(-1)?.[2],
  ).toEqual({
    revision: "new",
    settings: { ...settings, war_started: false },
  });
});

it("exposes dirty and pending state to the hosting navigation guard", async () => {
  const dirty = vi.fn(),
    busy = vi.fn();
  await render(target, true, { onDirty: dirty, onBusy: busy });
  await act(async () =>
    host.querySelector<HTMLInputElement>(".war-toggle input")!.click(),
  );
  expect(dirty).toHaveBeenLastCalledWith(true);
  let finish: (value: unknown) => void = () => {};
  api.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await act(async () => button("Save schedule").click());
  expect(busy).toHaveBeenLastCalledWith(true);
  await act(async () => finish({ settings, revision: "next", history: [] }));
  expect(busy).toHaveBeenLastCalledWith(false);
});

it.each([401, 403])(
  "a denied schedule save stops requests and disables writes (%s)",
  async (status) => {
    await render();
    api.mockRejectedValueOnce(new ApiError("Access changed", status));
    await act(async () => button("Save schedule").click());
    expect(api).toHaveBeenCalledTimes(2);
    expect(host.textContent).toContain("Your reminder access changed");
    expect(button("Try again")).toBeUndefined();
    expect(
      host.querySelector<HTMLButtonElement>("[role=switch]")!.disabled,
    ).toBe(true);
  },
);

it("a deleted saved channel needs a current selection after a complete inventory", async () => {
  const replacement = {
    id: "223456789012345678",
    name: "replacement-war",
    type: 0,
  };
  await render(target, true, { channels: [replacement] });
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "No reminder channel. Select one.",
  );
  expect(button("Save schedule").disabled).toBe(true);
  expect(host.textContent).not.toContain(settings.channel_id);
  await pickOption(
    host.querySelector<HTMLElement>(".search-picker")!,
    "#replacement-war",
  );
  expect(host.querySelector('[role="alert"]')?.textContent).toContain(
    "No reminder channel. Select one.",
  );
  expect(button("Save schedule").disabled).toBe(false);
  api.mockResolvedValueOnce({
    settings: { ...settings, channel_id: replacement.id },
    revision: "new",
    history: [],
  });
  await act(async () => button("Save schedule").click());
  expect(api.mock.calls.find((call) => call[1] === "PUT")?.[2]).toEqual({
    revision: "r1",
    settings: { ...settings, channel_id: replacement.id },
  });
});

it("an empty complete inventory marks a nonempty saved channel missing", async () => {
  await render(target, true, { channels: [] });
  expect(host.textContent).toContain("No reminder channel. Select one.");
  expect(host.textContent).not.toContain(settings.channel_id);
  expect(button("Save schedule").disabled).toBe(true);
});

it("pending or failed channel reads make no missing-channel claim", async () => {
  await render(target, true, {
    channels: [],
    channelsComplete: false,
    channelsLoading: true,
  });
  expect(host.textContent).toContain("Loading reminder channels");
  expect(host.textContent).not.toContain("No reminder channel");
  expect(host.textContent).not.toContain("Selected channel unavailable");
  expect(button("Save schedule").disabled).toBe(true);
  await render(target, true, {
    channels: [],
    channelsComplete: false,
    channelsError: "Offline",
  });
  expect(host.textContent).toContain("Reminder channels unavailable");
  expect(host.textContent).not.toContain("No reminder channel");
  expect(host.textContent).not.toContain(settings.channel_id);
  expect(button("Save schedule").disabled).toBe(true);
});

it("a saved channel in the complete authorized inventory keeps normal editing", async () => {
  await render();
  expect(host.textContent).not.toContain("No reminder channel");
  expect(host.textContent).toContain("#war");
  expect(button("Save schedule").disabled).toBe(false);
  expect(host.textContent).not.toContain(settings.channel_id);
});

it("Review describes an unknown destination without an identifier", async () => {
  await render({ ...target, mode: "review" }, true, {
    channels: [],
    channelsComplete: false,
  });
  expect(host.textContent).toContain("The channel can receive posts.");
  expect(host.textContent).not.toContain("#channel can receive posts.");
  expect(host.textContent).not.toContain(settings.channel_id);
  expect(api).not.toHaveBeenCalled();
});

it("Select channel waits for its inventory before asserting a missing destination", async () => {
  await render({ ...target, mode: "channel" }, true, {
    channels: [],
    channelsComplete: false,
    channelsLoading: true,
  });
  expect(host.textContent).not.toContain("No reminder channel");
  await render({ ...target, mode: "channel" }, true, {
    channels: [],
    channelsComplete: false,
    channelsError: "Offline",
  });
  expect(host.textContent).not.toContain("No reminder channel");
  await render({ ...target, mode: "channel" }, true, {
    channels: [],
    channelsComplete: true,
  });
  expect(host.textContent).toContain("No reminder channel. Select one.");
});

it.each([true, false])(
  "a deleted saved channel keeps the %s switch disabled until the replacement is saved",
  async (enabled) => {
    const savedSettings = { ...settings, enabled };
    const replacement = {
      id: "223456789012345678",
      name: "new-destination",
      type: 0,
    };
    api.mockResolvedValueOnce({
      settings: savedSettings,
      revision: "r1",
      history: [],
    });
    await render(target, true, { channels: [replacement] });
    const toggle = host.querySelector<HTMLInputElement>("[role=switch]")!;
    expect(toggle.checked).toBe(enabled);
    expect(toggle.disabled).toBe(true);
    const description = toggle.getAttribute("aria-describedby");
    expect(description).toBeTruthy();
    expect(document.getElementById(description!)?.textContent).toContain(
      "No reminder channel. Select one.",
    );
    await act(async () => toggle.click());
    expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(0);
    await pickOption(
      host.querySelector<HTMLElement>(".search-picker")!,
      "#new-destination",
    );
    expect(toggle.disabled).toBe(true);
    expect(toggle.checked).toBe(enabled);
    api.mockResolvedValueOnce({
      settings: { ...savedSettings, channel_id: replacement.id },
      revision: "r2",
      history: [],
    });
    await act(async () => button("Save schedule").click());
    const writes = api.mock.calls.filter((call) => call[1] === "PUT");
    expect(writes).toHaveLength(1);
    expect(writes[0][2]).toEqual({
      revision: "r1",
      settings: { ...savedSettings, channel_id: replacement.id },
    });
    expect(toggle.disabled).toBe(false);
    expect(toggle.checked).toBe(enabled);
    expect(toggle.hasAttribute("aria-describedby")).toBe(false);
    expect(host.textContent).not.toContain(settings.channel_id);
    api.mockResolvedValueOnce({
      settings: {
        ...savedSettings,
        channel_id: replacement.id,
        enabled: !enabled,
      },
      revision: "r3",
      history: [],
    });
    await act(async () => toggle.click());
    expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(2);
    expect(api.mock.calls.filter((call) => call[1] === "PUT")[1][2]).toEqual({
      revision: "r2",
      settings: {
        ...savedSettings,
        channel_id: replacement.id,
        enabled: !enabled,
      },
    });
  },
);

it("a failed inventory does not attach the deleted-channel switch rule", async () => {
  await render(target, true, {
    channels: [],
    channelsComplete: false,
    channelsError: "Offline",
  });
  const toggle = host.querySelector<HTMLInputElement>("[role=switch]")!;
  expect(toggle.checked).toBe(true);
  expect(toggle.disabled).toBe(true);
  expect(toggle.hasAttribute("aria-describedby")).toBe(false);
  expect(host.textContent).not.toContain("No reminder channel");
  expect(host.textContent).toContain("Reminder channels unavailable");
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(0);
});

it("links a removed clan to the canonical Family clans page", async () => {
  api.mockResolvedValueOnce({ state: "removed" });
  await render({ ...target, mode: "setup", missingFamily: true });
  const type = host.querySelector<HTMLSelectElement>("select")!;
  await act(async () => {
    type.value = "CWL";
    type.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await pickOption(host.querySelector<HTMLElement>(".search-picker")!, "#war");
  await act(async () => button("Add clan and turn on reminders").click());
  const link = host.querySelector<HTMLAnchorElement>("a")!;
  expect(link.textContent).toBe("Open Family clans");
  expect(link.getAttribute("href")).toBe("/clans");
  expect(managementTarget("", new URL(link.href).pathname)).toBe(
    "clan-management",
  );
});

it("only describes an add made here when a Family type save fails", async () => {
  const familyWithoutType = {
    tag: "#P2Y",
    name: "Existing",
    type: "",
    revision: "a",
  };
  api.mockImplementation(async (_path, method) => {
    if (_path.endsWith("/war-reminders"))
      return { settings, revision: "r1", history: [] };
    if (method === "PATCH") throw new Error("Type write failed");
    return { state: "existing", clan: familyWithoutType };
  });
  await render({ kind: "clan", mode: "setup", clan: familyWithoutType });
  const type = host.querySelector<HTMLSelectElement>("select")!;
  await act(async () => {
    type.value = "CWL";
    type.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await pickOption(host.querySelector<HTMLElement>(".search-picker")!, "#war");
  await act(async () => button("Turn on reminders").click());
  expect(host.textContent).toContain("The type did not save. Try again.");
  expect(host.textContent).not.toContain("Clan added");
  expect(host.textContent).not.toContain("Family clans · Added");
});

it.each([
  { status: 409, sharedSchedule: false },
  { status: 0, sharedSchedule: false },
  { status: 409, sharedSchedule: true },
  { status: 0, sharedSchedule: true },
])(
  "reconciles only enabled after an unconfirmed switch reply ($status, shared=$sharedSchedule)",
  async ({ status, sharedSchedule }) => {
    await render(
      sharedSchedule
        ? { kind: "shared", clanCount: 3, ownClanNames: [] }
        : target,
    );
    await act(async () =>
      host.querySelector<HTMLInputElement>(".war-toggle input")!.click(),
    );
    api
      .mockRejectedValueOnce(new ApiError("Lost reply", status))
      .mockResolvedValueOnce({
        settings: { ...settings, enabled: false, war_started: true },
        revision: "fresh",
        history: [],
      });
    await act(async () =>
      host.querySelector<HTMLElement>("[role=switch]")!.click(),
    );
    expect(host.querySelector<HTMLInputElement>("[role=switch]")!.checked).toBe(
      false,
    );
    expect(
      host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
    ).toBe(false);
    api.mockResolvedValueOnce({
      settings: { ...settings, enabled: false, war_started: false },
      revision: "saved",
      history: [],
    });
    expect(button("Try again")).toBeUndefined();
    expect(button("Discard edits and use latest settings")).toBeUndefined();
    expect(host.textContent).not.toContain("The switch did not save.");
    await act(async () => button("Save schedule").click());
    expect(
      api.mock.calls.filter((call) => call[1] === "PUT").at(-1)?.[2],
    ).toEqual({
      revision: "fresh",
      settings: sharedSchedule
        ? {
            enabled: false,
            channel_id: settings.channel_id,
            war_started: false,
            minutes: settings.minutes,
          }
        : { ...settings, enabled: false, war_started: false },
    });
  },
);

it.each([
  ["Alpha", "Alpha keeps its own schedule."],
  ["Alpha, Beta", "Alpha, Beta keep their own schedule."],
])("pluralizes own schedule names (%s)", async (names, text) => {
  await render({
    kind: "shared",
    clanCount: 3,
    ownClanNames: names.split(", "),
  });
  expect(host.textContent).toContain(text);
});

it("keeps an existing different Family type for a fresh staff decision", async () => {
  const existing = {
    tag: "#P2Y",
    name: "Already linked",
    type: "FWA",
    revision: "a",
  };
  api.mockImplementation(async (_path, method, body) => {
    if (method === "PUT")
      return { settings: body.settings, revision: "saved", history: [] };
    if (_path.endsWith("/lookup")) return { state: "existing", clan: existing };
    return {
      settings: { ...settings, enabled: false },
      revision: "r1",
      history: [],
    };
  });
  await render({
    kind: "clan",
    mode: "setup",
    missingFamily: true,
    clan: { tag: "#P2Y", name: "Already linked" },
  });
  const type = host.querySelector<HTMLSelectElement>("select")!;
  await act(async () => {
    type.value = "CWL";
    type.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await pickOption(host.querySelector<HTMLElement>(".search-picker")!, "#war");
  await act(async () => button("Add clan and turn on reminders").click());
  expect(host.textContent).toContain(
    "Already linked is already in Family clans as FWA. Its type stays FWA.",
  );
  expect(type.value).toBe("FWA");
  expect(
    api.mock.calls.filter(
      (call) => call[1] === "POST" || call[1] === "PATCH" || call[1] === "PUT",
    ),
  ).toHaveLength(0);
  expect(button("Turn on reminders")).toBeDefined();
  expect(
    host.querySelector<HTMLElement>(".search-picker")!.textContent,
  ).toContain("#war");
  await act(async () => button("Turn on reminders").click());
  expect(host.textContent).toContain("Reminders changed elsewhere.");
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(0);
  await act(async () =>
    button("Discard edits and use latest settings").click(),
  );
  await act(async () =>
    host.querySelector<HTMLInputElement>(".war-toggle input")!.click(),
  );
  await act(async () => button("Turn on reminders").click());
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});

it.each([true, false])(
  "keeps saved times and disabled state when the Family type is missing (%s)",
  async (enabled) => {
    const actual = {
      ...settings,
      enabled,
      channel_id: "",
      minutes: [300, 30],
      war_started: false,
    };
    api.mockResolvedValueOnce({
      settings: actual,
      revision: "persisted",
      history: [],
      health: {
        category: enabled ? "attention" : "off",
        label: "Saved",
        detail: "",
      },
    });
    await render({
      ...target,
      mode: "setup",
      clan: { tag: "#P2Y", name: "Untyped", type: "", revision: "family" },
    });
    expect(api).toHaveBeenCalledTimes(1);
    expect(host.querySelector<HTMLInputElement>("[role=switch]")!.checked).toBe(
      enabled,
    );
    expect(host.querySelector<HTMLSelectElement>("select")!.value).toBe("");
    expect(host.textContent).toContain("5h");
    expect(host.textContent).toContain("30m");
    expect(
      host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
    ).toBe(false);
    expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(0);
    expect(host.textContent).toContain("Select a type and channel");
  },
);

it("shows the known Review reason and named channel without any request", async () => {
  await render({
    ...target,
    mode: "review",
    reason: "War log is private",
    channelName: "war",
  });
  expect(host.querySelector('[role="alert"]')!.textContent).toBe(
    "War log is private",
  );
  expect(host.textContent).toContain("#war can receive posts.");
  expect(api).not.toHaveBeenCalled();
});

it("a 409 preserves drafts until explicit discard, and discard performs no save", async () => {
  await render();
  await act(async () =>
    host.querySelector<HTMLInputElement>(".war-toggle input")!.click(),
  );
  const latest = {
    ...settings,
    enabled: false,
    minutes: [240],
    war_started: true,
  };
  api
    .mockRejectedValueOnce(new ApiError("Changed", 409))
    .mockResolvedValueOnce({
      settings: latest,
      revision: "staff",
      history: [],
    });
  await act(async () => button("Save schedule").click());
  expect(host.textContent).toContain("Reminders changed elsewhere.");
  expect(
    host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
  ).toBe(false);
  expect(button("Save schedule").disabled).toBe(true);
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  await act(async () =>
    button("Discard edits and use latest settings").click(),
  );
  expect(
    host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
  ).toBe(true);
  expect(host.textContent).toContain("4h");
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  api.mockResolvedValueOnce({
    settings: latest,
    revision: "saved",
    history: [],
  });
  await act(async () => button("Save schedule").click());
  expect(
    api.mock.calls.filter((call) => call[1] === "PUT").at(-1)?.[2],
  ).toEqual({ settings: latest, revision: "staff" });
});

it("a failed conflict reconciliation blocks stale writes until explicit read and discard", async () => {
  await render();
  await act(async () =>
    host.querySelector<HTMLInputElement>(".war-toggle input")!.click(),
  );
  api
    .mockRejectedValueOnce(new ApiError("Changed", 409))
    .mockRejectedValueOnce(new ApiError("Unavailable", 503));
  await act(async () => button("Save schedule").click());
  expect(button("Save schedule").disabled).toBe(true);
  expect(host.querySelector<HTMLInputElement>("[role=switch]")!.disabled).toBe(
    true,
  );
  expect(
    host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
  ).toBe(false);
  expect(button("Load latest settings")).toBeDefined();
  expect(button("Discard edits and use latest settings")).toBeUndefined();
  await act(async () => button("Save schedule").click());
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  const latest = { ...settings, minutes: [240] };
  api.mockResolvedValueOnce({ settings: latest, revision: "new", history: [] });
  await act(async () => button("Load latest settings").click());
  expect(api.mock.calls.at(-1)?.[1]).toBeUndefined();
  expect(
    host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
  ).toBe(false);
  expect(button("Save schedule").disabled).toBe(true);
  await act(async () =>
    button("Discard edits and use latest settings").click(),
  );
  expect(
    host.querySelector<HTMLInputElement>(".war-toggle input")!.checked,
  ).toBe(true);
  expect(button("Save schedule").disabled).toBe(false);
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
});

it.each([false, true])(
  "a failed switch has no automatic toggle retry (shared=%s)",
  async (sharedSchedule) => {
    await render(
      sharedSchedule
        ? { kind: "shared", clanCount: 3, ownClanNames: [] }
        : target,
    );
    api
      .mockRejectedValueOnce(new ApiError("Unavailable", 503))
      .mockResolvedValueOnce({ settings, revision: "r1", history: [] });
    await act(async () =>
      host.querySelector<HTMLInputElement>("[role=switch]")!.click(),
    );
    expect(host.textContent).toContain(
      "The switch did not save. Select it again.",
    );
    expect(button("Try again")).toBeUndefined();
    expect(button("Save schedule")).toBeDefined();
    expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
    expect(close).not.toHaveBeenCalled();
    api.mockResolvedValueOnce({
      settings: { ...settings, enabled: false },
      revision: "saved",
      history: [],
    });
    await act(async () =>
      host.querySelector<HTMLInputElement>("[role=switch]")!.click(),
    );
    expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(2);
    expect(
      api.mock.calls.filter((call) => call[1] === "PUT").at(-1)?.[2],
    ).toMatchObject({ revision: "r1", settings: { enabled: false } });
  },
);

it("refreshes the list after a lost switch reply confirms the requested state", async () => {
  const updated = vi.fn();
  await render(target, true, { onUpdated: updated });
  api.mockRejectedValueOnce(new ApiError("Lost", 0)).mockResolvedValueOnce({
    settings: { ...settings, enabled: false },
    revision: "off",
    history: [],
  });
  await act(async () =>
    host.querySelector<HTMLInputElement>("[role=switch]")!.click(),
  );
  expect(updated).toHaveBeenCalledOnce();
  expect(host.querySelector<HTMLInputElement>("[role=switch]")!.checked).toBe(
    false,
  );
  expect(host.textContent).not.toContain("did not save");
  expect(close).not.toHaveBeenCalled();
});

it("keeps a Family type 409 in its step without reminder reconciliation", async () => {
  const untyped = {
    ...target,
    clan: { tag: "#P2Y", name: "Untyped", type: "", revision: "family" },
  } as HostingReminderTarget;
  await render(untyped);
  const select = host.querySelector<HTMLSelectElement>("select")!;
  await act(async () => {
    select.value = "CWL";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  api
    .mockResolvedValueOnce({
      state: "existing",
      clan: { tag: "#P2Y", name: "Untyped", type: "", revision: "family" },
    })
    .mockRejectedValueOnce(new ApiError("Type changed", 409));
  await act(async () => button("Save schedule").click());
  expect(host.textContent).toContain("The type did not save. Try again.");
  expect(host.textContent).not.toContain("Reminders changed elsewhere");
  expect(button("Try again").disabled).toBe(false);
  expect(
    api.mock.calls.filter((call) => call[0].endsWith("/war-reminders")),
  ).toHaveLength(1);
});

it("shows a single missing-channel prompt after loading", async () => {
  api.mockResolvedValueOnce({
    settings: { ...settings, channel_id: "" },
    revision: "empty",
    history: [],
  });
  await render({ ...target, mode: "channel" });
  expect(host.textContent?.match(/Select (?:a channel|one)\./g)).toHaveLength(
    1,
  );
});

it("Set up explicitly turns on a loaded saved Off schedule", async () => {
  const off = { ...settings, enabled: false };
  api.mockImplementation(async (_path, method, body) =>
    method === "PUT"
      ? { settings: body.settings, revision: "on", history: [] }
      : {
          settings: off,
          revision: "off",
          history: [],
          health: { category: "off", label: "Off", detail: "" },
        },
  );
  await render({ ...target, mode: "setup" });
  await act(async () => button("Turn on reminders").click());
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  expect(api.mock.calls.find((call) => call[1] === "PUT")?.[2]).toMatchObject({
    settings: { enabled: true },
    revision: "off",
  });
  expect(saved).toHaveBeenCalledWith("FifteenCharClan! reminders saved.");
});

it("finishes a lost setup PUT as saved after matching the refreshed settings", async () => {
  const off = {
    settings: { ...settings, enabled: false },
    revision: "off",
    history: [],
    health: { category: "off", label: "Off", detail: "" },
  };
  api
    .mockResolvedValueOnce(off)
    .mockResolvedValueOnce(off)
    .mockRejectedValueOnce(new ApiError("Lost reply", 0))
    .mockResolvedValueOnce({ ...off, settings, revision: "confirmed-on" });
  const updated = vi.fn();
  await render({ ...target, mode: "setup" }, true, { onUpdated: updated });
  await act(async () => button("Turn on reminders").click());
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  expect(updated).toHaveBeenCalledOnce();
  expect(saved).toHaveBeenCalledExactlyOnceWith(
    "FifteenCharClan! reminders saved.",
  );
  expect(close).toHaveBeenCalledOnce();
});

it("shows one missing-channel prompt only after the channel editor loads", async () => {
  let finish: (value: unknown) => void = () => {};
  api.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await render({ ...target, mode: "channel" }, true, { channelsLoading: true });
  expect(host.textContent).toContain("Loading reminders");
  expect(host.textContent).not.toContain("No reminder channel.");
  expect(host.textContent).not.toContain("Select a channel");
  await act(async () =>
    finish({
      settings: { ...settings, channel_id: "" },
      revision: "missing-channel",
      history: [],
    }),
  );
  expect(host.textContent).toContain("Loading reminder channels");
  expect(host.textContent).not.toContain("Select a channel");
  await render({ ...target, mode: "channel" });
  expect(
    [...host.querySelectorAll('[role="alert"]')].filter((item) =>
      item.textContent?.includes("No reminder channel."),
    ),
  ).toHaveLength(1);
  expect(host.querySelector(".hosting-reminder-help")?.textContent).not.toBe(
    "Select a channel",
  );
});

it("refreshes the list when both the save reply and reconciliation read are lost", async () => {
  const updated = vi.fn();
  await render(target, true, { onUpdated: updated });
  api
    .mockRejectedValueOnce(new ApiError("Lost", 0))
    .mockRejectedValueOnce(new ApiError("Lost check", 0));
  await act(async () =>
    host.querySelector<HTMLInputElement>('[role="switch"]')!.click(),
  );
  expect(updated).toHaveBeenCalledOnce();
  expect(host.textContent).toContain(
    "The reminder change could not be confirmed.",
  );
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  expect(close).not.toHaveBeenCalled();
});

it("returns keyboard focus to the switch after its save and after adopting settings", async () => {
  await render();
  const toggle = host.querySelector<HTMLInputElement>('[role="switch"]')!;
  toggle.focus();
  api.mockResolvedValueOnce({
    settings: { ...settings, enabled: false },
    revision: "off",
    history: [],
  });
  await act(async () => toggle.click());
  expect(document.activeElement).toBe(toggle);
  api
    .mockRejectedValueOnce(new ApiError("Conflict", 409))
    .mockResolvedValueOnce({
      settings: { ...settings, minutes: [240] },
      revision: "other",
      history: [],
    });
  await act(async () => toggle.click());
  const discard = button("Discard edits and use latest settings");
  discard.focus();
  await act(async () => discard.click());
  expect(document.activeElement).toBe(toggle);
});

it("keeps switch reconciliation in Checking until the fresh read settles", async () => {
  await render();
  let finish!: (data: unknown) => void;
  api
    .mockRejectedValueOnce(new ApiError("Unavailable", 503))
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
  await act(async () =>
    host.querySelector<HTMLInputElement>("[role=switch]")!.click(),
  );
  expect(host.textContent).toContain("Checking…");
  expect(host.textContent).not.toContain("The switch did not save");
  expect(host.querySelector('[role="status"]')?.textContent).toContain(
    "Checking…",
  );
  expect(host.querySelector<HTMLInputElement>("[role=switch]")!.disabled).toBe(
    true,
  );
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  await act(async () => finish({ settings, revision: "r1", history: [] }));
  expect(host.textContent).not.toContain("Checking…");
  expect(host.textContent).toContain(
    "The switch did not save. Select it again.",
  );
  expect(host.querySelector<HTMLInputElement>("[role=switch]")!.disabled).toBe(
    false,
  );
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
});

it("keeps channel LoadError in its row layout while stacking compound reminder errors", () => {
  const css = readFileSync(
    "src/hostingReminders/HostingReminderPanel.css",
    "utf8",
  );
  expect(css).toMatch(
    /\.hosting-reminder-panel \.notice:not\(\.load-error\)\s*\{[^}]*flex-direction: column/,
  );
  expect(css).not.toMatch(
    /\.hosting-reminder-panel \.notice\s*\{[^}]*flex-direction: column/,
  );
});
