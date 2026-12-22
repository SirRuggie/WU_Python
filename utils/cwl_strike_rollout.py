"""Forward-only eligibility for CWL strike recording."""

import os
from datetime import datetime, timedelta


def cwl_strikes_enabled_for(when: datetime) -> bool:
    """Allow only events strictly after the configured UTC activation instant."""
    try:
        effective_at = datetime.fromisoformat(os.environ.get("CWL_STRIKES_EFFECTIVE_AT", ""))
    except ValueError:
        return False

    return (
        effective_at.utcoffset() == timedelta(0)
        and when.utcoffset() is not None
        and when > effective_at
    )
