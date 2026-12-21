from datetime import date, time

import pytest

from app.models.records import MeetingFormat
from app.normalization.dates import parse_clock_time, parse_meeting_date, parse_timestamp
from app.normalization.text import (
    collapse_acronyms,
    company_matches_domain,
    infer_format_from_location,
    is_placeholder_name,
    name_matches_email,
    normalize_email,
)
from tests.conftest import NY


class TestMeetingDates:
    def test_iso_date(self):
        assert parse_meeting_date("2025-03-10").value == date(2025, 3, 10)

    def test_malformed_but_unambiguous_date_is_recovered_with_note(self):
        parsed = parse_meeting_date("03-15/2025")
        assert parsed.value == date(2025, 3, 15)
        assert parsed.outcome == "recovered"
        assert "03-15/2025" in parsed.note

    def test_ambiguous_day_month_is_not_guessed(self):
        parsed = parse_meeting_date("03-04/2025")
        assert parsed.value is None
        assert parsed.outcome == "invalid"
        assert "ambiguous" in parsed.note

    def test_identical_day_and_month_is_unambiguous(self):
        assert parse_meeting_date("03/03/2025").value == date(2025, 3, 3)

    @pytest.mark.parametrize("raw", ["15-03-25", "next tuesday", "2025-02-30", "13-13/2025"])
    def test_unusable_dates_are_invalid(self, raw):
        assert parse_meeting_date(raw).value is None

    @pytest.mark.parametrize("raw", [None, "", "   "])
    def test_missing_date(self, raw):
        assert parse_meeting_date(raw).outcome == "missing"


class TestTimes:
    def test_missing_time_is_unknown_not_midnight(self):
        parsed = parse_clock_time(None)
        assert parsed.value is None and parsed.outcome == "missing"

    def test_valid_and_invalid_times(self):
        assert parse_clock_time("08:30").value == time(8, 30)
        assert parse_clock_time("25:00").value is None

    def test_naive_timestamp_is_local_wall_clock(self):
        parsed = parse_timestamp("2025-03-10T14:00:00", NY)
        assert parsed.value.hour == 14 and not parsed.was_offset_aware
        assert parsed.value.utcoffset().total_seconds() == -4 * 3600  # EDT, DST began 2025-03-09

    def test_utc_timestamp_converted_using_daylight_time(self):
        # 19:00Z in mid-March 2025 is 15:00 EDT, not 14:00. A fixed UTC-5 offset would be wrong here.
        parsed = parse_timestamp("2025-03-13T19:00:00Z", NY)
        assert parsed.was_offset_aware
        assert (parsed.value.hour, parsed.value.tzname()) == (15, "EDT")

    def test_utc_timestamp_converted_using_standard_time_in_winter(self):
        parsed = parse_timestamp("2025-01-13T19:00:00Z", NY)
        assert (parsed.value.hour, parsed.value.tzname()) == (14, "EST")

    def test_timestamp_without_seconds_is_valid_iso(self):
        assert parse_timestamp("2025-03-14T20:00", NY).value.minute == 0

    def test_garbage_timestamp_is_invalid(self):
        assert parse_timestamp("tomorrow 3pm", NY).outcome == "invalid"


class TestEmailsAndNames:
    def test_obfuscated_email_is_recovered(self):
        result = normalize_email("raj.patel[at]atlasvc.com")
        assert (result.email, result.outcome) == ("raj.patel@atlasvc.com", "recovered")

    def test_non_email_attendee_is_not_invented(self):
        result = normalize_email("external-guests")
        assert result.email is None and result.outcome == "invalid"

    def test_full_name_matches_email_local_part(self):
        assert name_matches_email("Kevin O'Brien", "kevin.obrien@pinnaclegp.com")
        assert name_matches_email("David Park", "dpark@meridiancap.com")

    def test_shared_first_name_is_not_a_match(self):
        assert not name_matches_email("Michael Reeves", "michael.ross@firma.com")

    def test_single_token_name_never_matches(self):
        assert not name_matches_email("Michael", "michael@x.com")

    def test_company_matches_abbreviated_domain(self):
        assert company_matches_domain("Granite Point Capital", "t@granitepointcap.com")
        assert company_matches_domain("Horizon Wealth Partners", "e@horizonwp.com")

    def test_generic_company_words_do_not_match_domains(self):
        # "Capital" alone must not link "Meridian Capital" to evergreencap.com.
        assert not company_matches_domain("Meridian Capital", "m@capitalgroup.com")

    def test_placeholder_names(self):
        assert is_placeholder_name("Multiple")
        assert not is_placeholder_name("Lisa Tran")


class TestTitlesAndLocations:
    def test_acronyms_collapse_including_generic_words(self):
        assert collapse_acronyms(["quarterly", "business", "review"], ["qbr", "q1", "wrap"]) == ["qbr"]

    def test_acronym_with_short_prefix_token(self):
        assert collapse_acronyms(["lp", "advisory", "committee", "prep"], ["lpac", "prep"]) == ["lpac", "prep"]

    def test_words_present_in_both_texts_are_not_absorbed(self):
        assert collapse_acronyms(["lpac", "prep"], ["lp", "advisory", "committee", "prep"]) == ["lpac", "prep"]

    @pytest.mark.parametrize(
        "location,expected",
        [
            ("Zoom - https://zoom.us/j/1", MeetingFormat.VIRTUAL),
            ("Virtual - Microsoft Teams", MeetingFormat.VIRTUAL),
            ("HQ - Boardroom", MeetingFormat.IN_PERSON),
            (None, None),
        ],
    )
    def test_format_inferred_from_location(self, location, expected):
        assert infer_format_from_location(location) == expected
