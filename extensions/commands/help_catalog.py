"""Single structured catalog for the Components V2 help command.

Keep public command paths here in the same change that adds, renames, or removes
a command. The renderer deliberately stays separate so this inventory can be
tested without constructing Discord components.
"""

from utils.startup import RETIRED_EXTENSIONS


HELP_CATEGORIES = {
    "start": {
        "name": "Start Here",
        "emoji": "🧭",
        "description": "Everyday commands and self-service tools",
        "commands": [
            ("/help", "Open this command guide."),
            ("/ping", "Check whether the bot is online and responding."),
            ("/profile", "Show a Discord user and their linked Clash accounts."),
            ("/roles", "Show a member's server roles."),
            ("/cards", "Update your card collection and find family trade matches."),
            ("/todo", "Show what your linked Clash accounts still need to do."),
            ("/clear-my-dms", "Delete this bot's past messages from your private DM."),
            ("/slap", "Send a playful slap GIF to another member."),
        ],
        "notes": [
            "Use the Roles and clan links channel to manage your roles and open clan links.",
            "Open a user's menu → **Apps** → **View roles**, **View accounts** or **Get User ID**.",
            "Open a message's menu → **Apps** → **Get Message ID**.",
        ],
    },
    "roles": {
        "name": "Roles & Recruits",
        "emoji": "👥",
        "description": "Member roles and recruit onboarding",
        "commands": [
            ("/recruit questions", "Send the recruitment questionnaire to a recruit."),
            ("/warrior setup", "Open the new-member onboarding dashboard."),
        ],
    },
    "manage": {
        "name": "Management", "emoji": "🛡️", "description": "Private dashboards for server staff",
        "commands": [
            ("/manage", "Open the management home, or select a section: Server, Roles, Recruit Gauntlet, FWA, Recruitment Questions, Ticket Settings, Ticket Testing, CWL, or CWL Return Pings."),
            ("/members", "List a clan's current players with Town Hall, clan role, war weight, and linked Discord profiles. Staff only."),
        ],
    },
    "clan_fwa": {
        "name": "Clans & FWA",
        "emoji": "⚔️",
        "description": "Clan information, FWA tools, bases, and LazyCWL",
        "commands": [
            ("/loot-leaderboard", "Show the Gold Rush entrant leaderboard, or family loot when no event exists."),
            ("/goldrush post", "Post the Gold Rush signup and leaderboard. Admin only."),
            ("/goldrush configure", "Preview and confirm event start, duration and score reset. Admin only."),
            ("/goldrush finalize", "Refresh and lock results after the event ends. Admin only."),
            ("/fwa bases", "Select and show an FWA base layout. Works in DMs too."),
            ("/bases-panel", "Post the FWA base panel in this channel. Staff only."),
            ("/fwa chocolate", "Look up a player or clan on FWA Chocolate."),
            ("/fwa links", "Open FWA verification and war-weight links."),
            ("/fwa new-th-upgrade", "Show FWA Town Hall upgrade notes."),
            ("/fwa war-plans", "Generate a war plan for win, loss, blacklist, or mismatch."),
            ("/fwa weight", "Calculate war weight from a storage value."),
        ],
    },
    "tickets_v2": {
        "name": "Tickets",
        "emoji": "🧪",
        "description": "Recruitment tickets, console, history, flags, and administration",
        "commands": [
            ("/tickets approve", "Approve the current thread ticket. Recruiter/Admin only."),
            ("/tickets deny", "Deny the current thread ticket. Recruiter/Admin only."),
            ("/tickets flag-add", "Add or update an applicant flag. Recruiter/Admin only."),
            ("/tickets flag-remove", "Deactivate an applicant flag. Recruiter/Admin only."),
            ("/tickets console", "Post or repair the recruiter console. Admin only."),
        ],
    },
    "cwl": {
        "name": "CWL & Reminders",
        "emoji": "📅",
        "description": "One CWL announcement dashboard plus the separate bonus lottery",
        "commands": [
            ("/lazycwl-bonuses", "Open reviewed CWL bonus draws in the dashboard."),
        ],
    },
    "admin": {
        "name": "Admin Tools",
        "emoji": "🛠️",
        "description": "Bot operations, monitors, diagnostics, and privileged utilities",
        "commands": [
            ("/poll create", "Create a timed poll with named votes. Admin only."),
            ("/poll view", "View recent polls or named voters for one poll. Admin only."),
            ("/poll active", "List polls that are currently open. Admin only."),
            ("/say", "Send a message as the bot. Restricted role only."),
            ("/steal", "Copy an emoji into the bot application."),
            ("/reboot", "Restart the bot process. Owner only."),
        ],
    },
}

# The /cards command is retired along with the Clash of Cards event (see
# utils.startup.RETIRED_EXTENSIONS). Hide its row while the extension is
# switched off; the tuple stays above so re-enabling is a one-line revert
# in startup.py.
if "extensions.commands.cards" in RETIRED_EXTENSIONS:
    HELP_CATEGORIES["start"]["commands"] = [
        row for row in HELP_CATEGORIES["start"]["commands"] if row[0] != "/cards"
    ]


def command_paths() -> set[str]:
    """Return every documented slash-command path."""
    return {
        command
        for category in HELP_CATEGORIES.values()
        for command, _description in category["commands"]
    }
