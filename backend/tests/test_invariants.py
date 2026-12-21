"""Properties that must hold for any input, checked on the real data."""

import copy
import json
import random
from collections import Counter

from app.models.meeting import Comparison
from app.services.meeting_service import MeetingService
from tests.conftest import DATA_DIR, run


def _signature(result):
    return [
        (
            m.id,
            sorted(s.source_id for s in m.sources),
            m.reconciliation_status,
            m.match and m.match.score,
            m.conflict_fields,
            m.requires_review,
        )
        for m in result.meetings
    ]


def test_every_source_record_is_accounted_for_exactly_once(real_result, raw_crm, raw_calendar):
    members = Counter(s.source_id for m in real_result.meetings for s in m.sources)
    expected = {r["crm_id"] for r in raw_crm} | {r["event_id"] for r in raw_calendar}
    assert set(members) == expected
    assert all(count == 1 for count in members.values()), "a record belongs to more than one meeting"
    assert sum(members.values()) == 42


def test_each_meeting_has_at_most_one_record_per_source(real_result):
    for m in real_result.meetings:
        sources = [s.source for s in m.sources]
        assert len(sources) == len(set(sources))


def test_reordering_input_gives_equivalent_result(raw_crm, raw_calendar, settings, real_result):
    rng = random.Random(7)
    for _ in range(5):
        crm_shuffled, cal_shuffled = raw_crm[:], raw_calendar[:]
        rng.shuffle(crm_shuffled)
        rng.shuffle(cal_shuffled)
        assert _signature(run(crm_shuffled, cal_shuffled, settings)) == _signature(real_result)


def test_repeated_runs_are_identical(raw_crm, raw_calendar, settings, real_result):
    again = run(raw_crm, raw_calendar, settings)
    assert again.model_dump_json() == real_result.model_dump_json()


def test_original_values_are_not_mutated(raw_crm, raw_calendar, settings):
    crm_copy, cal_copy = copy.deepcopy(raw_crm), copy.deepcopy(raw_calendar)
    result = run(crm_copy, cal_copy, settings)
    assert crm_copy == raw_crm and cal_copy == raw_calendar
    on_disk = json.loads((DATA_DIR / "crm_events.json").read_text(encoding="utf-8"))
    for m in result.meetings:
        if m.raw_records["crm"]:
            assert m.raw_records["crm"] in on_disk


def test_statistics_agree_with_meetings(real_result):
    stats = MeetingService(real_result).statistics()
    meetings = real_result.meetings
    assert stats.total_meetings == len(meetings)
    assert stats.matched + stats.probable_matches + stats.ambiguous + stats.crm_only + stats.calendar_only == len(
        meetings
    )
    assert stats.with_conflicts == sum(m.has_conflicts for m in meetings)
    assert stats.requiring_review == sum(m.requires_review for m in meetings)
    assert stats.source_records_accounted_for == stats.source_records["total"] == 42


def test_every_selected_value_has_traceable_provenance(real_result):
    for m in real_result.meetings:
        for f in m.fields:
            assert f.reason, f"{m.id}.{f.field} has no reason"
            if f.value not in (None, []):
                assert f.selected_source in ("crm", "calendar", "both"), f"{m.id}.{f.field}"
                source_value = {"crm": f.crm_value, "calendar": f.calendar_value}
                if f.selected_source in source_value and f.field != "status":
                    assert f.value == source_value[f.selected_source]
            if f.comparison == Comparison.CONFLICT:
                assert f.crm_value is not None and f.calendar_value is not None


def test_meeting_ids_are_unique_and_stable(real_result, raw_crm, raw_calendar, settings):
    ids = [m.id for m in real_result.meetings]
    assert len(ids) == len(set(ids))
    assert ids == [m.id for m in run(list(reversed(raw_crm)), raw_calendar, settings).meetings]
