"""Reconciliation output: unified meetings, match explanations and field-level provenance."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.records import DataQualityIssue, SourceName


class SignalOutcome(str, Enum):
    SUPPORT = "support"
    CONTRADICT = "contradict"
    NEUTRAL = "neutral"  # Both values present, but they neither support nor contradict.
    MISSING = "missing"  # At least one side lacks the data, so no evidence either way.


class FeatureContribution(BaseModel):
    feature: str
    label: str
    points: float
    max_points: float
    outcome: SignalOutcome
    detail: str


class MatchDecision(str, Enum):
    HIGH_CONFIDENCE = "high_confidence"
    NEEDS_REVIEW = "needs_review"
    AMBIGUOUS = "ambiguous"
    BELOW_THRESHOLD = "below_threshold"


class MatchEvaluation(BaseModel):
    crm_id: str
    calendar_id: str
    score: float
    decision: MatchDecision
    contributions: list[FeatureContribution]
    supporting: list[str]
    contradicting: list[str]
    missing: list[str]
    explanation: str


class ReconciliationStatus(str, Enum):
    MATCHED = "matched"  # Cross-source match, high confidence.
    PROBABLE_MATCH = "probable_match"  # Cross-source match proposed, but a human should confirm it.
    AMBIGUOUS = "ambiguous"  # Competing candidates. Left unmerged on purpose.
    CRM_ONLY = "crm_only"
    CALENDAR_ONLY = "calendar_only"


class Comparison(str, Enum):
    AGREE = "agree"
    COMPATIBLE = "compatible"  # Different text, same meaning (for example a more specific location).
    CONFLICT = "conflict"
    CRM_ONLY = "crm_only"
    CALENDAR_ONLY = "calendar_only"
    MISSING = "missing"


class ConflictSeverity(str, Enum):
    MINOR = "minor"
    SIGNIFICANT = "significant"


class FieldProvenance(BaseModel):
    field: str
    label: str
    value: Any = None
    selected_source: SourceName | Literal["both"] | None = None
    crm_value: Any = None
    calendar_value: Any = None
    crm_original: Any = None
    calendar_original: Any = None
    comparison: Comparison
    severity: ConflictSeverity | None = None
    reason: str
    normalization_notes: list[str] = Field(default_factory=list)


class SourceRef(BaseModel):
    source: SourceName
    source_id: str


class DuplicateFlag(BaseModel):
    record: SourceRef
    duplicate_of: SourceRef
    other_meeting_id: str
    score: float
    reasons: list[str]
    explanation: str


class RecurringSeries(BaseModel):
    series_key: str
    occurrence_ids: list[str]
    explanation: str


class UnifiedMeeting(BaseModel):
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
    meeting_format: str | None
    status: str | None
    sources: list[SourceRef]
    reconciliation_status: ReconciliationStatus
    match: MatchEvaluation | None = None
    competing_candidates: list[MatchEvaluation] = Field(default_factory=list)
    fields: list[FieldProvenance]
    has_conflicts: bool
    conflict_fields: list[str]
    requires_review: bool
    review_reasons: list[str]
    data_quality: list[DataQualityIssue]
    duplicate_flags: list[DuplicateFlag] = Field(default_factory=list)
    recurring_series: RecurringSeries | None = None
    raw_records: dict[str, dict[str, Any] | None]


class ReconciliationResult(BaseModel):
    meetings: list[UnifiedMeeting]
    source_issues: list[DataQualityIssue]
    record_counts: dict[str, int]
    internal_domains: list[str]
    timezone: str
