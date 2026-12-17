// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import StrikeHistoryRow from "../StrikeHistoryRow";
import type { Entry } from "./types";
import StrikeDmSettings from "./StrikeDmSettings";
import StrikesSettingsTab from "./StrikesSettingsTab";

const transport = vi.hoisted(() => vi.fn());
vi.mock("../api", async (original) => ({
  ...(await original<object>()),
  api: transport,
}));
let host: HTMLDivElement;
let root: Root;
const onDirty = vi.fn();
const onBusy = vi.fn();
const path = "/strikes/settings/dms";
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  transport.mockReset();
  onDirty.mockReset();
  onBusy.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  transport.mockImplementation(async (_path, method) =>
    method === "POST" ? { result: "sent" } : { enabled: false, revision: 0 },
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
const render = async () => {
  await act(async () =>
    root.render(<StrikeDmSettings onDirty={onDirty} onBusy={onBusy} />),
  );
};
const button = (text: string) =>
  [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) => node.textContent === text,
  )!;
const toggle = () => host.querySelector<HTMLInputElement>('[role="switch"]')!;
const click = async (node: HTMLElement) => {
  await act(async () => node.click());
};
const writes = () =>
  transport.mock.calls.filter((call) => call[1] && call[1] !== "GET");

it("loads Off without writes; saves only explicitly with the returned revision", async () => {
  await render();
  expect(toggle().checked).toBe(false);
  expect(host.querySelector("details")!.open).toBe(false);
  expect(writes()).toHaveLength(0);
  await click(toggle());
  expect(writes()).toHaveLength(0);
  expect(onDirty).toHaveBeenLastCalledWith(true);
  expect(button("Send test DM").disabled).toBe(true);
  transport.mockResolvedValueOnce({ enabled: true, revision: 1 });
  await click(button("Save Strike DMs"));
  expect(writes()).toEqual([[path, "PUT", { enabled: true, revision: 0 }]]);
  expect(host.textContent).toContain("Strike DMs saved.");
  expect(onDirty).toHaveBeenLastCalledWith(false);
});

it.each(["sent", "dms_closed", "failed"])(
  "tests to the actor only while Off and reports %s outside the disclosure",
  async (result) => {
    await render();
    transport.mockResolvedValueOnce({ result });
    await click(button("Send test DM"));
    expect(writes()).toEqual([[`${path}/test`, "POST", {}]]);
    const feedback = host.querySelector(
      result === "sent" ? '[role="status"]' : '[role="alert"]',
    )!;
    expect(feedback.textContent).toContain(
      result === "sent"
        ? "sent to you"
        : result === "dms_closed"
          ? "DMs closed"
          : "failed",
    );
    expect(feedback.closest("details")).toBeNull();
    expect(toggle().checked).toBe(false);
  },
);

it("blocks duplicate test submissions synchronously and does not retry an unknown send", async () => {
  await render();
  let fail!: (error: Error) => void;
  transport.mockImplementationOnce(
    () =>
      new Promise((_resolve, reject) => {
        fail = reject;
      }),
  );
  const send = button("Send test DM");
  await act(async () => {
    send.click();
    send.click();
  });
  expect(writes()).toHaveLength(1);
  expect(onBusy).toHaveBeenLastCalledWith(true);
  await act(async () => fail(new Error("timeout")));
  expect(host.textContent).toContain("Test DM status unknown");
  expect(host.textContent).toContain("No retry was sent");
  expect(send.disabled).toBe(true);
  expect(writes()).toHaveLength(1);
});

it("keeps an explicit uncertain result locked after reopening the test", async () => {
  await render();
  const details = host.querySelector("details")!;
  details.open = true;
  transport.mockResolvedValueOnce({ result: "uncertain" });
  await click(button("Send test DM"));
  expect(host.textContent).toContain("Test DM status unknown");
  details.open = false;
  details.open = true;
  expect(button("Send test DM").disabled).toBe(true);
  expect(writes()).toEqual([[path + "/test", "POST", {}]]);
});

it("preserves the draft after a concurrent staff edit and requires explicit discard/refresh", async () => {
  await render();
  await click(toggle());
  transport.mockRejectedValueOnce(new ApiError("Changed by someone else", 409));
  await click(button("Save Strike DMs"));
  expect(toggle().checked).toBe(true);
  expect(toggle().disabled).toBe(true);
  expect(button("Save Strike DMs").disabled).toBe(true);
  expect(host.textContent).toContain("Changed by someone else");
  transport.mockResolvedValueOnce({ enabled: false, revision: 4 });
  await click(button("Discard changes and refresh Strike DMs"));
  expect(toggle().checked).toBe(false);
  expect(onDirty).toHaveBeenLastCalledWith(false);
  expect(writes()).toHaveLength(1);
});

it("distinguishes unavailable settings from Off and never invents a valid revision", async () => {
  transport.mockRejectedValueOnce(new Error("Settings unavailable"));
  await render();
  expect(toggle()).toBeNull();
  expect(host.querySelector('[role="alert"]')!.textContent).toContain(
    "Settings unavailable",
  );
  transport.mockResolvedValueOnce({ enabled: false });
  await click(button("Refresh Strike DMs"));
  expect(toggle()).toBeNull();
  expect(host.textContent).toContain("Could not load Strike DMs");
  expect(writes()).toHaveLength(0);
});

it("clears controls on permission loss", async () => {
  await render();
  await click(toggle());
  transport.mockRejectedValueOnce(new ApiError("Access revoked", 403));
  await click(button("Save Strike DMs"));
  expect(toggle()).toBeNull();
  expect(button("Send test DM")).toBeUndefined();
  expect(host.textContent).toContain("Access revoked");
});

it("ignores late test completion after unmount and never writes again", async () => {
  await render();
  let finish!: (value: unknown) => void;
  transport.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await click(button("Send test DM"));
  await act(async () => root.render(<p>Other page</p>));
  await act(async () => finish({ result: "sent" }));
  expect(host.textContent).toBe("Other page");
  expect(writes()).toHaveLength(1);
});

it("keeps unsaved DM state guarded while role settings are saved", async () => {
  const settings = {
    revision: 1,
    strike_limit: 3,
    excluded_roles: [],
    roles: [{ id: "123", name: "Fixture role" }],
    leaves: [],
  };
  await act(async () =>
    root.render(
      <StrikesSettingsTab
        settings={settings}
        error=""
        onSaved={() => {}}
        onDirty={onDirty}
        onBusy={onBusy}
      />,
    ),
  );
  await click(toggle());
  expect(onDirty).toHaveBeenLastCalledWith(true);
  // Role editor's clean state must not replace the dirty DM editor state.
  await act(async () =>
    root.render(
      <StrikesSettingsTab
        settings={{ ...settings, revision: 2 }}
        error=""
        onSaved={() => {}}
        onDirty={onDirty}
        onBusy={onBusy}
      />,
    ),
  );
  expect(onDirty).toHaveBeenLastCalledWith(true);
});

it.each([
  ["sent", "DM sent"],
  ["dms_closed", "DM not delivered · DMs closed"],
  ["left_server", "DM not delivered · left server"],
  ["uncertain", "DM status unknown"],
] as const)(
  "shows %s read-only on strike detail without raw IDs",
  async (dm_status, label) => {
    const item: Entry = {
      id: "receipt-123456789123456789",
      discord_id: "123456789123456789",
      player_tag: "#P2Y",
      player_name: "<b>Fixture</b>",
      kind: "strike",
      status: "active",
      source: "manual",
      dm_status,
    };
    await act(async () =>
      root.render(
        <StrikeHistoryRow
          item={item}
          showIdentity={false}
          canRemove={false}
          removing={false}
          onRemove={() => {}}
        />,
      ),
    );
    expect(host.textContent).not.toContain(label);
    await click(host.querySelector("button")!);
    expect(host.querySelector(".strike-dm-status")!.textContent).toBe(label);
    expect(host.innerHTML).not.toContain("123456789123456789");
    expect(writes()).toHaveLength(0);
  },
);

it("blocks duplicate saves before React disables the button", async () => {
  await render();
  await click(toggle());
  let finish!: (value: unknown) => void;
  transport.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const save = button("Save Strike DMs");
  await act(async () => {
    save.click();
    save.click();
  });
  expect(writes()).toHaveLength(1);
  await act(async () => finish({ enabled: true, revision: 1 }));
  expect(toggle().checked).toBe(true);
  expect(onDirty).toHaveBeenLastCalledWith(false);
});

it("keeps unknown-send warnings visible after a setting edit", async () => {
  await render();
  transport.mockRejectedValueOnce(new Error("timeout"));
  await click(button("Send test DM"));
  await click(toggle());
  expect(host.textContent).toContain("Test DM status unknown");
  expect(button("Send test DM").disabled).toBe(true);
  expect(writes()).toHaveLength(1);
});

it.each([undefined, "__proto__"])(
  "ignores absent or malformed receipt statuses (%s)",
  async (dm_status) => {
    const item = {
      id: "fixture",
      player_tag: "#P2Y",
      player_name: "Fixture",
      kind: "strike",
      status: "active",
      source: "manual",
      dm_status,
    } as Entry;
    await act(async () =>
      root.render(
        <StrikeHistoryRow
          item={item}
          showIdentity={false}
          canRemove={false}
          removing={false}
          onRemove={() => {}}
        />,
      ),
    );
    await click(host.querySelector("button")!);
    expect(host.querySelector(".strike-dm-status")).toBeNull();
  },
);
