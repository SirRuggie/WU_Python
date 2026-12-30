# Staff decision records

New ticket approvals and denials also post a red/green decision card in the
linked staff thread. It includes the recruit, ticket number/type, decision maker,
decision time, and the custom or standard denial reason. All mentions are disabled:
recording the recruit's identity never pings or adds them to the staff thread.
Application approvals say “Warriors United accepted the recruit.” New-account
approvals say “Staff approved the account.” Editing the applicant's approval
message leaves these staff lines fixed.

The normal decision transition creates a `resolution_effects.staff_notification`
obligation on the existing ticket document. Its state and Discord message ID are
checkpointed independently of the applicant notification. Failed delivery keeps
resolution effects incomplete and uses the existing restart-safe recovery worker.
A stable per-resolution Discord nonce and history lookup suppress repeated sends.

An archived/locked staff thread is opened to deliver the notice. Missing staff
threads follow existing missing-thread handling and are checkpointed as skipped.
Overturns append a new staff record, preserving earlier decisions. The applicant
card's existing replacement behavior is unchanged. Isolated tests use the test
thread and simulated wording, with the same isolated ticket storage.

This applies to decisions made after deployment. Previously completed decisions
are not backfilled or reannounced.

An authorized recruiter's Approve click is the account review confirmation.
At least one current linked Clash account is required. Newly discovered links,
provider warnings, and pending staff-context or identity refreshes do not require
a second click. A failed lookup may use the retained current linked snapshot;
a successful lookup returning no accounts still blocks approval. Historical
player tags alone do not count as linked accounts. Permission, blacklist, and
concurrent-decision checks still apply. Staff-context delivery retries separately.

## Editable decision messages

In the dashboard, open **Ticket settings → Staff responses** and select
**Approval messages** or **Denial messages**. The existing **Recruitment
messages** permission controls access. Approval has separate application and
new-account messages. Denial has an opening line for applications, separate FWA
and Main reasons, and an opening line for new accounts. The application opening
is also used with a custom reason. The applicant mention, the Reason heading,
the stamp, the color and the footer stay fixed. Saved text applies to the next
decision. Only the applicant can be pinged. Test and legacy tickets keep their
standard text.

The first save creates the guild's approval or denial record in
`ticket_decision_templates`, routed with `ticket_setup`. Reads, including
opening the editor, preview and history, do not create a record. Save, reset and
restore use revision checks. If another edit wins, reload and review the newer
version before saving. This adds no index, backfill, migration or ticket fields.

Each run of the resolution effects reads the item once with a short timeout.
The applicant message and staff record use that same version for the denial
reason. If the read fails, times out or returns an invalid item, the entire
item uses the standard text and the warning omits message text. The ticket
stores no text snapshot. If only the staff record fails and staff change the
text before it retries, the retry can use the newer wording.

Recovery checks the saved message ID first. The send uses the stable candidate
nonce for that decision. Discord checks a repeated nonce over a limited window,
and a later message fetch can omit it. When recovery has no usable ID or nonce,
it checks that WU Wizard sent the card, the text starts with the applicant's
mention and the section thumbnail URL ends in the expected stamp filename
(`Approved.png` or `Denied.png`, ignoring CDN query parameters). Legacy cards can
match the old fixed text. A card for the opposite decision cannot match.
[Discord message API](https://github.com/discord/discord-api-docs/blob/main/developers/resources/message.mdx)
[Discord message type](https://discord.js.org/docs/packages/discord-api-types/main/v10/APIBaseMessage%3AInterface)

A code rollback resumes sending standard text and leaves the saved templates
in place. The previous release can find an edited card by its saved ID. Without
that ID, its fixed-text lookup can miss the edited card during a retry or
overturn. Review unresolved effects before resuming them on the previous release.
