"""Small, explicit input validation for query strings and JSON bodies."""

from datetime import datetime, timedelta, timezone


class InvalidParameter(ValueError):
    """Turned into a 400 response with code 'invalid_parameter'."""


def int_param(args, name, default, low, high):
    raw = args.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise InvalidParameter(f"'{name}' must be a whole number") from None
    if not low <= value <= high:
        raise InvalidParameter(f"'{name}' must be between {low} and {high}")
    return value


def number_param(args, name, default, low, high):
    raw = args.get(name)
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        raise InvalidParameter(f"'{name}' must be a number")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise InvalidParameter(f"'{name}' must be a number") from None
    if not low <= value <= high:
        raise InvalidParameter(f"'{name}' must be between {low} and {high}")
    return value


def choice_param(args, name, choices, default=None):
    value = args.get(name)
    if value is None or value == "":
        return default
    if value not in choices:
        raise InvalidParameter(f"'{name}' must be one of: {', '.join(choices)}")
    return value


def bool_param(args, name, default):
    value = args.get(name, default)
    if isinstance(value, bool):
        return value
    if str(value).lower() in ("1", "true", "yes"):
        return True
    if str(value).lower() in ("0", "false", "no"):
        return False
    raise InvalidParameter(f"'{name}' must be true or false")


def since_minutes(minutes):
    """ISO timestamp for 'minutes ago' (UTC), matching how timestamps are stored."""
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(
        timespec="milliseconds")
