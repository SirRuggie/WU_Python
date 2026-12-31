// @vitest-environment happy-dom
vi.mock("./townHallRegistry", async () => {
  const { townHallRegistryTestFixture } = await import(
    "./townHallRegistryTestFixture"
  );
  return townHallRegistryTestFixture();
});
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { api } from "./api";
import StaffTagSignup from "./StaffTagSignup";

vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  api: vi.fn(),
}));
vi.mock("./useUnsavedWork", () => ({ default: () => {} }));
vi.mock("./MemberPicker", () => ({ default: () => null }));
vi.mock("./rosterUi/Menu", () => ({
  default: ({
    value,
    onValueChange,
  }: {
    value: string;
    onValueChange: (value: string) => void;
  }) => (
    <select
      aria-label="CWL type"
      value={value}
      onChange={(event) => onValueChange(event.target.value)}
    >
      <option value="">Select</option>
      <option value="main">Main CWL</option>
    </select>
  ),
}));

it("marks only lookup Checking, preserves disabled duplicate guards and leaves saving Find player unmarked", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let finishLookup!: (value: unknown) => void;
  let finishSave!: (value: unknown) => void;
  vi.mocked(api).mockImplementation((_path, method) =>
    method === "POST"
      ? new Promise((resolve) => {
          finishSave = resolve;
        })
      : new Promise((resolve) => {
          finishLookup = resolve;
        }),
  );
  const onSaved = vi.fn().mockResolvedValue(undefined);
  try {
    await act(async () =>
      root.render(
        <StaffTagSignup
          seasonId="1"
          onSaved={onSaved}
          onDirty={vi.fn()}
          onBusy={vi.fn()}
        />,
      ),
    );
    const find = host.querySelector<HTMLButtonElement>(
      ".staff-tag-lookup button",
    )!;
    expect(find.textContent).toBe("Find player");
    expect(find.disabled).toBe(true);
    expect(find.hasAttribute("aria-busy")).toBe(false);
    const input = host.querySelector<HTMLInputElement>("input")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, "#PYY");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(find.disabled).toBe(false);
    find.focus();
    expect(document.activeElement).toBe(find);
    await act(async () => find.click());
    expect(find.textContent).toBe("Checking…");
    expect(find.getAttribute("aria-busy")).toBe("true");
    expect(find.disabled).toBe(true);
    await act(async () => {
      find.click();
      find.click();
    });
    expect(api).toHaveBeenCalledTimes(1);
    await act(async () =>
      finishLookup({
        account: { tag: "#PYY", name: "Fixture", town_hall: 16 },
        linked_user_id: null,
        signed_up_pool: null,
      }),
    );
    expect(find.textContent).toBe("Find player");
    expect(find.hasAttribute("aria-busy")).toBe(false);
    const select = host.querySelector<HTMLSelectElement>(
      'select[aria-label="CWL type"]',
    )!;
    await act(async () => {
      select.value = "main";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    const save = [...host.querySelectorAll("button")].find(
      (button) => button.textContent === "Add signup",
    )!;
    await act(async () => save.click());
    expect(save.textContent).toBe("Saving…");
    expect(save.classList.contains("is-primary")).toBe(true);
    expect(save.hasAttribute("aria-busy")).toBe(false);
    expect(find.disabled).toBe(true);
    expect(find.textContent).toBe("Find player");
    expect(find.hasAttribute("aria-busy")).toBe(false);
    await act(async () => {
      find.click();
      save.click();
    });
    expect(api).toHaveBeenCalledTimes(2);
    await act(async () => finishSave({}));
    expect(onSaved).toHaveBeenCalledTimes(1);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

it.each([null, "reload", 400, 401, 403, 404, 409, 500, 0])(
  "403 Add signup preserves one saving status through reload, ending on outcome %s",
  async (status) => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    let accept!: (value: unknown) => void;
    let reject!: (error: unknown) => void;
    let reload!: () => void;
    let rejectReload!: (error: unknown) => void;
    vi.mocked(api).mockReset();
    vi.mocked(api).mockImplementation((_path, method) =>
      method === "POST"
        ? new Promise((yes, no) => {
            accept = yes;
            reject = no;
          })
        : Promise.resolve({
            account: { tag: "#PYY", name: "Fixture", town_hall: 16 },
            linked_user_id: null,
            signed_up_pool: null,
          }),
    );
    const saved = vi.fn(
      () =>
        new Promise<void>((resolve, reject) => {
          reload = resolve;
          rejectReload = reject;
        }),
    );
    try {
      await act(async () =>
        root.render(
          <StaffTagSignup
            seasonId="1"
            savingFeedback
            onSaved={saved}
            onDirty={vi.fn()}
            onBusy={vi.fn()}
          />,
        ),
      );
      const input = host.querySelector<HTMLInputElement>("input")!;
      await act(async () => {
        Object.getOwnPropertyDescriptor(
          HTMLInputElement.prototype,
          "value",
        )!.set!.call(input, "#PYY");
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      await act(async () =>
        host
          .querySelector<HTMLButtonElement>(".staff-tag-lookup button")!
          .click(),
      );
      const select = host.querySelector<HTMLSelectElement>(
        'select[aria-label="CWL type"]',
      )!;
      await act(async () => {
        select.value = "main";
        select.dispatchEvent(new Event("change", { bubbles: true }));
      });
      const button = [
        ...host.querySelectorAll<HTMLButtonElement>("button"),
      ].find((row) => row.textContent === "Add signup")!;
      await act(async () => {
        button.click();
        button.click();
      });
      expect(
        host.querySelectorAll('[data-roster-save-announcement][role="status"]'),
      ).toHaveLength(1);
      expect(
        host
          .querySelector("[data-roster-save-announcement]")
          ?.closest('[aria-busy="true"]'),
      ).toBeNull();
      expect(
        vi.mocked(api).mock.calls.filter(([, method]) => method === "POST"),
      ).toHaveLength(1);
      if (status === null || status === "reload") {
        await act(async () => accept({}));
        expect(host.textContent).toContain("Saving…");
        expect(host.textContent).not.toContain("Signup added.");
        await act(async () =>
          status === "reload"
            ? rejectReload(new TypeError("Reload failed"))
            : reload(),
        );
        expect(host.textContent).toContain("Signup added.");
        if (status === "reload") {
          expect(host.textContent).toContain(
            "Signup saved. Refresh the page to update the roster.",
          );
          expect(
            [...host.querySelectorAll("button")].some(
              (row) => row.textContent === "Add signup",
            ),
          ).toBe(false);
        }
      } else {
        const { ApiError } = await import("./api");
        await act(async () =>
          reject(
            typeof status === "number" && status !== 0
              ? new ApiError("Original signup failure", status)
              : new TypeError("Original signup failure"),
          ),
        );
        expect(host.textContent).toContain("Original signup failure");
        expect(saved).not.toHaveBeenCalled();
      }
      expect(host.querySelector(".roster-saving-status")).toBeNull();
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  },
);
