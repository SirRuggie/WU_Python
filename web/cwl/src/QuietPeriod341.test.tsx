// @vitest-environment happy-dom
import { act, createRef, type ComponentProps, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { type Account, type Season, type Session, type Signup } from "./api";
import DashboardHome, { homeNextStep } from "./DashboardHome";
import SignupPage from "./SignupPage";
import MemberSignupStatus from "./MemberSignupStatus";
import SavedSignups from "./SavedSignups";
import MemberAssignments from "./MemberAssignments";
import MemberSeasonLine from "./MemberSeasonLine";
import { cwlEnded } from "./memberSeason";

const { api } = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", async (load) => ({ ...(await load<object>()), api }));

const quiet: Season = {
  id: 1,
  label: "December 2026",
  cwl_month: "2026-12",
  status: "draft",
  signup_open: false,
  cwl_ended: true,
  signup_deadline: "2026-11-29T00:00:00Z",
  placements_by: "2099-12-01T00:00:00Z",
};
const newSeason: Season = {
  id: 2,
  label: "January 2027",
  cwl_month: "2027-01",
  status: "draft",
  signup_open: true,
  cwl_ended: false,
};
const accounts: Account[] = [
  {
    tag: "#SAVED",
    name: "Saved fixture",
    town_hall: 18,
    current_clan_name: "Fixture clan",
    current_clan_tag: "#CLAN",
    verified: true,
    lazy_eligible: true,
    lazy_ineligible_reason: null,
    family_clan_status: "approved",
  },
];
const signups = [
  {
    tag: "#SAVED",
    player_name: "Saved fixture",
    pool: "main",
    assigned_clan_tag: "#CLAN",
  },
];
const assignment = {
  accounts: [
    {
      tag: "#SAVED",
      player_name: "Saved fixture",
      town_hall: 18,
      pool: "main",
      assigned_clan_tag: "#CLAN",
      assigned_clan_name: "Fixture clan",
    },
  ],
  published: {
    version: 1,
    joining_instructions: "Retained joining instructions.",
  },
  visibility: "current",
  draft_changed: false,
};
const session = {
  user: { id: "1", username: "Member" },
  can_edit: false,
  csrf_token: "quiet341-fixture",
} as Session;
const noop = () => {};
let root: Root;
let host: HTMLDivElement;
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  localStorage.clear();
  sessionStorage.clear();
  api.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});
const render = async (node: ReactNode) => {
  await act(async () => root.render(node));
};
function SignupFixture({
  season,
  overrides = {},
}: {
  season: Season;
  overrides?: Partial<ComponentProps<typeof SignupPage>>;
}) {
  const props: ComponentProps<typeof SignupPage> = {
    accountError: "",
    accounts,
    accountsReady: true,
    activeCompletion: null,
    available: accounts,
    changeReviewStep: noop,
    changeSignupPanel: noop,
    changeView: noop,
    choosePool: noop,
    completionHeadingRef: createRef(),
    dataError: "",
    draft: {},
    existing: [],
    loadSeasons: async () => {},
    loadSignup: async () => {},
    loadingData: false,
    matchingAccounts: accounts,
    notice: null,
    pageAccounts: accounts,
    pending: false,
    pool: "main",
    poolRemoved: [],
    registeredHeadingRef: createRef(),
    retrySignupRead: async () => {},
    review: false,
    saveSavedSignups: async () => ({ saved: [], error: null }),
    savedSignupsLoaded: true,
    season,
    seasonError: "",
    seasonId: String(season.id),
    seasonsKnown: true,
    seasonsLoading: false,
    selected: [],
    selectionHeadingRef: createRef(),
    setCompletion: noop,
    setDraft: noop,
    setFwaBlocked: noop,
    setPool: noop,
    setPoolRemoved: noop,
    setReturnToReview: noop,
    setReview: noop,
    setSavedSignupDirty: noop,
    setSignupPage: noop,
    setSignupPanel: noop,
    setSignupSearch: noop,
    setSignupStep: noop,
    showSavedSignups: async () => {},
    signupPanel: "register",
    signupSearch: "",
    signupStep: 2,
    stepHeadingRef: createRef(),
    submit: async () => {},
    visibleAccounts: accounts,
    withdraw: async () => {},
    joinRequired: false,
  };
  return <SignupPage {...props} {...overrides} />;
}

it("uses the strict optional flag and leaves older backend responses on their existing path", () => {
  expect(cwlEnded(undefined)).toBe(false);
  expect(cwlEnded({ ...quiet, cwl_ended: undefined })).toBe(false);
  expect(cwlEnded({ ...quiet, cwl_ended: false })).toBe(false);
  expect(cwlEnded(quiet)).toBe(true);
  expect(homeNextStep(true, quiet, 2, 0)).toEqual({
    title: "December CWL ended",
    detail: "Next signups open during Clan Games.",
    destination: null,
  });
  expect(
    homeNextStep(true, { ...quiet, cwl_ended: undefined }, 2, 0).title,
  ).toContain("You are signed up");
  expect(
    homeNextStep(true, { ...quiet, cwl_ended: false }, 2, 0).title,
  ).toContain("You are signed up");
});

it.each([false, undefined])(
  "preserves Home signup summary when cwl_ended is %s",
  async (ended) => {
    const season = { ...quiet, cwl_ended: ended };
    api.mockImplementation(async (path: string) =>
      path.startsWith("/linked-accounts")
        ? { accounts, updating: false, total: 1, link_instruction: "" }
        : path.endsWith("/signups")
          ? { signups }
          : path.endsWith("/my-assignments")
            ? assignment
            : path === "/me/strikes"
              ? { accounts: [], disputed_accounts: [], links_partial: false }
              : path === "/seasons"
                ? { seasons: [season] }
                : {},
    );
    await render(
      <DashboardHome
        session={session}
        seasonId="1"
        seasons={[season]}
        onNavigate={noop}
        onStart={noop}
      />,
    );
    expect(host.querySelector(".home-signup-summary")).not.toBeNull();
    expect(host.querySelector(".hub-next")).toBeNull();
  },
);

it("replaces Home signup summary with a card containing only the ended heading and line", async () => {
  let season = quiet;
  api.mockImplementation(async (path: string) =>
    path.startsWith("/linked-accounts")
      ? { accounts, updating: false, total: 1, link_instruction: "" }
      : path.endsWith("/signups")
        ? { signups }
        : path.endsWith("/my-assignments")
          ? assignment
          : path === "/me/strikes"
            ? { accounts: [], disputed_accounts: [], links_partial: false }
            : path === "/seasons"
              ? { seasons: [season] }
              : {},
  );
  await render(
    <DashboardHome
      session={session}
      seasonId="1"
      seasons={[quiet]}
      onNavigate={noop}
      onStart={noop}
    />,
  );
  const card = host.querySelector(".hub-next")!;
  expect(card.querySelector("h2")?.textContent).toBe("December CWL ended");
  expect(card.querySelector("p")?.textContent).toBe(
    "Next signups open during Clan Games.",
  );
  expect(card.querySelector("button, a, ul")).toBeNull();
  expect(host.querySelector(".home-signup-summary")).toBeNull();
  expect(host.textContent).not.toContain("You are signed up");
  expect(host.textContent).toContain("My accounts");
  expect(host.textContent).toContain("Saved fixture");
  season = newSeason;
  await render(
    <DashboardHome
      session={session}
      seasonId="2"
      seasons={[newSeason]}
      onNavigate={noop}
      onStart={noop}
    />,
  );
  expect(host.querySelector(".hub-next")).toBeNull();
  expect(host.querySelector(".home-signup-summary")).not.toBeNull();
  expect(host.textContent).not.toContain("December CWL ended");
  expect(
    api.mock.calls.every(
      ([, options]) => !options || !options.method || options.method === "GET",
    ),
  ).toBe(true);
});

it("shows ended signup card and restores open controls for the next member season", async () => {
  await render(<SignupFixture season={quiet} />);
  const card = host.querySelector(".member-cwl-ended")!;
  expect(card.querySelector("h2")?.textContent).toBe("December CWL ended");
  expect(card.querySelector("p")?.textContent).toBe(
    "Next signups open during Clan Games.",
  );
  expect(host.querySelector('input[type="checkbox"]')).toBeNull();
  await render(<SignupFixture season={newSeason} />);
  expect(host.querySelector(".signup-closed-card")).toBeNull();
  expect(host.querySelector(".signup-flow")).not.toBeNull();
  expect(host.textContent).not.toContain("CWL ended");
});

it.each([[[]], [signups]])(
  "shows ended saved-signup heading without current signup or waiting copy",
  async (rows) => {
    await render(
      <MemberSignupStatus
        savedView
        signups={rows}
        accounts={accounts}
        season={quiet}
        published
        onRemaining={noop}
      />,
    );
    expect(host.querySelector("h2")?.textContent).toBe("December CWL ended");
    expect(host.textContent).toContain("Next signups open during Clan Games.");
    for (const text of [
      "You are signed up",
      "you will see your clan",
      "Waiting for a clan",
      "Signups are closed. Ask staff for help.",
    ]) {
      expect(host.textContent).not.toContain(text);
    }
    expect(host.querySelector("button")).toBeNull();
    await render(
      <MemberSignupStatus
        savedView
        signups={rows}
        accounts={accounts}
        season={newSeason}
        onRemaining={noop}
      />,
    );
    expect(host.textContent).not.toContain("CWL ended");
    expect(host.textContent).toContain(
      rows.length
        ? "You are signed up"
        : "You have not signed up any accounts yet.",
    );
  },
);

it("keeps published assignment history and joining instructions below the ended heading", async () => {
  api.mockResolvedValue(assignment);
  await render(<MemberAssignments seasonId="1" seasons={[quiet]} />);
  expect(host.querySelector(".member-cwl-ended h2")?.textContent).toBe(
    "December CWL ended",
  );
  expect(host.textContent).toContain("Next signups open during Clan Games.");
  expect(host.textContent).toContain("Fixture clan");
  expect(host.textContent).toContain("Saved fixture");
  expect(host.textContent).toContain("Retained joining instructions.");
  expect(host.textContent).not.toContain("May change");
  expect(host.textContent).not.toContain("Signed up · Waiting for a clan.");
  expect(host.textContent).not.toContain(
    "Signups are closed. Ask staff for help.",
  );
  expect(
    api.mock.calls.every(
      ([, options]) => !options || !options.method || options.method === "GET",
    ),
  ).toBe(true);
  await render(<MemberAssignments seasonId="2" seasons={[newSeason]} />);
  expect(host.textContent).not.toContain("CWL ended");
});

it("does not ask an ended-season member with no assignments to seek signup help", async () => {
  api.mockResolvedValue({ ...assignment, accounts: [] });
  await render(<MemberAssignments seasonId="1" seasons={[quiet]} />);
  expect(host.textContent).toContain("December CWL ended");
  expect(host.textContent).toContain("No accounts signed up");
  expect(host.textContent).not.toContain(
    "Signups are closed. Ask staff for help.",
  );
  expect(host.querySelector('a[href="/signup"]')).toBeNull();
});

it("shows CWL ended in the shared member season line even when closed status is hidden", async () => {
  await render(<MemberSeasonLine season={quiet} hideClosedStatus />);
  expect(host.textContent).toBe("December 2026 · CWL ended");
  await render(<MemberSeasonLine season={newSeason} />);
  expect(host.textContent).toContain("January 2027 · Signups open");
  expect(host.textContent).not.toContain("CWL ended");
});

it("retains saved-list history and keeps a failed assignment read discoverable during the quiet period", async () => {
  await render(
    <MemberSignupStatus
      signups={signups}
      accounts={accounts}
      season={quiet}
      onRemaining={noop}
      publicationUnavailable
    />,
  );
  expect(host.textContent).toContain("Saved fixture · Main CWL");
  expect(host.querySelector('[role="alert"]')?.textContent).toBe(
    "Clan assignments could not be checked.",
  );
  expect(host.textContent).not.toContain("You are signed up");
});

it("retains unassigned historical accounts without a current waiting instruction", async () => {
  api.mockResolvedValue({
    ...assignment,
    accounts: assignment.accounts.map((account) => ({
      ...account,
      assigned_clan_tag: null,
      assigned_clan_name: null,
    })),
  });
  await render(<MemberAssignments seasonId="1" seasons={[quiet]} />);
  expect(host.textContent).toContain("December CWL ended");
  expect(host.textContent).toContain("Saved fixture");
  expect(host.textContent).toContain("Unassigned accounts");
  expect(host.textContent).not.toContain("Waiting for a clan");
});

it("shows the ended card and linking guidance when Home has no linked accounts", async () => {
  api.mockImplementation(async (path: string) =>
    path.startsWith("/linked-accounts")
      ? { accounts: [], updating: false, total: 0, link_instruction: "" }
      : path.endsWith("/signups")
        ? { signups: [] }
        : path.endsWith("/my-assignments")
          ? { ...assignment, accounts: [] }
          : path === "/me/strikes"
            ? { accounts: [], disputed_accounts: [], links_partial: false }
            : path === "/seasons"
              ? { seasons: [quiet] }
              : {},
  );
  await render(
    <DashboardHome
      session={session}
      seasonId="1"
      seasons={[quiet]}
      onNavigate={noop}
      onStart={noop}
    />,
  );
  const card = host.querySelector(".hub-next")!;
  expect(card.querySelector("h2")?.textContent).toBe("December CWL ended");
  expect(card.querySelector("p")?.textContent).toBe(
    "Next signups open during Clan Games.",
  );
  expect(card.querySelector("button, a, ul")).toBeNull();
  expect(host.textContent).toContain("Link an account");
  expect(host.textContent).toContain("Link your Clash accounts in Discord");
});

it("shows the ended saved-signup state when the member has no saved accounts", async () => {
  api.mockResolvedValue({ ...assignment, accounts: [] });
  await render(
    <SignupFixture season={quiet} overrides={{ signupPanel: "saved" }} />,
  );
  expect(host.textContent).toContain("December CWL ended");
  expect(host.textContent).toContain("Next signups open during Clan Games.");
  expect(host.textContent).toContain("No signed-up accounts for this season.");
  expect(host.textContent).not.toContain("You are signed up");
  expect(host.textContent).not.toContain("Select accounts");
  expect(host.querySelector(".saved-signup-selection")).toBeNull();
});

it("lets ended-season state replace a stale successful signup completion for that season", async () => {
  const completion = {
    seasonId: "1",
    seasonLabel: "December 2026",
    pool: "main" as const,
    accounts: [
      {
        tag: "#SAVED",
        name: "Saved fixture",
        prefer_crystal_1_or_lower: false,
      },
    ],
    refreshWarning: false,
  };
  await render(
    <SignupFixture
      season={quiet}
      overrides={{ activeCompletion: completion }}
    />,
  );
  expect(host.querySelector(".completion-card")).toBeNull();
  expect(host.querySelector(".member-cwl-ended h2")?.textContent).toBe(
    "December CWL ended",
  );
  expect(host.textContent).toContain("Next signups open during Clan Games.");
  expect(host.textContent).not.toContain("Sign up more accounts");
});

it("keeps canonical waiting headings for an active season", async () => {
  api.mockResolvedValue({
    ...assignment,
    accounts: assignment.accounts.map((account) => ({
      ...account,
      assigned_clan_tag: null,
      assigned_clan_name: null,
    })),
  });
  await render(<MemberAssignments seasonId="2" seasons={[newSeason]} />);
  expect(
    [...host.querySelectorAll("h2")].some(
      (heading) => heading.textContent === "Waiting for a clan",
    ),
  ).toBe(true);
  expect(host.textContent).not.toContain("Unassigned accounts");
});

it("uses the same compact neutral ended card on Sign up, My signups and My clan assignments", async () => {
  const cards: string[] = [];
  await render(<SignupFixture season={quiet} />);
  cards.push(host.querySelector(".member-cwl-ended")!.outerHTML);
  await render(
    <MemberSignupStatus
      savedView
      signups={signups}
      accounts={accounts}
      season={quiet}
      published
      onRemaining={noop}
    />,
  );
  cards.push(host.querySelector(".member-cwl-ended")!.outerHTML);
  expect(host.querySelector(".member-signup-success")).toBeNull();
  expect(host.querySelector(".saved-view-summary")).toBeNull();
  api.mockResolvedValue(assignment);
  await render(<MemberAssignments seasonId="1" seasons={[quiet]} />);
  cards.push(host.querySelector(".member-cwl-ended")!.outerHTML);
  expect(new Set(cards).size).toBe(1);
  expect(cards[0]).toContain('class="card member-cwl-ended"');
  expect(cards[0]).toContain(
    "<h2>December CWL ended</h2><p>Next signups open during Clan Games.</p>",
  );
});

it("omits linked-account loading text on ended Sign up while keeping active loading feedback", async () => {
  await render(
    <SignupFixture season={quiet} overrides={{ loadingData: true }} />,
  );
  expect(host.textContent).not.toContain("Loading linked accounts");
  expect(host.textContent).toContain("December CWL ended");
  await render(
    <SignupFixture season={newSeason} overrides={{ loadingData: true }} />,
  );
  expect(host.textContent).toContain("Loading linked accounts");
});

it("keeps historical signup rows while suppressing current eligibility and selection hints", async () => {
  const historical = [
    {
      tag: "#SAVED",
      player_name: "Historical warrior",
      pool: "main",
      signup_clan_name: "Original clan",
      signup_clan_tag: "#ORIGINAL",
    },
    {
      tag: "#MISSING",
      player_name: "Missing linked warrior",
      pool: "lazy",
      signup_clan_tag: "#ARCHIVE",
    },
  ] as Signup[];
  api.mockResolvedValue(assignment);
  await render(
    <SignupFixture
      season={quiet}
      overrides={{
        signupPanel: "saved",
        existing: historical,
        accounts: [{ ...accounts[0], current_clan_type: "FWA" }],
      }}
    />,
  );
  expect(host.textContent).toContain("Historical warrior");
  expect(host.textContent).toContain("#SAVED");
  expect(host.textContent).toContain("Main CWL");
  expect(host.textContent).toContain("Clan at signup: Original clan");
  expect(host.textContent).toContain("Missing linked warrior");
  expect(host.textContent).toContain("#ARCHIVE");
  expect(host.querySelector(".saved-signup-card .inline-reason")).toBeNull();
  expect(host.textContent).not.toContain("can only select Lazy CWL");
  expect(host.textContent).not.toContain("Link needs checking");
  expect(host.textContent).not.toContain(
    "missing from the current linked-account list",
  );
  expect(host.querySelector(".saved-signup-toolbar")).toBeNull();
  expect(host.querySelector(".registered-actions")).toBeNull();
});

it("removes stale selection appearance and current eligibility feedback when saved rows become history", async () => {
  const historical = [
    {
      tag: "#SAVED",
      player_name: "Historical warrior",
      pool: "main",
      signup_clan_name: "Original clan",
    },
  ] as Signup[];
  const linked = [{ ...accounts[0], current_clan_type: "FWA" }];
  const before = JSON.stringify({ historical, linked });
  const save = vi.fn(async () => ({ saved: [], error: null }));
  const fixture = (historyOnly: boolean) => (
    <SavedSignups
      signups={historical}
      accounts={linked}
      editable
      historyOnly={historyOnly}
      busy={false}
      canMove
      headingRef={{ current: null }}
      onSave={save}
      onDirty={noop}
      onWithdraw={noop}
    />
  );
  await render(fixture(false));
  expect(host.textContent).toContain("can only select Lazy CWL");
  const select = [...host.querySelectorAll("button")].find(
    (button) => button.textContent === "Select accounts",
  )!;
  await act(async () => select.click());
  const checkbox = host.querySelector<HTMLInputElement>(
    '.saved-signup-card input[type="checkbox"]',
  )!;
  await act(async () => checkbox.click());
  expect(host.querySelector(".account-selected")).not.toBeNull();
  await render(fixture(true));
  expect(host.querySelector(".account-selected")).toBeNull();
  expect(host.querySelector('input[type="checkbox"]')).toBeNull();
  expect(host.querySelector(".saved-signup-toolbar")).toBeNull();
  expect(host.querySelector(".inline-reason")).toBeNull();
  expect(host.querySelector("button")).toBeNull();
  expect(host.textContent).toContain("Historical warrior");
  expect(host.textContent).toContain("Clan at signup: Original clan");
  expect(JSON.stringify({ historical, linked })).toBe(before);
  expect(save).not.toHaveBeenCalled();
});
