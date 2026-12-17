"""Canonical member removal wording and streak thresholds, shared with the UI."""
import json
from pathlib import Path

RULES = json.loads(Path(__file__).with_suffix('.json').read_text())
REMOVE_ONE_WARS = RULES['remove_one_wars']
REMOVE_ALL_WARS = RULES['remove_all_wars']
REMOVAL_LINE = RULES['dm_removal']
