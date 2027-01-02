// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import ManagementActions from "./ManagementActions";
import {
  ManagementRequestIds,
  type ManagementDocument,
} from "./serverManagement";
const transport = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  api: transport,
}));
it("keeps permitted publish actions on unrelated read-only documents", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const document: ManagementDocument = {
    id: "delivery",
    label: "Delivery",
    description: "Synthetic delivery",
    group: "Operations",
    endpoint: "/manage/delivery/fixture",
    readonly: true,
    revision: "one",
    fields: [],
    actions: [
      {
        id: "publish",
        label: "Publish",
        confirm: "Publish the saved message?",
      },
    ],
  };
  transport.mockImplementation(async (_url, method) =>
    method ? { message: "Published" } : document,
  );
  const host = window.document.createElement("div");
  window.document.body.append(host);
  const root = createRoot(host);
  await act(async () =>
    root.render(
      <ManagementActions
        document={document}
        selected={document}
        draft={{}}
        busy={false}
        dirty={false}
        statusUrl=""
        ask={async () => true}
        writing={{ current: false }}
        sequence={{ current: 0 }}
        requestIds={{ current: new ManagementRequestIds() }}
        pendingKeys={{ current: new Map() }}
        checkAction={async () => "done"}
        setBusy={() => {}}
        setError={() => {}}
        setNotice={() => {}}
        setActionResult={() => {}}
        setDraft={() => {}}
        setPreview={() => {}}
        setSelected={() => {}}
        setDocument={() => {}}
        setDocuments={() => {}}
      />,
    ),
  );
  await act(async () => host.querySelector("button")!.click());
  expect(
    transport.mock.calls.filter((call) => call[1] === "POST"),
  ).toHaveLength(1);
  await act(async () => root.unmount());
  host.remove();
});

it("refreshes failed-send recipients before every retry confirmation", async () => {
  const doc: ManagementDocument = {
    id: "retry421",
    label: "Retry",
    description: "Fixture",
    group: "War",
    revision: "r",
    fields: [],
    readonly: true,
    endpoint: "/manage/return-batches/retry421",
    return_retry_operation: "send",
    actions: [
      {
        id: "retry",
        label: "Retry failed clans only",
        endpoint: "/manage/return-batches/retry421/retry",
      },
    ],
  };
  let count = 7;
  let mode = "malformed";
  let resolveLate!: (value: unknown) => void;
  const errors = vi.fn();
  const ask = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true);
  transport.mockReset().mockImplementation(async (path, method) =>
    path.endsWith("/preview") && mode === "malformed"
      ? { revision: "r", clans: [null] }
      : path.endsWith("/preview") && mode === "late"
        ? new Promise((resolve) => {
            resolveLate = resolve;
          })
        : path.endsWith("/preview")
          ? {
              revision: "r",
              clans: [
                {
                  key: "FWA:#A",
                  clan_name: "Funnies",
                  destination: "123",
                  away_count: count,
                  review_token: "t" + count,
                  recipient_revision: "r" + count,
                },
              ],
            }
          : method
            ? { message: "Sent" }
            : doc,
  );
  const host = window.document.createElement("div");
  window.document.body.append(host);
  const root = createRoot(host);
  await act(async () =>
    root.render(
      <ManagementActions
        document={doc}
        selected={doc}
        draft={{}}
        busy={false}
        dirty={false}
        statusUrl=""
        ask={ask}
        writing={{ current: false }}
        sequence={{ current: 0 }}
        requestIds={{ current: new ManagementRequestIds() }}
        pendingKeys={{ current: new Map() }}
        checkAction={async () => "done"}
        setBusy={() => {}}
        setError={errors}
        setNotice={() => {}}
        setActionResult={() => {}}
        setDraft={() => {}}
        setPreview={() => {}}
        setSelected={() => {}}
        setDocument={() => {}}
        setDocuments={() => {}}
      />,
    ),
  );
  await act(async () => host.querySelector("button")!.click());
  expect(ask).not.toHaveBeenCalled();
  expect(errors).toHaveBeenCalledWith("Away players changed. Review again.");
  mode = "normal";
  await act(async () => host.querySelector("button")!.click());
  expect(ask.mock.calls[0][0]).toContain("7 players");
  expect(
    transport.mock.calls.filter(
      ([path, method]) => method === "POST" && !path.endsWith("/preview"),
    ),
  ).toHaveLength(0);
  count = 2;
  await act(async () => host.querySelector("button")!.click());
  expect(ask.mock.calls[1][0]).toContain("2 players");
  expect(ask.mock.calls[1][0]).not.toContain("123");
  const sends = transport.mock.calls.filter(
    ([path, method]) => method === "POST" && !path.endsWith("/preview"),
  );
  expect(sends).toHaveLength(1);
  expect(sends[0][2]).toMatchObject({
    values: {
      send_preview: { "FWA:#A": { away_count: 2, review_token: "t2" } },
    },
  });
  mode = "late";
  await act(async () => host.querySelector("button")!.click());
  await act(async () => root.unmount());
  await act(async () => resolveLate({ revision: "r", clans: [] }));
  expect(ask).toHaveBeenCalledTimes(2);
  expect(
    transport.mock.calls.filter(
      ([path, method]) => method === "POST" && !path.endsWith("/preview"),
    ),
  ).toHaveLength(1);
  host.remove();
});
