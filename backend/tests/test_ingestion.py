import json

from app.ingestion.loader import ingest, ingest_raw
from app.models.records import Severity
from tests.conftest import DATA_DIR, NY, cal, crm


def test_real_files_load_every_record():
    result = ingest(DATA_DIR / "crm_events.json", DATA_DIR / "calendar_events.json", NY)
    assert (len(result.crm), len(result.calendar)) == (20, 22)
    assert result.source_issues == []
    assert result.internal_domains == ["firma.com"]


def test_missing_file_is_contained_and_other_source_still_loads(tmp_path):
    result = ingest(tmp_path / "missing.json", DATA_DIR / "calendar_events.json", NY)
    assert result.crm == [] and len(result.calendar) == 22
    assert result.source_issues[0].code == "source_unreadable"


def test_invalid_json_and_wrong_shape_are_reported(tmp_path):
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json")
    wrong_shape = tmp_path / "obj.json"
    wrong_shape.write_text(json.dumps({"records": []}))
    result = ingest(bad_json, wrong_shape, NY)
    assert [i.source for i in result.source_issues] == ["crm", "calendar"]
    assert all(i.severity == Severity.ERROR for i in result.source_issues)


def test_non_object_row_is_rejected_without_breaking_others():
    result = ingest_raw([crm("CRM-1"), "garbage", crm("CRM-2")], [], NY)
    assert [r.source_id for r in result.crm] == ["CRM-1", "CRM-2"]
    assert result.source_issues[0].code == "record_rejected"


def test_missing_and_duplicate_ids_get_stable_identifiers():
    result = ingest_raw([crm(crm_id=None), crm("CRM-7"), crm("CRM-7")], [], NY)
    assert [r.source_id for r in result.crm] == ["CRM-ROW-0", "CRM-7", "CRM-7#2"]
    assert {i.code for i in result.source_issues} == {"missing_id", "duplicate_id"}


def test_missing_fields_do_not_crash_and_stay_unknown():
    result = ingest_raw([{"crm_id": "CRM-X"}], [{"event_id": "CAL-X"}], NY)
    crm_rec, cal_rec = result.crm[0], result.calendar[0]
    assert crm_rec.start is None and crm_rec.meeting_date is None and crm_rec.title is None
    assert cal_rec.start is None and cal_rec.attendee_emails == []
    assert any(i.code == "date_missing" and i.severity == Severity.ERROR for i in crm_rec.issues)


def test_missing_time_keeps_date_but_no_start():
    record = ingest_raw([crm(meeting_time=None)], [], NY).crm[0]
    assert record.meeting_date is not None and record.start is None
    assert any(i.code == "time_missing" for i in record.issues)


def test_recovered_date_is_flagged_as_warning_with_original_value():
    record = ingest_raw([crm(meeting_date="03-15/2025")], [], NY).crm[0]
    issue = next(i for i in record.issues if i.code == "date_recovered")
    assert issue.severity == Severity.WARNING
    assert issue.original_value == "03-15/2025" and issue.normalized_value == "2025-03-15"


def test_empty_notes_and_placeholder_client_become_unknown():
    record = ingest_raw([crm(notes="", client_name="Multiple")], [], NY).crm[0]
    assert record.notes is None and record.client_name is None
    assert record.is_internal is False  # a placeholder client still means an external meeting


def test_calendar_attendee_recovery_and_unresolved_entries():
    record = ingest_raw(
        [], [cal(attendees=["sam.lee@ourfirm.com", "raj.patel[at]atlasvc.com", "external-guests"])], NY
    ).calendar[0]
    assert record.attendee_emails == ["sam.lee@ourfirm.com", "raj.patel@atlasvc.com"]
    assert record.unresolved_attendees == ["external-guests"]


def test_internal_only_invite_detection():
    internal = ingest_raw([], [cal(attendees=["sam.lee@ourfirm.com", "ann.b@ourfirm.com"])], NY).calendar[0]
    empty = ingest_raw([], [cal(attendees=[])], NY).calendar[0]
    assert internal.is_internal is True
    assert empty.is_internal is None  # no attendees: unknown, not "internal"


def test_raw_record_is_preserved_unchanged():
    original = crm(meeting_date="03-15/2025", notes="")
    snapshot = json.loads(json.dumps(original))
    record = ingest_raw([original], [], NY).crm[0]
    assert record.raw == snapshot and original == snapshot
