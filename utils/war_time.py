"""Shared UTC and persisted war-identity normalization."""
from datetime import timezone


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def war_identity(value):
    """Compare the persisted war start at existing BSON-millisecond precision."""
    value = utc(value)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)
