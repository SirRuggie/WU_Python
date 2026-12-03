import React from "react";
import { createRoot } from "react-dom/client";
import ServerManagement from "../../src/ServerManagement";
import { returnClanDocument } from "./return-clan-panel-data";
import "../../src/tokens.css";
import "../../src/style.css";
import "../../src/workflowControls.css";
import "../../src/accessibility.css";
const mode = new URLSearchParams(location.search).get("state") || "running";
let saved = returnClanDocument(mode);
const calls: unknown[] = [];
Object.assign(window, {
  returnClanFixture: {
    calls,
    beforeCounts: { signups: 26, assigned: 20, locks: 3 },
  },
});
window.fetch = async (input, options) => {
  const url = new URL(String(input), location.origin);
  if (url.origin !== location.origin)
    throw new Error("Fixture requests must stay local.");
  const path = url.pathname.replace(/^\/api\/cwl/, "");
  const body = options?.body ? JSON.parse(String(options.body)) : null;
  calls.push({ path, method: options?.method || "GET", body });
  if (options?.method === "POST") {
    if (mode === "stale")
      return new Response(
        JSON.stringify({
          error: "Someone changed this list. Refresh to load the latest.",
        }),
        { status: 409 },
      );
    const id = path.split("/").pop();
    if (id === "remove") {
      const field = saved.fields.find((field) => field.key === "player_tags")!;
      field.options = field.options?.filter(
        (option) => !body.values.player_tags.includes(option.value),
      );
      saved = {
        ...saved,
        revision: saved.revision + "-next",
        return_status: {
          ...saved.return_status!,
          players: field.options!.length,
        },
      };
    }
    if (id === "add") {
      const field = saved.fields.find((field) => field.key === "player_tags")!;
      field.options?.push({
        value: body.values.player_tag,
        label: `Added player · ${body.values.player_tag}`,
      });
      saved = {
        ...saved,
        revision: saved.revision + "-next",
        return_status: {
          ...saved.return_status!,
          players: field.options!.length,
        },
      };
    }
    return new Response(
      JSON.stringify({
        message: id === "away" ? "3 players are away." : "Change saved.",
      }),
    );
  }
  let data: unknown = saved;
  if (path === "/manage/return-reminders")
    data = { id: "returns", fields: [], revision: "index", documents: [saved] };
  if (path === "/manage/return-channels") data = { fields: [] };
  if (path === "/announcement-channels")
    data = { channels: [{ id: "123", name: "fwa-come-home" }] };
  return new Response(JSON.stringify(data), {
    headers: { "Content-Type": "application/json" },
  });
};
createRoot(document.getElementById("root")!).render(
  <div className="shell" style={{ display: "block" }}>
    <main className="workspace" style={{ padding: 20 }}>
      <ServerManagement area="cwl-returns" />
    </main>
  </div>,
);
const observer = new MutationObserver(() => {
  if (mode.startsWith("main")) {
    const main = Array.from(document.querySelectorAll("button")).find(
      (button) =>
        button.textContent?.startsWith("Main") &&
        button.hasAttribute("aria-pressed"),
    );
    if (main && main.getAttribute("aria-pressed") !== "true") {
      if (!main.disabled) main.click();
      return;
    }
  }
  const button = Array.from(document.querySelectorAll("button")).find(
    (button) => button.textContent === "Members & details",
  );
  if (button) {
    observer.disconnect();
    button.click();
  }
});
observer.observe(document.body, {
  subtree: true,
  childList: true,
  attributes: true,
});
