"""Compatibility fixes for the pinned coc.py release.

coc.py 3.10.0 (and 4.0.0) build ``Clan`` objects with
``data["clanCapital"]["districts"]``. Since 2026-11-25 the official API returns
some clans with a ``clanCapital`` object that has no ``districts`` key. That
raised ``KeyError: 'districts'`` inside ``Client.get_clan`` and broke every
caller (strike scans, clan history, activity polling).

``apply()`` wraps ``coc.Clan._from_data`` so a missing ``districts`` list reads
as empty. All other fields pass through unchanged. Remove this module when an
upstream coc.py release reads the key with ``.get``.
"""

from __future__ import annotations

import coc

_PATCH_FLAG = "_wu_tolerant_capital_districts"


def _with_districts(data: dict) -> dict:
    capital = data.get("clanCapital")
    if isinstance(capital, dict) and capital and not isinstance(capital.get("districts"), list):
        return {**data, "clanCapital": {**capital, "districts": []}}
    return data


def apply() -> None:
    """Install the tolerant ``Clan._from_data``. Safe to call more than once."""
    original = coc.Clan._from_data
    if getattr(original, _PATCH_FLAG, False):
        return

    def _from_data(self, data: dict) -> None:
        return original(self, _with_districts(data))

    setattr(_from_data, _PATCH_FLAG, True)
    _from_data.__wrapped__ = original
    coc.Clan._from_data = _from_data
