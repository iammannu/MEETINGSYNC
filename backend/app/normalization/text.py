"""Text normalization helpers for names, emails, companies, titles and locations.

The word lists below are generic English or business vocabulary, not values taken from the dataset. They
stop common words from counting as identifying evidence.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.models.records import MeetingFormat

_EMAIL = re.compile(r"^[a-z0-9._%+'-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")
_OBFUSCATED_AT = re.compile(r"\s*(\[at\]|\(at\)|\{at\})\s*")
_URL = re.compile(r"https?://\S+")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

# Words that describe *kinds* of meeting rather than a specific one. Sharing them is not evidence.
GENERIC_TITLE_WORDS = frozenset(
    """
    a an and the of for with to re on at in by w meeting meet call sync review discussion discuss update
    updates follow up followup check quick session weekly daily monthly team internal working chat touch
    base catch intro introductory
    """.split()
)

# Business-entity words that appear in many company names and so cannot identify one.
GENERIC_COMPANY_WORDS = frozenset(
    """
    the and of co company corp corporation inc llc llp ltd lp plc group holdings holding capital partners
    partner advisors advisers advisory investments investment investors ventures venture management asset
    assets wealth institutional fund funds financial global international associates trust
    """.split()
)

GENERIC_LOCATION_WORDS = frozenset(
    """
    the a of room conference office floor main hq building suite restaurant virtual meeting large small
    """.split()
)

STOPWORDS = frozenset(
    """
    a an and the of for with to re on at in by is are be was were will may from as it its this that our
    their his her they he she we you i about into over via per so if or not no up
    """.split()
)

VIRTUAL_KEYWORDS = frozenset({"zoom", "teams", "webex", "meet", "virtual", "dial", "video", "hangouts", "online"})

# Values that occupy a name field without naming anyone.
PLACEHOLDER_NAMES = frozenset({"multiple", "various", "tbd", "tba", "unknown", "n a", "na", "none", "group"})


def clean_text(value: object) -> str | None:
    """Trim a free-text value. Empty strings become None (unknown), never ""."""
    if value is None or not isinstance(value, str):
        return None
    collapsed = " ".join(value.split())
    return collapsed or None


def fold(value: str) -> str:
    """Lowercase, strip accents and apostrophes, and replace punctuation with spaces."""
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    ascii_text = ascii_text.lower().replace("'", "").replace("’", "")
    return _NON_ALNUM.sub(" ", ascii_text).strip()


def tokens(value: str | None) -> list[str]:
    return fold(value).split() if value else []


def is_placeholder_name(value: str | None) -> bool:
    return value is not None and fold(value) in PLACEHOLDER_NAMES


@dataclass(frozen=True)
class EmailResult:
    email: str | None
    outcome: str  # ok | recovered | invalid
    note: str | None = None


def normalize_email(raw: object) -> EmailResult:
    if not isinstance(raw, str) or not raw.strip():
        return EmailResult(None, "invalid", "Empty attendee entry.")
    candidate = raw.strip().lower()
    if _EMAIL.match(candidate):
        return EmailResult(candidate, "ok")
    recovered = _OBFUSCATED_AT.sub("@", candidate)
    if recovered != candidate and _EMAIL.match(recovered):
        return EmailResult(recovered, "recovered", f"Obfuscated address '{raw}' recovered as '{recovered}'.")
    return EmailResult(None, "invalid", f"'{raw}' is not an email address; kept as an unresolved attendee.")


def email_domain(email: str) -> str:
    return email.rsplit("@", 1)[1]


def domain_label(email: str) -> str:
    """Return the registrable label of an email domain: 'david@meridiancap.com' -> 'meridiancap'."""
    labels = email_domain(email).split(".")
    return labels[-2] if len(labels) >= 2 else labels[0]


def email_local_tokens(email: str) -> list[str]:
    return [t for t in re.split(r"[._+\-']", email.split("@", 1)[0].lower()) if t]


def name_matches_email(name: str | None, email: str) -> bool:
    """True when a person's full name is the email local part.

    Accepts first.last, firstlast and flast. A first name on its own is never enough, so
    'Michael Reeves' does not match 'michael.ross@...'.
    """
    name_tokens = tokens(name)
    if len(name_tokens) < 2:
        return False
    local_tokens = email_local_tokens(email)
    local_joined = "".join(local_tokens)
    first, last = name_tokens[0], name_tokens[-1]
    return (
        set(local_tokens) == set(name_tokens)
        or local_joined == "".join(name_tokens)
        or local_joined == first + last
        or local_joined == first[0] + last
    )


def distinctive_company_tokens(company: str | None) -> list[str]:
    return [t for t in tokens(company) if t not in GENERIC_COMPANY_WORDS and len(t) >= 4]


def company_matches_domain(company: str | None, email: str) -> bool:
    """Companies abbreviate their domains ('Granite Point Capital' -> granitepointcap), so we check whether
    the domain label begins with, or contains, a distinctive (non-generic) company word."""
    label = domain_label(email)
    return any(token in label for token in distinctive_company_tokens(company))


def informative_tokens(value: str | None, exclude: set[str] | frozenset[str] = frozenset()) -> list[str]:
    return [t for t in tokens(value) if t not in GENERIC_TITLE_WORDS and t not in exclude]


def collapse_acronyms(words: list[str], acronym_source: list[str]) -> list[str]:
    """Replace phrases in `words` with an acronym that appears in `acronym_source`.

    'quarterly business review' becomes 'qbr' if 'qbr' is in the other text. Very short tokens are often
    acronyms already, so they contribute all their letters: 'lp advisory committee' -> 'lpac'.
    """
    source = set(acronym_source)
    acronyms = {t for t in source if 2 <= len(t) <= 5 and t.isalpha() and t not in words}
    if not acronyms:
        return list(words)
    result: list[str] = []
    i = 0
    while i < len(words):
        for j in range(len(words), i + 1, -1):
            window = words[i:j]
            # A word that already appears in the other text is matched directly. Absorbing it into an
            # acronym would lose that match ('lpac prep' must not become 'lp').
            if any(w in source for w in window):
                continue
            initials = "".join(w if len(w) <= 2 else w[0] for w in window)
            if initials in acronyms:
                result.append(initials)
                i = j
                break
        else:
            result.append(words[i])
            i += 1
    return result


def tokens_equivalent(a: str, b: str) -> bool:
    """Exact match, or a shared stem of at least 5 characters ('invest' / 'investment')."""
    if a == b:
        return True
    shorter, longer = sorted((a, b), key=len)
    return len(shorter) >= 5 and longer.startswith(shorter)


def shared_tokens(a: list[str], b: list[str]) -> list[str]:
    """Tokens of `a` that have an equivalent in `b`, each token of `b` used at most once."""
    remaining = list(dict.fromkeys(b))
    shared: list[str] = []
    for token in dict.fromkeys(a):
        partner = next((r for r in remaining if tokens_equivalent(token, r)), None)
        if partner is not None:
            shared.append(token)
            remaining.remove(partner)
    return shared


def dice(a: list[str], b: list[str]) -> tuple[float, list[str]]:
    """Dice coefficient on unique tokens, using the equivalence rule above."""
    ua, ub = list(dict.fromkeys(a)), list(dict.fromkeys(b))
    if not ua or not ub:
        return 0.0, []
    common = shared_tokens(ua, ub)
    return 2 * len(common) / (len(ua) + len(ub)), common


def location_tokens(location: str | None) -> list[str]:
    return tokens(_URL.sub(" ", location)) if location else []


def infer_format_from_location(location: str | None) -> MeetingFormat | None:
    words = set(location_tokens(location))
    if not words:
        return None
    return MeetingFormat.VIRTUAL if words & VIRTUAL_KEYWORDS else MeetingFormat.IN_PERSON


def content_tokens(value: str | None) -> list[str]:
    """Words of a free-text description that carry topic meaning."""
    return [t for t in tokens(value) if t not in STOPWORDS and t not in GENERIC_TITLE_WORDS and len(t) > 1]
