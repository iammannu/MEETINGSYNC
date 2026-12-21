"""HTTP routes. Thin: parse and validate the request, delegate to MeetingService, shape the response."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.models.api import (
    ConflictListResponse,
    DataQualityResponse,
    HealthResponse,
    MeetingListResponse,
    Statistics,
)
from app.models.meeting import ReconciliationStatus, UnifiedMeeting
from app.models.records import MeetingStatus
from app.services.meeting_service import MeetingFilters, MeetingService, to_summary

router = APIRouter(prefix="/api")


def get_service(request: Request) -> MeetingService:
    return request.app.state.meeting_service


Service = Annotated[MeetingService, Depends(get_service)]


@router.get("/health", response_model=HealthResponse, tags=["system"])
def health(service: Service) -> HealthResponse:
    errors = [i.message for i in service.result.source_issues if i.code == "source_unreadable"]
    return HealthResponse(
        status="degraded" if errors else "ok",
        meetings=len(service.result.meetings),
        source_records={
            "crm": service.result.record_counts["crm"],
            "calendar": service.result.record_counts["calendar"],
        },
        source_errors=errors,
    )


@router.get("/meetings", response_model=MeetingListResponse, tags=["meetings"])
def list_meetings(
    service: Service,
    q: Annotated[
        str | None, Query(description="Case-insensitive search over title, client, people, location and source IDs.")
    ] = None,
    date_from: Annotated[date | None, Query(description="Inclusive local meeting date (YYYY-MM-DD).")] = None,
    date_to: Annotated[date | None, Query(description="Inclusive local meeting date (YYYY-MM-DD).")] = None,
    source: Annotated[
        Literal["crm", "calendar"] | None, Query(description="Meetings containing a record from this source.")
    ] = None,
    reconciliation_status: Annotated[list[ReconciliationStatus] | None, Query(description="Repeatable.")] = None,
    has_conflicts: bool | None = None,
    requires_review: bool | None = None,
    meeting_status: MeetingStatus | None = None,
    potential_duplicate: bool | None = None,
) -> MeetingListResponse:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="date_from must be on or before date_to.")
    filters = MeetingFilters(
        q=q.strip() if q and q.strip() else None,
        date_from=date_from,
        date_to=date_to,
        source=source,
        reconciliation_status=tuple(reconciliation_status or ()),
        has_conflicts=has_conflicts,
        requires_review=requires_review,
        meeting_status=meeting_status.value if meeting_status else None,
        potential_duplicate=potential_duplicate,
    )
    items = [to_summary(m) for m in service.list_meetings(filters)]
    return MeetingListResponse(total=len(items), items=items)


@router.get(
    "/meetings/{meeting_id}",
    response_model=UnifiedMeeting,
    tags=["meetings"],
    responses={404: {"description": "No meeting with this ID."}},
)
def get_meeting(meeting_id: str, service: Service) -> UnifiedMeeting:
    meeting = service.get(meeting_id)
    if meeting is None:
        raise HTTPException(status_code=404, detail=f"Meeting '{meeting_id}' not found.")
    return meeting


@router.get("/statistics", response_model=Statistics, tags=["reporting"])
def statistics(service: Service) -> Statistics:
    return service.statistics()


@router.get("/conflicts", response_model=ConflictListResponse, tags=["reporting"])
def conflicts(service: Service) -> ConflictListResponse:
    items = service.conflicts()
    return ConflictListResponse(total=len(items), items=items)


@router.get("/data-quality", response_model=DataQualityResponse, tags=["reporting"])
def data_quality(service: Service) -> DataQualityResponse:
    return service.data_quality()
