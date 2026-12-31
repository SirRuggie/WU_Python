"""Shared ticket read shape across legacy, thread and onboarding runtimes."""

# Field updates preserve this write-only history without loading its snapshots.
RUNTIME_PROJECTION = {"account_identity_audit": 0}
