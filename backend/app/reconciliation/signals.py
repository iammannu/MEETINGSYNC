"""Cross-source matching signals.

Each signal compares one aspect of a CRM record with a calendar record and returns a FeatureContribution:
points, the maximum it could have earned, whether it supports, contradicts or lacks evidence, and a
sentence a reviewer can read. Missing data always scores 0, so absence is never counted as disagreement.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import MatchWeights
from app.models.meeting import FeatureContribution, SignalOutcome
from app.models.records import MeetingFormat, NormalizedRecord
from app.normalization.text import (
    GENERIC_LOCATION_WORDS,
    collapse_acronyms,
    company_matches_domain,
    content_tokens,
    dice,
    distinctive_company_tokens,
    email_domain,
    informative_tokens,
    location_tokens,
    name_matches_email,
    shared_tokens,
    tokens,
)


@dataclass(frozen=True)
class SignalContext:
    weights: MatchWeights
    internal_domains: frozenset[str]

    def external_emails(self, record: NormalizedRecord) -> list[str]:
        return [e for e in record.attendee_emails if email_domain(e) not in self.internal_domains]


def _contribution(
    feature: str, label: str, points: float, max_points: float, outcome: SignalOutcome, detail: str
) -> FeatureContribution:
    return FeatureContribution(
        feature=feature, label=label, points=round(points, 1), max_points=max_points, outcome=outcome, detail=detail
    )


def date_signal(crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext) -> FeatureContribution:
    w = ctx.weights.same_date
    if crm.meeting_date is None or cal.meeting_date is None:
        return _contribution(
            "date",
            "Meeting date",
            0,
            w,
            SignalOutcome.MISSING,
            "Date unknown in at least one source, so it can't support or rule out a match.",
        )
    if crm.meeting_date == cal.meeting_date:
        return _contribution(
            "date",
            "Meeting date",
            w,
            w,
            SignalOutcome.SUPPORT,
            f"Both records are on {crm.meeting_date.isoformat()} (local time).",
        )
    # Candidate generation normally excludes these pairs. This branch keeps the signal total on its own.
    return _contribution(
        "date",
        "Meeting date",
        0,
        w,
        SignalOutcome.CONTRADICT,
        f"Different dates: {crm.meeting_date} vs {cal.meeting_date}.",
    )


def start_gap_minutes(crm: NormalizedRecord, cal: NormalizedRecord) -> int | None:
    if crm.start is None or cal.start is None:
        return None
    return int(abs((crm.start - cal.start).total_seconds()) // 60)


def time_signal(crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext) -> FeatureContribution:
    w = ctx.weights
    gap = start_gap_minutes(crm, cal)
    label = "Start time"
    if gap is None:
        return _contribution(
            "time", label, 0, w.time_exact, SignalOutcome.MISSING, "Start time unknown in at least one source."
        )
    times = f"CRM {crm.start:%H:%M} vs calendar {cal.start:%H:%M %Z}"
    if gap == 0:
        return _contribution(
            "time", label, w.time_exact, w.time_exact, SignalOutcome.SUPPORT, f"Same start time ({times})."
        )
    if gap <= 15:
        return _contribution(
            "time", label, w.time_within_15, w.time_exact, SignalOutcome.SUPPORT, f"Within {gap} min ({times})."
        )
    if gap <= 30:
        return _contribution(
            "time", label, w.time_within_30, w.time_exact, SignalOutcome.SUPPORT, f"{gap} min apart ({times})."
        )
    points = w.time_within_60 if gap <= 60 else w.time_far
    return _contribution(
        "time", label, points, w.time_exact, SignalOutcome.CONTRADICT, f"Start times differ by {gap} min ({times})."
    )


def identity_signal(crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext) -> FeatureContribution:
    """Client identity: CRM client and company against the calendar's *external* attendees.

    Internal attendees appear on nearly every invite, so they're excluded. Otherwise they'd make unrelated
    meetings look related.
    """
    w = ctx.weights
    label = "Client / participants"
    external = ctx.external_emails(cal)
    crm_internal = crm.is_internal is True
    company_tokens = distinctive_company_tokens(crm.client_company)

    if crm_internal:
        if cal.is_internal is True:
            return _contribution(
                "identity",
                label,
                w.internal_consistent,
                w.identity_cap,
                SignalOutcome.SUPPORT,
                "Both records describe internal-only meetings.",
            )
        if external:
            return _contribution(
                "identity",
                label,
                w.audience_mismatch,
                w.identity_cap,
                SignalOutcome.CONTRADICT,
                f"CRM marks the meeting internal, but the invite includes external attendees "
                f"({', '.join(external)}).",
            )
        return _contribution(
            "identity",
            label,
            0,
            w.identity_cap,
            SignalOutcome.MISSING,
            "CRM meeting is internal; the calendar participant list doesn't confirm or refute it.",
        )

    if crm.client_name is None and not company_tokens:
        return _contribution(
            "identity",
            label,
            0,
            w.identity_cap,
            SignalOutcome.MISSING,
            "CRM record has no usable client identity (missing or placeholder).",
        )

    points, reasons = 0.0, []
    name_hit = next((e for e in external if name_matches_email(crm.client_name, e)), None)
    if name_hit:
        points += w.client_name_email
        reasons.append(f"client {crm.client_name} matches attendee {name_hit}")
    domain_hit = next((e for e in external if company_matches_domain(crm.client_company, e)), None)
    if domain_hit:
        points += w.company_domain
        reasons.append(f"company {crm.client_company} matches domain {email_domain(domain_hit)}")
    elif company_tokens and set(company_tokens) & set(tokens(cal.title)):
        points += w.company_in_title
        reasons.append(f"company {crm.client_company} named in calendar title")

    if points > 0:
        points = min(points, w.identity_cap)
        return _contribution(
            "identity",
            label,
            points,
            w.identity_cap,
            SignalOutcome.SUPPORT,
            "Identity agrees: " + "; ".join(reasons) + ".",
        )
    if external:
        return _contribution(
            "identity",
            label,
            w.identity_contradiction,
            w.identity_cap,
            SignalOutcome.CONTRADICT,
            f"The invite's external attendees ({', '.join(external)}) don't include the CRM client "
            f"({crm.client_name or crm.client_company}).",
        )
    if cal.is_internal is True:
        return _contribution(
            "identity",
            label,
            w.audience_mismatch,
            w.identity_cap,
            SignalOutcome.CONTRADICT,
            "CRM meeting has an external client, but the invite has internal attendees only.",
        )
    return _contribution(
        "identity",
        label,
        0,
        w.identity_cap,
        SignalOutcome.MISSING,
        "The calendar record lists no identifiable external attendees to compare with the client.",
    )


def title_signal(crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext) -> FeatureContribution:
    """Title similarity on informative words only.

    Company and client words are removed (identity already counts them), generic meeting words are ignored,
    and acronyms are aligned (QBR <-> Quarterly Business Review). Titles vary a lot between systems, so a
    low score is never treated as a contradiction.
    """
    w = ctx.weights.title_max
    label = "Title"
    if not crm.title or not cal.title:
        return _contribution("title", label, 0, w, SignalOutcome.MISSING, "Title missing in at least one source.")
    identity_words = set(tokens(crm.client_company)) | set(tokens(crm.client_name))
    crm_words = [t for t in tokens(crm.title) if t not in identity_words]
    cal_words = [t for t in tokens(cal.title) if t not in identity_words]
    # Collapse acronyms before dropping generic words: 'review' is generic but is the R in 'QBR'.
    crm_words, cal_words = collapse_acronyms(crm_words, cal_words), collapse_acronyms(cal_words, crm_words)
    similarity, common = dice(informative_tokens(" ".join(crm_words)), informative_tokens(" ".join(cal_words)))
    if not common:
        return _contribution(
            "title",
            label,
            0,
            w,
            SignalOutcome.NEUTRAL,
            f"No distinctive words in common ('{crm.title}' vs '{cal.title}'); generic words ignored.",
        )
    return _contribution(
        "title",
        label,
        w * similarity,
        w,
        SignalOutcome.SUPPORT,
        f"Shared distinctive words: {', '.join(common)} (similarity {similarity:.2f}).",
    )


def organizer_signal(crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext) -> FeatureContribution:
    """CRM relationship owner against calendar organizer. These are related but distinct roles, so a
    mismatch is only weak contradictory evidence."""
    w = ctx.weights
    label = "Owner / organizer"
    if not crm.owner_name or not cal.organizer_email:
        return _contribution(
            "organizer", label, 0, w.organizer_is_owner, SignalOutcome.MISSING, "Owner or organizer missing."
        )
    if name_matches_email(crm.owner_name, cal.organizer_email):
        return _contribution(
            "organizer",
            label,
            w.organizer_is_owner,
            w.organizer_is_owner,
            SignalOutcome.SUPPORT,
            f"Relationship owner {crm.owner_name} organized the invite.",
        )
    attendee = next((e for e in cal.attendee_emails if name_matches_email(crm.owner_name, e)), None)
    if attendee:
        return _contribution(
            "organizer",
            label,
            w.owner_is_attendee,
            w.organizer_is_owner,
            SignalOutcome.SUPPORT,
            f"Relationship owner {crm.owner_name} is an attendee ({cal.organizer_email} organized).",
        )
    return _contribution(
        "organizer",
        label,
        w.owner_mismatch,
        w.organizer_is_owner,
        SignalOutcome.CONTRADICT,
        f"Relationship owner {crm.owner_name} is not on the invite ({cal.organizer_email} organized).",
    )


def location_relation(a: str | None, b: str | None) -> str | None:
    """Classify two location strings: same | contained | similar | different. None if either is missing."""
    ta, tb = location_tokens(a), location_tokens(b)
    if not ta or not tb:
        return None
    sa, sb = set(ta), set(tb)
    if sa == sb:
        return "same"
    if sa <= sb or sb <= sa:
        return "contained"
    distinctive = [t for t in shared_tokens(ta, tb) if t not in GENERIC_LOCATION_WORDS]
    return "similar" if distinctive else "different"


def location_signal(crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext) -> FeatureContribution:
    w = ctx.weights
    label = "Location / format"
    if crm.meeting_format and cal.meeting_format and crm.meeting_format != cal.meeting_format:
        return _contribution(
            "location",
            label,
            w.location_conflict,
            w.location_compatible,
            SignalOutcome.CONTRADICT,
            f"Format differs: CRM {crm.meeting_format.value.replace('_', '-')} "
            f"('{crm.location or 'no location'}') vs calendar '{cal.location}'.",
        )
    relation = location_relation(crm.location, cal.location)
    if relation in ("same", "contained"):
        return _contribution(
            "location",
            label,
            w.location_compatible,
            w.location_compatible,
            SignalOutcome.SUPPORT,
            f"Locations agree ('{crm.location}' / '{cal.location}').",
        )
    if relation == "similar":
        return _contribution(
            "location",
            label,
            w.location_similar,
            w.location_compatible,
            SignalOutcome.SUPPORT,
            f"Locations look like the same place ('{crm.location}' / '{cal.location}').",
        )
    if relation == "different":
        both_virtual = crm.meeting_format == cal.meeting_format == MeetingFormat.VIRTUAL
        return _contribution(
            "location",
            label,
            0 if both_virtual else w.location_conflict,
            w.location_compatible,
            SignalOutcome.NEUTRAL if both_virtual else SignalOutcome.CONTRADICT,
            f"Different locations ('{crm.location}' vs '{cal.location}').",
        )
    if crm.meeting_format and crm.meeting_format == cal.meeting_format:
        return _contribution(
            "location",
            label,
            w.format_consistent,
            w.location_compatible,
            SignalOutcome.SUPPORT,
            f"Both {crm.meeting_format.value.replace('_', '-')}; one side has no location text.",
        )
    return _contribution(
        "location", label, 0, w.location_compatible, SignalOutcome.MISSING, "Location missing in at least one source."
    )


def description_signal(crm: NormalizedRecord, cal: NormalizedRecord, ctx: SignalContext) -> FeatureContribution:
    w = ctx.weights.description_max
    label = "Notes / description"
    if not crm.notes or not cal.notes:
        return _contribution("description", label, 0, w, SignalOutcome.MISSING, "Notes or description missing.")
    crm_words, cal_words = content_tokens(crm.notes), content_tokens(cal.notes)
    crm_words, cal_words = collapse_acronyms(crm_words, cal_words), collapse_acronyms(cal_words, crm_words)
    common = shared_tokens(crm_words, cal_words)
    if not common:
        return _contribution("description", label, 0, w, SignalOutcome.NEUTRAL, "No topic words in common.")
    # Counting shared topic words (rather than a ratio) avoids penalising long CRM notes.
    points = min(w, len(common) * w / 3)
    return _contribution(
        "description", label, points, w, SignalOutcome.SUPPORT, f"Shared topic words: {', '.join(common)}."
    )


SIGNALS = (
    date_signal,
    time_signal,
    identity_signal,
    title_signal,
    organizer_signal,
    location_signal,
    description_signal,
)
