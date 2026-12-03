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
