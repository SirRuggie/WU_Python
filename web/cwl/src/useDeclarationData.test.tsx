// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { summarizeArrivalReadiness } from "./arrivalReadiness";
import useDeclarationData from "./useDeclarationData";
let root: ReturnType<typeof createRoot>,
  host: HTMLDivElement,
  value: ReturnType<typeof useDeclarationData>;
const now = Date.parse("2026-10-28T12:00:00Z");
function Probe({ season = "1" }: { season?: string }) {
  value = useDeclarationData(season);
  return null;
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(now);
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    value: "visible",
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async (url: string) =>
        new Response(
          JSON.stringify(
            url.includes("arrival-check")
              ? {
                  source: "draft",
                  version: null,
                  accounts: [
                    {
                      tag: "#P",
                      current_clan_tag: "#A",
                      current_clan_name: "Amber",
                      current_clan_checked_at: new Date(now).toISOString(),
                    },
                  ],
                }
              : { accounts: [], clans: [], published: null },
          ),
        ),
    ),
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
it("reads published only, retains last records on failure, and never forces except Refresh", async () => {
  await act(async () => root.render(<Probe />));
  expect(
    vi
      .mocked(fetch)
      .mock.calls.every((c) => !String(c[0]).includes("refresh=1")),
  ).toBe(true);
  expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain(
    "source=published",
  );
  await act(async () => vi.advanceTimersByTimeAsync(299999));
  expect(fetch).toHaveBeenCalledTimes(3);
  await act(async () => vi.advanceTimersByTimeAsync(1));
  expect(fetch).toHaveBeenCalledTimes(6);
  vi.mocked(fetch).mockResolvedValue(new Response("{}", { status: 400 }));
  await act(async () => value.refresh());
  expect(value.error).toBe("Could not update · showing last results");
  expect(value.records["#P"].current_clan_name).toBe("Amber");
  expect(
    vi.mocked(fetch).mock.calls.some((c) => String(c[0]).includes("refresh=1")),
  ).toBe(true);
  expect(
    vi
      .mocked(fetch)
      .mock.calls.every((c) => !c[1]?.method || c[1]?.method === "GET"),
  ).toBe(true);
});

function arrivalReads() {
  return vi
    .mocked(fetch)
    .mock.calls.filter((c) => String(c[0]).includes("arrival-check"));
}
function pendingLocations() {
  let updating = true;
  let timestamp: string | undefined;
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (!String(url).includes("arrival-check")) return original(url, options);
    return new Response(
      JSON.stringify({
        source: "draft",
        version: null,
        updating,
        accounts: [
          {
            tag: "#P",
            assigned_clan_tag: "#A",
            current_clan_tag: "#A",
            current_clan_name: "Amber",
            current_clan_checked_at: timestamp,
          },
        ],
      }),
    );
  });
  return {
    finish() {
      updating = false;
      timestamp = new Date(Date.now()).toISOString();
    },
    stale() {
      updating = true;
      timestamp = new Date(now - 600_000).toISOString();
    },
  };
}
it("follows an updating first load until actual locations arrive, with result-based Last checked", async () => {
  const pending = pendingLocations();
  await act(async () => root.render(<Probe />));
  expect(value.checkedAt).toBeUndefined();
  expect(value.records).toEqual({});
  pending.finish();
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(arrivalReads()).toHaveLength(2);
  expect(value.records["#P"].current_clan_name).toBe("Amber");
  expect(value.checkedAt).toBe(now);
  await act(async () => vi.advanceTimersByTimeAsync(6000));
  expect(arrivalReads()).toHaveLength(2);
});
function readiness() {
  return summarizeArrivalReadiness(
    Array.from({ length: 15 }, (_, i) => ({
      ...value.records["#P"],
      tag: String(i),
      assigned_clan_tag: "#A",
    })),
    { now: Date.now(), capacity: 15 },
  );
}
it("Refresh follows stale results until readiness becomes fresh", async () => {
  const pending = pendingLocations();
  pending.finish();
  await act(async () => root.render(<Probe />));
  await act(async () => vi.advanceTimersByTimeAsync(600_000));
  pending.stale();
  expect(readiness().refreshToConfirm).toBe(true);
  await act(async () => value.refresh());
  expect(value.checkedAt).toBe(now);
  pending.finish();
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(value.checkedAt).toBe(now + 600_000);
  expect(readiness().ready).toBe(true);
  expect(readiness().refreshToConfirm).toBe(false);
  expect(
    arrivalReads().filter((c) => String(c[0]).includes("refresh=1")),
  ).toHaveLength(1);
});
it("caps follow-ups at 60 seconds and never starts them from the five-minute check", async () => {
  pendingLocations();
  await act(async () => root.render(<Probe />));
  await act(async () => vi.advanceTimersByTimeAsync(60_000));
  const count = arrivalReads().length;
  expect(count).toBe(30);
  await act(async () => vi.advanceTimersByTimeAsync(298_000));
  expect(arrivalReads()).toHaveLength(count + 1);
  await act(async () => vi.advanceTimersByTimeAsync(10_000));
  expect(arrivalReads()).toHaveLength(count + 1);
});
it("pauses the follow-up window while hidden and aborts on unmount", async () => {
  pendingLocations();
  await act(async () => root.render(<Probe />));
  await act(async () => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      value: "hidden",
    });
    document.dispatchEvent(new Event("visibilitychange"));
    await vi.advanceTimersByTimeAsync(10_000);
  });
  expect(arrivalReads()).toHaveLength(1);
  await act(async () => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      value: "visible",
    });
    document.dispatchEvent(new Event("visibilitychange"));
    await vi.advanceTimersByTimeAsync(2000);
  });
  expect(arrivalReads()).toHaveLength(2);
});
it("reports first-load failure without claiming previous results", async () => {
  vi.mocked(fetch).mockResolvedValue(new Response("{}", { status: 400 }));
  await act(async () => root.render(<Probe />));
  expect(value.error).toBe("Could not check locations");
});

it("148 failed explicit read stays failed when a later background poll succeeds", async () => {
  await act(async () => root.render(<Probe />));
  const good = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(
    async () => new Response("{}", { status: 400 }),
  );
  let failedId = 0;
  await act(async () => {
    failedId = value.refresh();
  });
  expect(value.refreshResult).toEqual({ id: failedId, status: "failed" });
  const before = value.data;
  vi.mocked(fetch).mockImplementation(good);
  await act(async () => vi.advanceTimersByTimeAsync(300000));
  expect(value.data).not.toBe(before);
  expect(value.refreshResult).toEqual({ id: failedId, status: "failed" });
  let successId = 0;
  await act(async () => {
    successId = value.refresh();
  });
  expect(successId).toBeGreaterThan(failedId);
  expect(value.refreshResult).toEqual({ id: successId, status: "success" });
});

function publishedLocations() {
  let version: number | null = 1;
  let source = "published";
  let rejectFull = false;
  vi.mocked(fetch).mockImplementation(async (url) => {
    const path = String(url);
    if (path.includes("arrival-check"))
      return new Response(
        JSON.stringify({
          source,
          version,
          updating: true,
          accounts: [],
          cwl_clans: [
            {
              clan_tag: "#A",
              state: "INWAR",
              observed_at: new Date(now).toISOString(),
            },
          ],
        }),
      );
    if (path.includes("/publication"))
      return new Response(
        JSON.stringify({
          published:
            source === "draft"
              ? null
              : { version: rejectFull ? (version ?? 0) + 1 : version },
        }),
      );
    if (path.includes("export-preview"))
      return new Response(
        JSON.stringify({ rows: [], summary: { published_version: version } }),
      );
    return new Response(
      JSON.stringify({ revision: version ?? 1, accounts: [], clans: [] }),
    );
  });
  return {
    change(nextVersion: number | null, nextSource = "published") {
      version = nextVersion;
      source = nextSource;
    },
    rejectFull() {
      rejectFull = true;
    },
  };
}
function endpointReads(endpoint: string) {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([url]) => String(url).includes(endpoint));
}
it("reads published metadata once across the sixty-second locations window", async () => {
  publishedLocations();
  await act(async () => root.render(<Probe />));
  const initial = value.data!;
  await act(async () => vi.advanceTimersByTimeAsync(60_000));
  expect(arrivalReads()).toHaveLength(30);
  expect(endpointReads("/roster")).toHaveLength(1);
  expect(endpointReads("/publication")).toHaveLength(1);
  expect(endpointReads("export-preview")).toHaveLength(1);
  expect(String(endpointReads("/roster")[0][0])).toMatch(
    /\/roster\?background=1$/,
  );
  expect(value.data!.roster).toBe(initial.roster);
  expect(value.data!.publication).toBe(initial.publication);
  expect(value.data!.publishedAccounts).toBe(initial.publishedAccounts);
  expect(value.data!.arrival.cwl_clans?.[0].state).toBe("INWAR");
  expect(
    arrivalReads().every(([url]) => !String(url).includes("refresh=1")),
  ).toBe(true);
});
it.each([
  [2, "published"],
  [null, "draft"],
])(
  "reloads once when locations change publication identity to %s/%s",
  async (version, source) => {
    const fixture = publishedLocations();
    await act(async () => root.render(<Probe />));
    fixture.change(version, source);
    await act(async () => vi.advanceTimersByTimeAsync(2000));
    expect(arrivalReads()).toHaveLength(3);
    expect(endpointReads("/roster")).toHaveLength(2);
    expect(endpointReads("/publication")).toHaveLength(2);
    expect(value.data!.arrival.version).toBe(version);
    expect(value.data!.arrival.source).toBe(source);
    expect(value.data!.roster.revision).toBe(version ?? 1);
    await act(async () => vi.advanceTimersByTimeAsync(2000));
    expect(endpointReads("/roster")).toHaveLength(2);
  },
);
it("retains the last coherent publication if the replacement full read disagrees", async () => {
  const fixture = publishedLocations();
  await act(async () => root.render(<Probe />));
  const first = value.data;
  fixture.change(2);
  fixture.rejectFull();
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(value.data).toBe(first);
  expect(value.data!.arrival.version).toBe(1);
  expect(endpointReads("/roster")).toHaveLength(2);
  expect(endpointReads("export-preview")).toHaveLength(1);
  expect(value.error).toBe("Could not check locations");
});
it("uses full background reads for explicit Refresh and the five-minute interval", async () => {
  publishedLocations();
  await act(async () => root.render(<Probe />));
  let id = 0;
  await act(async () => {
    id = value.refresh();
  });
  expect(value.refreshResult).toEqual({ id, status: "success" });
  expect(endpointReads("/roster")).toHaveLength(2);
  expect(endpointReads("export-preview")).toHaveLength(2);
  expect(
    arrivalReads().filter(([url]) => String(url).includes("refresh=1")),
  ).toHaveLength(1);
  await act(async () => vi.advanceTimersByTimeAsync(358_000));
  expect(endpointReads("/roster")).toHaveLength(3);
  expect(endpointReads("export-preview")).toHaveLength(3);
  expect(
    endpointReads("/roster").every(([url]) =>
      String(url).endsWith("?background=1"),
    ),
  ).toBe(true);
});
it("ignores a late locations-only response after changing season", async () => {
  publishedLocations();
  await act(async () => root.render(<Probe />));
  const read = vi.mocked(fetch).getMockImplementation()!;
  let finish!: (response: Response) => void;
  let oldSignal: AbortSignal | undefined;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (String(url).includes("/seasons/1/arrival-check")) {
      oldSignal = options?.signal as AbortSignal;
      return new Promise<Response>((resolve) => {
        finish = resolve;
      });
    }
    return read(url, options);
  });
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  await act(async () => root.render(<Probe season="2" />));
  expect(oldSignal?.aborted).toBe(true);
  const second = value.data;
  await act(async () =>
    finish(
      new Response(
        JSON.stringify({ source: "published", version: 99, accounts: [] }),
      ),
    ),
  );
  expect(value.data).toBe(second);
  expect(value.data!.arrival.version).toBe(1);
  expect(endpointReads("/seasons/2/roster")).toHaveLength(1);
});

it.each([
  "published arrival with no publication",
  "draft arrival with a publication",
])("rejects a full-read race with %s", async (scenario) => {
  publishedLocations();
  await act(async () => root.render(<Probe />));
  const initial = value.data;
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    const path = String(url);
    if (
      scenario === "published arrival with no publication" &&
      path.includes("/publication")
    )
      return new Response(JSON.stringify({ published: null }));
    if (
      scenario === "draft arrival with a publication" &&
      path.includes("arrival-check")
    )
      return new Response(
        JSON.stringify({
          source: "draft",
          version: null,
          accounts: [],
          updating: false,
        }),
      );
    return original(url, options);
  });
  let id = 0;
  await act(async () => {
    id = value.refresh();
  });
  expect(value.data).toBe(initial);
  expect(value.data!.arrival.source).toBe("published");
  expect(value.refreshResult).toEqual({ id, status: "failed" });
  expect(endpointReads("export-preview")).toHaveLength(1);
});

it("requests publication without announcement images only for Declaration", async () => {
  await act(async () => root.render(<Probe />));
  const publication = endpointReads("/publication");
  expect(publication).toHaveLength(1);
  expect(String(publication[0][0])).toBe(
    "/api/cwl/seasons/1/publication?images=0",
  );
});
