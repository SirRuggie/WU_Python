from datetime import datetime, timedelta, timezone

import pytest

from utils.cwl_strike_rollout import cwl_strikes_enabled_for


EFFECTIVE_AT = datetime(2026, 12, 22, 19, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize("setting", [None, "", "invalid", "2026-12-22T19:30:00", "2026-12-22T14:30:00-05:00"])
def test_missing_or_non_utc_configuration_fails_closed(monkeypatch, setting):
    if setting is None:
        monkeypatch.delenv("CWL_STRIKES_EFFECTIVE_AT", raising=False)
    else:
        monkeypatch.setenv("CWL_STRIKES_EFFECTIVE_AT", setting)

    assert not cwl_strikes_enabled_for(EFFECTIVE_AT + timedelta(days=1))


def test_events_must_have_a_timezone_and_be_strictly_after_activation(monkeypatch):
    monkeypatch.setenv("CWL_STRIKES_EFFECTIVE_AT", "2026-12-22T19:30:00Z")

    assert not cwl_strikes_enabled_for(EFFECTIVE_AT - timedelta(seconds=1))
    assert not cwl_strikes_enabled_for(EFFECTIVE_AT)
    assert not cwl_strikes_enabled_for(datetime(2026, 12, 23))
    assert cwl_strikes_enabled_for(EFFECTIVE_AT + timedelta(seconds=1))
