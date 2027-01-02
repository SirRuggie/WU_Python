import generatedStatuses from "../../tests/fixtures/return-status421.json";
import type { ReturnStatus } from "../serverManagement";
const statuses = generatedStatuses as {
  cases: { id: string; status: ReturnStatus }[];
};
// @vitest-environment happy-dom
import { act, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ReturnClanPanel from "./ReturnClanPanel";
import { returnClanDocument } from "../../tests/fixtures/return-clan-panel-data";
import {
  fieldValues,
  ManagementRequestIds,
  type ManagementDocument,
  type ManagementResult,
} from "../serverManagement";
const transport = vi.hoisted(() => vi.fn());
vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  api: transport,
}));
let host: HTMLDivElement,
  root: ReturnType<typeof createRoot>,
  saved: ManagementDocument;
const ask = vi.fn(
  async (_text: string, _label?: string, _options?: { danger?: boolean }) =>
    true,
);
let busyOverride = false;
let queued = false;
let finishPending: (success: boolean) => void;
let refreshDocument: () => void;
function Harness() {
  const [document, setDocument] = useState(saved);
  const [draft, setDraft] = useState(fieldValues(saved.fields));
  const [busy, setBusy] = useState(busyOverride);
  const [statusUrl, setStatusUrl] = useState("");
  const [result, setResult] = useState<ManagementResult | null>(null);
  const writing = useRef(false),
    sequence = useRef(0),
    requestIds = useRef(new ManagementRequestIds()),
    pendingKeys = useRef(new Map<string, string>());
  refreshDocument = () => setDocument({ ...saved });
  finishPending = (success) => {
    setStatusUrl("");
    if (success) {
      setResult({ message: "Saved." });
      setDocument({ ...saved });
      setDraft(fieldValues(saved.fields));
    }
  };
  return (
    <ReturnClanPanel
      selected={saved}
      document={document}
      draft={draft}
      busy={busy}
      dirty={false}
      statusUrl={statusUrl}
      ask={ask}
      writing={writing}
      sequence={sequence}
      requestIds={requestIds}
      pendingKeys={pendingKeys}
      checkAction={async () => {
        if (queued) {
          setStatusUrl("/request/pending");
          return undefined;
        }
        return "done";
      }}
      setBusy={setBusy}
      setError={() => {}}
      setNotice={() => {}}
      setActionResult={setResult}
      setDraft={setDraft}
      setPreview={() => {}}
      setSelected={() => {}}
      setDocument={(value) => setDocument(value as ManagementDocument)}
      setDocuments={() => {}}
      actionResult={result}
    />
  );
}
async function render(mode = "running") {
  saved = returnClanDocument(mode);
  await act(async () => root.render(<Harness />));
}
const button = (label: string) =>
  Array.from(host.querySelectorAll("button")).find(
    (node) =>
      node.textContent?.trim() === label ||
      node.getAttribute("aria-label") === label,
  )!;
async function click(label: string) {
  await act(async () => button(label).click());
}
async function input(selector: string, value: string) {
  const element = host.querySelector<HTMLInputElement>(selector)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function tick(label: string) {
  const node = host.querySelector<HTMLInputElement>(
    `input[aria-label="${label}"]`,
  )!;
  await act(async () => node.click());
}
const confirmation = () =>
  String(ask.mock.calls[0][0]).replace(/[\u2068\u2069]/g, "");
const posts = () => transport.mock.calls.filter((call) => call[1] === "POST");
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  window.requestAnimationFrame = (callback) =>
    window.setTimeout(() => callback(0), 0);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  ask.mockClear();
  busyOverride = false;
  queued = false;
  transport
    .mockReset()
    .mockImplementation(async (_url, method) =>
      method ? { message: "Saved" } : saved,
    );
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
for (const [mode, present, absent] of [
  ["idle", "Start reminders", "Resume"],
  ["running", "Pause", "Start reminders"],
  ["scheduled", "Start now", "Resume"],
  ["paused", "Resume", "Pause"],
  ["main", "Send reminder now", "Start reminders"],
  ["expired", "Replace with current members", "Send now"],
  ["main-expired", "Replace with current members", "Add"],
  ["not_saved", "Save current members", "Add"],
])
  it(`shows state-valid controls in ${mode}`, async () => {
    await render(mode);
    expect(button(present)).toBeTruthy();
    expect(button(absent)).toBeUndefined();
    if (mode.includes("expired"))
      expect(host.querySelector('input[type="checkbox"]')).toBeNull();
  });
for (const [mode, label, id] of [
  ["idle", "Start reminders", "start"],
  ["paused", "Resume", "resume"],
  ["running", "Pause", "pause"],
  ["scheduled", "Start now", "start"],
  ["main", "Send reminder now", "send"],
  ["not_saved", "Save current members", "save"],
  ["expired", "Replace with current members", "replace"],
  ["running", "Check who is away", "away"],
])
  it(`preserves full draft for ${id}`, async () => {
    await render(mode);
    await click(label);
    expect(posts()).toHaveLength(1);
    expect(posts()[0][0]).toBe(saved.endpoint + "/actions/" + id);
    expect(posts()[0][2].values).toEqual(fieldValues(saved.fields));
    expect(posts()[0][2].revision).toBe("fixture-321");
    expect(typeof posts()[0][2].request_id).toBe("string");
    if (id === "replace")
      expect(ask.mock.calls[0][2]).toEqual({ danger: true });
    if (id === "send")
      expect(confirmation()).toBe(
        "Send to #main-come-home now? Away players and account links are checked again when sent.",
      );
  });
it("removes one row with only its tag and red named confirmation", async () => {
  await render();
  await click("Remove Player 1");
  expect(posts()[0][2].values.player_tags).toEqual(["#2Q2001"]);
  expect([confirmation(), ...ask.mock.calls[0].slice(1)]).toEqual([
    "Remove Player 1 (#2Q2001) from the Lazy Dragons list?",
    "Remove player",
    { danger: true },
  ]);
});
it("select all includes collapsed players and has three checkbox states", async () => {
  await render("55");
  expect(host.querySelectorAll(".return-clan-players li")).toHaveLength(20);
  await tick("Select Player 1");
  const all = host.querySelector<HTMLInputElement>(
    'input[aria-label="Select all saved players"]',
  )!;
  expect(all.indeterminate).toBe(true);
  await tick("Select all saved players");
  expect(all.checked).toBe(true);
  expect(host.querySelector(".return-clan-selection")?.textContent).toContain(
    "55 selected",
  );
  expect(button("Remove 55").disabled).toBe(true);
  expect(host.textContent).toContain("Select up to 50 players");
  await tick("Select all saved players");
  expect(all.checked).toBe(false);
  expect(all.indeterminate).toBe(false);
});
it("search select-all scopes matching rows and bulk confirms hidden selections", async () => {
  await render();
  await tick("Select Player 1");
  await input('input[type="search"]', "Player 26");
  await tick("Select all saved players");
  await click("Remove 2");
  expect(posts()[0][2].values.player_tags).toEqual(["#2Q2001", "#2Q2026"]);
  expect(confirmation()).toContain("2 players");
  expect(confirmation()).toContain("Player 1 (#2Q2001)");
  expect(confirmation()).toContain("Player 26 (#2Q2026)");
  expect(ask.mock.calls[0][2]).toEqual({ danger: true, preserveLines: true });
});
it("add submits full draft on Enter with tag confirmation", async () => {
  await render();
  await input('input[placeholder="#2Q2…"]', "#2Q2YYY");
  await act(async () =>
    host
      .querySelector("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  expect(posts()[0][2].values).toEqual({
    ...fieldValues(saved.fields),
    player_tag: "#2Q2YYY",
  });
  expect(confirmation()).toBe("Add #2Q2YYY to the saved list?");
});
it("frequency uses resume with the new interval and retained stop-time confirm", async () => {
  await render();
  const select = host.querySelector("select")!;
  await act(async () => {
    select.value = "120";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click("Save frequency");
  expect(posts()[0][0]).toContain("/actions/resume");
  expect(posts()[0][2].values.every_minutes).toBe(120);
  expect(confirmation()).toContain("stop time stays the same");
});
it("readonly disables writes and gives the permission reason", async () => {
  await render("readonly");
  expect(button("Send now").disabled).toBe(true);
  expect(button("Remove Player 1").disabled).toBe(true);
  expect(host.textContent).toContain("read-only access");
  await click("Send now");
  expect(posts()).toHaveLength(0);
});
it("busy double-select sends one request", async () => {
  await render();
  let finish: (value: unknown) => void;
  transport.mockImplementation((_url, method) =>
    method
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : Promise.resolve(saved),
  );
  await act(async () => {
    button("Pause").click();
    button("Pause").click();
  });
  expect(posts()).toHaveLength(1);
  await act(async () => finish!({ message: "Saved" }));
});
it("retry reuses request identity after a failed response", async () => {
  await render();
  transport.mockRejectedValueOnce(new Error("Network unavailable"));
  await click("Pause");
  await click("Pause");
  expect(posts()).toHaveLength(2);
  expect(posts()[0][2].request_id).toBe(posts()[1][2].request_id);
});
it("uses singular counts and isolates Arabic names", async () => {
  await render("one");
  expect(host.textContent).toContain("1 player");
  expect(host.querySelector('input[type="search"]')).toBeNull();
  expect(host.querySelector("bdi")).toBeTruthy();
});
it("shows add failure under the input and retains the entered tag", async () => {
  await render();
  await input('input[placeholder="#2Q2…"]', "#2Q2YYY");
  transport.mockRejectedValueOnce(
    new Error("Player lookup unavailable. Try again."),
  );
  await click("Add");
  expect(host.querySelector("#return-add-error")?.textContent).toContain(
    "Player lookup unavailable",
  );
  expect(
    host.querySelector<HTMLInputElement>('input[placeholder="#2Q2…"]')!.value,
  ).toBe("#2Q2YYY");
});
it("cancelled confirmation sends nothing and keeps selection", async () => {
  await render();
  await tick("Select Player 1");
  ask.mockResolvedValueOnce(false);
  await click("Remove 1");
  expect(posts()).toHaveLength(0);
  expect(host.querySelector(".return-clan-selection")?.textContent).toContain(
    "1 selected",
  );
});
it("close and replace in More use red confirmations", async () => {
  await render();
  await click("More");
  const menu = document.querySelector(
    '[role="menuitem"][data-key="clear"]',
  ) as HTMLElement;
  expect(menu).toBeTruthy();
  await act(async () => menu.click());
  expect(posts()[0][0]).toContain("/actions/clear");
  expect(ask.mock.calls[0][2]).toEqual({ danger: true });
});

it("expired storage-active lists retain the read-only away check", async () => {
  await render("expired");
  await click("Check who is away");
  expect(posts()[0][0]).toContain("/actions/away");
  expect(host.querySelector("input[type=checkbox]")).toBeNull();
});

it("keeps row focus intent through pending status and a successful reload", async () => {
  await render();
  queued = true;
  transport.mockImplementation(async (_url, method) =>
    method ? { status_url: "/request/pending" } : saved,
  );
  await click("Remove Player 1");
  await act(async () => {
    finishPending(true);
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(window.document.activeElement?.getAttribute("aria-label")).toBe(
    "Remove محارب العائلة",
  );
});
it("clears pending focus on failure before a later unrelated refresh", async () => {
  await render();
  const input = host.querySelector<HTMLInputElement>(
    'input[placeholder="#2Q2…"]',
  )!;
  input.focus();
  queued = true;
  transport.mockImplementation(async (_url, method) =>
    method ? { status_url: "/request/pending" } : saved,
  );
  await click("Remove Player 1");
  await act(async () => finishPending(false));
  await act(async () => {
    refreshDocument();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(window.document.activeElement).toBe(input);
});

it("double row removal keeps the first pending focus request", async () => {
  await render();
  queued = true;
  transport.mockImplementation(async (_url, method) =>
    method ? { status_url: "/request/pending" } : saved,
  );
  await act(async () => {
    button("Remove Player 1").click();
    button("Remove Player 1").click();
  });
  expect(posts()).toHaveLength(1);
  await act(async () => {
    finishPending(true);
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(window.document.activeElement?.getAttribute("aria-label")).toBe(
    "Remove محارب العائلة",
  );
});

it("previews recipient count and channel before the single-clan send", async () => {
  saved = returnClanDocument();
  saved.return_recipient_review_available = true;
  const reviewed = {
    key: "FWA:#AAA",
    clan_name: "Lazy Dragons",
    destination: "123",
    away_count: 7,
    recipient_revision: "players-current",
    review_token: "review-current",
  };
  transport.mockImplementation(async (url, method) =>
    url.endsWith("/send/preview")
      ? { revision: saved.revision, clans: [reviewed] }
      : method
        ? { message: "Sent" }
        : saved,
  );
  await act(async () => root.render(<Harness />));
  await click("Send now");
  expect(confirmation()).toBe(
    "Send to 7 players of Lazy Dragons in #fwa-come-home?",
  );
  const writes = posts().filter(([path]) => !path.endsWith("/preview"));
  expect(writes).toHaveLength(1);
  expect(writes[0][2]).toMatchObject({
    values: {
      send_preview: { "FWA:#AAA": reviewed },
      clan_tag: "#AAA",
      section: "FWA",
    },
  });
});
it("blocks a single-clan send when the recipient preview fails", async () => {
  saved = returnClanDocument();
  saved.return_recipient_review_available = true;
  transport.mockImplementation(async (url) => {
    if (url.endsWith("/preview")) throw new Error("Account links unavailable");
    return saved;
  });
  await act(async () => root.render(<Harness />));
  await click("Send now");
  expect(ask).not.toHaveBeenCalled();
  expect(posts().filter(([path]) => !path.endsWith("/preview"))).toHaveLength(
    0,
  );
});
it("keeps the failed result and reason visible while paused", async () => {
  saved = returnClanDocument("paused");
  Object.assign(saved.return_status!, {
    last_run_at: "2027-01-02T00:00:00Z",
    last_result: "failed",
    last_error: "Channel",
  });
  await act(async () => root.render(<Harness />));
  expect(host.textContent).toContain("Last send failed · Channel");
  expect(host.textContent).toContain("Paused");
  expect(button("Resume")).toBeTruthy();
});

it("gates Start during worker rollout and preserves other controls", async () => {
  saved = returnClanDocument("idle");
  saved.return_expiry_window_available = false;
  await act(async () => root.render(<Harness />));
  expect(button("Start reminders").disabled).toBe(true);
  expect(button("Send now").disabled).toBe(false);
  expect(host.textContent).toContain(
    "temporarily unavailable while WU Wizard is being updated",
  );
  await click("Start reminders");
  expect(posts()).toHaveLength(0);
});

it("uses a named fallback when the configured channel label is numeric", async () => {
  saved = returnClanDocument();
  saved.fields.find((field) => field.key === "destination")!.options = [
    { value: "123", label: "123" },
  ];
  await act(async () => root.render(<Harness />));
  await click("Send now");
  expect(confirmation()).toContain("Send to the return channel now?");
  expect(confirmation()).not.toContain("123");
});
it("shows a home clan without confirmation or a queued send", async () => {
  saved = returnClanDocument();
  saved.return_recipient_review_available = true;
  transport.mockImplementation(async (path) =>
    path.endsWith("/preview")
      ? {
          revision: saved.revision,
          clans: [
            {
              key: "FWA:#AAA",
              clan_name: "Lazy Dragons",
              destination: "123",
              away_count: 0,
              recipient_revision: "r",
              review_token: "t",
            },
          ],
        }
      : saved,
  );
  await act(async () => root.render(<Harness />));
  await click("Send now");
  expect(ask).not.toHaveBeenCalled();
  expect(posts().filter(([path]) => !path.endsWith("/preview"))).toHaveLength(
    0,
  );
  expect(host.textContent).toContain(
    "Lazy Dragons: nobody away. Nothing sent.",
  );
});

it.each(["idle", "scheduled"])(
  "retains the real %s controls after a failed send",
  async (mode) => {
    saved = returnClanDocument(mode);
    Object.assign(saved.return_status!, {
      last_result: "failed",
      last_error: "Channel",
      last_run_at: "2027-01-02T00:00:00Z",
      attention: true,
    });
    await act(async () => root.render(<Harness />));
    expect(
      button(mode === "idle" ? "Start reminders" : "Start now"),
    ).toBeTruthy();
    expect(
      host.querySelector(".return-clan-status strong")?.textContent,
    ).not.toBe("Needs attention");
    expect(host.querySelector(".return-last-failed")?.textContent).toContain(
      "Channel",
    );
  },
);
it("shows Window ended and Start while the list remains valid", async () => {
  saved = returnClanDocument("idle");
  saved.return_status = statuses.cases.find(
    (item) => item.id === "ended",
  )!.status;
  await act(async () => root.render(<Harness />));
  expect(host.querySelector(".return-clan-status strong")?.textContent).toBe(
    "Window ended",
  );
  expect(button("Start reminders")).toBeTruthy();
  expect(host.textContent).toContain("Stopped");
  expect(host.textContent).toContain("A new start runs until");
  expect(host.querySelector(".return-clan-frequency")).not.toBeNull();
});
