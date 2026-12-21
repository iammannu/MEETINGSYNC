"""Normalized source records and data-quality issues."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

SourceName = Literal["crm", "calendar"]


class Severity(str, Enum):
    INFO = "info"  # Missing optional data, placeholders, or a harmless format variation.
    WARNING = "warning"  # A value was recovered or interpreted. A human should confirm it.
    ERROR = "error"  # A value or record could not be used.


class DataQualityIssue(BaseModel):
    source: SourceName
    source_id: str
    field: str
    severity: Severity
    code: str
    message: str
    original_value: Any = None
    normalized_value: Any = None


class MeetingFormat(str, Enum):
    IN_PERSON = "in_person"
    VIRTUAL = "virtual"


class MeetingStatus(str, Enum):
    SCHEDULED = "scheduled"
    TENTATIVE = "tentative"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class NormalizedRecord(BaseModel):
    """One source record after validation and normalization. `raw` is the record exactly as read."""

    source: SourceName
    source_id: str
    raw: dict[str, Any]

    title: str | None = None
    meeting_date: date | None = None
    # Timezone-aware start. None when the date or the time is unknown.
    start: datetime | None = None
    end: datetime | None = None
    start_was_offset_aware: bool = False

    client_name: str | None = None
    client_company: str | None = None
    owner_name: str | None = None  # CRM relationship owner
    organizer_email: str | None = None  # Calendar organizer
    attendee_emails: list[str] = Field(default_factory=list)
    unresolved_attendees: list[str] = Field(default_factory=list)

    location: str | None = None
    meeting_format: MeetingFormat | None = None
    # True when the record describes an internal-only meeting. None when unknown.
    is_internal: bool | None = None
    status: MeetingStatus | None = None
    status_raw: str | None = None
    notes: str | None = None
    is_recurring: bool | None = None
    created_at: datetime | None = None

    issues: list[DataQualityIssue] = Field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"
