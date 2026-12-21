import pytest

from app.models.meeting import Comparison, ConflictSeverity, ReconciliationStatus
from app.models.records import MeetingStatus
from app.reconciliation.merge import merge_status
from tests.conftest import cal, crm, field, meeting_with, run


class TestSameSourceDuplicates:
    def test_overlapping_events_with_same_participants_are_flagged_not_merged(self):
        result = run(
            [],
            [
                cal("CAL-1"),
                cal(
                    "CAL-2",
                    start_time="2025-06-10T14:30:00",
                    end_time="2025-06-10T15:30:00",
                    created_at="2025-06-05T10:00:00Z",
                ),
            ],
        )
        assert len(result.meetings) == 2  # both records kept
        first = meeting_with(result, "CAL-1")
        assert first.duplicate_flags[0].duplicate_of.source_id == "CAL-2"
        assert first.duplicate_flags[0].other_meeting_id == meeting_with(result, "CAL-2").id
        assert first.requires_review
        assert "created 4 day(s) after" in first.duplicate_flags[0].explanation

    def test_back_to_back_meetings_are_not_duplicates(self):
        result = run([], [cal("CAL-1"), cal("CAL-2", start_time="2025-06-10T15:00:00", end_time="2025-06-10T16:00:00")])
        assert all(not m.duplicate_flags for m in result.meetings)

    def test_same_client_at_separate_times_is_not_a_duplicate(self):
        result = run([crm("CRM-1", meeting_time="09:00"), crm("CRM-2", meeting_time="15:00")], [])
        assert all(not m.duplicate_flags for m in result.meetings)

    def test_crm_records_without_end_time_use_start_proximity(self):
        result = run([crm("CRM-1"), crm("CRM-2", meeting_time="14:15")], [])
        assert meeting_with(result, "CRM-1").duplicate_flags

    def test_recurring_occurrences_are_grouped_and_never_duplicates(self):
        weekly = dict(title="Weekly Team Sync", is_recurring=True, attendees=["sam.lee@ourfirm.com", "a.b@ourfirm.com"])
        result = run(
            [],
            [
                cal("CAL-1", **weekly),
                cal("CAL-2", start_time="2025-06-17T14:00:00", end_time="2025-06-17T15:00:00", **weekly),
            ],
        )
        assert len(result.meetings) == 2
        assert all(not m.duplicate_flags for m in result.meetings)
        series = meeting_with(result, "CAL-1").recurring_series
        assert series.occurrence_ids == ["CAL-1", "CAL-2"]


class TestStatusPolicy:
    @pytest.mark.parametrize(
        "crm_status,cal_status,expected,comparison",
        [
            (MeetingStatus.COMPLETED, MeetingStatus.CONFIRMED, MeetingStatus.COMPLETED, Comparison.COMPATIBLE),
            (MeetingStatus.SCHEDULED, MeetingStatus.CONFIRMED, MeetingStatus.CONFIRMED, Comparison.COMPATIBLE),
            (MeetingStatus.CONFIRMED, MeetingStatus.CONFIRMED, MeetingStatus.CONFIRMED, Comparison.AGREE),
            (MeetingStatus.TENTATIVE, MeetingStatus.CONFIRMED, MeetingStatus.CONFIRMED, Comparison.CONFLICT),
            (MeetingStatus.CANCELLED, MeetingStatus.CONFIRMED, MeetingStatus.CANCELLED, Comparison.CONFLICT),
            (MeetingStatus.CONFIRMED, MeetingStatus.CANCELLED, MeetingStatus.CANCELLED, Comparison.CONFLICT),
        ],
    )
    def test_status_compatibility(self, crm_status, cal_status, expected, comparison):
        value, result, _, _ = merge_status(crm_status, cal_status)
        assert (value, result) == (expected, comparison)

    def test_cancellation_disagreement_is_significant_and_needs_review(self):
        meeting = run([crm(status="Cancelled")], [cal()]).meetings[0]
        status = field(meeting, "status")
        assert status.severity == ConflictSeverity.SIGNIFICANT
        assert (status.crm_value, status.calendar_value, status.value) == ("cancelled", "confirmed", "cancelled")
        assert meeting.requires_review and "status" in meeting.conflict_fields


class TestFieldMerge:
    def test_more_specific_compatible_location_is_not_a_conflict(self):
        meeting = run([crm(location="HQ - Conference Room B")], [cal(location="Conference Room B")]).meetings[0]
        loc = field(meeting, "location")
        assert loc.comparison == Comparison.COMPATIBLE
        assert loc.value == "HQ - Conference Room B" and loc.selected_source == "crm"
        assert not meeting.has_conflicts

    def test_in_person_vs_zoom_is_a_significant_conflict_but_still_a_match(self):
        meeting = run([crm(location="NYC Office")], [cal(location="Zoom - https://zoom.us/j/1")]).meetings[0]
        assert meeting.reconciliation_status == ReconciliationStatus.MATCHED  # identity is separate from conflicts
        assert field(meeting, "location").severity == ConflictSeverity.SIGNIFICANT
        assert {"location", "meeting_format"} <= set(meeting.conflict_fields)
        assert meeting.requires_review

    def test_small_time_difference_is_minor_and_calendar_time_selected(self):
        meeting = run([crm(meeting_time="14:15")], [cal()]).meetings[0]
        start = field(meeting, "start")
        assert start.severity == ConflictSeverity.MINOR and start.selected_source == "calendar"
        assert start.crm_original == "2025-06-10 14:15"

    def test_titles_with_different_wording_are_compatible_not_conflicting(self):
        meeting = run([crm()], [cal()]).meetings[0]
        assert field(meeting, "title").comparison == Comparison.COMPATIBLE
        assert meeting.title == "Portfolio Review"  # CRM subject is the business name
