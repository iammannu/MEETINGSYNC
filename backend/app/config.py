"""Centralised configuration.

Runtime settings come from environment variables. Matching weights and thresholds sit here rather than in
the algorithm so they can be reviewed in one place. Their reasoning is in docs/RECONCILIATION.md.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class MatchWeights:
    """Points added (positive) or subtracted (negative) by each cross-source signal.

    Missing evidence always contributes 0. The positive maxima add up to 105 and the final score is
    clamped to 0..100, so the score is a heuristic and not a probability.
    """

    same_date: float = 20.0

    time_exact: float = 20.0
    time_within_15: float = 14.0
    time_within_30: float = 8.0
    time_within_60: float = -5.0
    time_far: float = -15.0

    client_name_email: float = 22.0
    company_domain: float = 10.0
    company_in_title: float = 6.0
    identity_cap: float = 30.0
    internal_consistent: float = 10.0
    identity_contradiction: float = -15.0
    audience_mismatch: float = -10.0

    title_max: float = 15.0

    organizer_is_owner: float = 10.0
    owner_is_attendee: float = 6.0
    owner_mismatch: float = -5.0

    location_compatible: float = 5.0
    location_similar: float = 3.0
    format_consistent: float = 2.0
    location_conflict: float = -3.0

    description_max: float = 5.0


@dataclass(frozen=True)
class MatchThresholds:
    high_confidence: float = 70.0
    review: float = 45.0
    # A rival candidate within this many points makes a pairing ambiguous.
    ambiguity_margin: float = 10.0
    # A high-confidence match needs at least this many independent signals with positive points.
    min_supporting_signals: int = 3
    # A start-time gap above this is strong contradictory evidence.
    strong_time_conflict_minutes: int = 60


@dataclass(frozen=True)
class DuplicateThresholds:
    potential_duplicate: float = 60.0
    # Start times this close count as overlapping when no end time is known (CRM records).
    start_proximity_minutes: int = 30


@dataclass(frozen=True)
class Settings:
    crm_file: Path
    calendar_file: Path
    default_timezone: str
    # Empty means: infer internal domains from calendar organizer addresses.
    internal_domains: tuple[str, ...]
    cors_origins: tuple[str, ...]
    # Built React app (frontend/dist). When it exists, FastAPI serves the UI alongside the API.
    frontend_dist: Path
    weights: MatchWeights = field(default_factory=MatchWeights)
    thresholds: MatchThresholds = field(default_factory=MatchThresholds)
    duplicates: DuplicateThresholds = field(default_factory=DuplicateThresholds)


def _split_env(name: str, default: str = "") -> tuple[str, ...]:
    return tuple(part.strip().lower() for part in os.getenv(name, default).split(",") if part.strip())


def load_settings() -> Settings:
    data_dir = Path(os.getenv("DATA_DIR", _REPO_ROOT / "data"))
    return Settings(
        crm_file=Path(os.getenv("CRM_FILE", data_dir / "crm_events.json")),
        calendar_file=Path(os.getenv("CALENDAR_FILE", data_dir / "calendar_events.json")),
        default_timezone=os.getenv("DEFAULT_TIMEZONE", "America/New_York"),
        internal_domains=_split_env("INTERNAL_DOMAINS"),
        # Only the Vite dev server (npm run dev) is cross-origin; the built UI is served same-origin by FastAPI.
        cors_origins=_split_env("CORS_ORIGINS", "http://localhost:5173"),
        frontend_dist=Path(os.getenv("FRONTEND_DIST", _REPO_ROOT / "frontend" / "dist")),
    )
