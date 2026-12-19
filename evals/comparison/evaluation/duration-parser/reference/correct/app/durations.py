"""Duration helpers."""
from app.units import SECONDS_PER_UNIT

MAX_SECONDS = 365 * 86400
ORDER = ("d", "h", "m", "s")
ASCII_DIGITS = frozenset("0123456789")


def parse_duration(text):
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    if not text:
        raise ValueError("empty duration")
    total = 0
    last = -1
    digits = ""
    for char in text:
        if char in ASCII_DIGITS:
            digits += char
        elif char in SECONDS_PER_UNIT and digits:
            position = ORDER.index(char)
            if position <= last:
                raise ValueError("units must be in descending order, once each")
            last = position
            total += int(digits) * SECONDS_PER_UNIT[char]
            digits = ""
        else:
            raise ValueError("invalid character or unit without digits")
    if digits:
        raise ValueError("digits without a unit")
    if total > MAX_SECONDS:
        raise ValueError("duration is longer than 365 days")
    return total


def format_duration(seconds):
    if not isinstance(seconds, int) or isinstance(seconds, bool):
        raise TypeError("seconds must be an int")
    if seconds < 0 or seconds > MAX_SECONDS:
        raise ValueError("seconds out of range")
    if seconds == 0:
        return "0s"
    parts = []
    for unit in ORDER:
        size = SECONDS_PER_UNIT[unit]
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count}{unit}")
    return "".join(parts)
