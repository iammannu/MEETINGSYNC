from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.config import Settings, load_settings
from app.ingestion.loader import ingest_raw
from app.models.meeting import ReconciliationResult, UnifiedMeeting
from app.reconciliation.engine import reconcile

NY = ZoneInfo("America/New_York")
DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings()


@pytest.fixture(scope="session")
def raw_crm() -> list[dict[str, Any]]:
    return json.loads((DATA_DIR / "crm_events.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def raw_calendar() -> list[dict[str, Any]]:
    return json.loads((DATA_DIR / "calendar_events.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def real_result(raw_crm, raw_calendar, settings) -> ReconciliationResult:
    return run(raw_crm, raw_calendar, settings)


def run(raw_crm: list[Any], raw_calendar: list[Any], settings: Settings | None = None) -> ReconciliationResult:
    settings = settings or load_settings()
    return reconcile(ingest_raw(raw_crm, raw_calendar, NY), settings)


def crm(crm_id: str = "CRM-1", **overrides: Any) -> dict[str, Any]:
    record = {
        "crm_id": crm_id,
        "subject": "Portfolio Review",
        "client_name": "Jane Doe",
        "client_company": "Acme Capital",
        "relationship_owner": "Sam Lee",
        "meeting_date": "2025-06-10",
        "meeting_time": "14:00",
        "meeting_type": "In-Person",
        "location": "HQ - Room 1",
        "notes": "Review allocation strategy.",
        "status": "Confirmed",
        "created_at": "2025-06-01T09:00:00Z",
    }
    record.update(overrides)
    return record


def cal(event_id: str = "CAL-1", **overrides: Any) -> dict[str, Any]:
    record = {
        "event_id": event_id,
        "title": "Acme Capital - Portfolio Review",
        "organizer": "sam.lee@ourfirm.com",
        "attendees": ["sam.lee@ourfirm.com", "jane.doe@acmecap.com"],
        "start_time": "2025-06-10T14:00:00",
        "end_time": "2025-06-10T15:00:00",
        "location": "HQ - Room 1",
        "description": "Allocation strategy review.",
        "is_recurring": False,
        "status": "confirmed",
        "created_at": "2025-06-01T10:00:00Z",
    }
    record.update(overrides)
    return record


def meeting_with(result: ReconciliationResult, source_id: str) -> UnifiedMeeting:
    for m in result.meetings:
        if any(s.source_id == source_id for s in m.sources):
            return m
    raise AssertionError(f"{source_id} not found in any meeting")


def member_ids(meeting: UnifiedMeeting) -> set[str]:
    return {s.source_id for s in meeting.sources}


def field(meeting: UnifiedMeeting, name: str):
    return next(f for f in meeting.fields if f.field == name)
