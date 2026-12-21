"""Field-level merge with provenance.

Source-preference policy (see docs/RECONCILIATION.md):
  CRM wins for business context: title/subject, client, company, relationship owner, lifecycle status.
  Calendar wins for logistics: start/end time, attendees, organizer, location, recurrence.
A "compatible" difference (same meaning, different text) is not a conflict. Every field records both
original values, the selected value and source, and the reason it was chosen.
"""

from __future__ import annotations

from typing import Any

from app.models.meeting import Comparison, ConflictSeverity, FieldProvenance
from app.models.records import DataQualityIssue, MeetingStatus, NormalizedRecord, Severity
from app.normalization.text import fold, location_tokens
from app.reconciliation.signals import location_relation

_MINOR_TIME_GAP_MINUTES = 30


def _notes_for(record: NormalizedRecord | None, *fields: str) -> list[str]:
    if record is None:
        return []
    return [
        f"{record.source_id}: {i.message}"
        for i in record.issues
        if i.field in fields
        and i.severity in (Severity.WARNING, Severity.ERROR)
        or (i.field in fields and i.code in ("timezone_converted", "placeholder_client", "email_recovered"))
    ]


def _single(
    field: str,
    label: str,
    crm_value: Any,
    cal_value: Any,
    crm_original: Any,
    cal_original: Any,
    reason_crm: str,
    reason_cal: str,
    notes: list[str] | None = None,
) -> FieldProvenance:
    """A field that only one source carries (or that each source carries as a distinct concept)."""
    if crm_value not in (None, [], "") and cal_value in (None, [], ""):
        comparison, value, source, reason = Comparison.CRM_ONLY, crm_value, "crm", reason_crm
    elif cal_value not in (None, [], "") and crm_value in (None, [], ""):
        comparison, value, source, reason = Comparison.CALENDAR_ONLY, cal_value, "calendar", reason_cal
    elif crm_value in (None, [], "") and cal_value in (None, [], ""):
        comparison, value, source, reason = Comparison.MISSING, None, None, "No source provides this value."
    else:
        comparison, value, source, reason = Comparison.AGREE, crm_value, "both", "Both sources agree."
    return FieldProvenance(
        field=field,
        label=label,
        value=value,
        selected_source=source,
        crm_value=crm_value,
        calendar_value=cal_value,
        crm_original=crm_original,
        calendar_original=cal_original,
        comparison=comparison,
        reason=reason,
        normalization_notes=notes or [],
    )


def _title(crm: NormalizedRecord | None, cal: NormalizedRecord | None) -> FieldProvenance:
    crm_title, cal_title = crm and crm.title, cal and cal.title
    if crm_title and cal_title:
        same = fold(crm_title) == fold(cal_title)
        return FieldProvenance(
            field="title",
            label="Title",
            value=crm_title,
            selected_source="crm",
            crm_value=crm_title,
            calendar_value=cal_title,
            crm_original=crm.raw.get("subject"),
            calendar_original=cal.raw.get("title"),
            comparison=Comparison.AGREE if same else Comparison.COMPATIBLE,
            reason="Same title in both sources."
            if same
            else "The systems name meetings differently, so this isn't a conflict. The CRM subject is used as the "
            "business name and the calendar title is kept for reference.",
        )
    return _single(
        "title",
        "Title",
        crm_title,
        cal_title,
        crm and crm.raw.get("subject"),
        cal and cal.raw.get("title"),
        "Only the CRM has a subject.",
        "Only the calendar has a title.",
    )


def _date(crm: NormalizedRecord | None, cal: NormalizedRecord | None) -> FieldProvenance:
    crm_date = crm.meeting_date.isoformat() if crm and crm.meeting_date else None
    cal_date = cal.meeting_date.isoformat() if cal and cal.meeting_date else None
    notes = _notes_for(crm, "meeting_date") + _notes_for(cal, "start_time")
    crm_orig, cal_orig = crm and crm.raw.get("meeting_date"), cal and cal.raw.get("start_time")
    if crm_date and cal_date:
        same = crm_date == cal_date
        return FieldProvenance(
            field="date",
            label="Date",
            value=cal_date,
            selected_source="both" if same else "calendar",
            crm_value=crm_date,
            calendar_value=cal_date,
            crm_original=crm_orig,
            calendar_original=cal_orig,
            comparison=Comparison.AGREE if same else Comparison.CONFLICT,
            severity=None if same else ConflictSeverity.SIGNIFICANT,
            reason="Both sources give the same local date."
            if same
            else "Dates differ. The calendar is preferred for scheduling, but this needs review.",
            normalization_notes=notes,
        )
    return _single(
        "date",
        "Date",
        crm_date,
        cal_date,
        crm_orig,
        cal_orig,
        "Only the CRM has a usable date.",
        "Only the calendar has a usable date.",
        notes,
    )


def _fmt_time(record: NormalizedRecord | None, attr: str) -> str | None:
    value = getattr(record, attr) if record else None
    return value.isoformat() if value else None


def _start(crm: NormalizedRecord | None, cal: NormalizedRecord | None) -> FieldProvenance:
    crm_start, cal_start = _fmt_time(crm, "start"), _fmt_time(cal, "start")
    # CRM splits the start over two fields; show both raw values and make a missing time explicit.
    crm_orig = f"{crm.raw.get('meeting_date')} {crm.raw.get('meeting_time') or '(no time)'}" if crm else None
    cal_orig = cal.raw.get("start_time") if cal else None
    notes = _notes_for(crm, "meeting_date", "meeting_time") + _notes_for(cal, "start_time")
    if crm and cal and crm.start and cal.start:
        gap = int(abs((crm.start - cal.start).total_seconds()) // 60)
        if gap == 0:
            return FieldProvenance(
                field="start",
                label="Start time",
                value=cal_start,
                selected_source="both",
                crm_value=crm_start,
                calendar_value=cal_start,
                crm_original=crm_orig,
                calendar_original=cal_orig,
                comparison=Comparison.AGREE,
                reason="Both sources give the same start time after timezone normalization.",
                normalization_notes=notes,
            )
        severity = ConflictSeverity.MINOR if gap <= _MINOR_TIME_GAP_MINUTES else ConflictSeverity.SIGNIFICANT
        return FieldProvenance(
            field="start",
            label="Start time",
            value=cal_start,
            selected_source="calendar",
            crm_value=crm_start,
            calendar_value=cal_start,
            crm_original=crm_orig,
            calendar_original=cal_orig,
            comparison=Comparison.CONFLICT,
            severity=severity,
            reason=f"Start times differ by {gap} minutes after timezone normalization. The calendar value is "
            "shown because the invite is what attendees act on, but neither value can be confirmed "
            "from the data.",
            normalization_notes=notes,
        )
    return _single(
        "start",
        "Start time",
        crm_start,
        cal_start,
        crm_orig,
        cal_orig,
        "Only the CRM has a start time.",
        "Only the calendar has a start time (CRM time missing)." if crm else "Only the calendar has a start time.",
        notes,
    )


def _location(crm: NormalizedRecord | None, cal: NormalizedRecord | None) -> FieldProvenance:
    crm_loc, cal_loc = crm and crm.location, cal and cal.location
    if crm_loc and cal_loc:
        relation = location_relation(crm_loc, cal_loc)
        formats_clash = crm.meeting_format and cal.meeting_format and crm.meeting_format != cal.meeting_format
        base = dict(
            field="location",
            label="Location",
            crm_value=crm_loc,
            calendar_value=cal_loc,
            crm_original=crm.raw.get("location"),
            calendar_original=cal.raw.get("location"),
        )
        if relation == "same":
            return FieldProvenance(
                **base,
                value=cal_loc,
                selected_source="both",
                comparison=Comparison.AGREE,
                reason="Same location in both sources.",
            )
        if relation in ("contained", "similar") and not formats_clash:
            more_specific = max((crm_loc, "crm"), (cal_loc, "calendar"), key=lambda v: len(location_tokens(v[0])))
            return FieldProvenance(
                **base,
                value=more_specific[0],
                selected_source=more_specific[1],
                comparison=Comparison.COMPATIBLE,
                reason="Both describe the same place; the more specific value is shown.",
            )
        return FieldProvenance(
            **base,
            value=cal_loc,
            selected_source="calendar",
            comparison=Comparison.CONFLICT,
            severity=ConflictSeverity.SIGNIFICANT,
            reason="The sources name different locations"
            + (" and different meeting formats" if formats_clash else "")
            + ". The calendar invite is shown, but attendees may go to the wrong place, so this needs review.",
        )
    return _single(
        "location",
        "Location",
        crm_loc,
        cal_loc,
        crm and crm.raw.get("location"),
        cal and cal.raw.get("location"),
        "Only the CRM has a location.",
        "Only the calendar has a location.",
    )


def _format(crm: NormalizedRecord | None, cal: NormalizedRecord | None) -> FieldProvenance:
    crm_fmt = crm.meeting_format.value if crm and crm.meeting_format else None
    cal_fmt = cal.meeting_format.value if cal and cal.meeting_format else None
    crm_orig, cal_orig = crm and crm.raw.get("meeting_type"), cal and cal.raw.get("location")
    if crm_fmt and cal_fmt:
        same = crm_fmt == cal_fmt
        return FieldProvenance(
            field="meeting_format",
            label="Meeting format",
            value=cal_fmt,
            selected_source="both" if same else "calendar",
            crm_value=crm_fmt,
            calendar_value=cal_fmt,
            crm_original=crm_orig,
            calendar_original=cal_orig,
            comparison=Comparison.AGREE if same else Comparison.CONFLICT,
            severity=None if same else ConflictSeverity.SIGNIFICANT,
            reason="Formats agree (calendar format inferred from its location)."
            if same
            else "CRM meeting type and the calendar location imply different formats. The calendar invite is shown.",
        )
    return _single(
        "meeting_format",
        "Meeting format",
        crm_fmt,
        cal_fmt,
        crm_orig,
        cal_orig,
        "From the CRM meeting type.",
        "Inferred from the calendar location.",
    )


def merge_status(
    crm: MeetingStatus | None, cal: MeetingStatus | None
) -> tuple[MeetingStatus | None, Comparison, ConflictSeverity | None, str]:
    """Reconcile CRM lifecycle status with calendar invitation status.

    The two describe different things, so different text isn't automatically a conflict: a meeting can be
    Completed in the CRM while its invite still says confirmed.
    """
    if crm is None or cal is None:
        return (
            crm or cal,
            Comparison.CRM_ONLY if crm else Comparison.CALENDAR_ONLY if cal else Comparison.MISSING,
            None,
            "Only one source has a status.",
        )
    if crm == cal:
        return crm, Comparison.AGREE, None, "Both sources agree."
    if MeetingStatus.CANCELLED in (crm, cal):
        side = "CRM" if crm == MeetingStatus.CANCELLED else "calendar"
        return (
            MeetingStatus.CANCELLED,
            Comparison.CONFLICT,
            ConflictSeverity.SIGNIFICANT,
            (
                f"The {side} says the meeting is cancelled and the other source doesn't. Cancelled is shown because "
                "a cancellation is the safer signal to act on, but it needs confirmation."
            ),
        )
    if crm == MeetingStatus.COMPLETED:
        return (
            crm,
            Comparison.COMPATIBLE,
            None,
            (
                "CRM lifecycle 'completed' is consistent with a confirmed or tentative invite; CRM is authoritative "
                "for lifecycle."
            ),
        )
    if crm == MeetingStatus.SCHEDULED and cal in (MeetingStatus.CONFIRMED, MeetingStatus.TENTATIVE):
        return (
            cal,
            Comparison.COMPATIBLE,
            None,
            (f"CRM 'scheduled' is generic; the calendar's '{cal.value}' is more specific."),
        )
    return (
        cal,
        Comparison.CONFLICT,
        ConflictSeverity.MINOR,
        (
            f"CRM says '{crm.value}' but the invite says '{cal.value}'. The invite reflects current attendance "
            "state and is shown."
        ),
    )


def _status(crm: NormalizedRecord | None, cal: NormalizedRecord | None) -> FieldProvenance:
    crm_status, cal_status = crm and crm.status, cal and cal.status
    value, comparison, severity, reason = merge_status(crm_status, cal_status)
    if comparison in (Comparison.AGREE, Comparison.COMPATIBLE):
        source = "both" if comparison == Comparison.AGREE else ("crm" if value == crm_status else "calendar")
    elif comparison == Comparison.CONFLICT:
        source = "crm" if value == crm_status else "calendar"
    else:
        source = "crm" if crm_status else "calendar" if cal_status else None
    return FieldProvenance(
        field="status",
        label="Status",
        value=value.value if value else None,
        selected_source=source,
        crm_value=crm_status.value if crm_status else None,
        calendar_value=cal_status.value if cal_status else None,
        crm_original=crm and crm.raw.get("status"),
        calendar_original=cal and cal.raw.get("status"),
        comparison=comparison,
        severity=severity,
        reason=reason,
    )


def build_fields(crm: NormalizedRecord | None, cal: NormalizedRecord | None) -> list[FieldProvenance]:
    raw = lambda r, k: r.raw.get(k) if r else None  # noqa: E731 - tiny local accessor
    return [
        _title(crm, cal),
        _date(crm, cal),
        _start(crm, cal),
        _single(
            "end",
            "End time",
            None,
            _fmt_time(cal, "end"),
            None,
            raw(cal, "end_time"),
            "",
            "Only the calendar records an end time.",
            _notes_for(cal, "end_time"),
        ),
        _status(crm, cal),
        _single(
            "client_name",
            "Client",
            crm and crm.client_name,
            None,
            raw(crm, "client_name"),
            None,
            "Client identity comes from the CRM.",
            "",
            _notes_for(crm, "client_name"),
        ),
        _single(
            "client_company",
            "Company",
            crm and crm.client_company,
            None,
            raw(crm, "client_company"),
            None,
            "Company comes from the CRM.",
            "",
        ),
        _single(
            "relationship_owner",
            "Relationship owner",
            crm and crm.owner_name,
            None,
            raw(crm, "relationship_owner"),
            None,
            "Relationship owner is a CRM concept.",
            "",
        ),
        _single(
            "organizer",
            "Organizer",
            None,
            cal and cal.organizer_email,
            None,
            raw(cal, "organizer"),
            "",
            "Organizer is a calendar concept.",
            _notes_for(cal, "organizer"),
        ),
        _location(crm, cal),
        _format(crm, cal),
        _single(
            "attendees",
            "Attendees",
            [],
            (cal.attendee_emails + cal.unresolved_attendees) if cal else [],
            None,
            raw(cal, "attendees"),
            "",
            "Attendees come from the calendar invite.",
            _notes_for(cal, "attendees"),
        ),
        _single(
            "notes",
            "CRM notes",
            crm and crm.notes,
            None,
            raw(crm, "notes"),
            None,
            "Business notes come from the CRM.",
            "",
        ),
        _single(
            "description",
            "Calendar description",
            None,
            cal and cal.notes,
            None,
            raw(cal, "description"),
            "",
            "Invite description comes from the calendar.",
        ),
        _single(
            "is_recurring",
            "Recurring",
            None,
            cal.is_recurring if cal else None,
            None,
            raw(cal, "is_recurring"),
            "",
            "Recurrence is a calendar concept.",
        ),
    ]


def record_issues(*records: NormalizedRecord | None) -> list[DataQualityIssue]:
    return [issue for r in records if r for issue in r.issues]
