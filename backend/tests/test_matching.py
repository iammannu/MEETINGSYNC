"""Synthetic cross-source matching scenarios. Each test states the behaviour we want, independent of the data."""

from app.models.meeting import MatchDecision, ReconciliationStatus, SignalOutcome
from tests.conftest import cal, crm, field, meeting_with, member_ids, run


def test_exact_match_is_high_confidence():
    result = run([crm()], [cal()])
    assert len(result.meetings) == 1
    meeting = result.meetings[0]
    assert meeting.reconciliation_status == ReconciliationStatus.MATCHED
    assert meeting.match.decision == MatchDecision.HIGH_CONFIDENCE
    assert meeting.match.supporting and not meeting.match.contradicting


def test_every_match_explains_each_feature():
    meeting = run([crm()], [cal()]).meetings[0]
    features = {c.feature for c in meeting.match.contributions}
    assert features == {"date", "time", "identity", "title", "organizer", "location", "description"}
    assert all(c.detail for c in meeting.match.contributions)
    assert meeting.match.score == round(min(100, sum(c.points for c in meeting.match.contributions)), 1)


def test_fuzzy_title_with_acronym_and_different_wording_still_matches():
    result = run(
        [crm(subject="Quarterly Business Review")],
        [cal(title="QBR - Q2 Wrap", attendees=["sam.lee@ourfirm.com", "jane.doe@acmecap.com"])],
    )
    meeting = result.meetings[0]
    title = next(c for c in meeting.match.contributions if c.feature == "title")
    assert title.outcome == SignalOutcome.SUPPORT and "qbr" in title.detail
    assert meeting.reconciliation_status == ReconciliationStatus.MATCHED


def test_company_domain_supports_identity_without_named_person():
    result = run([crm(client_name=None)], [cal(attendees=["sam.lee@ourfirm.com", "someone.else@acmecap.com"])])
    identity = next(c for c in result.meetings[0].match.contributions if c.feature == "identity")
    assert identity.outcome == SignalOutcome.SUPPORT and "acmecap.com" in identity.detail


def test_missing_time_is_not_a_disagreement():
    meeting = run([crm(meeting_time=None)], [cal()]).meetings[0]
    time_signal = next(c for c in meeting.match.contributions if c.feature == "time")
    assert time_signal.outcome == SignalOutcome.MISSING and time_signal.points == 0
    assert "Start time" in meeting.match.missing
    assert field(meeting, "start").selected_source == "calendar"


def test_large_time_difference_is_never_high_confidence():
    # Everything else agrees strongly, so the score reaches the high-confidence threshold. Only the
    # 2-hour contradiction keeps this from being an automatic match.
    meeting = run(
        [crm(meeting_time="12:00", notes="Allocation strategy and fee schedule.")],
        [cal(description="Allocation strategy, fee schedule.")],
    ).meetings[0]
    assert meeting.match.score >= 70
    assert meeting.reconciliation_status == ReconciliationStatus.PROBABLE_MATCH
    assert meeting.requires_review
    assert field(meeting, "start").comparison.value == "conflict"


def test_same_date_with_no_other_evidence_is_not_enough():
    # Everything except the date is unknown on the CRM side. A shared date alone must not merge records.
    sparse = {"crm_id": "CRM-1", "meeting_date": "2025-06-10", "subject": "Meeting"}
    result = run([sparse], [cal()])
    assert len(result.meetings) == 2
    closest = meeting_with(result, "CRM-1").competing_candidates[0]
    assert closest.decision == MatchDecision.BELOW_THRESHOLD
    assert closest.score == 20


def test_same_date_with_contradicting_evidence_is_not_merged():
    result = run(
        [
            crm(
                subject="Budget Planning",
                client_name="Bob Stone",
                client_company="Stone Ltd",
                relationship_owner="Ann Bee",
                meeting_time="09:00",
                location="Cafe",
                notes="Budget.",
            )
        ],
        [cal()],
    )
    assert {m.reconciliation_status for m in result.meetings} == {
        ReconciliationStatus.CRM_ONLY,
        ReconciliationStatus.CALENDAR_ONLY,
    }


def test_different_dates_are_never_merged():
    result = run([crm(meeting_date="2025-06-11")], [cal()])
    assert len(result.meetings) == 2


def test_generic_title_words_earn_no_title_points():
    meeting = run([crm(subject="Weekly Team Sync")], [cal(title="Acme Capital - Weekly Team Sync")]).meetings[0]
    title = next(c for c in meeting.match.contributions if c.feature == "title")
    assert title.points == 0 and title.outcome == SignalOutcome.NEUTRAL


def test_generic_title_with_weak_other_evidence_does_not_match():
    result = run(
        [
            crm(
                subject="Weekly Team Sync",
                client_name=None,
                client_company=None,
                meeting_type="Internal",
                meeting_time=None,
                location=None,
                notes=None,
                relationship_owner=None,
            )
        ],
        [
            cal(
                title="Weekly Team Sync",
                attendees=["x.y@ourfirm.com", "a.b@ourfirm.com"],
                location=None,
                description=None,
            )
        ],
    )
    # Date (20) + internal-on-both-sides (10) is 30, below the review threshold.
    assert len(result.meetings) == 2


def test_internal_attendees_do_not_count_as_client_identity():
    # Same owner and internal attendee, but the client on the invite is someone else.
    result = run(
        [crm()],
        [
            cal(
                title="Other Corp - Intro",
                attendees=["sam.lee@ourfirm.com", "pat.k@othercorp.com"],
                description="Intro call.",
                location="Zoom",
            )
        ],
    )
    meeting = meeting_with(result, "CRM-1")
    assert meeting.reconciliation_status == ReconciliationStatus.CRM_ONLY
    closest = meeting.competing_candidates[0]
    identity = next(c for c in closest.contributions if c.feature == "identity")
    assert identity.outcome == SignalOutcome.CONTRADICT


def test_same_client_twice_on_one_day_pairs_by_time():
    result = run(
        [crm("CRM-A", meeting_time="09:00"), crm("CRM-B", meeting_time="16:00", subject="Fee Follow-up")],
        [
            cal("CAL-A", start_time="2025-06-10T09:00:00", end_time="2025-06-10T10:00:00"),
            cal(
                "CAL-B", title="Acme - Fee Follow-up", start_time="2025-06-10T16:00:00", end_time="2025-06-10T16:30:00"
            ),
        ],
    )
    assert member_ids(meeting_with(result, "CRM-A")) == {"CRM-A", "CAL-A"}
    assert member_ids(meeting_with(result, "CRM-B")) == {"CRM-B", "CAL-B"}


def test_competing_candidates_within_margin_are_left_unmerged_as_ambiguous():
    # Two calendar events are equally good matches for one CRM record. Picking one would be a coin flip.
    result = run([crm()], [cal("CAL-1"), cal("CAL-2")])
    statuses = {m.reconciliation_status for m in result.meetings}
    assert statuses == {ReconciliationStatus.AMBIGUOUS}
    assert len(result.meetings) == 3
    crm_meeting = meeting_with(result, "CRM-1")
    assert {c.calendar_id for c in crm_meeting.competing_candidates} == {"CAL-1", "CAL-2"}
    assert crm_meeting.requires_review


def test_near_tie_within_margin_is_ambiguous():
    # CAL-2 starts 15 minutes later: it scores a few points lower than CAL-1, well inside the 10-point margin.
    result = run(
        [crm()], [cal("CAL-1"), cal("CAL-2", start_time="2025-06-10T14:15:00", end_time="2025-06-10T15:15:00")]
    )
    scores = sorted(c.score for c in meeting_with(result, "CRM-1").competing_candidates)
    assert 0 < scores[1] - scores[0] <= 10
    assert meeting_with(result, "CRM-1").reconciliation_status == ReconciliationStatus.AMBIGUOUS


def test_clearly_better_candidate_wins_and_runner_up_is_reported():
    result = run(
        [crm()],
        [
            cal("CAL-1"),
            cal(
                "CAL-2",
                start_time="2025-06-10T14:30:00",
                end_time="2025-06-10T15:30:00",
                title="Acme - Catch up",
                description=None,
                location="Zoom",
            ),
        ],
    )
    winner = meeting_with(result, "CRM-1")
    assert member_ids(winner) == {"CRM-1", "CAL-1"}
    assert meeting_with(result, "CAL-2").reconciliation_status == ReconciliationStatus.CALENDAR_ONLY


def test_runner_up_with_better_partner_does_not_cause_false_ambiguity():
    # CRM-1 prefers CAL-1. CAL-2 is close for CRM-1, but CAL-2's best partner is CRM-2.
    result = run(
        [crm("CRM-1"), crm("CRM-2", meeting_time="14:15", subject="Acme Portfolio Review Two")],
        [
            cal("CAL-1"),
            cal(
                "CAL-2",
                start_time="2025-06-10T14:15:00",
                end_time="2025-06-10T15:00:00",
                title="Acme Portfolio Review Two",
            ),
        ],
    )
    assert member_ids(meeting_with(result, "CRM-1")) == {"CRM-1", "CAL-1"}
    assert member_ids(meeting_with(result, "CRM-2")) == {"CRM-2", "CAL-2"}


def test_single_source_records_survive():
    result = run([crm()], [])
    assert result.meetings[0].reconciliation_status == ReconciliationStatus.CRM_ONLY
    assert field(result.meetings[0], "start").comparison.value == "crm_only"


def test_empty_datasets_produce_no_meetings():
    assert run([], []).meetings == []
