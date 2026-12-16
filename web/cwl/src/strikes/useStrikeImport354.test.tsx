// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import useStrikeImport from "./useStrikeImport";
import { importStorageKey, savedImport } from "./format";
import type { ImportDraft, ImportPreview } from "./types";

const transport = vi.hoisted(() => vi.fn());
const waitForJob = vi.hoisted(() => vi.fn());
vi.mock("../api", () => ({
  api: (...args: unknown[]) => transport(...args),
  ApiError: class extends Error {
    status = 500;
  },
}));
vi.mock("../strikeImportJobs", () => ({
  isStrikeImportJob: (value: { job_id?: string }) => !!value.job_id,
  StrikeImportFailed: class extends Error {},
  waitForStrikeImport: (...args: unknown[]) => waitForJob(...args),
}));
const preview: ImportPreview = {
  preview_id: "preview-354",
  wars_scanned: 0,
  complete_wars: 0,
  incomplete_wars: 0,
  entries: [],
  coverage: [],
  wars: [],
};
let host: HTMLDivElement;
let root: Root;
let flow: ReturnType<typeof useStrikeImport>;
const notice = vi.fn();
const mutation = { current: false };
function Fixture({ initial = savedImport("354") }: { initial?: ImportDraft }) {
  flow = useStrikeImport({
    userId: "354",
    initial,
    mutation,
    setBusy: () => {},
    setError: () => {},
    setNotice: notice,
    refreshHistory: async () => {},
  });
  return (
    <span>
      {flow.days}/{flow.previewDays ?? "none"}
    </span>
  );
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  sessionStorage.clear();
  transport.mockReset();
  waitForJob.mockReset();
  notice.mockReset();
  mutation.current = false;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});
const render = async (initial?: ImportDraft) => {
  await act(async () => root.render(<Fixture initial={initial} />));
};
it("checks seven days by default without a duplicate preview notice", async () => {
  transport.mockResolvedValue(preview);
  await render();
  expect(flow.days).toBe(7);
  await act(async () => flow.startImportPreview());
  expect(transport).toHaveBeenCalledWith("/strikes/import/preview", "POST", {
    days: 7,
  });
  expect(flow.previewDays).toBe(7);
  expect(notice).not.toHaveBeenCalledWith("Preview ready.");
  expect(flow.selectedWars).toEqual([]);
});
it.each([3, 7, 14, 30, 60])(
  "sends the chosen %s-day range and keeps it with the saved preview",
  async (days) => {
    transport.mockResolvedValue(preview);
    await render();
    await act(async () => flow.setDays(days));
    await act(async () => flow.startImportPreview());
    expect(transport).toHaveBeenLastCalledWith(
      "/strikes/import/preview",
      "POST",
      { days },
    );
    await act(async () => flow.setDays(days === 3 ? 60 : 3));
    expect(flow.previewDays).toBe(days);
    const saved = savedImport("354");
    expect(saved.previewDays).toBe(days);
    await act(async () => root.unmount());
    root = createRoot(host);
    await render(saved);
    expect(flow.previewDays).toBe(days);
    expect(flow.selectedWars).toEqual([]);
  },
);
it("resumes a job with its requested range and never restores war selection", async () => {
  waitForJob.mockResolvedValue(preview);
  await render({
    job: { job_id: "resume-354", phase: "preview", days: 14 },
    preview: null,
    excluded: [],
    days: 3,
  });
  expect(flow.days).toBe(3);
  expect(flow.previewDays).toBe(14);
  expect(flow.selectedWars).toEqual([]);
  expect(transport).not.toHaveBeenCalled();
});
it("labels legacy saved previews and preview jobs with the historical sixty-day range", async () => {
  sessionStorage.setItem(
    importStorageKey("354"),
    JSON.stringify({
      preview,
      excluded: [],
      selectedWars: ["never-restore"],
      job: { job_id: "old-preview", phase: "preview" },
    }),
  );
  const saved = savedImport("354");
  expect(saved.days).toBe(7);
  expect(saved.previewDays).toBe(60);
  expect(saved.job?.days).toBe(60);
  waitForJob.mockResolvedValue(preview);
  await render(saved);
  expect(flow.previewDays).toBe(60);
  expect(flow.selectedWars).toEqual([]);
});
it("ignores invalid range values and blocks a second request while the first is active", async () => {
  let resolve!: (value: ImportPreview) => void;
  transport.mockImplementation(
    () =>
      new Promise<ImportPreview>((done) => {
        resolve = done;
      }),
  );
  await render();
  await act(async () => flow.setDays(90));
  expect(flow.days).toBe(7);
  let pending!: Promise<void>;
  await act(async () => {
    pending = flow.startImportPreview();
  });
  await act(async () => {
    flow.setDays(30);
    void flow.startImportPreview();
  });
  expect(flow.days).toBe(7);
  expect(transport).toHaveBeenCalledTimes(1);
  await act(async () => {
    resolve(preview);
    await pending;
  });
  expect(flow.previewDays).toBe(7);
});
it("keeps the original apply body and requires a current explicit selection", async () => {
  transport.mockResolvedValue({ applied: 1, strikes: 1, skipped: 0 });
  await render({
    job: null,
    preview,
    excluded: ["hidden-record"],
    previewDays: 14,
  });
  await act(async () => flow.startImportApply());
  expect(transport).not.toHaveBeenCalled();
  await act(async () => flow.setSelectedWars(["chosen-war"]));
  await act(async () => flow.startImportApply());
  expect(transport).toHaveBeenCalledWith("/strikes/import/apply", "POST", {
    preview_id: "preview-354",
    war_keys: ["chosen-war"],
    excluded_keys: ["hidden-record"],
  });
});
