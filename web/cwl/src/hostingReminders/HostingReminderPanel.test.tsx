// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import HostingReminderPanel, {
  type HostingReminderTarget,
} from "./HostingReminderPanel";
import { DashboardPermissions } from "../DashboardPermissions";
import { ApiError } from "../api";
import { pickOption } from "../searchPickerTestUtils";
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
    "Reminders did not save",
  );
  api.mockResolvedValueOnce({
    settings: { ...settings, war_started: false },
    revision: "saved",
    history: [],
  });
  await act(async () => button("Try again").click());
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
