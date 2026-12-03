import React from "react";
import { createRoot } from "react-dom/client";
import HomeSnapshotStatus from "../../src/clanManagement/HomeSnapshotStatus";
import "../../src/tokens.css";
import "../../src/style.css";
import "../../src/workflowControls.css";
import "../../src/accessibility.css";

createRoot(document.getElementById("root")!).render(
  <main
    className="app"
    style={{ maxWidth: 960, margin: "0 auto", padding: 16 }}
  >
    <h1>Seasons</h1>
    <section className="card" aria-label="December 2026">
      <h2>December 2026</h2>
      <HomeSnapshotStatus
        snapshot={{
          status: "saved",
          saved_at: "2026-12-03T04:08:00Z",
          return_lists_filled_at: "2026-12-03T04:09:00Z",
        }}
      />
    </section>
  </main>,
);
