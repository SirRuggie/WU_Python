// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import ClanFields from "./ClanFields";
import {
  clickOption,
  openPicker,
  optionTexts,
  pickerByLabel,
} from "../searchPickerTestUtils";
const leaderId = "123456789012345678";
const clan = {
  tag: "#AAA",
  revision: "one",
  name: "Test clan",
  type: "CWL",
  logo: "",
  leader_id: leaderId,
  leader_role_id: "",
  role_id: "",
};
it("shows leader name and avatar, with IDs only on hover, and shares ordered role search", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host),
    change = vi.fn();
  const props = {
    section: "Roles",
    draft: clan,
    saved: clan,
    disabled: false,
    dirty: false,
    data: { types: [], town_halls: [] },
    channels: [],
    roles: [
      { id: "9", name: "Bot integration", managed: true },
      { id: "3", name: "Captain", color: 0xff0000 },
      { id: "1", name: "Admiral" },
    ],
    memberQuery: "",
    setMemberQuery: vi.fn(),
    members: [
      {
        id: leaderId,
        name: "Captain Jane",
        avatar_url: "https://cdn.discordapp.com/embed/avatars/1.png",
      },
    ],
    memberError: "",
    change,
    action: vi.fn(),
    upload: vi.fn(),
  };
  try {
    await act(async () => root.render(<ClanFields {...props} />));
    expect(host.textContent).toContain("Captain Jane");
    expect(host.textContent).not.toContain(leaderId);
    expect(
      host
        .querySelector(".roster-discord-identity")!
        .getAttribute("aria-label"),
    ).toBe("Linked Discord member");
    expect(host.querySelector(".roster-discord-identity img")).not.toBeNull();
    const picker = pickerByLabel(host, "Find leader role");
    await openPicker(picker);
    expect(optionTexts(picker)).toEqual(["Captain", "Admiral"]);
    await clickOption(picker, "Captain");
    expect(change).toHaveBeenCalledWith("leader_role_id", "3");
    await act(async () => root.render(<ClanFields {...props} members={[]} />));
    expect(host.textContent).toContain("Current leader unavailable");
    expect(host.textContent).not.toContain(leaderId);
  } finally {
    act(() => root.unmount());
    host.remove();
  }
});

it("shows an unknown saved minimum Town Hall unchanged alongside registry choices", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const change = vi.fn();
  const current = { ...clan, th_requirements: "99", profile: "" };
  try {
    await act(async () =>
      root.render(
        <ClanFields
          section="Details"
          draft={current}
          saved={current}
          disabled={false}
          dirty={false}
          data={{ types: ["CWL"], town_halls: ["19", "18", "1"] }}
          channels={[]}
          roles={[]}
          memberQuery=""
          setMemberQuery={vi.fn()}
          members={[]}
          memberError=""
          change={change}
          action={vi.fn()}
          upload={vi.fn()}
        />,
      ),
    );
    const select = [...host.querySelectorAll<HTMLSelectElement>("select")].find(
      (node) => node.parentElement?.textContent?.includes("Minimum Town Hall"),
    )!;
    expect(select.value).toBe("99");
    expect(select.selectedOptions[0].textContent).toBe("TH 99");
    expect([...select.options].map((option) => option.value)).toEqual([
      "",
      "99",
      "19",
      "18",
      "1",
    ]);
    expect(change).not.toHaveBeenCalled();
    await act(async () => {
      select.value = "19";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(change).toHaveBeenCalledWith("th_requirements", "19");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

it("keeps the clan name read-only while details retain native selects", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const change = vi.fn();
  try {
    await act(async () =>
      root.render(
        <ClanFields
          section="Details"
          draft={{ ...clan, profile: "", th_requirements: "" }}
          saved={clan}
          disabled={false}
          dirty={false}
          data={{ types: ["FWA", "Awaiting"], town_halls: ["18"] }}
          channels={[]}
          roles={[]}
          memberQuery=""
          setMemberQuery={vi.fn()}
          members={[]}
          memberError=""
          change={change}
          action={vi.fn()}
          upload={vi.fn()}
        />,
      ),
    );
    expect(
      [...host.querySelectorAll("label")].some((label) =>
        label.textContent?.startsWith("Clan name"),
      ),
    ).toBe(false);
    expect(host.querySelectorAll("select")).toHaveLength(2);
    expect(change).not.toHaveBeenCalled();
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

it("uses named artwork buttons and shows a selected file without uploading on cancel", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const upload = vi.fn().mockResolvedValue(undefined);
  const props = {
    section: "Artwork",
    draft: { ...clan, banner: "", emoji: "" },
    saved: clan,
    disabled: false,
    dirty: false,
    data: { types: [], town_halls: [] },
    channels: [],
    roles: [],
    memberQuery: "",
    setMemberQuery: vi.fn(),
    members: [],
    memberError: "",
    change: vi.fn(),
    action: vi.fn(),
    upload,
  };
  try {
    await act(async () => root.render(<ClanFields {...props} />));
    for (const slot of ["logo", "banner"]) {
      const input = host.querySelector<HTMLInputElement>(
        `input[aria-label="Choose ${slot} file"]`,
      )!;
      expect(input.hidden).toBe(true);
      const trigger = [...host.querySelectorAll("button")].find(
        (button) => button.textContent === `Upload ${slot}`,
      )!;
      expect(trigger.classList.contains("roster-ui-button")).toBe(true);
      expect(trigger.getAttribute("aria-describedby")).toBeTruthy();
      const helper = host.querySelector(
        `[id="${trigger.getAttribute("aria-describedby")}"]`,
      )!;
      expect(helper.textContent).toBe("PNG, JPG, GIF or WEBP · up to 10 MB");
      expect(
        helper.parentElement?.classList.contains("clan-artwork-file-upload"),
      ).toBe(true);
      const fromLink = [...host.querySelectorAll("button")].find(
        (button) => button.textContent === `Upload ${slot} from link`,
      )!;
      expect(fromLink).toBeTruthy();
      expect(fromLink.disabled).toBe(true);
      const click = vi.spyOn(input, "click");
      await act(async () => trigger.click());
      expect(click).toHaveBeenCalledOnce();
      await act(async () =>
        input.dispatchEvent(new Event("change", { bubbles: true })),
      );
      expect(upload).not.toHaveBeenCalled();
    }
    const logo = host.querySelector<HTMLInputElement>(
      'input[aria-label="Choose logo file"]',
    )!;
    const file = new File(["fixture image"], "team-logo.png", {
      type: "image/png",
    });
    Object.defineProperty(logo, "files", { configurable: true, value: [file] });
    await act(async () =>
      logo.dispatchEvent(new Event("change", { bubbles: true })),
    );
    expect(upload).toHaveBeenCalledOnce();
    expect(upload).toHaveBeenCalledWith("logo", file);
    expect(host.querySelector('[role="status"]')?.textContent).toBe(
      "team-logo.png",
    );
    await act(async () =>
      root.render(
        <ClanFields {...props} draft={{ ...props.draft, tag: "#BBB" }} />,
      ),
    );
    expect(host.querySelector('[role="status"]')).toBeNull();
    await act(async () =>
      root.render(
        <ClanFields
          {...props}
          draft={{ ...props.draft, logo: "https://example.com/logo.png" }}
        />,
      ),
    );
    const link = [...host.querySelectorAll("button")].find(
      (button) => button.textContent === "Upload logo from link",
    )!;
    expect(link.disabled).toBe(false);
    upload.mockClear();
    await act(async () => link.click());
    expect(upload).toHaveBeenCalledOnce();
    expect(upload).toHaveBeenCalledWith("logo");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
