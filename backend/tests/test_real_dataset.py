"""Outcomes on the supplied data.

The expectations come from the manual investigation in docs/DATA_ANALYSIS.md, written before the engine
existed. They are engineering judgments, not ground truth.
"""

import pytest

from app.models.meeting import ConflictSeverity, ReconciliationStatus
from tests.conftest import field, meeting_with, member_ids

EXPECTED_PAIRS = [
    ("CRM-1001", "CAL-A1"),
    ("CRM-1002", "CAL-A2"),
    ("CRM-1004", "CAL-A4"),
    ("CRM-1005", "CAL-A5"),
    ("CRM-1006", "CAL-A7"),
    ("CRM-1007", "CAL-A8"),
    ("CRM-1008", "CAL-A9"),
    ("CRM-1009", "CAL-A10"),
    ("CRM-1011", "CAL-A12"),
    ("CRM-1012", "CAL-A13"),
    ("CRM-1013", "CAL-A14"),
    ("CRM-1014", "CAL-A15"),
    ("CRM-1015", "CAL-A16"),
    ("CRM-1016", "CAL-A17"),
    ("CRM-1017", "CAL-A20"),
    ("CRM-1018", "CAL-A21"),
    ("CRM-1019", "CAL-A22"),
]
EXPECTED_SINGLES = ["CRM-1003", "CRM-1010", "CRM-1020", "CAL-A3", "CAL-A6", "CAL-A11", "CAL-A18", "CAL-A19"]


@pytest.mark.parametrize("crm_id,cal_id", EXPECTED_PAIRS)
def test_expected_cross_source_pairs(real_result, crm_id, cal_id):
    assert member_ids(meeting_with(real_result, crm_id)) == {crm_id, cal_id}


@pytest.mark.parametrize("source_id", EXPECTED_SINGLES)
def test_expected_single_source_meetings(real_result, source_id):
    assert member_ids(meeting_with(real_result, source_id)) == {source_id}


def test_total_unified_meetings(real_result):
    assert len(real_result.meetings) == 25


def test_utc_timestamp_reveals_one_hour_conflict_after_dst(real_result):
    meeting = meeting_with(real_result, "CRM-1004")
    start = field(meeting, "start")
    assert start.comparison.value == "conflict"
    assert start.crm_value.startswith("2025-03-13T14:00") and start.calendar_value.startswith("2025-03-13T15:00")
    assert any("timezone_converted" == i.code for i in meeting.data_quality)
    assert meeting.requires_review


def test_two_hour_gap_is_a_probable_match_needing_review(real_result):
    meeting = meeting_with(real_result, "CRM-1016")
    assert meeting.reconciliation_status == ReconciliationStatus.PROBABLE_MATCH
    assert field(meeting, "start").severity == ConflictSeverity.SIGNIFICANT


def test_pinnacle_duplicate_is_flagged_and_both_records_kept(real_result):
    a5, a6 = meeting_with(real_result, "CAL-A5"), meeting_with(real_result, "CAL-A6")
    assert a5.id != a6.id
    assert a5.duplicate_flags[0].duplicate_of.source_id == "CAL-A6"
    assert a6.duplicate_flags[0].duplicate_of.source_id == "CAL-A5"
    assert any(c.calendar_id == "CAL-A6" for c in a5.competing_candidates)


def test_only_one_same_source_duplicate_pair(real_result):
    flagged = {m.id for m in real_result.meetings if m.duplicate_flags}
    assert len(flagged) == 2


def test_cancellation_disagreement_is_visible(real_result):
    status = field(meeting_with(real_result, "CRM-1009"), "status")
    assert (status.crm_value, status.calendar_value) == ("cancelled", "confirmed")
    assert status.severity == ConflictSeverity.SIGNIFICANT


def test_completed_vs_confirmed_is_not_a_conflict(real_result):
    assert field(meeting_with(real_result, "CRM-1001"), "status").comparison.value == "compatible"


def test_recurring_weekly_sync_occurrences_stay_separate(real_result):
    a3, a18 = meeting_with(real_result, "CAL-A3"), meeting_with(real_result, "CAL-A18")
    assert a3.id != a18.id
    assert a3.recurring_series.occurrence_ids == ["CAL-A3", "CAL-A18"]
    assert not a3.duplicate_flags


def test_recovered_date_record_matches_and_is_flagged(real_result):
    meeting = meeting_with(real_result, "CRM-1008")
    assert member_ids(meeting) == {"CRM-1008", "CAL-A9"}
    assert any(i.code == "date_recovered" for i in meeting.data_quality)
    assert meeting.requires_review


def test_missing_crm_time_is_filled_from_calendar_with_provenance(real_result):
    start = field(meeting_with(real_result, "CRM-1007"), "start")
    assert start.selected_source == "calendar" and start.crm_value is None


def test_location_format_conflict_from_problem_statement(real_result):
    meeting = meeting_with(real_result, "CRM-1002")
    assert {"location", "meeting_format"} <= set(meeting.conflict_fields)


def test_same_day_fund_vii_events_are_not_merged(real_result):
    assert member_ids(meeting_with(real_result, "CAL-A19")) == {"CAL-A19"}
