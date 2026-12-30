"""Pure applicant decision cards shared by Discord delivery and dashboard previews."""

from hikari.impl import (
    ContainerComponentBuilder as Container,
    MediaGalleryComponentBuilder as Media,
    MediaGalleryItemBuilder as MediaItem,
    SectionComponentBuilder as Section,
    TextDisplayComponentBuilder as Text,
    ThumbnailComponentBuilder as Thumbnail,
)

from utils.constants import WU_GREEN, WU_RED
from utils import ticket_decision_content


def components(kind, *, user_id, ticket_type, template, reason=None, testing=False):
    if kind not in {"approve", "deny_fwa", "deny_main", "deny_custom"}:
        raise ValueError("Unsupported decision card kind.")
    approved = kind == "approve"
    item = "approval" if approved else "denial"
    # Test tickets always retain their fixed, isolated copy.
    template = ticket_decision_content.defaults(item) if template is None or testing else template
    ticket_decision_content.validate(item, template)
    sections = template["sections"]
    mention = "@Applicant" if user_id is None else f"<@{int(user_id)}>"
    account = ticket_type == "account"
    if approved:
        body = sections["account_approved" if account else "application_approved"]["body"]
        text = f"{mention} {body}"
        if testing:
            text = f"TEST MODE: Simulated approval.\n{mention} No role, membership, invitation, or permanent history was changed."
    else:
        body = reason if kind == "deny_custom" else sections["fwa_reason" if kind == "deny_fwa" else "main_reason"]["body"]
        opening = sections["account_opening" if account else "application_opening"]["body"]
        text = f"{mention}, {opening}\n\n## **Reason:**\n{body}"
        if testing:
            body = reason or "This is a simulated decision."
            text = f"TEST MODE: Simulated denial.\n{mention} This decision affects only the test ticket.\n\n## **Reason:**\n{body}"
    return [Container(
        accent_color=WU_GREEN if approved else WU_RED,
        components=[
            Section(components=[Text(content=text)], accessory=Thumbnail(
                media="assets/tickets/static/Approved.png" if approved else "assets/tickets/static/Denied.png",
            )),
            Media(items=[MediaItem(media="assets/Green_Footer.png" if approved else "assets/Red_Footer.png")]),
        ],
    )]
