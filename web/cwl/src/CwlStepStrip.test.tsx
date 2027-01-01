import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { DashboardPermissions } from "./DashboardPermissions";
import CwlStepStrip, { MemberStepStrip } from "./CwlStepStrip";
import type { PublicationDraft } from "./publication";
function markup(
  permissions: string[],
  draft: Partial<PublicationDraft> | null,
) {
  return renderToStaticMarkup(
    <DashboardPermissions.Provider value={{ owner: false, permissions }}>
      <CwlStepStrip
        step="review"
        draft={draft as PublicationDraft | null}
        onBuild={() => {}}
        onFinalize={() => {}}
        onAnnounce={() => {}}
      />
    </DashboardPermissions.Provider>,
  );
}
describe("CWL step strip", () => {
  it("shows changes, current publication and first draft distinctly", () => {
    expect(markup(["cwl"], { draft_changed: true })).toContain(
      'aria-label="Unpublished changes"',
    );
    expect(
      markup(["cwl"], {
        draft_changed: false,
        published: { version: 1 } as PublicationDraft["published"],
      }),
    ).toContain('aria-label="Published and current"');
    expect(
      markup(["cwl"], {
        published: null,
        last_publication: null,
        draft_changed: false,
        preview: { assigned_count: 125 } as PublicationDraft["preview"],
      }),
    ).toContain('aria-label="Unpublished changes"');
    expect(
      markup(["cwl"], {
        published: null,
        last_publication: null,
        draft_changed: false,
        preview: { assigned_count: 0 } as PublicationDraft["preview"],
      }),
    ).not.toContain('aria-label="Unpublished changes"');
    expect(markup(["cwl"], null)).not.toContain(
      'aria-label="Published and current"',
    );
    expect(markup(["cwl"], null)).toContain('aria-current="step"');
  });
  it("empty never-published seasons show neither status marker", () => {
    const html = markup(["cwl"], {
      published: null,
      last_publication: null,
      draft_changed: false,
      preview: { assigned_count: 0 } as PublicationDraft["preview"],
    });
    expect(html).not.toContain("Unpublished changes");
    expect(html).not.toContain("Published and current");
    expect(html).not.toContain("✓");
    expect(html).not.toContain("●");
  });
  it("respects independent build, publish and send permissions", () => {
    expect(markup(["cwl_send"], null)).toContain("3 Announce");
    expect(markup(["cwl_send"], null)).not.toContain("2 Finalize");
    expect(markup(["cwl_publish"], null)).not.toContain("1 Build");
    expect(markup(["cwl_signups"], null)).toContain("1 Build");
  });
});

it("marks withdrawn rosters with placements even when draft_changed is false", () => {
  const html = markup(["cwl"], {
    published: null,
    last_publication: {
      version: 1,
      published_at: "2026-10-15T19:58:00Z",
      withdrawn_at: "2026-10-28T12:00:00Z",
      joining_instructions: "",
    },
    draft_changed: false,
    preview: { assigned_count: 5 } as PublicationDraft["preview"],
  });
  expect(html).toContain('aria-label="Unpublished changes"');
  expect(html).not.toContain('aria-label="Published and current"');
});

it("uses unnumbered member destinations while retaining numbered staff steps", () => {
  const member = renderToStaticMarkup(
    <MemberStepStrip step="saved" onNavigate={() => {}} />,
  );
  expect(member).toContain('aria-label="My CWL steps"');
  expect(member).toMatch(
    />Sign up<\/a>.*aria-current="step"[^>]*>My signups<\/a>.*>My clan<\/a>/,
  );
  expect(member).not.toMatch(/>[123] (?:Sign up|My signups|My clan)/);
  const staff = markup(["cwl"], null);
  expect(staff).toContain("1 Build");
  expect(staff).toContain("2 Finalize");
  expect(staff).toContain("3 Announce");
});

function completedMarkup(permissions: string[], complete: boolean) {
  return renderToStaticMarkup(
    <DashboardPermissions.Provider value={{ owner: false, permissions }}>
      <CwlStepStrip
        step="declare"
        season="42"
        draft={null}
        onBuild={() => {}}
        onFinalize={() => {}}
        onAnnounce={() => {}}
        onDeclare={() => {}}
        announcementsComplete={complete}
        declarationComplete={complete}
      />
    </DashboardPermissions.Provider>,
  );
}
it("gates Declare independently and labels both completion marks", () => {
  const html = completedMarkup(["cwl_roster", "cwl_send"], true);
  expect(html).toContain("4 Declare");
  expect(html).toContain('href="/cwl/readiness?season=42"');
  expect(html).toContain('aria-label="Both posts sent"');
  expect(html).toContain('aria-label="All hosting clans started"');
  expect(html).toMatch(/aria-current="step"[^>]*>4 Declare/);
  expect(completedMarkup(["cwl_send"], true)).not.toContain("4 Declare");
  const pending = completedMarkup(["cwl_roster", "cwl_send"], false);
  expect(pending).not.toContain("✓");
});
