"""Per-source record normalization. Pure functions: raw dict in, NormalizedRecord out."""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any

from app.models.records import (
    DataQualityIssue,
    MeetingFormat,
    MeetingStatus,
    NormalizedRecord,
    Severity,
    SourceName,
)
from app.normalization.dates import parse_clock_time, parse_meeting_date, parse_timestamp
from app.normalization.text import (
    clean_text,
    email_domain,
    infer_format_from_location,
    is_placeholder_name,
    normalize_email,
)

_STATUS_ALIASES = {
    "scheduled": MeetingStatus.SCHEDULED,
    "tentative": MeetingStatus.TENTATIVE,
    "confirmed": MeetingStatus.CONFIRMED,
    "accepted": MeetingStatus.CONFIRMED,
    "completed": MeetingStatus.COMPLETED,
    "held": MeetingStatus.COMPLETED,
    "cancelled": MeetingStatus.CANCELLED,
    "canceled": MeetingStatus.CANCELLED,
}

_CRM_FORMATS = {
    "in-person": MeetingFormat.IN_PERSON,
    "in person": MeetingFormat.IN_PERSON,
    "virtual": MeetingFormat.VIRTUAL,
}


class _IssueCollector:
    def __init__(self, source: SourceName, source_id: str) -> None:
        self.source, self.source_id = source, source_id
        self.issues: list[DataQualityIssue] = []

    def add(
        self, field: str, severity: Severity, code: str, message: str, original: Any = None, normalized: Any = None
    ) -> None:
        self.issues.append(
            DataQualityIssue(
                source=self.source,
                source_id=self.source_id,
                field=field,
                severity=severity,
                code=code,
                message=message,
                original_value=original,
                normalized_value=normalized.isoformat() if hasattr(normalized, "isoformat") else normalized,
            )
        )


def _status(raw: object, issues: _IssueCollector) -> MeetingStatus | None:
    text = clean_text(raw)
    if text is None:
        issues.add("status", Severity.INFO, "missing_status", "Status is missing.")
        return None
    status = _STATUS_ALIASES.get(text.lower())
    if status is None:
        issues.add(
            "status", Severity.WARNING, "unknown_status", f"Unrecognised status '{text}'; treated as unknown.", text
        )
    return status


def _created_at(raw: object, local_tz: tzinfo) -> datetime | None:
    return parse_timestamp(raw, local_tz).value


def normalize_crm_record(
    source_id: str, raw: dict[str, Any], local_tz: tzinfo, internal_domains: list[str]
) -> NormalizedRecord:
    issues = _IssueCollector("crm", source_id)

    title = clean_text(raw.get("subject"))
    if title is None:
        issues.add("subject", Severity.INFO, "missing_title", "Subject is missing.")

    parsed_date = parse_meeting_date(raw.get("meeting_date"))
    if parsed_date.outcome == "recovered":
        issues.add(
            "meeting_date",
            Severity.WARNING,
            "date_recovered",
            parsed_date.note or "",
            raw.get("meeting_date"),
            parsed_date.value,
        )
    elif parsed_date.outcome in ("missing", "invalid"):
        issues.add(
            "meeting_date",
            Severity.ERROR,
            f"date_{parsed_date.outcome}",
            f"{parsed_date.note} The meeting date is unknown.",
            raw.get("meeting_date"),
        )

    parsed_time = parse_clock_time(raw.get("meeting_time"))
    if parsed_time.outcome == "missing":
        issues.add(
            "meeting_time",
            Severity.INFO,
            "time_missing",
            "Meeting time is missing. The start time is unknown, not midnight.",
        )
    elif parsed_time.outcome == "invalid":
        issues.add("meeting_time", Severity.WARNING, "time_invalid", parsed_time.note or "", raw.get("meeting_time"))

    start = None
    if parsed_date.value and parsed_time.value:
        # Naive CRM times are local wall-clock times (documented assumption). Attaching the zone lets
        # zoneinfo pick EST or EDT for that date.
        start = datetime.combine(parsed_date.value, parsed_time.value, tzinfo=local_tz)

    client_name = clean_text(raw.get("client_name"))
    client_company = clean_text(raw.get("client_company"))
    has_external_party = client_name is not None or client_company is not None
    if is_placeholder_name(client_name):
        issues.add(
            "client_name",
            Severity.INFO,
            "placeholder_client",
            f"Client name '{client_name}' is a placeholder, not a person; treated as unknown.",
            client_name,
        )
        client_name = None

    location = clean_text(raw.get("location"))
    meeting_type = clean_text(raw.get("meeting_type"))
    type_key = (meeting_type or "").lower()
    is_internal: bool | None
    if type_key == "internal":
        is_internal = True
        meeting_format = infer_format_from_location(location)
    else:
        is_internal = False if has_external_party else None
        meeting_format = _CRM_FORMATS.get(type_key)
        if meeting_type and meeting_format is None:
            issues.add(
                "meeting_type",
                Severity.INFO,
                "unknown_meeting_type",
                f"Unrecognised meeting type '{meeting_type}'.",
                meeting_type,
            )

    if location is None:
        issues.add("location", Severity.INFO, "missing_location", "Location is missing.")

    notes = clean_text(raw.get("notes"))
    if notes is None and raw.get("notes") is not None:
        issues.add(
            "notes",
            Severity.INFO,
            "empty_notes",
            "Notes field is present but empty; treated as missing.",
            raw.get("notes"),
        )

    return NormalizedRecord(
        source="crm",
        source_id=source_id,
        raw=raw,
        title=title,
        meeting_date=parsed_date.value,
        start=start,
        client_name=client_name,
        client_company=client_company,
        owner_name=clean_text(raw.get("relationship_owner")),
        location=location,
        meeting_format=meeting_format,
        is_internal=is_internal,
        status=_status(raw.get("status"), issues),
        status_raw=clean_text(raw.get("status")),
        notes=notes,
        created_at=_created_at(raw.get("created_at"), local_tz),
        issues=issues.issues,
    )


def normalize_calendar_record(
    source_id: str, raw: dict[str, Any], local_tz: tzinfo, internal_domains: list[str]
) -> NormalizedRecord:
    issues = _IssueCollector("calendar", source_id)

    title = clean_text(raw.get("title"))
    if title is None:
        issues.add("title", Severity.INFO, "missing_title", "Title is missing.")

    organizer = normalize_email(raw.get("organizer"))
    if organizer.outcome == "recovered":
        issues.add(
            "organizer", Severity.INFO, "email_recovered", organizer.note or "", raw.get("organizer"), organizer.email
        )
    elif organizer.outcome == "invalid":
        issues.add("organizer", Severity.WARNING, "organizer_invalid", organizer.note or "", raw.get("organizer"))

    emails, unresolved = _attendees(raw.get("attendees"), issues)

    start_parsed = parse_timestamp(raw.get("start_time"), local_tz)
    end_parsed = parse_timestamp(raw.get("end_time"), local_tz)
    for field, parsed in (("start_time", start_parsed), ("end_time", end_parsed)):
        if parsed.outcome != "ok":
            severity = Severity.ERROR if field == "start_time" else Severity.WARNING
            issues.add(field, severity, f"timestamp_{parsed.outcome}", parsed.note or "", raw.get(field))
        elif parsed.was_offset_aware:
            issues.add(field, Severity.INFO, "timezone_converted", parsed.note or "", raw.get(field), parsed.value)
    start, end = start_parsed.value, end_parsed.value
    if start and end and end < start:
        issues.add(
            "end_time",
            Severity.WARNING,
            "end_before_start",
            "End time is before start time; end ignored.",
            raw.get("end_time"),
        )
        end = None

    location = clean_text(raw.get("location"))
    if location is None:
        issues.add("location", Severity.INFO, "missing_location", "Location is missing.")
    description = clean_text(raw.get("description"))
    if description is None:
        issues.add("description", Severity.INFO, "missing_description", "Description is missing.")

    is_recurring = raw.get("is_recurring")
    return NormalizedRecord(
        source="calendar",
        source_id=source_id,
        raw=raw,
        title=title,
        meeting_date=start.date() if start else None,
        start=start,
        end=end,
        start_was_offset_aware=start_parsed.was_offset_aware,
        organizer_email=organizer.email,
        attendee_emails=emails,
        unresolved_attendees=unresolved,
        location=location,
        meeting_format=infer_format_from_location(location),
        is_internal=_calendar_is_internal(organizer.email, emails, unresolved, internal_domains),
        status=_status(raw.get("status"), issues),
        status_raw=clean_text(raw.get("status")),
        notes=description,
        is_recurring=is_recurring if isinstance(is_recurring, bool) else None,
        created_at=_created_at(raw.get("created_at"), local_tz),
        issues=issues.issues,
    )


def _attendees(raw: object, issues: _IssueCollector) -> tuple[list[str], list[str]]:
    if raw is None:
        issues.add("attendees", Severity.INFO, "missing_attendees", "Attendee list is missing.")
        return [], []
    if not isinstance(raw, list):
        issues.add("attendees", Severity.WARNING, "attendees_invalid", "Attendees is not a list; ignored.", raw)
        return [], []
    if not raw:
        issues.add("attendees", Severity.INFO, "empty_attendees", "Attendee list is empty.")
    emails: list[str] = []
    unresolved: list[str] = []
    for entry in raw:
        result = normalize_email(entry)
        if result.email:
            if result.outcome == "recovered":
                issues.add("attendees", Severity.INFO, "email_recovered", result.note or "", entry, result.email)
            if result.email not in emails:
                emails.append(result.email)
        else:
            unresolved.append(str(entry))
            issues.add("attendees", Severity.INFO, "attendee_unresolved", result.note or "", entry)
    return emails, unresolved


def _calendar_is_internal(
    organizer: str | None, emails: list[str], unresolved: list[str], internal_domains: list[str]
) -> bool | None:
    participants = [e for e in emails if e != organizer]
    if not participants and not unresolved:
        return None  # Nobody invited: we can't say who the meeting is for.
    if any(email_domain(e) not in internal_domains for e in participants):
        return False
    return None if unresolved else True
