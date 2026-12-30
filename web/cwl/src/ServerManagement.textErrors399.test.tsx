// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ServerManagement from "./ServerManagement";
import { ApiError } from "./api";
import { historyRestoreCopy } from "./ChangeHistory";
import type { ManagementDocument } from "./serverManagement";
const transport = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  api: transport,
}));
vi.mock("./useCompactPreview", () => ({ default: () => true }));
vi.mock("./DiscordMessagePreview", async () => ({
  default: (await import("./DiscordPreview")).default,
}));
let host: HTMLDivElement,
  root: ReturnType<typeof createRoot>,
  current: ManagementDocument;
const labels = [
  "Application approved",
  "New account approved",
  "Application denied: opening line",
  "FWA reason",
  "Main reason",
  "New account denied: opening line",
];
function decision(kind: "approval" | "denial"): ManagementDocument {
  return {
    id: `decision--${kind}`,
    endpoint: `/manage/content/decision--${kind}`,
    label: kind === "approval" ? "Approval messages" : "Denial messages",
    description: "Changes apply to the next decision.",
    group: "Recruitment staff",
    revision: 1,
    allowed: true,
    preview_supported: true,
    preview: [{ type: "text", text: "Saved preview" }],
    fields: (kind === "approval" ? labels.slice(0, 2) : labels.slice(2)).map(
      (label, index) => ({
        key: `sections.field${index}.body`,
        label,
        type: "textarea",
        required: true,
        value: "Saved text",
        max_length: 1800,
        description: "Existing help.",
      }),
    ),
  };
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  });
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    callback(0);
    return 0;
  });
  vi.spyOn(HTMLElement.prototype, "scrollIntoView").mockImplementation(
    () => {},
  );
  current = decision("approval");
  transport.mockReset();
  transport.mockImplementation(async (path: string, method?: string) => {
    if (path === "/manage") return { sections: [current] };
    if (method === "PATCH") return { ...current, revision: 2 };
    return current;
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
function button(text: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) => node.textContent?.trim() === text,
  )!;
}
async function open(
  area: "applications-settings" | "fwa-settings" = "applications-settings",
) {
  await act(async () => root.render(<ServerManagement area={area} />));
  const entry = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) => node.textContent?.trim().startsWith(current.label),
  )!;
  await act(async () => entry.click());
}
async function edit(index: number, value: string) {
  const input = host.querySelectorAll<HTMLTextAreaElement>("textarea")[index];
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  return input;
}
async function save() {
  await act(async () => button("Save changes").click());
}
const writes = () =>
  transport.mock.calls.filter(([, method]) => method === "PATCH");
it.each([
  ["approval", ""],
  ["approval", " \n\n "],
  ["denial", ""],
  ["denial", " \n\n "],
] as const)(
  "required %s fields get one inline error for %j and clear on valid input",
  async (kind, blank) => {
    current = decision(kind);
    await open();
    for (let i = 0; i < current.fields.length; i++) {
      const input = await edit(i, blank);
      expect(input.hasAttribute("aria-invalid")).toBe(false);
      await save();
      expect(writes()).toHaveLength(0);
      expect(input.getAttribute("aria-invalid")).toBe("true");
      expect(document.activeElement).toBe(input);
      const described = input.getAttribute("aria-describedby")!.split(" ");
      expect(described).toHaveLength(2);
      expect(document.getElementById(described[0])?.textContent).toBe(
        "Existing help.",
      );
      expect(document.getElementById(described[1])?.textContent).toBe(
        `${current.fields[i].label} is required.`,
      );
      expect(host.querySelector(".load-error")).toBeNull();
      await edit(i, "Corrected text");
      expect(input.hasAttribute("aria-invalid")).toBe(false);
      expect(input.getAttribute("aria-describedby")).toBe(described[0]);
    }
  },
);
it("keeps long paste, focuses the first error from Preview, and resumes preview after shortening", async () => {
  await open();
  const first = await edit(0, "😀".repeat(1812));
  await edit(1, "");
  expect(first.hasAttribute("maxlength")).toBe(false);
  expect(first.value).toBe("😀".repeat(1812));
  expect(host.textContent).toContain("12 characters over the limit of 1,800.");
  expect(first.hasAttribute("aria-invalid")).toBe(false);
  const descriptions = first.getAttribute("aria-describedby")!.split(" ");
  expect(descriptions).toHaveLength(2);
  expect(document.getElementById(descriptions[0])?.textContent).toBe(
    "Existing help.",
  );
  expect(document.getElementById(descriptions[1])?.textContent).toBe(
    "12 characters over the limit of 1,800.",
  );
  expect(document.getElementById(descriptions[1])?.className).toBe(
    "manage-field-error",
  );
  await act(async () => button("Preview message").click());
  await act(async () => new Promise((resolve) => setTimeout(resolve, 80)));
  expect(
    host
      .querySelector(".manage-editor-layout")
      ?.classList.contains("manage-preview-save"),
  ).toBe(true);
  expect(host.textContent).toContain("Showing the last valid preview.");
  expect(
    transport.mock.calls.filter(([path]) => path.endsWith("/preview")),
  ).toHaveLength(0);
  await save();
  expect(
    host
      .querySelector(".manage-editor-layout")
      ?.classList.contains("mobile-edit"),
  ).toBe(true);
  expect(document.activeElement).toBe(first);
  expect(writes()).toHaveLength(0);
  expect(first.scrollIntoView).toHaveBeenCalledWith({ block: "center" });
  await edit(0, "😀".repeat(1800));
  await edit(1, "Recovered");
  await act(async () => button("Preview message").click());
  await act(async () => new Promise((resolve) => setTimeout(resolve, 750)));
  expect(
    transport.mock.calls.filter(([path]) => path.endsWith("/preview")),
  ).toHaveLength(1);
  await save();
  expect(writes()).toHaveLength(1);
});
it("preserves the typed draft through 409 and confirms before Try again discards it", async () => {
  await open();
  const input = await edit(0, "My unsaved words");
  transport.mockImplementation(async (_path: string, method?: string) => {
    if (method === "PATCH")
      throw new ApiError("Someone changed this message.", 409);
    return current;
  });
  await save();
  expect(input.value).toBe("My unsaved words");
  const retry = [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (node) => node.textContent?.includes("Try again"),
  )!;
  await act(async () => retry.click());
  expect(document.querySelector("dialog")?.textContent).toContain("Discard");
  expect(input.value).toBe("My unsaved words");
});
it("limits the new History wording to exactly the two decision items", () => {
  for (const kind of ["approval", "denial"])
    expect(
      historyRestoreCopy(`/api/cwl/manage/content/decision--${kind}`),
    ).toEqual({
      description: "Restoring applies to the next decision.",
      confirm:
        "Restore this saved text? It replaces the current text and applies to the next decision.",
    });
  for (const target of [
    "/manage/content/staff--main",
    "/manage/content/question--family_codes",
    "/manage/content/war--win",
    "/manage/town-halls/18",
    "/manage/text-commands/test",
    "/manage/content/decision--other",
  ])
    expect(historyRestoreCopy(target)).toEqual({
      description:
        "Saved edits from the dashboard and connected /manage editors appear here. Restoring does not publish a Discord post.",
      confirm:
        "Restore these saved settings? This replaces the current saved version. It does not send a Discord message.",
    });
});

it.each([
  ["question--family_codes", "applications-settings"],
  ["war--win", "fwa-settings"],
  ["staff--main", "applications-settings"],
] as const)(
  "preserves optional-empty saves and request shape for %s",
  async (id, area) => {
    current = {
      ...decision("approval"),
      id,
      endpoint: `/manage/content/${id}`,
      fields: [
        {
          key: "sections.0",
          label: "Message",
          type: "textarea",
          value: "Original optional words",
        },
      ],
    };
    await open(area);
    expect(
      host
        .querySelector(".manage-editor-layout")
        ?.classList.contains("manage-preview-save"),
    ).toBe(false);
    await edit(0, "");
    await save();
    expect(writes()).toHaveLength(1);
    expect(writes()[0]).toEqual([
      `/manage/content/${id}`,
      "PATCH",
      {
        revision: 1,
        values: { "sections.0": "" },
        request_id: expect.any(String),
      },
    ]);
  },
);
it.each(["Base instructions", "Upgrade notes"])(
  "Town Hall %s accepts full paste and refuses over-limit save",
  async (label) => {
    current = {
      ...decision("approval"),
      id: "town_halls",
      endpoint: "/manage/town-halls/18",
      level: 18,
      base_management: true,
      partial_save: true,
      preview_supported: false,
      base_originals: {
        "bases.merged.instructions": { exists: true, value: "Original" },
      },
      fields: [
        {
          key: "bases.merged.instructions",
          label,
          type: "textarea",
          group: "Base",
          value: "Original",
          max_length: 4000,
        },
      ],
    };
    await open("fwa-settings");
    const input = await edit(0, "😀".repeat(4001));
    expect(input.value).toBe("😀".repeat(4001));
    expect(input.hasAttribute("maxlength")).toBe(false);
    await save();
    expect(writes()).toHaveLength(0);
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(host.textContent).toContain("1 character over the limit of 4,000.");
    await edit(0, "");
    await save();
    expect(writes()).toHaveLength(1);
    expect(writes()[0][2]).toEqual({
      revision: 1,
      role_revision: undefined,
      values: { "bases.merged.instructions": "" },
      originals: {
        "bases.merged.instructions": { exists: true, value: "Original" },
      },
      request_id: expect.any(String),
    });
  },
);

it.each([
  ["approval", ""],
  ["approval", " \n "],
  ["denial", ""],
  ["denial", " \n "],
] as const)(
  "locally validates empty %s preview without a server error (%j)",
  async (kind, blank) => {
    current = decision(kind);
    await open();
    for (let index = 0; index < current.fields.length; index++) {
      const input = await edit(index, blank);
      await act(async () => button("Preview message").click());
      expect(host.textContent).toContain(
        `Showing the last valid preview. ${current.fields[index].label} is required.`,
      );
      expect(input.hasAttribute("aria-invalid")).toBe(false);
      expect(input.value).toBe(blank);
      await act(async () => button("Edit message").click());
      await edit(index, "Recovered text");
    }
    await act(async () => new Promise((resolve) => setTimeout(resolve, 750)));
    expect(
      transport.mock.calls.filter(([path]) => path.endsWith("/preview")),
    ).toHaveLength(0);
    expect(writes()).toHaveLength(0);
  },
);
