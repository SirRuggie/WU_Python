import { beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import {
  saveHostingSetup,
  RemovedHostingClan,
  HostingSetupFailure,
  HostingClanTypeConflict,
  HostingReminderSettingsConflict,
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
  expect(progress.addedHere).not.toBe(true);
});
it("a confirmed absent add permits a later explicit retry without posting immediately", async () => {
  progress.addAttempted = true;
  api.mockResolvedValue({ state: "found", name: clan.name });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("A clan was not added. Try again.");
  expect(progress.addAttempted).toBe(false);
  expect(api).toHaveBeenCalledTimes(1);
  expect(progress.clan).toBeNull();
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
  ).rejects.toThrow("Family clans could not be checked. Try again.");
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

it("503 then two explicit retries sends exactly two POSTs and retains settings", async () => {
  api
    .mockResolvedValueOnce({ state: "found", name: clan.name })
    .mockRejectedValueOnce(new ApiError("Clash unavailable", 503));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("could not be confirmed");
  expect(progress.addAttempted).toBe(true);
  api.mockResolvedValueOnce({ state: "found", name: clan.name });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("A clan was not added. Try again.");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(progress.addAttempted).toBe(false);
  const typed = { ...settings, minutes: [500, 70] };
  api
    .mockResolvedValueOnce({ state: "found", name: clan.name })
    .mockResolvedValueOnce({ clan: { ...clan, type: "CWL" } })
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings: typed });
  await saveHostingSetup(clan.tag, "CWL", typed, progress, vi.fn());
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(2);
  expect(progress.addedHere).toBe(true);
  expect(
    api.mock.calls.filter((call) => call[1] === "PUT").at(-1)?.[2],
  ).toEqual({
    settings: typed,
    revision: "reminder1",
  });
});

it("a failed reconciliation lookup stays unconfirmed without another POST", async () => {
  progress.addAttempted = true;
  api.mockRejectedValueOnce(new ApiError("Lookup unavailable", 503));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("could not be confirmed");
  expect(progress.addAttempted).toBe(true);
  expect(progress.clan).toBeNull();
  expect(api).toHaveBeenCalledTimes(1);
});

it("409 on the second explicit POST continues with the current Family clan", async () => {
  api
    .mockResolvedValueOnce({ state: "found", name: clan.name })
    .mockRejectedValueOnce(new ApiError("Lost response", 0));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toBeInstanceOf(HostingSetupFailure);
  api.mockResolvedValueOnce({ state: "found", name: clan.name });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("was not added");
  api
    .mockResolvedValueOnce({ state: "found", name: clan.name })
    .mockRejectedValueOnce(new ApiError("Already in Family clans", 409))
    .mockResolvedValueOnce({
      state: "existing",
      clan: { ...clan, type: "CWL" },
    })
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn());
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(2);
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  expect(progress.clan?.type).toBe("CWL");
  expect(progress.addedHere).not.toBe(true);
});

it.each([false, true])(
  "type failure attributes an add only when confirmed here (%s)",
  async (addedHere) => {
    progress.clan = clan;
    progress.addedHere = addedHere;
    api
      .mockResolvedValueOnce({ state: "existing", clan })
      .mockRejectedValueOnce(new ApiError("Type did not save", 503));
    await expect(
      saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
    ).rejects.toThrow(
      addedHere
        ? "Clan added. The type did not save. Try again."
        : /^The type did not save. Try again\.$/,
    );
    expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(0);
  },
);

it("a 409 add reconciliation that cannot read the clan does not repeat its POST", async () => {
  api
    .mockResolvedValueOnce({ state: "found", name: clan.name })
    .mockRejectedValueOnce(new ApiError("Already exists", 409))
    .mockRejectedValueOnce(new ApiError("Lookup unavailable", 503));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("could not be confirmed");
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
});

it("keeps a different type returned by the initial existing lookup without a PATCH", async () => {
  const existing = { ...clan, type: "Tactical", revision: "staff-2" };
  api.mockResolvedValueOnce({ state: "existing", clan: existing });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toMatchObject({
    message:
      "A clan is already in Family clans as Tactical. Its type stays Tactical.",
    clan: existing,
  });
  expect(progress.clan).toEqual(existing);
  expect(progress.addedHere).not.toBe(true);
  expect(api).toHaveBeenCalledTimes(1);
  api
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, existing.type, settings, progress, vi.fn());
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
});

it("does not replace a type another staff member set while this panel was open", async () => {
  progress.clan = clan;
  const current = { ...clan, type: "FWA", revision: "staff-3" };
  api.mockResolvedValueOnce({ state: "existing", clan: current });
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toBeInstanceOf(HostingClanTypeConflict);
  expect(progress.clan).toEqual(current);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});

it("a type changed by another staff member after this panel saved is also kept", async () => {
  progress.clan = { ...clan, type: "CWL" };
  progress.typeSaved = true;
  api.mockResolvedValueOnce({
    state: "existing",
    clan: { ...clan, type: "FWA" },
  });
  await expect(
    saveHostingSetup(clan.tag, "Tactical", settings, progress, vi.fn()),
  ).rejects.toBeInstanceOf(HostingClanTypeConflict);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(0);
});

it("can apply a new explicit type selection when the current type was saved by this panel", async () => {
  progress.clan = { ...clan, type: "CWL" };
  progress.typeSaved = true;
  api
    .mockResolvedValueOnce({ state: "existing", clan: progress.clan })
    .mockResolvedValueOnce({ ...clan, type: "FWA", revision: "saved-fwa" })
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, "FWA", settings, progress, vi.fn());
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
  expect(api.mock.calls.find((call) => call[1] === "PATCH")?.[2]).toEqual({
    revision: "family1",
    values: { type: "FWA" },
  });
});

it("an existing clan with the selected type proceeds without a type write", async () => {
  api
    .mockResolvedValueOnce({
      state: "existing",
      clan: { ...clan, type: "CWL" },
    })
    .mockResolvedValueOnce(reminder)
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn());
  expect(
    api.mock.calls.filter((call) => call[1] === "PATCH" || call[1] === "POST"),
  ).toHaveLength(0);
});

it("does not attribute an ambiguous add when an existing untyped clan then fails its type save", async () => {
  api
    .mockResolvedValueOnce({ state: "found", name: clan.name })
    .mockRejectedValueOnce(new ApiError("Lost add response", 0));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("could not be confirmed");
  api
    .mockResolvedValueOnce({ state: "existing", clan })
    .mockResolvedValueOnce({ state: "existing", clan })
    .mockRejectedValueOnce(new ApiError("Type failed", 503));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow(/^The type did not save. Try again\.$/);
  expect(progress.clan).toEqual(clan);
  expect(progress.addedHere).not.toBe(true);
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PATCH")).toHaveLength(1);
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(0);
});

it.each([true, false])(
  "does not replace discovered saved settings even without a channel (%s)",
  async (enabled) => {
    progress.clan = { ...clan, type: "CWL" };
    const persisted = {
      ...reminder,
      settings: { ...settings, enabled, channel_id: "", minutes: [300, 30] },
      health: {
        category: enabled ? "attention" : "off",
        label: "Saved",
        detail: "",
      },
    };
    api.mockResolvedValueOnce(persisted);
    await expect(
      saveHostingSetup(
        clan.tag,
        "CWL",
        settings,
        progress,
        vi.fn(),
        () => true,
        null,
      ),
    ).rejects.toBeInstanceOf(HostingReminderSettingsConflict);
    expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(0);
  },
);

it("an initial failed Family check makes no add claim or write", async () => {
  api.mockRejectedValueOnce(new ApiError("Unavailable", 503));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toThrow("Family clans could not be checked. Try again.");
  expect(api).toHaveBeenCalledTimes(1);
  expect(progress.addAttempted).toBe(false);
});

it("preserves the authenticated saved hidden audience while adding a missing Family type", async () => {
  progress.clan = clan;
  const existing = {
    ...reminder,
    settings: { ...settings, audience: "zero" as const },
    health: { category: "tracking", label: "Monitoring", detail: "" },
  };
  const typed = { ...settings, minutes: [300, 30] };
  api
    .mockResolvedValueOnce({ state: "existing", clan })
    .mockResolvedValueOnce({ ...clan, type: "CWL", revision: "typed" })
    .mockResolvedValueOnce(existing)
    .mockResolvedValueOnce({
      ...existing,
      settings: { ...typed, audience: "zero" },
    });
  await saveHostingSetup(
    clan.tag,
    "CWL",
    typed,
    progress,
    vi.fn(),
    () => true,
    existing.revision,
  );
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  expect(api.mock.calls.find((call) => call[1] === "PUT")?.[2]).toEqual({
    revision: existing.revision,
    settings: { ...typed, audience: "zero" },
  });
});

it("uses the approved remaining audience for genuinely new setup", async () => {
  progress.clan = { ...clan, type: "CWL" };
  api
    .mockResolvedValueOnce({
      ...reminder,
      health: {
        category: "not_configured",
        label: "Not configured",
        detail: "",
      },
    })
    .mockResolvedValueOnce({ ...reminder, settings });
  await saveHostingSetup(
    clan.tag,
    "CWL",
    { ...settings, audience: "zero" },
    progress,
    vi.fn(),
    () => true,
    reminder.revision,
  );
  expect(api.mock.calls.find((call) => call[1] === "PUT")?.[2]).toEqual({
    settings,
    revision: reminder.revision,
  });
});

it("a definite rejected add after a successful lookup is not a lookup failure", async () => {
  api
    .mockResolvedValueOnce({ state: "found", name: clan.name })
    .mockRejectedValueOnce(new ApiError("Invalid clan", 400));
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toMatchObject({
    step: "clan",
    message: "A clan was not added. Try again.",
    cause: expect.objectContaining({ status: 400 }),
  });
  expect(api.mock.calls.map((call) => call[1] || "GET")).toEqual([
    "GET",
    "POST",
  ]);
  expect(progress.addAttempted).toBe(false);
  expect(progress.clan).toBeNull();
});

it("explicit setup turns on the latest off schedule while preserving its settings", async () => {
  progress.clan = { ...clan, type: "CWL" };
  const existing = {
    ...reminder,
    revision: "latest-off",
    settings: {
      ...settings,
      enabled: false,
      audience: "zero" as const,
      minutes: [300, 30],
    },
    health: { category: "off", label: "Off", detail: "" },
  };
  api.mockResolvedValueOnce(existing).mockResolvedValueOnce({
    ...existing,
    settings: { ...existing.settings, enabled: true },
  });
  await saveHostingSetup(
    clan.tag,
    "CWL",
    existing.settings,
    progress,
    vi.fn(),
    () => true,
    existing.revision,
  );
  expect(api.mock.calls[1]).toEqual([
    expect.any(String),
    "PUT",
    {
      revision: existing.revision,
      settings: { ...existing.settings, enabled: true },
    },
  ]);
  expect(progress.reminderSave).toBe("written");
});

it("recognizes a saved setup PUT after a lost reply before checking its revision", async () => {
  progress.clan = { ...clan, type: "CWL" };
  const absent = {
    ...reminder,
    health: { category: "not_configured", label: "Not configured", detail: "" },
  };
  const persisted = {
    ...reminder,
    revision: "new-revision",
    settings,
    health: { category: "pending", label: "Awaiting check", detail: "" },
  };
  api
    .mockResolvedValueOnce(absent)
    .mockRejectedValueOnce(new ApiError("Lost reply", 0))
    .mockResolvedValueOnce(persisted);
  const save = () =>
    saveHostingSetup(
      clan.tag,
      "CWL",
      settings,
      progress,
      vi.fn(),
      () => true,
      null,
    );
  await expect(save()).rejects.toThrow("Reminders did not save");
  await expect(save()).resolves.toEqual(persisted);
  expect(api.mock.calls.filter((call) => call[1] === "PUT")).toHaveLength(1);
  expect(progress.reminderSave).toBe("recovered");
});

it("names the add step when a conflict lookup still finds an absent clan", async () => {
  const found = { state: "found", name: clan.name };
  api
    .mockResolvedValueOnce(found)
    .mockRejectedValueOnce(new ApiError("Conflict", 409))
    .mockResolvedValueOnce(found);
  await expect(
    saveHostingSetup(clan.tag, "CWL", settings, progress, vi.fn()),
  ).rejects.toMatchObject({
    step: "clan",
    message: "The clan add did not save. Try again.",
  });
  expect(api.mock.calls.filter((call) => call[1] === "POST")).toHaveLength(1);
  expect(progress.addAttempted).toBe(false);
});
