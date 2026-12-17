# ClashKing to ClashPerk link sync

This maintenance script reads an operator-supplied Warriors United member file,
reads each member's ClashKing player tags and copies only tags that ClashPerk
currently leaves unlinked. ClashPerk owns the authoritative link. A tag already
linked there to any user is skipped. The script calls the existing public link
helpers and processes one member at a time, with two seconds between members.

Every production invocation needs Ruggie's separate authorization, including a
dry run. Building and testing this script does not authorize a production run.
Shaka exports the current roster read only immediately before the authorized
dry run. The script uses no Discord token or Discord REST operation.

## Member file

`--members-file` is required and accepts UTF-8 JSON in this form:

```json
[
  {"discord_id": "123456789012345678", "is_bot": false},
  {"discord_id": "223456789012345678", "is_bot": true}
]
```

The exporter must supply a complete current roster for guild
`644963518025826315`. File validation checks structure and canonical numeric
snowflake strings. It cannot establish roster freshness, completeness or guild
membership. Bot rows are skipped. An empty list, malformed JSON, missing fields,
non-numeric ID or duplicate ID is rejected before credentials, clients or provider
calls. Duplicate IDs are rejected even when one of the rows is a bot.

Use a fresh, existing Git-ignored `.local/` directory in the intended checkout
for the reports. Report files must be new and untracked. Paths outside `.local/`,
tracked paths, symbolic-link directories and existing names are refused. The
script writes a same-directory mode `0600` temporary file, flushes and fsyncs it,
then publishes it with Linux `renameat2(RENAME_NOREPLACE)` and fsyncs the directory.
The final name appears atomically with complete bytes and never replaces an
existing file or symbolic link. The temporary file is opened before clients or
provider calls, so a known unwritable destination fails before processing.
Unsupported rename behavior fails closed.
Credentials use the existing `MONGODB_URI`, `CLASHKING_API_TOKEN` and
`CLASHPERK_PASSKEY` environment configuration. The CLI loads the usual `.env`
after validating its input and confirmation. For apply, stderr prints the
resolved Mongo route, the human guild label "Warriors United" and the operator’s
non-secret ClashPerk account label before opening the client. Stdout contains
only aggregate counts. The label is supplied by the operator and is not an
independently verified provider identity. Do not put credentials into that label.

## Modes and commands

The following commands are examples for Ruggie to approve individually. Replace
the roster/report paths with the actual private files exported for that run.
Run from the intended checked-out revision.

Dry run, the default mode:

```bash
./.venv/bin/python -m tools.maintenance.clashperk_link_sync \
  --members-file .local/link-sync-members.json \
  --dry-run \
  --report .local/link-sync-dry-run.json
```

A dry run calls no `create_link` and sends no link-creation `POST /links`.
The reused ClashKing read helper sends its query as an HTTP POST, and the
ClashPerk token helper may authenticate with an HTTP POST. These operations read
links or authenticate. Dry-run receipts are written separately in the script's
progress collection and never mark real member progress or reserve a link.
An existing unresolved link receipt is reported as `unknown`, not `would_link`.

A one-link test, after separate approval:

```bash
./.venv/bin/python -m tools.maintenance.clashperk_link_sync \
  --members-file .local/link-sync-members.json \
  --apply --yes --max-writes 1 \
  --clashperk-account 'Warriors United' \
  --report .local/link-sync-one-link.json
```

Full run, after separate approval:

```bash
./.venv/bin/python -m tools.maintenance.clashperk_link_sync \
  --members-file .local/link-sync-members.json \
  --apply --yes \
  --clashperk-account 'Warriors United' \
  --report .local/link-sync-full.json
```

`--apply` requires both `--yes` and a non-secret `--clashperk-account` label.
`--max-writes N` stops after N confirmed or potentially accepted link POSTs.
An uncertain result consumes a slot even when the helper cannot prove a POST was
sent. A capped run stops immediately on that result. Confirmed rejections and
pre-write unavailability do not consume a slot. The cap applies to one invocation;
a later invocation is a new production run requiring separate authorization.

`--delay` defaults to `2` seconds between members. `--max-failures` defaults to
`10` consecutive member read failures, including an unavailable helper ownership
precheck. A successful member resets that consecutive failure count. A failed
member is saved as `retry_later`; other members can continue until the limit.
ClashPerk owner lookups contain at most 100 tags per batch. Malformed ownership
responses fail closed and produce no link call.

## Receipts, resume and uncertainty

`utils/clashperk_link_sync.py` owns all progress in the `clashperk_link_sync`
Mongo route, default `settings.clashperk_link_sync`. It uses majority writes,
the existing `_id` uniqueness, and no TTL index. It changes no schema in an
existing collection. A bounded run document records mode, target, counts, state,
elapsed time and
the private detail file’s `.local/` path and SHA-256. The full file is published
before that final Mongo receipt. The hash covers its exact UTF-8 bytes.
Full per-member details and the `would_link`, `cp_other_owner`, `rejected` and
`unknown` lists are stored in the private JSON report, using tags and member
mention form. If publication fails or is interrupted, the run is never marked
complete; any apply progress already written stays available.
Apply member documents record tags, per-tag statuses and attempt time. A dry run
creates exactly one separate run document with its summary and no member or tag
progress documents. This keeps large roster results below Mongo’s document-size
limit.

An apply lease excludes a second active process. A crash may leave the lease
for up to three minutes. After expiry a new run may take it over. Before each
link call the store inserts a permanent receipt keyed by the player tag with
status `unknown` and conservative `wrote=True`. This means a POST may have been
attempted, including a crash before its outcome can be stored. The receipt has
the current `run_id` and is durable before the provider helper is called. A
confirmed pre-write failure or refusal records `wrote=False`.
If the process crashes, is cancelled or cannot store the final result, a future
run will not call the helper for that tag. Two members with the same ClashKing
tag share that fence, so a reordered file cannot retry it. The helper also
checks ClashPerk again immediately before attempting its write.

A restart skips member documents already `done` and processes unfinished or
`retry_later` members. `--recheck` allows rereading completed members, but never
retries a permanent `unknown`, `linked`, `rejected` or `invalid` tag receipt.
Only a confirmed `unavailable` result may be reserved again, since that status
proves the helper did not send a link POST. A crash before it records that proof
stays conservatively `unknown`.

The stdout summary contains only aggregate counts. `previously_linked` identifies
a completed receipt from an earlier run; it does not count as a new write.
A result’s `wrote=True` means a confirmed or uncertain attempt in the current
invocation. Prior-run receipts are marked separately with `wrote=False` in that
new report. The private JSON file includes conflict, rejection and unknown lists
using player tags and Discord mention form. The run document contains aggregate
counts, its target and the detail path/hash; it does not duplicate the full
roster or review list. Provider response bodies, exceptions, tokens and
secret-bearing URLs are suppressed by the script around the reused helpers.

There is no automatic rollback. Confirmed writes and uncertain attempts are
listed in the private report and apply progress receipts. If the file is missing,
read `kind=tag`, `run_id=<run>` and `wrote=True` receipts from the script’s
collection to recover every potentially attempted or created link. Those rows
are the rollback audit record; the script never removes provider links. An
`unknown` needs a separate manual read/check before
any decision to change a provider link. The script offers no option to clear or
retry that receipt.

## Fixture validation

The fixture suite covers authoritative existing owners, a single missing link,
uncertainty across restart/recheck/member order, cancellation after reservation,
dedicated dry-run receipts, capped runs, failure pacing, concurrent reservation,
lease takeover, input validation and safe diagnostics. Provider responses and
Mongo behavior use fakes. No validation run calls a provider or production Mongo.
