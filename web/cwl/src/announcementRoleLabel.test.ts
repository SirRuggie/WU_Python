import { expect, it } from "vitest";
import { announcementRoleLabel } from "./announcementRoleLabel";

const id = "123456789012345678";

it("marks an unread role as checking while its lookup is loading", () => {
  expect(
    announcementRoleLabel(id, { items: [], loading: true, error: "" }),
  ).toBe("Checking role…");
});

it("keeps a failed role read distinct from a deleted role", () => {
  expect(
    announcementRoleLabel(id, {
      items: [],
      loading: false,
      error: "Could not load roles.",
    }),
  ).toBe("Role name unavailable");
});

it("identifies a missing role after a successful lookup", () => {
  expect(
    announcementRoleLabel(id, {
      items: [{ id: "234567890123456789", name: "Other role" }],
      loading: false,
      error: "",
    }),
  ).toBe("Deleted role");
});

it.each([
  { loading: false, error: "" },
  { loading: true, error: "" },
  { loading: false, error: "Could not refresh roles." },
])("preserves a known role name through lookup state %s", (status) => {
  expect(
    announcementRoleLabel(id, {
      items: [{ id, name: "Main players" }],
      ...status,
    }),
  ).toBe("Main players");
});
