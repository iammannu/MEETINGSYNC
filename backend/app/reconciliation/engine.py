"""Reconciliation pipeline: normalized records in, unified meetings out.

Pure and deterministic. It doesn't depend on FastAPI and does no I/O, so it can be tested directly.
"""

from __future__ import annotations

import hashlib
from datetime import time

from app.config import Settings
from app.ingestion.loader import IngestionResult
from app.models.meeting import (
    Comparison,
    ConflictSeverity,
    DuplicateFlag,
    MatchDecision,
    MatchEvaluation,
    ReconciliationResult,
    ReconciliationStatus,
    RecurringSeries,
    SourceRef,
    UnifiedMeeting,
)
from app.models.records import NormalizedRecord, Severity
from app.reconciliation.duplicates import find_duplicates, find_recurring_series
from app.reconciliation.matcher import AssignmentResult, assign
from app.reconciliation.merge import build_fields, record_issues
from app.reconciliation.signals import SignalContext


def meeting_id(*records: NormalizedRecord | None) -> str:
    """Stable ID derived from the member source IDs, independent of input order and run."""
    keys = sorted(r.key for r in records if r)
    return "mtg-" + hashlib.sha1("|".join(keys).encode()).hexdigest()[:10]


def reconcile(ingested: IngestionResult, settings: Settings) -> ReconciliationResult:
    internal = frozenset(ingested.internal_domains)
    ctx = SignalContext(weights=settings.weights, internal_domains=internal)
    assignment = assign(ingested.crm, ingested.calendar, ctx, settings.thresholds)

    crm_by_id = {r.source_id: r for r in ingested.crm}
    cal_by_id = {r.source_id: r for r in ingested.calendar}
    meetings: dict[str, UnifiedMeeting] = {}
    meeting_of: dict[str, str] = {}

    def add(
        crm: NormalizedRecord | None,
        cal: NormalizedRecord | None,
        status: ReconciliationStatus,
        match: MatchEvaluation | None,
        candidates: list[MatchEvaluation],
    ) -> None:
        meeting = _build_meeting(crm, cal, status, match, candidates)
        meetings[meeting.id] = meeting
        for record in (crm, cal):
            if record:
                meeting_of[record.key] = meeting.id

    for pair in assignment.pairs:
        crm, cal = crm_by_id[pair.crm_id], cal_by_id[pair.calendar_id]
        status = (
            ReconciliationStatus.MATCHED
            if pair.decision == MatchDecision.HIGH_CONFIDENCE
            else ReconciliationStatus.PROBABLE_MATCH
        )
        add(crm, cal, status, pair, _competitors(assignment, pair))

    for record in [*ingested.crm, *ingested.calendar]:
        if record.key in meeting_of:
            continue
        crm, cal = (record, None) if record.source == "crm" else (None, record)
        if record.key in assignment.ambiguous:
            candidates = [_as_ambiguous(e) for e in assignment.ambiguous[record.key]]
            add(crm, cal, ReconciliationStatus.AMBIGUOUS, None, candidates)
        else:
            status = ReconciliationStatus.CRM_ONLY if crm else ReconciliationStatus.CALENDAR_ONLY
            closest = assignment.best_by_record.get(record.key)
            if closest and closest.decision != MatchDecision.BELOW_THRESHOLD:
                closest = closest.model_copy(
                    update={
                        "explanation": (
                            f"{closest.explanation} Not selected: the other record was matched to a higher-scoring "
                            "candidate, and a source record can belong to only one meeting."
                        )
                    }
                )
            add(crm, cal, status, None, [closest] if closest else [])

    _attach_duplicates(meetings, meeting_of, ingested, internal, settings)
    _attach_recurring(meetings, meeting_of, ingested.calendar)
    for meeting in meetings.values():
        _finalise_review(meeting)

    ordered = sorted(meetings.values(), key=_order_key)
    return ReconciliationResult(
        meetings=ordered,
        source_issues=ingested.source_issues,
        record_counts={
            "crm": len(ingested.crm),
            "calendar": len(ingested.calendar),
            "crm_raw": ingested.raw_counts.get("crm", 0),
            "calendar_raw": ingested.raw_counts.get("calendar", 0),
        },
        internal_domains=sorted(internal),
        timezone=settings.default_timezone,
    )


def _competitors(assignment: AssignmentResult, chosen: MatchEvaluation) -> list[MatchEvaluation]:
    """Other plausible pairings that involve either record of the chosen match."""
    rivals = [
        e
        for e in assignment.plausible
        if e is not chosen and (e.crm_id == chosen.crm_id or e.calendar_id == chosen.calendar_id)
    ]
    return [
        e.model_copy(
            update={
                "explanation": (
                    f"{e.explanation} Not selected: {chosen.crm_id} + {chosen.calendar_id} scored higher "
                    f"({chosen.score:.0f} vs {e.score:.0f}), and a source record can belong to only one meeting."
                )
            }
        )
        for e in rivals
    ]


def _as_ambiguous(evaluation: MatchEvaluation) -> MatchEvaluation:
    return evaluation.model_copy(
        update={
            "decision": MatchDecision.AMBIGUOUS,
            "explanation": evaluation.explanation
            + " Not merged: another candidate scored within the ambiguity margin.",
        }
    )


def _build_meeting(
    crm: NormalizedRecord | None,
    cal: NormalizedRecord | None,
    status: ReconciliationStatus,
    match: MatchEvaluation | None,
    candidates: list[MatchEvaluation],
) -> UnifiedMeeting:
    fields = build_fields(crm, cal)
    by_name = {f.field: f for f in fields}
    start = (cal.start if cal and cal.start else None) or (crm.start if crm else None)
    conflicts = [f.field for f in fields if f.comparison == Comparison.CONFLICT]
    return UnifiedMeeting(
        id=meeting_id(crm, cal),
        title=by_name["title"].value,
        client_name=by_name["client_name"].value,
        client_company=by_name["client_company"].value,
        relationship_owner=by_name["relationship_owner"].value,
        organizer=by_name["organizer"].value,
        meeting_date=(cal.meeting_date if cal and cal.meeting_date else None) or (crm.meeting_date if crm else None),
        start=start,
        end=cal.end if cal else None,
        time_known=start is not None,
        location=by_name["location"].value,
        meeting_format=by_name["meeting_format"].value,
        status=by_name["status"].value,
        sources=[SourceRef(source=r.source, source_id=r.source_id) for r in (crm, cal) if r],
        reconciliation_status=status,
        match=match,
        competing_candidates=candidates,
        fields=fields,
        has_conflicts=bool(conflicts),
        conflict_fields=conflicts,
        requires_review=False,
        review_reasons=[],
        data_quality=record_issues(crm, cal),
        raw_records={"crm": crm.raw if crm else None, "calendar": cal.raw if cal else None},
    )


def _attach_duplicates(
    meetings: dict[str, UnifiedMeeting],
    meeting_of: dict[str, str],
    ingested: IngestionResult,
    internal: frozenset[str],
    settings: Settings,
) -> None:
    for records in (ingested.crm, ingested.calendar):
        for dup in find_duplicates(records, internal, settings.duplicates):
            first_id, second_id = meeting_of[dup.first.key], meeting_of[dup.second.key]
            for record, other, own_id, other_id in (
                (dup.first, dup.second, first_id, second_id),
                (dup.second, dup.first, second_id, first_id),
            ):
                meetings[own_id].duplicate_flags.append(
                    DuplicateFlag(
                        record=SourceRef(source=record.source, source_id=record.source_id),
                        duplicate_of=SourceRef(source=other.source, source_id=other.source_id),
                        other_meeting_id=other_id,
                        score=dup.score,
                        reasons=dup.reasons,
                        explanation=dup.explanation,
                    )
                )


def _attach_recurring(
    meetings: dict[str, UnifiedMeeting], meeting_of: dict[str, str], calendar: list[NormalizedRecord]
) -> None:
    for key, occurrences in find_recurring_series(calendar).items():
        ids = [r.source_id for r in occurrences]
        series = RecurringSeries(
            series_key=key,
            occurrence_ids=ids,
            explanation=f"{len(ids)} occurrences of the same recurring series ({', '.join(ids)}). Different "
            "dates are separate meetings, not duplicates.",
        )
        for record in occurrences:
            meetings[meeting_of[record.key]].recurring_series = series


def _finalise_review(meeting: UnifiedMeeting) -> None:
    reasons: list[str] = []
    if meeting.reconciliation_status == ReconciliationStatus.PROBABLE_MATCH and meeting.match:
        reasons.append(meeting.match.explanation)
    if meeting.reconciliation_status == ReconciliationStatus.AMBIGUOUS:
        reasons.append("Several plausible cross-source matches scored too close to call; records left unmerged.")
    for f in meeting.fields:
        if f.severity == ConflictSeverity.SIGNIFICANT:
            reasons.append(f"Significant conflict in {f.label.lower()}: {f.reason}")
    for flag in meeting.duplicate_flags:
        reasons.append(f"{flag.record.source_id} may duplicate {flag.duplicate_of.source_id} (same source).")
    for issue in meeting.data_quality:
        if issue.severity in (Severity.WARNING, Severity.ERROR):
            reasons.append(f"Data quality ({issue.source_id} {issue.field}): {issue.message}")
    meeting.review_reasons = reasons
    meeting.requires_review = bool(reasons)


def _order_key(meeting: UnifiedMeeting) -> tuple:
    """Chronological order. Unknown times go to the end of their day, unknown dates to the end of the list."""
    if meeting.start:
        return (0, meeting.start.date().isoformat(), meeting.start.time().isoformat(), meeting.id)
    if meeting.meeting_date:
        return (0, meeting.meeting_date.isoformat(), time.max.isoformat(), meeting.id)
    return (1, "", "", meeting.id)
