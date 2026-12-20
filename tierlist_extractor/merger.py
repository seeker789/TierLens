"""Cross-tile tier alignment and fuzzy deduplication.

Preserves detected tier ordering and collapses overlap duplicates using
normalized titles and difflib.SequenceMatcher >= 0.88, keeping highest confidence.
"""

from __future__ import annotations

import difflib
import re
from typing import Dict, List, Optional, Tuple

from .models import ExtractedMovie, ExtractedTier

CONFIDENCE_RANK = {
    "high": 3,
    "medium": 2,
    "low": 1,
}

# Standard known tier orderings (normalized uppercase)
STANDARD_TIER_ORDER = [
    "S+", "S", "S-", "SS", "SSS",
    "A+", "A", "A-",
    "B+", "B", "B-",
    "C+", "C", "C-",
    "D+", "D", "D-",
    "E", "F",
    "MASTERPIECE", "EXCELLENT", "GREAT", "VERY GOOD", "GOOD",
    "DECENT", "AVERAGE", "MID", "MEDIOCRE", "BAD", "TERRIBLE", "TRASH",
    "UNWATCHED", "WATCHLIST", "DID NOT FINISH"
]


def normalize_title(title: str) -> str:
    """Normalize a movie title for fuzzy comparison.

    Lowercases, removes leading articles ('the ', 'a ', 'an '),
    removes punctuation, and collapses multiple spaces.
    """
    if not title:
        return ""
    t = title.lower().strip()
    # Strip common leading articles
    for article in ("the ", "a ", "an "):
        if t.startswith(article):
            t = t[len(article) :].strip()
            break
    # Remove punctuation, keep alphanumeric and spaces
    t = re.sub(r"[^\w\s]", " ", t)
    # Collapse multiple whitespaces
    t = re.sub(r"\s+", " ", t).strip()
    return t


def normalize_tier_name(tier_name: str) -> str:
    """Normalize tier name for grouping."""
    return re.sub(r"\s+", " ", tier_name.strip())


def is_title_match(title_a: str, title_b: str, threshold: float = 0.88) -> bool:
    """Check if two movie titles match using exact normalized or difflib similarity."""
    norm_a = normalize_title(title_a)
    norm_b = normalize_title(title_b)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    ratio = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
    return ratio >= threshold


def get_standard_tier_rank(tier_name: str) -> int:
    """Return standard rank index if known, or 999 if custom."""
    clean = tier_name.strip().upper()
    try:
        return STANDARD_TIER_ORDER.index(clean)
    except ValueError:
        return 999


def merge_movie_entries(existing: ExtractedMovie, incoming: ExtractedMovie) -> None:
    """Merge incoming movie data into existing, keeping highest confidence and backfilling fields."""
    ex_conf_score = CONFIDENCE_RANK.get(existing.confidence.lower(), 1)
    in_conf_score = CONFIDENCE_RANK.get(incoming.confidence.lower(), 1)

    if in_conf_score > ex_conf_score:
        existing.confidence = incoming.confidence
        # Prefer the title with higher confidence
        existing.title = incoming.title

    # Backfill missing year
    if not existing.year and incoming.year:
        existing.year = incoming.year

    # Merge or append notes
    if incoming.notes:
        if not existing.notes:
            existing.notes = incoming.notes
        elif incoming.notes not in existing.notes:
            existing.notes = f"{existing.notes}; {incoming.notes}"

    # Preserve verified state if either was marked
    if incoming.verified:
        existing.verified = True


def merge_tiers(raw_tiers: List[ExtractedTier], similarity_threshold: float = 0.88) -> List[ExtractedTier]:
    """Merge a collection of ExtractedTier objects from multiple tiles.

    - Preserves top-to-bottom tier ordering.
    - Groups movies by tier name (case-insensitive / normalized).
    - Deduplicates movies within each tier using normalized titles + SequenceMatcher >= threshold.
    - Keeps the highest confidence entry and fills missing year/notes.
    - Re-indexes position sequentially (1, 2, 3...) per tier.
    """
    ordered_tier_keys: List[str] = []
    tiers_by_key: Dict[str, ExtractedTier] = {}

    for raw_tier in raw_tiers:
        tier_key = normalize_tier_name(raw_tier.tier_name).upper()
        if not tier_key:
            continue

        if tier_key not in tiers_by_key:
            ordered_tier_keys.append(tier_key)
            tiers_by_key[tier_key] = ExtractedTier(
                tier_name=raw_tier.tier_name.strip(),
                tier_order=len(ordered_tier_keys),
                movies=[],
            )

        target_tier = tiers_by_key[tier_key]

        # Deduplicate movies inside this tier
        for movie in raw_tier.movies:
            if not movie.title.strip():
                continue

            matched_existing: Optional[ExtractedMovie] = None
            for ex in target_tier.movies:
                if is_title_match(ex.title, movie.title, threshold=similarity_threshold):
                    # Check years if both are present
                    if ex.year and movie.year and ex.year != movie.year:
                        # Year difference might mean different movie (e.g. remake), unless confidence is low
                        # If years differ by > 2 years, don't merge
                        try:
                            y1, y2 = int(ex.year), int(movie.year)
                            if abs(y1 - y2) > 2:
                                continue
                        except ValueError:
                            pass
                    matched_existing = ex
                    break

            if matched_existing is not None:
                merge_movie_entries(matched_existing, movie)
            else:
                new_m = ExtractedMovie(
                    title=movie.title.strip(),
                    year=movie.year.strip(),
                    confidence=movie.confidence.lower() if movie.confidence else "high",
                    notes=movie.notes.strip(),
                    position=len(target_tier.movies) + 1,
                    verified=movie.verified,
                    tier_name=target_tier.tier_name,
                )
                target_tier.movies.append(new_m)

    # Sort tiers if they match standard order, otherwise preserve original discovery order
    # Check if most tiers belong to STANDARD_TIER_ORDER
    known_count = sum(1 for k in ordered_tier_keys if get_standard_tier_rank(k) < 999)
    if known_count >= len(ordered_tier_keys) * 0.7 and len(ordered_tier_keys) >= 2:
        # Sort by standard rank
        sorted_keys = sorted(ordered_tier_keys, key=lambda k: (get_standard_tier_rank(k), ordered_tier_keys.index(k)))
    else:
        # Keep discovery order
        sorted_keys = ordered_tier_keys

    result_tiers: List[ExtractedTier] = []
    for order_idx, key in enumerate(sorted_keys, start=1):
        tier = tiers_by_key[key]
        tier.tier_order = order_idx
        # Renumber positions 1..N
        for pos_idx, m in enumerate(tier.movies, start=1):
            m.position = pos_idx
            m.tier_name = tier.tier_name
        result_tiers.append(tier)

    return result_tiers
