import { expect, it } from "vitest";
import {
  hostingReminderSeason,
  lazyHostingReminderLine,
  mainHostingReminderLine,
  mainHostingReminderSummary,
} from "./hostingReminderModel";
import type { RosterClan } from "../roster";
import type { OverviewData } from "../clanManagement/reminderOverview";
import type { LazyReminderData } from "../lazyWarReminders";
const clan = {
  tag: "#AAA",
  name: "Alpha",
  pool: "main",
  archived: false,
} as RosterClan;
const settings = {
  enabled: true,
  channel_id: "123",
  war_started: true,
  minutes: [720, 60],
  audience: "remaining" as const,
};
const family = [
  { tag: clan.tag, name: clan.name, type: "CWL", revision: "r", logo: "" },
];
const overview = {
  clans: [
    {
      clan: family[0],
      settings,
      revision: "r",
      health: { category: "tracking", label: "Monitoring", detail: "the bot" },
      checked_at: null,
      last_delivery: null,
    },
  ],
  generated_at: "now",
} as OverviewData;
it("classifies all season bounds without guessing malformed months", () => {
  const season = { cwl_month: "2027-01", status: "open" };
  expect(hostingReminderSeason(season, "2027-01")).toBe("same");
  expect(hostingReminderSeason(season, "2026-12")).toBe("future");
  expect(hostingReminderSeason(season, "2027-02")).toBe("hidden");
  expect(
    hostingReminderSeason({ ...season, status: "archived" }, "2027-01"),
  ).toBe("hidden");
  expect(hostingReminderSeason({ ...season, cwl_month: null }, "2027-01")).toBe(
    "unknown",
  );
  expect(hostingReminderSeason(season, "2027-13")).toBe("unknown");
});
it("does not infer a missing family row during unavailable identity", () => {
  expect(
    mainHostingReminderLine(
      clan,
      { ...overview, unavailable: ["clan_identity"] },
      [],
      true,
    ),
  ).toMatchObject({ label: "Reminders on", action: "edit" });
  expect(mainHostingReminderLine(clan, overview, [], true)?.label).toBe(
    "Not in Family clans",
  );
});
it("maps main settings and disables all write actions for read-only staff", () => {
  expect(mainHostingReminderLine(clan, overview, family, false)).toMatchObject({
    label: "Reminders on",
    action: null,
    detail: "War start · 12h, 1h before end",
  });
  for (const [category, label] of [
    ["not_configured", "Reminders on"],
    ["attention", "Reminders need attention"],
    ["maintenance", "Clash maintenance"],
    ["pending", "Awaiting check"],
  ] as const) {
    const data = {
      ...overview,
      clans: [
        {
          ...overview.clans[0],
          health: {
            category,
            label:
              category === "maintenance"
                ? "Clash maintenance"
                : "Awaiting check",
            detail: "the bot",
          },
        },
      ],
    };
    expect(mainHostingReminderLine(clan, data, family, true)?.label).toBe(
      label,
    );
  }
  expect(
    mainHostingReminderLine(
      clan,
      {
        ...overview,
        clans: [
          { ...overview.clans[0], settings: { ...settings, enabled: false } },
        ],
      },
      family,
      true,
    )?.label,
  ).toBe("Reminders off");
  expect(
    mainHostingReminderLine(
      clan,
      {
        ...overview,
        clans: [
          { ...overview.clans[0], settings: { ...settings, channel_id: "" } },
        ],
      },
      family,
      true,
    )?.action,
  ).toBe("channel");
});
it("normalizes lazy health without reading server detail and preserves own schedules", () => {
  const data = {
    settings,
    clans: [
      {
        tag: clan.tag,
        own_reminders: false,
        health: "waiting",
        detail: "the bot is in maintenance",
      },
    ],
  } as unknown as LazyReminderData;
  expect(
    lazyHostingReminderLine(clan, data, "same", "2027-01", null, true),
  ).toMatchObject({
    label: "Waiting for a check",
    detail: "Shared schedule",
    action: null,
  });
  data.clans[0].health = "ok";
  expect(
    lazyHostingReminderLine(clan, data, "same", "2027-01", null, true)?.label,
  ).toBe("Reminders on");
  expect(
    lazyHostingReminderLine(clan, data, "future", "2027-01", null, true)?.label,
  ).toBe("Starts with January CWL");
  expect(
    lazyHostingReminderLine(clan, data, "hidden", "2027-01", null, true),
  ).toBeNull();
  data.clans[0].own_reminders = true;
  expect(
    lazyHostingReminderLine(clan, data, "same", "2027-01", null, true)?.action,
  ).toBeNull();
  expect(
    lazyHostingReminderLine(clan, data, "same", "2027-01", overview, true)
      ?.action,
  ).toBe("edit");
});
it("summarizes only nonzero main categories", () => {
  const line = mainHostingReminderLine(clan, overview, family, true)!;
  expect(mainHostingReminderSummary([line])).toBe("1 on");
});

it("covers absent config, disabled own schedules and unavailable clan status", () => {
  expect(
    mainHostingReminderLine(clan, { ...overview, clans: [] }, family, true),
  ).toMatchObject({
    label: "Reminders not set up",
    action: "setup",
  });
  expect(
    mainHostingReminderLine(
      clan,
      { ...overview, clans: [], unavailable: [clan.tag] },
      family,
      true,
    ),
  ).toMatchObject({ label: "Reminder status unavailable", action: null });
  expect(
    mainHostingReminderLine({ ...clan, pool: null }, overview, family, true),
  ).toBeNull();
  for (const health of ["attention", "off", "waiting"] as const) {
    const data: LazyReminderData = {
      settings,
      revision: "r1",
      updated_at: null,
      updated_by_name: null,
      season: { id: 1, label: "January", cycle: "2027-01" },
      season_error: null,
      history: [],
      clans: [
        {
          tag: clan.tag,
          name: clan.name,
          health,
          own_reminders: false,
          detail: "",
          checked_at: null,
          war_end: null,
          latest: null,
        },
      ],
    };
    expect(
      lazyHostingReminderLine(clan, data, "same", "2027-01", null, true)?.label,
    ).toBe(
      {
        attention: "Reminders need attention",
        off: "Reminders off",
        waiting: "Waiting for a check",
      }[health],
    );
  }
});

it("preserves saved settings for a Family clan without a type", () => {
  expect(
    mainHostingReminderLine(clan, overview, [{ ...family[0], type: "" }], true),
  ).toMatchObject({
    label: "Reminders on",
    action: "edit",
  });
});

it("does not count waiting or maintenance checks as confirmed on schedules", () => {
  expect(
    mainHostingReminderSummary([
      {
        label: "Waiting for a check",
        detail: "",
        tone: "muted",
        action: "edit",
      },
      { label: "Clash maintenance", detail: "", tone: "muted", action: "edit" },
    ]),
  ).toBe("2 waiting");
});

it("shows unavailable settings as attention before the default disabled setting", () => {
  const failed: OverviewData = {
    ...overview,
    unavailable: [clan.tag],
    clans: [
      {
        ...overview.clans[0],
        settings: { ...settings, enabled: false, channel_id: "" },
        health: {
          category: "attention",
          label: "Summary unavailable",
          detail: "",
        },
      },
    ],
  };
  expect(mainHostingReminderLine(clan, failed, family, true)).toMatchObject({
    label: "Reminders need attention",
    detail: "Summary unavailable",
    action: "review",
  });
  expect(
    mainHostingReminderLine(clan, failed, family, false)?.action,
  ).toBeNull();
});

it("uses singular and plural attention wording", () => {
  const attention = {
    label: "Reminders need attention",
    detail: "",
    tone: "error" as const,
    action: null,
  };
  expect(mainHostingReminderSummary([attention])).toBe("1 needs attention");
  expect(mainHostingReminderSummary([attention, attention])).toBe(
    "2 need attention",
  );
});

const lazyOwnData: LazyReminderData = {
  settings,
  revision: "r",
  updated_at: null,
  updated_by_name: null,
  season: { id: 1, label: "January", cycle: "2027-01" },
  season_error: null,
  history: [],
  clans: [
    {
      tag: clan.tag,
      name: clan.name,
      own_reminders: true,
      health: "ok",
      detail: "",
      checked_at: null,
      war_end: null,
      latest: null,
    },
  ],
};
it("uses the individual overview health for Lazy own schedules", () => {
  const own = { ...clan, pool: "lazy" } as RosterClan;
  const cases = [
    {
      row: { ...overview.clans[0], settings: { ...settings, channel_id: "" } },
      label: "No reminder channel",
      action: "channel",
    },
    {
      row: { ...overview.clans[0], settings: { ...settings, enabled: false } },
      label: "Reminders off",
      action: "edit",
    },
    {
      row: {
        ...overview.clans[0],
        health: {
          category: "attention" as const,
          label: "Check delivery",
          detail: "",
        },
      },
      label: "Reminders need attention",
      action: "review",
    },
    {
      row: {
        ...overview.clans[0],
        health: {
          category: "pending" as const,
          label: "Waiting for a check",
          detail: "",
        },
      },
      label: "Waiting for a check",
      action: "edit",
    },
    {
      row: {
        ...overview.clans[0],
        health: {
          category: "maintenance" as const,
          label: "Clash maintenance",
          detail: "",
        },
      },
      label: "Clash maintenance",
      action: "edit",
    },
  ];
  for (const { row, label, action } of cases) {
    const current = { ...overview, clans: [row] };
    const line = lazyHostingReminderLine(
      own,
      lazyOwnData,
      "same",
      "2027-01",
      current,
      true,
      family,
    );
    expect(line).toMatchObject({ label, action });
    expect(line?.detail).toMatch(/^Own schedule/);
    expect(
      lazyHostingReminderLine(
        own,
        lazyOwnData,
        "same",
        "2027-01",
        current,
        false,
        family,
      )?.action,
    ).toBeNull();
  }
  expect(
    lazyHostingReminderLine(own, lazyOwnData, "same", "2027-01", null, false),
  ).toMatchObject({
    label: "Reminders on",
    detail: "Own schedule",
    action: null,
  });
});

it("only marks inactive Lazy Family rows after both authorized reads succeeded", () => {
  const own = { ...clan, pool: "lazy" } as RosterClan;
  const absent = { ...overview, clans: [] };
  for (const ownReminders of [true, false]) {
    const data = {
      ...lazyOwnData,
      clans: [{ ...lazyOwnData.clans[0], own_reminders: ownReminders }],
    };
    expect(
      lazyHostingReminderLine(
        own,
        data,
        "same",
        "2027-01",
        absent,
        true,
        family,
      ),
    ).toMatchObject({
      label: "Reminders off",
      detail: "Not active in Family clans",
      action: null,
    });
  }
  for (const unavailable of [[clan.tag], ["clan_identity"]]) {
    expect(
      lazyHostingReminderLine(
        own,
        lazyOwnData,
        "same",
        "2027-01",
        { ...absent, unavailable },
        true,
        family,
      ),
    ).toMatchObject({
      label: "Reminder status unavailable",
      detail: "Own schedule",
      tone: "error",
      action: null,
    });
  }
  for (const writable of [true, false]) {
    expect(
      lazyHostingReminderLine(
        own,
        lazyOwnData,
        "same",
        "2027-01",
        absent,
        writable,
      ),
    ).toMatchObject({
      label: "Reminder status unavailable",
      detail: "Own schedule",
      action: null,
    });
    expect(
      lazyHostingReminderLine(
        own,
        lazyOwnData,
        "same",
        "2027-01",
        null,
        writable,
      ),
    ).toMatchObject({
      label: "Reminders on",
      detail: "Own schedule",
      action: null,
    });
  }
  expect(
    lazyHostingReminderLine(
      own,
      lazyOwnData,
      "same",
      "2027-01",
      null,
      true,
      family,
    )?.label,
  ).toBe("Reminders on");
});

it("uses saved own status in every applicable month, including an untyped Family clan", () => {
  const untyped = [{ ...family[0], type: "" }];
  for (const visibility of ["same", "future"] as const) {
    for (const writable of [true, false]) {
      for (const state of [
        "on",
        "off",
        "channel",
        "attention",
        "pending",
        "maintenance",
        "setup",
      ] as const) {
        const row = {
          ...overview.clans[0],
          settings: { ...settings },
          health: { ...overview.clans[0].health },
        };
        if (state === "off") row.settings.enabled = false;
        if (state === "channel") row.settings.channel_id = "";
        if (state === "attention")
          row.health = {
            category: "attention",
            label: "War log is private",
            detail: "",
          };
        if (state === "pending")
          row.health = {
            category: "pending",
            label: "Awaiting check",
            detail: "",
          };
        if (state === "maintenance")
          row.health = {
            category: "maintenance",
            label: "Clash maintenance",
            detail: "",
          };
        if (state === "setup") {
          row.settings.enabled = false;
          row.settings.channel_id = "";
          row.health.category = "not_configured";
        }
        const current = { ...overview, clans: [row] };
        const main = mainHostingReminderLine(clan, current, untyped, writable)!;
        const own = lazyHostingReminderLine(
          clan,
          lazyOwnData,
          visibility,
          "2027-01",
          current,
          writable,
          untyped,
        )!;
        expect(own).toEqual({
          ...main,
          detail: `Own schedule${main.detail ? ` · ${main.detail}` : ""}`,
        });
        expect(main.label).toBe(
          {
            on: "Reminders on",
            off: "Reminders off",
            channel: "No reminder channel",
            attention: "Reminders need attention",
            pending: "Awaiting check",
            maintenance: "Clash maintenance",
            setup: "Reminders not set up",
          }[state],
        );
        expect(main.icon).toBe(
          {
            on: "bell",
            off: "off",
            channel: "warning",
            attention: "warning",
            pending: "clock",
            maintenance: "clock",
            setup: "off",
          }[state],
        );
        if (!writable) expect(own.action).toBeNull();
      }
    }
  }
});

it("does not promise future shared reminders while their saved switch is off", () => {
  const shared = {
    ...lazyOwnData,
    settings: { ...settings, enabled: false },
    clans: [{ ...lazyOwnData.clans[0], own_reminders: false }],
  };
  expect(
    lazyHostingReminderLine(clan, shared, "future", "2027-01", null, true),
  ).toMatchObject({
    label: "Reminders off",
    detail: "Shared schedule",
    icon: "off",
    action: null,
  });
  expect(
    lazyHostingReminderLine(
      clan,
      { ...shared, settings },
      "future",
      "2027-01",
      null,
      true,
    ),
  ).toMatchObject({
    label: "Starts with January CWL",
    icon: "clock",
    action: null,
  });
});

it("requires both successful reads before removed, Awaiting or inactive Family claims", () => {
  for (const own_reminders of [true, false]) {
    const data = {
      ...lazyOwnData,
      clans: [{ ...lazyOwnData.clans[0], own_reminders }],
    };
    for (const visibility of ["same", "future"] as const) {
      expect(
        lazyHostingReminderLine(
          clan,
          data,
          visibility,
          "2027-01",
          overview,
          true,
          [],
        ),
      ).toMatchObject({
        label: own_reminders
          ? "Not in Family clans"
          : visibility === "same"
            ? "Reminders on"
            : "Starts with January CWL",
        detail: own_reminders ? "No reminders are sent" : "Shared schedule",
      });
      expect(
        lazyHostingReminderLine(
          clan,
          data,
          visibility,
          "2027-01",
          overview,
          true,
          [{ ...family[0], type: "Awaiting" }],
        ),
      ).toMatchObject({
        label: "Reminders off",
        detail: "Awaiting in Family clans",
        action: null,
      });
      // Either failed/unauthorized optional read preserves the Lazy-only status.
      for (const optionalFamily of [null, undefined, []]) {
        expect(
          lazyHostingReminderLine(
            clan,
            data,
            visibility,
            "2027-01",
            null,
            true,
            optionalFamily,
          )?.label,
        ).toBe(
          own_reminders || visibility === "same"
            ? "Reminders on"
            : "Starts with January CWL",
        );
      }
      expect(
        lazyHostingReminderLine(
          clan,
          data,
          visibility,
          "2027-01",
          overview,
          true,
          null,
        )?.label,
      ).toBe(
        own_reminders || visibility === "same"
          ? "Reminders on"
          : "Starts with January CWL",
      );
    }
  }
});

it("places failed reads before membership and keeps known unavailable reasons", () => {
  expect(mainHostingReminderLine(clan, null, [], true)).toMatchObject({
    label: "Reminder status unavailable",
    action: null,
  });
  expect(mainHostingReminderLine(clan, overview, null, true)).toMatchObject({
    label: "Reminder status unavailable",
    action: null,
  });
  for (const unavailable of [[clan.tag], ["clan_identity"]]) {
    expect(
      lazyHostingReminderLine(
        clan,
        lazyOwnData,
        "same",
        "2027-01",
        { ...overview, unavailable },
        true,
        [],
      )?.label,
    ).not.toBe("Not in Family clans");
  }
});

it("keeps future-only hosts visible when the Lazy endpoint lists current hosts only", () => {
  const data = { ...lazyOwnData, clans: [] };
  expect(
    lazyHostingReminderLine(clan, data, "same", "2027-01", null, true),
  ).toBeNull();
  expect(
    lazyHostingReminderLine(clan, data, "future", "2027-01", null, true),
  ).toMatchObject({
    label: "Starts with January CWL",
    detail: "Shared schedule",
    icon: "clock",
  });
  expect(
    lazyHostingReminderLine(
      clan,
      { ...data, settings: { ...settings, enabled: false } },
      "future",
      "2027-01",
      null,
      true,
    ),
  ).toMatchObject({
    label: "Reminders off",
    detail: "Shared schedule",
    icon: "off",
  });
  expect(
    lazyHostingReminderLine(
      clan,
      data,
      "future",
      "2027-01",
      overview,
      true,
      family,
    ),
  ).toMatchObject({
    label: "Reminders on",
    detail: "Own schedule · War start · 12h, 1h before end",
    action: "edit",
  });
  const disabledOwn = {
    ...overview,
    clans: [
      { ...overview.clans[0], settings: { ...settings, enabled: false } },
    ],
  };
  expect(
    lazyHostingReminderLine(
      clan,
      data,
      "future",
      "2027-01",
      disabledOwn,
      true,
      family,
    ),
  ).toMatchObject({
    label: "Starts with January CWL",
    detail: "Shared schedule",
  });
  expect(
    lazyHostingReminderLine(
      clan,
      data,
      "future",
      "2027-01",
      { ...overview, unavailable: ["clan_identity"] },
      true,
      [],
    )?.label,
  ).not.toBe("Not in Family clans");
});

it("keeps Lazy.132, Lazy.133 and Lazy.134 on shared states without Family membership", () => {
  for (const [index, name] of ["Lazy.132", "Lazy.133", "Lazy.134"].entries()) {
    const host = {
      ...clan,
      pool: "lazy",
      name,
      tag: `#HOST${index}`,
    } as RosterClan;
    for (const visibility of ["same", "future"] as const) {
      for (const health of ["ok", "waiting", "attention", "off"] as const) {
        const data = {
          ...lazyOwnData,
          settings: { ...settings, enabled: health !== "off" },
          clans: [
            {
              ...lazyOwnData.clans[0],
              tag: host.tag,
              name,
              own_reminders: false,
              health,
            },
          ],
        };
        const expected =
          health === "off"
            ? "Reminders off"
            : visibility === "future"
              ? "Starts with January CWL"
              : {
                  ok: "Reminders on",
                  waiting: "Waiting for a check",
                  attention: "Reminders need attention",
                }[health];
        for (const unavailable of [undefined, [host.tag], ["clan_identity"]]) {
          const source = { ...overview, clans: [], unavailable };
          for (const members of [[], [{ ...family[0], tag: host.tag }], null]) {
            const line = lazyHostingReminderLine(
              host,
              data,
              visibility,
              "2027-01",
              source,
              true,
              members,
            );
            expect(line?.label).toBe(
              members?.length && !unavailable ? "Reminders off" : expected,
            );
            expect(line?.action).not.toBe("setup");
            if (members?.length && !unavailable)
              expect(line?.detail).toBe("Not active in Family clans");
            else expect(line?.detail).not.toMatch(/Family clans/);
          }
        }
        expect(
          lazyHostingReminderLine(
            host,
            data,
            visibility,
            "2027-01",
            null,
            true,
            [],
          )?.label,
        ).toBe(expected);
      }
    }
  }
});

it("keeps explicit Awaiting evidence when the optional overview is unavailable", () => {
  for (const own_reminders of [true, false]) {
    const data = {
      ...lazyOwnData,
      clans: [{ ...lazyOwnData.clans[0], own_reminders }],
    };
    for (const visibility of ["same", "future"] as const) {
      for (const source of [
        null,
        { ...overview, unavailable: [clan.tag] },
        { ...overview, unavailable: ["clan_identity"] },
      ]) {
        expect(
          lazyHostingReminderLine(
            clan,
            data,
            visibility,
            "2027-01",
            source,
            true,
            [{ ...family[0], type: "Awaiting" }],
          ),
        ).toMatchObject({
          label: "Reminders off",
          detail: "Awaiting in Family clans",
          action: null,
        });
      }
    }
  }
});

it("keeps valid settings and actions when delivery counts or another identity fail", () => {
  for (const unavailable of [
    [clan.tag],
    ["clan_identity"],
    [clan.tag, "clan_identity"],
  ]) {
    for (const enabled of [true, false]) {
      const current = {
        ...overview,
        counts: null,
        unavailable,
        clans: [{ ...overview.clans[0], settings: { ...settings, enabled } }],
      };
      const expected = mainHostingReminderLine(
        clan,
        { ...current, unavailable: [] },
        family,
        true,
      )!;
      expect(mainHostingReminderLine(clan, current, family, true)).toEqual(
        expected,
      );
      expect(
        lazyHostingReminderLine(
          clan,
          lazyOwnData,
          "same",
          "2027-01",
          current,
          true,
          family,
        ),
      ).toEqual({
        ...expected,
        detail: `Own schedule${expected.detail ? ` · ${expected.detail}` : ""}`,
      });
    }
  }
});

it("isolates a malformed summary to its tag and protects identity omissions", () => {
  const other = { ...clan, tag: "#OTHER", name: "Other" };
  const current: OverviewData = {
    ...overview,
    unavailable: [other.tag, "clan_identity"],
    clans: [
      overview.clans[0],
      {
        ...overview.clans[0],
        clan: { ...family[0], tag: other.tag },
        settings: { ...settings, enabled: false, channel_id: "" },
        health: {
          category: "attention",
          label: "Summary unavailable",
          detail: "Could not read this clan’s reminder summary.",
        },
      },
    ],
  };
  expect(mainHostingReminderLine(clan, current, family, true)).toMatchObject({
    label: "Reminders on",
    action: "edit",
  });
  expect(mainHostingReminderLine(other, current, family, true)).toMatchObject({
    label: "Reminders need attention",
    detail: "Summary unavailable",
    action: "review",
  });
  expect(
    mainHostingReminderLine(
      other,
      { ...current, clans: [overview.clans[0]] },
      family,
      true,
    ),
  ).toMatchObject({ label: "Reminder status unavailable", action: null });
});

it("counts unavailable statuses separately from delivery attention", () => {
  expect(
    mainHostingReminderSummary([
      {
        label: "Reminder status unavailable",
        detail: "",
        tone: "error",
        action: null,
      },
      {
        label: "Reminders need attention",
        detail: "Check delivery",
        tone: "error",
        action: "review",
      },
    ]),
  ).toBe("1 unavailable · 1 needs attention");
});
