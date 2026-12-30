import { expect, it } from "vitest";
import {
  fieldError,
  textCodePointLength,
  textareaLimitError,
  type ManagementField,
} from "./serverManagement";
const field: ManagementField = {
  key: "body",
  label: "Application approved",
  type: "textarea",
  value: "saved",
  required: true,
  max_length: 1800,
};
it("counts Python code points including emoji and line breaks", () => {
  expect(textCodePointLength("😀\nA\r\n")).toBe(5);
  expect(textCodePointLength("e\u0301")).toBe(2);
  expect(textareaLimitError(field, "😀".repeat(1800))).toBeNull();
  expect(textareaLimitError(field, "😀".repeat(1800) + "\n")).toBe(
    "1 character over the limit of 1,800.",
  );
  expect(textareaLimitError(field, "x".repeat(1812))).toBe(
    "12 characters over the limit of 1,800.",
  );
  expect(textareaLimitError(field, "x".repeat(5000))).toBe(
    "3,200 characters over the limit of 1,800.",
  );
  expect(textareaLimitError(field, "shorter")).toBeNull();
});
it.each(["", " \n\r\t "])("requires nonblank decision text: %j", (value) => {
  expect(fieldError(field, value)).toBe("Application approved is required.");
  expect(fieldError({ ...field, required: false }, value)).toBeNull();
});
it.each(["Base instructions", "Upgrade notes"])(
  "counts the limited %s textarea without changing optional rules",
  (label) => {
    const townHall = { ...field, label, required: false, max_length: 10 };
    expect(fieldError(townHall, "")).toBeNull();
    expect(fieldError(townHall, " \n ")).toBeNull();
    expect(fieldError(townHall, "😀".repeat(10))).toBeNull();
    expect(fieldError(townHall, "😀".repeat(11))).toBe(
      "1 character over the limit of 10.",
    );
  },
);
it("does not change one-line length validation or valid optional text", () => {
  expect(
    fieldError({ ...field, type: "text", required: false }, "x".repeat(1801)),
  ).toBeNull();
  expect(
    fieldError({ ...field, required: false, max_length: undefined }, ""),
  ).toBeNull();
});
