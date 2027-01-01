# Declaration location loading polish

Queued in Claude smoke 280 and scoped for review in entry 282. This frontend-only change replaces provisional zero counts with Checking locations while assigned accounts lack checked location records. Settled incomplete results say Locations unavailable. Confirmed counts remain visible during refresh, and a confirmed zero remains a real zero.

The same derived checking count drives the pool-wide Ping control, clan readiness labels, summary and pool tabs. Live preview is disabled while that pool has unknown locations; Copy mentions is disabled for an incomplete clan. Existing notification confirmation, receipts, authorization, destinations, channel picker and transport are unchanged. No API calls or polling were added.

Checks: pending to ready, settled unavailable, cached refresh and confirmed zero; no live preview while partially unknown; 1,360 frontend tests across 242 files, 31 focused cases and TypeScript/build; three mutants caught (provisional Ping zero, provisional clan zero, enabling Ping with some unknown accounts). Isolated read-only fixture states pending/unavailable/recovered pass at 320/360/390/1440 with no overflow or non-GET calls and 44px affected controls. Narrow/wide screenshots visually reviewed. No live Discord delivery is tested or claimed.

Ruggie approved release directly in this Codex chat (thread `01a15eb6-0df0-75d0-98d9-a660b07086c2`), not in Claude’s chat: ‘You are authorized for release’. PR136 merged as `83cf5fcbd03284e8c0bd880be67622f77c9376bc`, tagged `declaration-loading-1`. Frontend activation passed. Public entry `assets/index-p3ueJ-cO.js` SHA256 `7ee6f7edb8e6202668aaebef7dd7b43be412c584f9521561fbebd0b739d81db2` and affected ArrivalCheck/RosterWorkspace assets match the immutable release manifest. Fresh SQLite backup/integrity and Mongo isolated restore passed. Exact protected counts: 3,560 active strikes, 301 accounts, 582 strike profiles, 274 eligible accounts and 479 member profiles; protected digests unchanged. Backend PID 1327025 and bot PID 1326839/invocations unchanged; no restart, rollback, database restore or agent production writes. Rollback frontend a700 remains retained. Evidence `.local/declaration-loading-release`. Claude read-only smoke 285 passed: current frontend, unchanged backend/bot and public entry hash matched. At 360 px, samples every 150 ms for 20 seconds showed no Ping label until 4.9 seconds, then 72 missing and later 71; neither provisional `Ping 0` nor `0/30` appeared. Requests stayed below HTTP 400, and 360/1440 px had no overflow. One earlier `Todo clan history unavailable: NetworkTimeout` journal warning at 07:58:37 predates this release; no traceback. `Checking locations…` and `Locations unavailable` were not observed live and remain fixture-only evidence. Nothing was pressed or written.

Review preview: port 44581, `declaration-extras-preview.html?locations=pending` (or `unavailable`; Refresh recovers loaded data), entry `declaration-extras-preview-S1xcfTHB.js`, SHA256 `1d5751d0fdd0a491930f1ffbdef921359ed331b72b1cf5c89066668601c3a8c3`. Evidence `.local/loading-layout`, `.local/full-fe-release.log`, `.local/build-ready.log`, `.local/mutants.json`. Pre-release public page/roster asset hashes matched nickname-review-1. Final public hashes match the activated manifest; smoke limits are recorded above.

## Load path and spin status (2026-12-02)

The roster read uses `background=1`. Follow-ups read only `arrival-check`
and retain the loaded roster, publication and export preview. A changed
source or publication version triggers a full read before the page combines
the results.

Each hosting clan has a spin status and check age at the top of its pool.
The `cwl_clans` field comes from saved participation sync state. Observations
can be up to 15 minutes behind the game, and the field is empty when sync
is off and there are no saved observations for the season and cycle.

## One section per clan (2026-12-02)

The top spin list is removed. A closed row shows the clan status and a muted
line for in-clan count, nonzero extras and check age. Sort on full reads and
pool changes, and preserve order during location follow-ups.

Clan cards use neutral surfaces. Status colour appears on the edge and status
word. Saved CWL started or ended uses the existing muted surface.

Staff can select Didn't join on a missing player row or in its profile popup. The card moves that player to the collapsed Didn't join line.

Each clan row has an Open ↗ link to the clan in Clash of Clans (2026-12-02); it does not toggle the card.

## Declaration member check recovery (2027-01-01, batch 413)

The initial Declaration load requests publication state without announcement
image receipts. Its roster and export data use the displayed draft or
publication basis, and export previews run outside the writer queue on a
query-only snapshot. For the Lazy member check, the displayed basis, current
roster revision and filler marks come from one committed snapshot. The server
still checks the revision again before returning member results.

A member check that returns 409 repeats once after this page's local mark saves
end. The second read uses the member data already fetched by the server and
has its own request timeout. Refresh stays pending until it receives the
actual result. A changed season, newer refresh or closed page cancels stale
work. This recovery does not repeat a write or send.

At 360×800, the first clan card appeared after 7.33 s in the baseline and
0.76 s in the candidate. At 1440×1000, it appeared after 7.37 s and 0.64 s.
Both isolated browser runs use a 6.4 s full-publication receipt delay and a
5.5 s synthetic save transaction. The candidate showed the first card before
the writer finished. Both fixture Refresh checks sent one forced member read
and then one cached read after 409. The success and failure variants ended
after the second request. Publish still requested the full publication.
The fixture counts and filler marks stayed equal. These are fixture timings.
