"""REST response schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel

from app.models.meeting import ConflictSeverity, ReconciliationStatus, SourceRef
from app.models.records import DataQualityIssue


class HealthResponse(BaseModel):
    status: str
    meetings: int
    source_records: dict[str, int]
    source_errors: list[str]


class MeetingSummary(BaseModel):
    id: str
    title: str | None
    client_name: str | None
    client_company: str | None
    relationship_owner: str | None
    organizer: str | None
    meeting_date: date | None
    start: datetime | None
    end: datetime | None
    time_known: bool
    location: str | None
    status: str | None
    sources: list[SourceRef]
    reconciliation_status: ReconciliationStatus
    match_score: float | None
    has_conflicts: bool
    conflict_fields: list[str]
    requires_review: bool
    review_reasons: list[str]
    potential_duplicate: bool
    is_recurring: bool
    data_quality_warnings: int


class MeetingListResponse(BaseModel):
    total: int
    items: list[MeetingSummary]


class Statistics(BaseModel):
    total_meetings: int
    matched: int
    probable_matches: int
    ambiguous: int
    crm_only: int
    calendar_only: int
    with_conflicts: int
    requiring_review: int
    potential_duplicate_meetings: int
    potential_duplicate_pairs: int
    recurring_series: int
    source_records: dict[str, int]
    source_records_accounted_for: int
    data_quality_issues: dict[str, int]
    timezone: str
    internal_domains: list[str]


class ConflictItem(BaseModel):
    meeting_id: str
    meeting_title: str | None
    meeting_date: date | None
    field: str
    label: str
    severity: ConflictSeverity | None
    crm_value: Any
    calendar_value: Any
    selected_value: Any
    selected_source: str | None
    reason: str


class ConflictListResponse(BaseModel):
    total: int
    items: list[ConflictItem]


class DataQualityItem(DataQualityIssue):
    meeting_id: str | None


class DataQualityResponse(BaseModel):
    total: int
    by_severity: dict[str, int]
    items: list[DataQualityItem]
