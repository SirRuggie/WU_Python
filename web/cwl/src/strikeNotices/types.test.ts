import { expect, it } from "vitest";
import { noticeStatus } from "./types";

it("shows late skipped notices as an informational outcome", () => {
  expect(noticeStatus("skipped")).toBe("Skipped");
  expect(noticeStatus("uncertain")).toContain("Needs review");
});
