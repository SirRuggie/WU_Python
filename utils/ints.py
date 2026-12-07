"""Integer validation that also accepts Mongo's BSON int64 values."""


def strict_int(value):
    """Accept integer values while keeping booleans invalid."""
    return isinstance(value, int) and not isinstance(value, bool)
