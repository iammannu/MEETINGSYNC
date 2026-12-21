"""Date, time and timestamp parsing with narrow, explicit recovery rules.

Every function returns the parsed value (or None) together with an optional note describing any
interpretation it made, so callers can surface it as a data-quality issue. Nothing is guessed: a value is
recovered only when exactly one reading is possible.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, tzinfo

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_DATE_PARTS = re.compile(r"^(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})$")


@dataclass(frozen=True)
class Parsed[T]:
    value: T | None
    # "recovered" means a non-standard value was interpreted unambiguously; "invalid" means unusable.
    outcome: str = "ok"
    note: str | None = None


def parse_meeting_date(raw: object) -> Parsed[date]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return Parsed(None, "missing", "Meeting date is missing.")
    if not isinstance(raw, str):
        return Parsed(None, "invalid", f"Meeting date has unexpected type {type(raw).__name__}.")
    text = raw.strip()
    if _ISO_DATE.match(text):
        try:
            return Parsed(date.fromisoformat(text))
        except ValueError:
            return Parsed(None, "invalid", f"'{text}' is not a real calendar date.")
    return _recover_date(text)


def _recover_date(text: str) -> Parsed[date]:
    """Recover numeric dates whose year is 4 digits and whose day/month order can be decided.

    Two readings are possible (month-day or day-month). We recover only when exactly one of them is a valid
    date, or when both give the same date (for example 03-03). Otherwise we refuse to guess.
    """
    match = _DATE_PARTS.match(text)
    if not match:
        return Parsed(None, "invalid", f"'{text}' is not a recognisable date.")
    parts = [int(p) for p in match.groups()]
    if len(match.group(1)) == 4:
        year, a, b = parts
    elif len(match.group(3)) == 4:
        a, b, year = parts
    else:
        return Parsed(None, "invalid", f"'{text}' has no 4-digit year; refusing to guess the century.")

    readings = {d for d in (_safe_date(year, a, b), _safe_date(year, b, a)) if d is not None}
    if len(readings) == 1:
        recovered = readings.pop()
        return Parsed(
            recovered,
            "recovered",
            f"Non-standard date '{text}' interpreted as {recovered.isoformat()} "
            "(only one month/day ordering is valid).",
        )
    if not readings:
        return Parsed(None, "invalid", f"'{text}' does not form a valid date in any field order.")
    return Parsed(None, "invalid", f"'{text}' is ambiguous between month/day and day/month; not recovered.")


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_clock_time(raw: object) -> Parsed[time]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return Parsed(None, "missing", "Meeting time is missing.")
    if not isinstance(raw, str):
        return Parsed(None, "invalid", f"Meeting time has unexpected type {type(raw).__name__}.")
    match = _TIME.match(raw.strip())
    if not match:
        return Parsed(None, "invalid", f"'{raw}' is not a recognisable time.")
    hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return Parsed(None, "invalid", f"'{raw}' is outside the valid range for a time of day.")
    return Parsed(time(hour, minute, second))


@dataclass(frozen=True)
class ParsedTimestamp:
    value: datetime | None
    was_offset_aware: bool = False
    outcome: str = "ok"
    note: str | None = None


def parse_timestamp(raw: object, local_tz: tzinfo) -> ParsedTimestamp:
    """Parse an ISO-8601 timestamp into an aware datetime in `local_tz`.

    Naive values are taken to be wall-clock time in `local_tz`, which is a documented assumption.
    Aware values are converted. zoneinfo resolves the UTC offset for that specific date, so DST is
    always applied correctly and never as a fixed offset.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return ParsedTimestamp(None, outcome="missing", note="Timestamp is missing.")
    if not isinstance(raw, str):
        return ParsedTimestamp(None, outcome="invalid", note=f"Timestamp has unexpected type {type(raw).__name__}.")
    try:
        parsed = datetime.fromisoformat(raw.strip())
    except ValueError:
        return ParsedTimestamp(None, outcome="invalid", note=f"'{raw}' is not a valid ISO-8601 timestamp.")

    if parsed.tzinfo is None:
        return ParsedTimestamp(parsed.replace(tzinfo=local_tz))
    local = parsed.astimezone(local_tz)
    note = (
        f"Offset-aware timestamp '{raw}' converted to {local.strftime('%Y-%m-%d %H:%M %Z')} "
        f"(UTC{local.strftime('%z')[:3]}:{local.strftime('%z')[3:]} on that date)."
    )
    return ParsedTimestamp(local, was_offset_aware=True, note=note)
