"""Data models for TierList Movie Extractor."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Tile:
    """Represents a cropped slice of a tier list image ready for vision analysis."""
    index: int
    row_index: int
    col_index: int
    x: int
    y: int
    width: int
    height: int
    data: bytes  # PNG encoded image bytes
    tier_hint: str = ""
    badge_attached: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractedMovie:
    """A single movie identified in a tier row."""
    title: str
    year: str = ""
    confidence: str = "high"  # "high", "medium", "low"
    notes: str = ""
    position: int = 0
    verified: bool = False
    id: Optional[int] = None
    tier_id: Optional[int] = None
    tierlist_id: Optional[int] = None
    tier_name: str = ""  # contextual helper when flattened

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "year": self.year,
            "confidence": self.confidence,
            "notes": self.notes,
            "position": self.position,
            "verified": self.verified,
            "tier_id": self.tier_id,
            "tierlist_id": self.tierlist_id,
            "tier_name": self.tier_name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ExtractedMovie:
        return cls(
            id=data.get("id"),
            title=str(data.get("title", "")).strip(),
            year=str(data.get("year", "")).strip(),
            confidence=str(data.get("confidence", "high")).lower(),
            notes=str(data.get("notes", "")).strip(),
            position=int(data.get("position", 0)),
            verified=bool(data.get("verified", False)),
            tier_id=data.get("tier_id"),
            tierlist_id=data.get("tierlist_id"),
            tier_name=str(data.get("tier_name", "")).strip(),
        )


@dataclass
class ExtractedTier:
    """A ranked tier containing an ordered list of movies."""
    tier_name: str
    tier_order: int = 0
    movies: List[ExtractedMovie] = field(default_factory=list)
    id: Optional[int] = None
    tierlist_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "tierlist_id": self.tierlist_id,
            "tier_name": self.tier_name,
            "tier_order": self.tier_order,
            "movies": [m.to_dict() for m in self.movies],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ExtractedTier:
        tier = cls(
            id=data.get("id"),
            tierlist_id=data.get("tierlist_id"),
            tier_name=str(data.get("tier_name", "")).strip(),
            tier_order=int(data.get("tier_order", 0)),
            movies=[],
        )
        for m in data.get("movies", []):
            movie_obj = ExtractedMovie.from_dict(m)
            if not movie_obj.tier_name:
                movie_obj.tier_name = tier.tier_name
            tier.movies.append(movie_obj)
        return tier


@dataclass
class ExtractionResult:
    """The complete result of extracting a tier list from an image."""
    tierlist_name: str = ""
    source_image: str = ""
    tiers: List[ExtractedTier] = field(default_factory=list)
    total_tiles: int = 0
    processed_tiles: int = 0
    errors: List[str] = field(default_factory=list)

    def total_movies(self) -> int:
        return sum(len(t.movies) for t in self.tiers)

    def low_confidence_count(self) -> int:
        return sum(1 for t in self.tiers for m in t.movies if m.confidence.lower() == "low")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tierlist_name": self.tierlist_name,
            "source_image": self.source_image,
            "total_tiles": self.total_tiles,
            "processed_tiles": self.processed_tiles,
            "errors": self.errors,
            "tiers": [t.to_dict() for t in self.tiers],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ExtractionResult:
        result = cls(
            tierlist_name=str(data.get("tierlist_name", "")),
            source_image=str(data.get("source_image", "")),
            total_tiles=int(data.get("total_tiles", 0)),
            processed_tiles=int(data.get("processed_tiles", 0)),
            errors=list(data.get("errors", [])),
            tiers=[],
        )
        for t in data.get("tiers", []):
            result.tiers.append(ExtractedTier.from_dict(t))
        return result


@dataclass
class TierListRecord:
    """Full database record representing a saved tier list."""
    id: Optional[int] = None
    name: str = ""
    source_image: str = ""
    created_at: str = ""
    notes: str = ""
    tiers: List[ExtractedTier] = field(default_factory=list)

    def total_movies(self) -> int:
        return sum(len(t.movies) for t in self.tiers)

    def low_confidence_count(self) -> int:
        return sum(1 for t in self.tiers for m in t.movies if m.confidence.lower() == "low")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "source_image": self.source_image,
            "created_at": self.created_at,
            "notes": self.notes,
            "tiers": [t.to_dict() for t in self.tiers],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TierListRecord:
        record = cls(
            id=data.get("id"),
            name=str(data.get("name", "")),
            source_image=str(data.get("source_image", "")),
            created_at=str(data.get("created_at", "")),
            notes=str(data.get("notes", "")),
            tiers=[],
        )
        for t in data.get("tiers", []):
            record.tiers.append(ExtractedTier.from_dict(t))
        return record
