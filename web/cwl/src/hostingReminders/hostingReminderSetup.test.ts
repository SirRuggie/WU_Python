import { beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import {
  saveHostingSetup,
  RemovedHostingClan,
  HostingSetupFailure,
  type SetupProgress,
} from "./hostingReminderSetup";
const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", async (original) => ({ ...(await original<object>()), api }));
const clan = { tag: "#P2Y", name: "A clan", type: "", revision: "family1" };
const settings = {
  enabled: true,
  channel_id: "123456789012345678",
  war_started: true,
  minutes: [720, 480, 60],
  audience: "remaining" as const,
};
const reminder = {
  settings: { ...settings, enabled: false },
  revision: "reminder1",
  history: [],
};
let progress: SetupProgress;
beforeEach(() => {
  api.mockReset();
  progress = { clan: null, addAttempted: false, typeSaved: false };
});
it("saves add, selected type, then full reminders using reply revisions", async () => {
  api
    .mockResolvedValueOnce({ state: "found" })
    .mockResolvedValueOnce({ clan })
    .mockResolvedValueOnce({ state: "existing", clan })
    .mockResolvedValueOnce({ ...clan, type: "CWL", revision: "family2" })
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn());
  expect(api.mock.calls.map((c) => c[1] || "GET")).toEqual([
    "GET",
    "POST",
    "GET",
    "PATCH",
    "GET",
    "PUT",
  ]);
  expect(api.mock.calls[3][2]).toEqual({
    revision: "family1",
    values: { type: "CWL" },
  });
  expect(api.mock.calls[5][2]).toEqual({ settings, revision: "reminder1" });
});
it("stops removed clans without a write", async () => {
  api.mockResolvedValue({ state: "removed" });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toBeInstanceOf(RemovedHostingClan);
  expect(api).toHaveBeenCalledTimes(1);
});
it("reconciles a lost add response without repeating POST", async () => {
  api
    .mockResolvedValueOnce({ state: "found" })
    .mockRejectedValueOnce(new ApiError("lost", 0));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toBeInstanceOf(HostingSetupFailure);
  api
    .mockResolvedValueOnce({
      state: "existing",
      clan: { ...clan, type: "CWL" },
    })
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn());
  expect(api.mock.calls.filter((c) => c[1] === "POST")).toHaveLength(1);
});
it("an unresolved absent add stays fail closed", async () => {
  progress.addAttempted = true;
  api.mockResolvedValue({ state: "found" });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("could not be confirmed");
  expect(api).toHaveBeenCalledTimes(1);
});
it("type failure retry reads latest type and sends only missing reminder step", async () => {
  progress.clan = clan;
  api
    .mockResolvedValueOnce({ state: "existing", clan })
    .mockRejectedValueOnce(new ApiError("conflict", 409));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("type did not save");
  api
    .mockResolvedValueOnce({
      state: "existing",
      clan: { ...clan, type: "CWL", revision: "new" },
    })
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn());
  expect(api.mock.calls.filter((c) => c[1] === "PATCH")).toHaveLength(1);
  expect(api.mock.calls.filter((c) => c[1] === "POST")).toHaveLength(0);
});
it("lost reminder save is reconciled with no second PUT", async () => {
  progress.clan = { ...clan, type: "CWL" };
  api
    .mockResolvedValueOnce(reminder)
    .mockRejectedValueOnce(new ApiError("lost", 0));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("Reminders did not save");
  api.mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn());
  expect(api.mock.calls.filter((c) => c[1] === "PUT")).toHaveLength(1);
});
it("revoked permission between steps suppresses later writes", async () => {
  let current = true;
  api.mockImplementationOnce(async () => {
    current = false;
    return { state: "found" };
  });
  expect(
    await saveHostingSetup(
      clan.tag,
      "CWL",
      settings,
      progress,
      vi.fn(),
      () => current,
    ),
  ).toBeNull();
  expect(api).toHaveBeenCalledTimes(1);
});

it("does not add a clan after an incomplete lookup reply", async () => {
  api.mockResolvedValue({ state: "existing" });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("could not be confirmed");
  expect(api).toHaveBeenCalledTimes(1);
});

it("a reminder conflict retries only settings with the fresh revision", async () => {
  progress.clan = { ...clan, type: "CWL" };
  api
    .mockResolvedValueOnce(reminder)
    .mockRejectedValueOnce(new ApiError("conflict", 409));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("Reminders did not save");
  api
    .mockResolvedValueOnce({ ...reminder, revision: "fresh" })
    .mockResolvedValueOnce({ ...reminder, settings, revision: "saved" });
  await saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn());
  expect(api.mock.calls.map((call) => call[1] || "GET")).toEqual([
    "GET",
    "PUT",
    "GET",
    "PUT",
  ]);
  expect(api.mock.calls[3][2]).toEqual({ settings, revision: "fresh" });
});
