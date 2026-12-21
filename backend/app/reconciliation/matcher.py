"""Cross-source candidate generation, scoring and one-to-one assignment."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.config import MatchThresholds
from app.models.meeting import FeatureContribution, MatchDecision, MatchEvaluation, SignalOutcome
from app.models.records import NormalizedRecord
from app.reconciliation.signals import SIGNALS, SignalContext, start_gap_minutes


def is_candidate_pair(crm: NormalizedRecord, cal: NormalizedRecord) -> bool:
    """Blocking rule: only records on the same local date are compared.

    Neither source gives us a way to tell a reschedule from a different meeting, so meetings on different
    dates are never merged. A record with an unknown date stays a candidate, but it then has to earn its
    score without the date signal.
    """
    if crm.meeting_date is None or cal.meeting_date is None:
        return True
    return crm.meeting_date == cal.meeting_date


def evaluate_pair(
    crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext, thresholds: MatchThresholds
) -> MatchEvaluation:
    contributions = [signal(crm, cal, ctx) for signal in SIGNALS]
    score = round(max(0.0, min(100.0, sum(c.points for c in contributions))), 1)
    supporting = [c.detail for c in contributions if c.outcome == SignalOutcome.SUPPORT]
    contradicting = [c.detail for c in contributions if c.outcome == SignalOutcome.CONTRADICT]
    missing = [c.label for c in contributions if c.outcome == SignalOutcome.MISSING]
    decision, reason = _decide(score, contributions, crm, cal, thresholds)
    return MatchEvaluation(
        crm_id=crm.source_id,
        calendar_id=cal.source_id,
        score=score,
        decision=decision,
        contributions=contributions,
        supporting=supporting,
        contradicting=contradicting,
        missing=missing,
        explanation=reason,
    )


def _decide(
    score: float,
    contributions: list[FeatureContribution],
    crm: NormalizedRecord,
    cal: NormalizedRecord,
    t: MatchThresholds,
) -> tuple[MatchDecision, str]:
    support_count = sum(1 for c in contributions if c.outcome == SignalOutcome.SUPPORT and c.points > 0)
    gap = start_gap_minutes(crm, cal)
    strong_contradictions = []
    if gap is not None and gap > t.strong_time_conflict_minutes:
        strong_contradictions.append(f"start times are {gap} minutes apart")
    if any(c.feature == "identity" and c.outcome == SignalOutcome.CONTRADICT for c in contributions):
        strong_contradictions.append("the participants contradict each other")

    if score < t.review:
        return MatchDecision.BELOW_THRESHOLD, (
            f"Score {score:.0f} is below the review threshold of {t.review:.0f}; treated as different meetings."
        )
    if score >= t.high_confidence and support_count >= t.min_supporting_signals and not strong_contradictions:
        return MatchDecision.HIGH_CONFIDENCE, (
            f"Score {score:.0f} with {support_count} independent supporting signals and no strong contradiction."
        )
    reasons = []
    if strong_contradictions:
        reasons.append("strong contradictory evidence: " + "; ".join(strong_contradictions))
    if score < t.high_confidence:
        reasons.append(f"score {score:.0f} is below the high-confidence threshold of {t.high_confidence:.0f}")
    if support_count < t.min_supporting_signals:
        reasons.append(f"only {support_count} independent supporting signal(s)")
    return MatchDecision.NEEDS_REVIEW, "Probable match that needs human review: " + "; ".join(reasons) + "."


@dataclass
class AssignmentResult:
    pairs: list[MatchEvaluation] = field(default_factory=list)
    # Records left unmerged because two or more candidates were too close to call, keyed by record key.
    ambiguous: dict[str, list[MatchEvaluation]] = field(default_factory=dict)
    # Every evaluation at or above the review threshold, for "competing candidate" reporting.
    plausible: list[MatchEvaluation] = field(default_factory=list)
    # The best evaluation for each record, even below threshold, to explain why it stayed unmatched.
    best_by_record: dict[str, MatchEvaluation] = field(default_factory=dict)


def _sort_key(e: MatchEvaluation) -> tuple[float, str, str]:
    return (-e.score, e.crm_id, e.calendar_id)


def assign(
    crm_records: list[NormalizedRecord],
    cal_records: list[NormalizedRecord],
    ctx: SignalContext,
    thresholds: MatchThresholds,
) -> AssignmentResult:
    """Greedy one-to-one assignment in descending score order, with an ambiguity guard.

    Before accepting a pair we look for a *rival*: another plausible candidate for either record that scores
    within `ambiguity_margin` and has no better partner of its own. If there's a rival we don't merge. All
    records involved are reported as ambiguous instead.

    Ties are broken by source IDs, so results don't depend on input order. At this size greedy plus the
    guard is easier to explain than a global optimiser, and it gives the same answer whenever there's no
    near-tie. Near-ties are exactly the cases the guard sends to a human.
    """
    result = AssignmentResult()
    evaluations = [
        evaluate_pair(c, k, ctx, thresholds) for c in crm_records for k in cal_records if is_candidate_pair(c, k)
    ]
    for e in sorted(evaluations, key=_sort_key):
        for key in (f"crm:{e.crm_id}", f"calendar:{e.calendar_id}"):
            result.best_by_record.setdefault(key, e)

    plausible = sorted((e for e in evaluations if e.score >= thresholds.review), key=_sort_key)
    result.plausible = plausible
    taken: set[str] = set()

    def available(e: MatchEvaluation) -> bool:
        return f"crm:{e.crm_id}" not in taken and f"calendar:{e.calendar_id}" not in taken

    def best_score(record_key: str) -> float:
        return max(
            (
                e.score
                for e in plausible
                if available(e) and record_key in (f"crm:{e.crm_id}", f"calendar:{e.calendar_id}")
            ),
            default=0.0,
        )

    for pair in plausible:
        if not available(pair):
            continue
        rivals = []
        for other in plausible:
            if other is pair or not available(other):
                continue
            if other.crm_id == pair.crm_id:
                rival_key = f"calendar:{other.calendar_id}"
            elif other.calendar_id == pair.calendar_id:
                rival_key = f"crm:{other.crm_id}"
            else:
                continue
            close = other.score >= pair.score - thresholds.ambiguity_margin
            # A rival counts only if *this* contested record is its best option. Otherwise it's
            # better explained by another match.
            if close and best_score(rival_key) <= other.score:
                rivals.append(other)
        if rivals:
            group = [pair, *rivals]
            keys = {k for e in group for k in (f"crm:{e.crm_id}", f"calendar:{e.calendar_id}")}
            for key in sorted(keys):
                result.ambiguous[key] = [e for e in group if key in (f"crm:{e.crm_id}", f"calendar:{e.calendar_id}")]
            taken |= keys
            continue
        result.pairs.append(pair)
        taken |= {f"crm:{pair.crm_id}", f"calendar:{pair.calendar_id}"}
    return result
