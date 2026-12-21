import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models.api import MeetingListResponse, Statistics
from app.models.meeting import UnifiedMeeting
from app.services.meeting_service import MeetingService
from tests.conftest import run


@pytest.fixture(scope="module")
def client(real_result):
    with TestClient(create_app(service=MeetingService(real_result))) as test_client:
        yield test_client


def test_health(client):
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "meetings": 25, "source_records": {"crm": 20, "calendar": 22}, "source_errors": []}


def test_list_meetings_validates_against_schema_and_is_ordered(client):
    response = client.get("/api/meetings")
    assert response.status_code == 200
    body = MeetingListResponse.model_validate(response.json())
    assert body.total == len(body.items) == 25
    starts = [m.start for m in body.items]
    assert starts == sorted(starts)


def test_meeting_detail_round_trips(client):
    first = client.get("/api/meetings").json()["items"][0]
    detail = client.get(f"/api/meetings/{first['id']}")
    assert detail.status_code == 200
    meeting = UnifiedMeeting.model_validate(detail.json())
    assert meeting.id == first["id"] and meeting.fields and meeting.raw_records


def test_unknown_meeting_is_404_with_message(client):
    response = client.get("/api/meetings/mtg-doesnotexist")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"]


@pytest.mark.parametrize(
    "params,check",
    [
        ({"requires_review": "true"}, lambda m: m["requires_review"]),
        ({"has_conflicts": "true"}, lambda m: m["has_conflicts"]),
        ({"reconciliation_status": "crm_only"}, lambda m: m["reconciliation_status"] == "crm_only"),
        ({"source": "calendar"}, lambda m: any(s["source"] == "calendar" for s in m["sources"])),
        ({"meeting_status": "cancelled"}, lambda m: m["status"] == "cancelled"),
        ({"date_from": "2025-03-25", "date_to": "2025-03-25"}, lambda m: m["meeting_date"] == "2025-03-25"),
        ({"potential_duplicate": "true"}, lambda m: m["potential_duplicate"]),
    ],
)
def test_filters(client, params, check):
    body = client.get("/api/meetings", params=params).json()
    assert body["total"] > 0
    assert all(check(m) for m in body["items"])


def test_filter_counts(client):
    def total(**params):
        return client.get("/api/meetings", params=params).json()["total"]

    assert total(reconciliation_status=["crm_only", "calendar_only"]) == 8
    assert total(date_from="2025-03-25", date_to="2025-03-25") == 2
    assert total(q="michael reeves") == 1
    assert total(q="no such meeting anywhere") == 0


def test_search_finds_calendar_title_and_attendee(client):
    assert client.get("/api/meetings", params={"q": "QBR"}).json()["total"] == 1
    assert client.get("/api/meetings", params={"q": "sandra.mills"}).json()["total"] == 1


def test_invalid_filters_are_rejected(client):
    assert client.get("/api/meetings", params={"date_from": "2025-04-01", "date_to": "2025-03-01"}).status_code == 400
    assert client.get("/api/meetings", params={"reconciliation_status": "bogus"}).status_code == 422
    assert client.get("/api/meetings", params={"date_from": "03/01/2025"}).status_code == 422


def test_statistics_conflicts_and_data_quality(client):
    stats = Statistics.model_validate(client.get("/api/statistics").json())
    conflicts = client.get("/api/conflicts").json()
    quality = client.get("/api/data-quality").json()
    assert stats.with_conflicts == len({c["meeting_id"] for c in conflicts["items"]})
    assert quality["total"] == sum(quality["by_severity"].values())
    assert all(i["meeting_id"] for i in quality["items"])


def test_empty_dataset_serves_empty_results():
    with TestClient(create_app(service=MeetingService(run([], [])))) as empty:
        assert empty.get("/api/meetings").json() == {"total": 0, "items": []}
        assert empty.get("/api/statistics").json()["total_meetings"] == 0


def test_unreadable_source_reports_degraded_health(tmp_path, settings):
    from dataclasses import replace

    broken = replace(settings, crm_file=tmp_path / "missing.json")
    with TestClient(create_app(settings=broken)) as degraded:
        body = degraded.get("/api/health").json()
        assert body["status"] == "degraded" and body["source_records"]["crm"] == 0
        assert degraded.get("/api/meetings").json()["total"] == 22
