import React from "react";
import { createRoot } from "react-dom/client";
import LazyWarReminders, {
  type LazyReminderData,
} from "../../src/LazyWarReminders";
import WarReminders from "../../src/WarReminders";
import "../../src/tokens.css";
import "../../src/style.css";
import "../../src/workflowControls.css";
import "../../src/accessibility.css";
const params = new URLSearchParams(location.search);
const state = params.get("state") || "default";
const channels = [
  { id: "123", name: "lazy-war-reminders", type: 0 },
  { id: "456", name: "staff-war-room", type: 0 },
];
const at = new Date(Date.now() - 12 * 60000).toISOString();
let data: LazyReminderData = {
  settings: {
    enabled: true,
    channel_id: "123",
    minutes: [240, 60],
    war_started: false,
  },
  revision: "fixture-one",
  updated_at: at,
  updated_by_name: "Local staff",
  season: { id: 5, label: "December 2026", cycle: "2026-12" },
  season_error: null,
  clans: [
    {
      tag: "#LZY84",
      name: "WU Lazy 84",
      own_reminders: false,
      health: "ok",
      detail: "Tracking battle day · round 3",
      checked_at: at,
      war_end: null,
      latest: {
        status: "sent",
        at,
        event: "240",
        url: "https://discord.com/channels/1/2/3",
      },
    },
    {
      tag: "#LZY85",
      name: "WU Lazy 85",
      own_reminders: true,
      health: "off",
      detail: "Uses its own war reminders.",
      checked_at: at,
      war_end: null,
      latest: null,
    },
    {
      tag: "#LZY86",
      name: "WU Lazy 86",
      own_reminders: false,
      health: "attention",
      detail: "The selected channel is unavailable. Check channel permissions.",
      checked_at: at,
      war_end: null,
      latest: null,
    },
    {
      tag: "#LZY87",
      name: "WU Lazy 87",
      own_reminders: false,
      health: "waiting",
      detail: "Waiting for the next CWL battle day.",
      checked_at: at,
      war_end: null,
      latest: null,
    },
    {
      tag: "#LZY88",
      name: "WU Lazy 88",
      own_reminders: false,
      health: "attention",
      detail:
        "Delivery is unconfirmed. Check the channel before sending another reminder.",
      checked_at: at,
      war_end: null,
      latest: {
        status: "uncertain",
        at,
        event: "60",
        url: "https://discord.com/channels/1/2/4",
      },
    },
    {
      tag: "#LZY89",
      name: "WU Lazy 89",
      own_reminders: false,
      health: "ok",
      detail: "Tracking battle day · round 3",
      checked_at: at,
      war_end: null,
      latest: {
        status: "sent",
        at,
        event: "240",
        url: "https://discord.com/channels/1/2/5",
      },
    },
  ],
  history: [
    {
      clan_name: "WU Lazy 88",
      at,
      event: "60",
      status: "uncertain",
      test: false,
      detail: "Check the channel before sending another reminder.",
      urls: ["https://discord.com/channels/1/2/4"],
    },
    {
      clan_name: "WU Lazy 84",
      at,
      event: "240",
      status: "sent",
      test: false,
      url: "https://discord.com/channels/1/2/3",
    },
  ],
};
let reads = 0;
const answer = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
window.fetch = async (input, init) => {
  const raw =
    typeof input === "string"
      ? input
      : input instanceof URL
        ? input.href
        : input.url;
  const path = new URL(raw, location.href).pathname.replace("/api/cwl", "");
  const method = init?.method || "GET";
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  if (path === "/announcement-channels") return answer({ channels });
  if (path.endsWith("/preview")) {
    const name =
      data.clans.find((row) => row.tag === body.clan_tag)?.name || "WU Lazy 84";
    return answer({
      messages: [
        {
          content: `🔔 ${name} vs Local rivals · 1 hour left\n\n**Sample accounts**\nAlex\n• Archer — 0/1 attacks\n• Builder — 0/1 attacks`,
        },
        {
          content:
            "**Sample accounts, continued**\nJamie\n• Dragon — 0/1 attacks\n\nMorgan\n• Healer — 0/1 attacks",
        },
        {
          content:
            "**Not linked**\n• Unlinked example — 0/1 attacks\n\nUse My tasks or Wars to check your attacks.",
          footer: true,
        },
      ],
    });
  }
  if (path.endsWith("/test"))
    return answer({
      status: "sent",
      clan_name: "WU Lazy 84",
      urls: ["https://discord.com/channels/1/2/9"],
      detail: "Local fixture only.",
    });
  if (path.includes("/clans/"))
    return answer({
      settings: { ...data.settings, audience: "remaining" },
      revision: "one",
      history: [],
      status: null,
    });
  if (path === "/manage/lazy-cwl-reminders") {
    if (method === "PUT") {
      if (state === "conflict")
        return answer(
          { error: "Lazy CWL reminders changed. Refresh to see the latest." },
          409,
        );
      data = { ...data, settings: body.settings, revision: "fixture-two" };
    } else reads += 1;
    if (state === "season-error" && reads > 1)
      return answer({
        ...data,
        season: null,
        season_error:
          "The season snapshot could not be loaded. Try again shortly.",
        clans: [],
      });
    if (state === "empty") return answer({ ...data, clans: [] });
    return answer(data);
  }
  return answer({ error: "Fixture endpoint unavailable" }, 404);
};
createRoot(document.getElementById("root")!).render(
  <main
    className="fixture-lazy-page"
    style={{ maxWidth: 1180, margin: "0 auto", padding: 16 }}
  >
    <LazyWarReminders disabled={state === "read-only"} />
    {params.has("compare") && (
      <section className="clan-management" style={{ marginTop: 40 }}>
        <h2>Per-clan War reminders · local fixture</h2>
        <WarReminders tag="#LZY84" channels={channels} onDirty={() => {}} />
      </section>
    )}
  </main>,
);
