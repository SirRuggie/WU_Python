"""Keep exact-type checks confined to reviewed non-Mongo boundaries."""

import ast
from collections import Counter
from pathlib import Path

import pytest

# Request JSON and SQLite/API values retain their existing exact-type contracts.
# A new check, or a duplicate in a Mongo path, requires a provenance review.
SAFE_CHECKS = {
    "utils/card_scan.py": ["type(record.source_index) is not int"],
    "cwl_web/manage_operations.py": ["type(value) is not int"],
    "cwl_web/text_commands.py": [],
    "cwl_web/manage_bridge.py": ["type(body.get('version')) is not int"],
    "utils/strike_store.py": ["type(strike_limit) is not int"],
    "cwl_web/th_upgrade_alerts.py": [],
    "extensions/tasks/cwl_reminder.py": [],
    "extensions/warrior/profile_dashboard.py": [],
    "utils/cwl_campaign.py": ["type(limit) is not int"],
    "utils/cwl_dashboard_state.py": [
        "type(pointer[1]) is not int",
        "type(pointer[0]) is not int",
        "type(row[2]) is not int",
    ],
    "utils/cwl_post_update_store.py": [
        "type(guild_id) is not int",
        "type(user_id) is not int",
    ]
    * 2,
    "utils/maintenance_alert_store.py": [],
    "utils/manage_operations_runtime.py": [],
    "utils/manage_web_worker.py": [],
    "utils/member_profile_runs.py": [],
    "utils/player_activity_history.py": [],
    "utils/player_activity_polling.py": [
        "type(new_level) is not int",
        "type(count) is not int",
    ],
    "utils/player_activity_projection.py": [],
    "utils/player_activity_signals.py": [],
    "utils/server_roles.py": [
        "type(item['order']) is not int",
        "type(expected_revision) is not int",
    ],
    "utils/strike_activity_projection.py": [],
    "utils/town_halls.py": [
        "type(level) is not int",
        "type(reviewed_revision) is not int",
    ],
    "utils/text_commands.py": [],
    "utils/ticket_settings.py": [],
    "utils/world_clock_store.py": [],
}


def test_exact_integer_checks_stay_at_reviewed_boundaries():
    root = Path(__file__).resolve().parents[1]
    for filename, allowed in SAFE_CHECKS.items():
        found = []
        for node in ast.walk(ast.parse((root / filename).read_text())):
            if not isinstance(node, ast.Compare):
                continue
            operands = [node.left, *node.comparators]
            checks_type = any(
                isinstance(item, ast.Call)
                and isinstance(item.func, ast.Name)
                and item.func.id == "type"
                for item in operands
            )
            has_int = any(
                isinstance(item, ast.Name) and item.id == "int"
                for item in ast.walk(node)
            )
            if checks_type and has_int:
                found.append(ast.unparse(node))
        assert Counter(found) == Counter(allowed), filename


def test_guard_rejects_a_new_exact_integer_check(monkeypatch):
    original = Path.read_text

    def read_text(path, *args, **kwargs):
        source = original(path, *args, **kwargs)
        if path.name == "player_activity_signals.py":
            source += "\nassert type(mongo_value) is int\n"
        return source

    monkeypatch.setattr(Path, "read_text", read_text)
    with pytest.raises(AssertionError, match="player_activity_signals.py"):
        test_exact_integer_checks_stay_at_reviewed_boundaries()
