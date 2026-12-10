from decimal import Decimal

MAX_LOGGED_BODY_CHARS = 2000


def decimal_to_str(value: Decimal) -> str:
    """Serialize a Decimal in fixed-point notation, without losing precision.

    `str(Decimal("10") / Decimal("0.5"))` produces "2E+1"; this returns "20".
    """
    return format(value, "f")


def truncate_for_log(text: str) -> str:
    """Cap a received payload so a huge message cannot flood the logs."""
    if len(text) > MAX_LOGGED_BODY_CHARS:
        return text[:MAX_LOGGED_BODY_CHARS] + "...(truncated)"
    return text
