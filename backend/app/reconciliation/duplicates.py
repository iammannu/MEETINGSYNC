"""Same-source duplicate detection and recurring-series grouping.

This runs separately from cross-source matching and **never merges or deletes anything**. It flags pairs so
a human can decide. Recurring occurrences (same series, different dates) are grouped as a series and never
treated as duplicates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from itertools import combinations

from app.config import DuplicateThresholds
from app.models.records import NormalizedRecord
from app.normalization.text import content_tokens, dice, email_domain, fold, shared_tokens, tokens
from app.reconciliation.signals import location_relation

# Weights for same-source similarity. Time overlap is required before anything is flagged.
_OVERLAP_POINTS = 35
_SAME_ORGANIZER_POINTS = 15
_SHARED_PARTY_POINTS = 25
_TITLE_POINTS = 15
_LOCATION_POINTS = 10
_DESCRIPTION_POINTS = 5


@dataclass(frozen=True)
class DuplicateCandidate:
    first: NormalizedRecord
    second: NormalizedRecord
    score: float
    reasons: list[str]
    explanation: str


def _time_relation(a: NormalizedRecord, b: NormalizedRecord, start_proximity: int) -> tuple[bool, str] | None:
    """Return (overlaps, description), or None if the times can't be compared."""
    if a.start is None or b.start is None:
        return None
    if a.end and b.end:
        overlap = min(a.end, b.end) - max(a.start, b.start)
        if overlap > timedelta(0):
            return True, f"time windows overlap by {int(overlap.total_seconds() // 60)} min"
        gap = int(-overlap.total_seconds() // 60)
        return False, "back-to-back meetings" if gap <= 15 else f"separate time slots ({gap} min apart)"
    gap = int(abs((a.start - b.start).total_seconds()) // 60)
    if gap <= start_proximity:
        return True, f"start times {gap} min apart (no end times to compare)"
    return False, f"start times {gap} min apart"


def _shared_external_party(a: NormalizedRecord, b: NormalizedRecord, internal: frozenset[str]) -> str | None:
    if a.source == "crm":
        if a.client_name and b.client_name and fold(a.client_name) == fold(b.client_name):
            return f"same client ({a.client_name})"
        if a.client_company and b.client_company and fold(a.client_company) == fold(b.client_company):
            return f"same client company ({a.client_company})"
        return None
    external_a = {e for e in a.attendee_emails if email_domain(e) not in internal}
    external_b = {e for e in b.attendee_emails if email_domain(e) not in internal}
    shared = sorted(external_a & external_b)
    return f"shared external attendees ({', '.join(shared)})" if shared else None


def _same_organizer(a: NormalizedRecord, b: NormalizedRecord) -> bool:
    if a.source == "crm":
        return bool(a.owner_name and b.owner_name and fold(a.owner_name) == fold(b.owner_name))
    return bool(a.organizer_email and a.organizer_email == b.organizer_email)


def score_duplicate(
    a: NormalizedRecord, b: NormalizedRecord, internal: frozenset[str], thresholds: DuplicateThresholds
) -> DuplicateCandidate | None:
    if a.meeting_date is None or a.meeting_date != b.meeting_date:
        return None
    relation = _time_relation(a, b, thresholds.start_proximity_minutes)
    if relation is None or not relation[0]:
        return None  # Separate or back-to-back slots are different meetings, even with the same client.

    score, reasons = float(_OVERLAP_POINTS), [relation[1]]
    if _same_organizer(a, b):
        score += _SAME_ORGANIZER_POINTS
        reasons.append("same organizer/owner")
    party = _shared_external_party(a, b, internal)
    if party:
        score += _SHARED_PARTY_POINTS
        reasons.append(party)
    similarity, common = dice(tokens(a.title), tokens(b.title))
    if common:
        score += _TITLE_POINTS * similarity
        reasons.append(f"titles share: {', '.join(common)}")
    if location_relation(a.location, b.location) in ("same", "contained", "similar"):
        score += _LOCATION_POINTS
        reasons.append("compatible locations")
    common_desc = shared_tokens(content_tokens(a.notes), content_tokens(b.notes))
    if common_desc:
        score += min(_DESCRIPTION_POINTS, len(common_desc) * _DESCRIPTION_POINTS / 3)
        reasons.append(f"descriptions share: {', '.join(common_desc)}")

    score = round(min(score, 100.0), 1)
    if score < thresholds.potential_duplicate:
        return None
    return DuplicateCandidate(a, b, score, reasons, _explain(a, b))


def _explain(a: NormalizedRecord, b: NormalizedRecord) -> str:
    older, newer = sorted((a, b), key=lambda r: (r.created_at is None, r.created_at, r.source_id))
    text = (
        f"{a.source_id} and {b.source_id} overlap on the same day with the same participants. They may be a "
        "duplicate booking, or a reschedule where the original was never removed."
    )
    if older.created_at and newer.created_at and older.start and newer.start and older.start != newer.start:
        days = (newer.created_at - older.created_at).days
        text += (
            f" {newer.source_id} was created {days} day(s) after {older.source_id} and starts at "
            f"{newer.start:%H:%M} instead of {older.start:%H:%M}."
        )
    return text + " Both records are kept; a human should decide which one is current."


def find_duplicates(
    records: list[NormalizedRecord], internal: frozenset[str], thresholds: DuplicateThresholds
) -> list[DuplicateCandidate]:
    ordered = sorted(records, key=lambda r: r.source_id)
    found = [score_duplicate(a, b, internal, thresholds) for a, b in combinations(ordered, 2)]
    return sorted((d for d in found if d), key=lambda d: (-d.score, d.first.source_id, d.second.source_id))


def find_recurring_series(records: list[NormalizedRecord]) -> dict[str, list[NormalizedRecord]]:
    """Group recurring calendar events that are occurrences of the same series.

    The key is the normalized title plus the organizer. Occurrences on different dates are expected and are
    *not* duplicates. Only groups with two or more occurrences are returned.
    """
    groups: dict[str, list[NormalizedRecord]] = {}
    for record in records:
        if record.is_recurring and record.title:
            key = f"{fold(record.title)}|{record.organizer_email or ''}"
            groups.setdefault(key, []).append(record)
    return {
        k: sorted(v, key=lambda r: (r.start is None, r.start, r.source_id))
        for k, v in sorted(groups.items())
        if len(v) > 1
    }
