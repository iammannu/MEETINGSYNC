"""Read-only query layer over one reconciliation result.

The dataset is small and static, so reconciliation runs once at startup and is held in memory. A database
would add setup cost without any benefit here (see README trade-offs).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from app.config import Settings
from app.ingestion.loader import ingest
from app.models.api import (
    ConflictItem,
    DataQualityItem,
    DataQualityResponse,
    MeetingSummary,
    Statistics,
)
from app.models.meeting import Comparison, ReconciliationResult, ReconciliationStatus, UnifiedMeeting
from app.models.records import Severity
from app.reconciliation.engine import reconcile


@dataclass(frozen=True)
class MeetingFilters:
    q: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    source: str | None = None
    reconciliation_status: tuple[ReconciliationStatus, ...] = ()
    has_conflicts: bool | None = None
    requires_review: bool | None = None
    meeting_status: str | None = None
    potential_duplicate: bool | None = None


def _search_text(m: UnifiedMeeting) -> str:
    parts = [
        m.title,
        m.client_name,
        m.client_company,
        m.relationship_owner,
        m.organizer,
        m.location,
        m.status,
        *(s.source_id for s in m.sources),
    ]
    parts += [f.calendar_value for f in m.fields if f.field == "title" and isinstance(f.calendar_value, str)]
    parts += [a for f in m.fields if f.field == "attendees" for a in (f.value or [])]
    return " ".join(p for p in parts if p).lower()


def _matches(m: UnifiedMeeting, f: MeetingFilters) -> bool:
    if f.q and not all(term in _search_text(m) for term in f.q.lower().split()):
        return False
    if f.date_from and (m.meeting_date is None or m.meeting_date < f.date_from):
        return False
    if f.date_to and (m.meeting_date is None or m.meeting_date > f.date_to):
        return False
    if f.source and f.source not in {s.source for s in m.sources}:
        return False
    if f.reconciliation_status and m.reconciliation_status not in f.reconciliation_status:
        return False
    if f.has_conflicts is not None and m.has_conflicts != f.has_conflicts:
        return False
    if f.requires_review is not None and m.requires_review != f.requires_review:
        return False
    if f.meeting_status and (m.status or "").lower() != f.meeting_status.lower():
        return False
    if f.potential_duplicate is not None and bool(m.duplicate_flags) != f.potential_duplicate:
        return False
    return True


def to_summary(m: UnifiedMeeting) -> MeetingSummary:
    return MeetingSummary(
        id=m.id,
        title=m.title,
        client_name=m.client_name,
        client_company=m.client_company,
        relationship_owner=m.relationship_owner,
        organizer=m.organizer,
        meeting_date=m.meeting_date,
        start=m.start,
        end=m.end,
        time_known=m.time_known,
        location=m.location,
        status=m.status,
        sources=m.sources,
        reconciliation_status=m.reconciliation_status,
        match_score=m.match.score if m.match else None,
        has_conflicts=m.has_conflicts,
        conflict_fields=m.conflict_fields,
        requires_review=m.requires_review,
        review_reasons=m.review_reasons,
        potential_duplicate=bool(m.duplicate_flags),
        is_recurring=m.recurring_series is not None
        or any(f.field == "is_recurring" and f.value is True for f in m.fields),
        data_quality_warnings=sum(1 for i in m.data_quality if i.severity != Severity.INFO),
    )


class MeetingService:
    def __init__(self, result: ReconciliationResult) -> None:
        self.result = result
        self._by_id = {m.id: m for m in result.meetings}

    @classmethod
    def from_settings(cls, settings: Settings) -> MeetingService:
        tz = ZoneInfo(settings.default_timezone)
        ingested = ingest(settings.crm_file, settings.calendar_file, tz, settings.internal_domains)
        return cls(reconcile(ingested, settings))

    def list_meetings(self, filters: MeetingFilters) -> list[UnifiedMeeting]:
        return [m for m in self.result.meetings if _matches(m, filters)]

    def get(self, meeting_id: str) -> UnifiedMeeting | None:
        return self._by_id.get(meeting_id)

    def statistics(self) -> Statistics:
        meetings = self.result.meetings
        status_counts = Counter(m.reconciliation_status for m in meetings)
        duplicate_pairs = {
            tuple(sorted((f.record.source_id, f.duplicate_of.source_id))) for m in meetings for f in m.duplicate_flags
        }
        series = {m.recurring_series.series_key for m in meetings if m.recurring_series}
        counts = self.result.record_counts
        return Statistics(
            total_meetings=len(meetings),
            matched=status_counts[ReconciliationStatus.MATCHED],
            probable_matches=status_counts[ReconciliationStatus.PROBABLE_MATCH],
            ambiguous=status_counts[ReconciliationStatus.AMBIGUOUS],
            crm_only=status_counts[ReconciliationStatus.CRM_ONLY],
            calendar_only=status_counts[ReconciliationStatus.CALENDAR_ONLY],
            with_conflicts=sum(m.has_conflicts for m in meetings),
            requiring_review=sum(m.requires_review for m in meetings),
            potential_duplicate_meetings=sum(bool(m.duplicate_flags) for m in meetings),
            potential_duplicate_pairs=len(duplicate_pairs),
            recurring_series=len(series),
            source_records={
                "crm": counts["crm"],
                "calendar": counts["calendar"],
                "total": counts["crm"] + counts["calendar"],
            },
            source_records_accounted_for=sum(len(m.sources) for m in meetings),
            data_quality_issues=self.data_quality().by_severity,
            timezone=self.result.timezone,
            internal_domains=self.result.internal_domains,
        )

    def conflicts(self) -> list[ConflictItem]:
        return [
            ConflictItem(
                meeting_id=m.id,
                meeting_title=m.title,
                meeting_date=m.meeting_date,
                field=f.field,
                label=f.label,
                severity=f.severity,
                crm_value=f.crm_value,
                calendar_value=f.calendar_value,
                selected_value=f.value,
                selected_source=f.selected_source,
                reason=f.reason,
            )
            for m in self.result.meetings
            for f in m.fields
            if f.comparison == Comparison.CONFLICT
        ]

    def data_quality(self) -> DataQualityResponse:
        items = [
            DataQualityItem(**i.model_dump(), meeting_id=m.id) for m in self.result.meetings for i in m.data_quality
        ]
        items += [DataQualityItem(**i.model_dump(), meeting_id=None) for i in self.result.source_issues]
        order = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}
        items.sort(key=lambda i: (order[i.severity], i.source, i.source_id, i.field))
        by_severity = {s.value: sum(1 for i in items if i.severity == s) for s in Severity}
        return DataQualityResponse(total=len(items), by_severity=by_severity, items=items)
