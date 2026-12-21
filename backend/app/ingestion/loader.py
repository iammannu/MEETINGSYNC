"""Load and normalize source files.

Failures are contained at the smallest scope possible. An unreadable file yields a source-level error and no
records. A malformed record yields issues on that record. A record that can't be used at all (not a JSON
object) is reported as rejected. None of these stop ingestion of anything else.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import tzinfo
from pathlib import Path
from typing import Any

from app.ingestion.normalizers import normalize_calendar_record, normalize_crm_record
from app.models.records import DataQualityIssue, NormalizedRecord, Severity, SourceName
from app.normalization.text import email_domain, normalize_email

logger = logging.getLogger(__name__)

_ID_FIELD: dict[SourceName, str] = {"crm": "crm_id", "calendar": "event_id"}


@dataclass
class IngestionResult:
    crm: list[NormalizedRecord] = field(default_factory=list)
    calendar: list[NormalizedRecord] = field(default_factory=list)
    source_issues: list[DataQualityIssue] = field(default_factory=list)
    raw_counts: dict[str, int] = field(default_factory=dict)
    internal_domains: list[str] = field(default_factory=list)


def read_json_list(path: Path, source: SourceName) -> tuple[list[Any], list[DataQualityIssue]]:
    def fail(message: str) -> tuple[list[Any], list[DataQualityIssue]]:
        logger.error("Cannot ingest %s source: %s", source, message)
        issue = DataQualityIssue(
            source=source,
            source_id="(file)",
            field="(file)",
            severity=Severity.ERROR,
            code="source_unreadable",
            message=message,
            original_value=str(path),
        )
        return [], [issue]

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fail(f"Source file not found: {path}")
    except (OSError, json.JSONDecodeError) as exc:
        return fail(f"Source file could not be parsed as JSON: {exc}")
    if not isinstance(payload, list):
        return fail(f"Expected a JSON array of records, found {type(payload).__name__}.")
    return payload, []


def infer_internal_domains(raw_calendar: list[Any]) -> list[str]:
    """A calendar organizer is someone inside the organization, so organizer domains are internal domains."""
    domains: Counter[str] = Counter()
    for record in raw_calendar:
        if isinstance(record, dict):
            result = normalize_email(record.get("organizer"))
            if result.email:
                domains[email_domain(result.email)] += 1
    return sorted(domains)


def _assign_ids(raw: list[Any], source: SourceName) -> tuple[list[tuple[str, dict[str, Any]]], list[DataQualityIssue]]:
    """Give every usable record a unique, stable identifier, reporting anything we had to do to get one."""
    id_field = _ID_FIELD[source]
    seen: Counter[str] = Counter()
    records: list[tuple[str, dict[str, Any]]] = []
    issues: list[DataQualityIssue] = []
    for index, record in enumerate(raw):
        if not isinstance(record, dict):
            issues.append(
                DataQualityIssue(
                    source=source,
                    source_id=f"(row {index})",
                    field="(record)",
                    severity=Severity.ERROR,
                    code="record_rejected",
                    message=f"Row {index} is not a JSON object and was rejected.",
                    original_value=record,
                )
            )
            continue
        source_id = record.get(id_field)
        if not isinstance(source_id, str) or not source_id.strip():
            source_id = f"{source.upper()}-ROW-{index}"
            issues.append(
                DataQualityIssue(
                    source=source,
                    source_id=source_id,
                    field=id_field,
                    severity=Severity.WARNING,
                    code="missing_id",
                    message=f"Record at row {index} has no {id_field}; assigned '{source_id}'.",
                )
            )
        source_id = source_id.strip()
        seen[source_id] += 1
        if seen[source_id] > 1:
            original = source_id
            source_id = f"{original}#{seen[original]}"
            issues.append(
                DataQualityIssue(
                    source=source,
                    source_id=source_id,
                    field=id_field,
                    severity=Severity.WARNING,
                    code="duplicate_id",
                    message=f"ID '{original}' appears more than once; this copy is '{source_id}'.",
                )
            )
        records.append((source_id, record))
    return records, issues


def ingest(
    crm_path: Path, calendar_path: Path, local_tz: tzinfo, internal_domains_override: tuple[str, ...] = ()
) -> IngestionResult:
    raw_crm, crm_file_issues = read_json_list(crm_path, "crm")
    raw_calendar, cal_file_issues = read_json_list(calendar_path, "calendar")
    return ingest_raw(
        raw_crm, raw_calendar, local_tz, internal_domains_override, source_issues=crm_file_issues + cal_file_issues
    )


def ingest_raw(
    raw_crm: list[Any],
    raw_calendar: list[Any],
    local_tz: tzinfo,
    internal_domains_override: tuple[str, ...] = (),
    source_issues: list[DataQualityIssue] | None = None,
) -> IngestionResult:
    internal = list(internal_domains_override) or infer_internal_domains(raw_calendar)
    result = IngestionResult(
        source_issues=list(source_issues or []),
        raw_counts={"crm": len(raw_crm), "calendar": len(raw_calendar)},
        internal_domains=internal,
    )
    crm_records, crm_issues = _assign_ids(raw_crm, "crm")
    cal_records, cal_issues = _assign_ids(raw_calendar, "calendar")
    result.source_issues.extend(crm_issues + cal_issues)

    for source_id, record in crm_records:
        result.crm.append(_safely(normalize_crm_record, source_id, record, "crm", local_tz, internal))
    for source_id, record in cal_records:
        result.calendar.append(_safely(normalize_calendar_record, source_id, record, "calendar", local_tz, internal))

    logger.info(
        "Ingested %d CRM and %d calendar records (internal domains: %s)",
        len(result.crm),
        len(result.calendar),
        ", ".join(internal) or "none",
    )
    return result


def _safely(
    normalizer, source_id: str, record: dict[str, Any], source: SourceName, local_tz: tzinfo, internal: list[str]
) -> NormalizedRecord:
    """Normalizers should never raise, but if one does, keep the raw record rather than lose it."""
    try:
        return normalizer(source_id, record, local_tz, internal)
    except Exception as exc:  # noqa: BLE001 - deliberate containment boundary
        logger.exception("Normalization failed for %s %s", source, source_id)
        return NormalizedRecord(
            source=source,
            source_id=source_id,
            raw=record,
            issues=[
                DataQualityIssue(
                    source=source,
                    source_id=source_id,
                    field="(record)",
                    severity=Severity.ERROR,
                    code="normalization_failed",
                    message=f"Record could not be normalized: {exc}",
                )
            ],
        )
