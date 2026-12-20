"""SQLite Rank Catalogue persistence, search, filtering, and CRUD operations."""

from __future__ import annotations

import datetime
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from .models import ExtractedMovie, ExtractedTier, TierListRecord

DEFAULT_DB_PATH = Path("data/catalogue.db")


def get_db_connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open SQLite connection with row factory and foreign keys enabled."""
    if db_path is None:
        db_path = DEFAULT_DB_PATH
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session(db_path: str | Path | None = None) -> Generator[sqlite3.Connection, None, None]:
    """Context manager for SQLite connection that guarantees connection is closed."""
    conn = get_db_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: str | Path | None = None) -> None:
    """Initialize SQLite database tables and indexes."""
    with db_session(db_path) as conn:
        with conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tierlists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    source_image TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS tiers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tierlist_id INTEGER NOT NULL REFERENCES tierlists(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    rank_order INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS movies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tierlist_id INTEGER NOT NULL REFERENCES tierlists(id) ON DELETE CASCADE,
                    tier_id INTEGER NOT NULL REFERENCES tiers(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL DEFAULT 0,
                    title TEXT NOT NULL,
                    year TEXT DEFAULT '',
                    confidence TEXT NOT NULL DEFAULT 'high',
                    notes TEXT DEFAULT '',
                    verified INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_tiers_tierlist ON tiers(tierlist_id);
                CREATE INDEX IF NOT EXISTS idx_movies_tierlist ON movies(tierlist_id);
                CREATE INDEX IF NOT EXISTS idx_movies_tier ON movies(tier_id);
                CREATE INDEX IF NOT EXISTS idx_movies_title ON movies(title);
                CREATE INDEX IF NOT EXISTS idx_movies_conf ON movies(confidence);
                CREATE INDEX IF NOT EXISTS idx_movies_verified ON movies(verified);
                """
            )


def save_tierlist(
    name: str,
    tiers: List[ExtractedTier],
    source_image: str = "",
    notes: str = "",
    db_path: str | Path | None = None,
) -> int:
    """Save a tier list and its tiers & movies into SQLite catalogue. Returns new tierlist id."""
    init_db(db_path)
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with db_session(db_path) as conn:
        with conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO tierlists (name, source_image, created_at, notes) VALUES (?, ?, ?, ?)",
                (name, source_image, now_str, notes),
            )
            tierlist_id = cur.lastrowid
            assert tierlist_id is not None

            for t_order, tier in enumerate(tiers, start=1):
                cur.execute(
                    "INSERT INTO tiers (tierlist_id, name, rank_order) VALUES (?, ?, ?)",
                    (tierlist_id, tier.tier_name, tier.tier_order or t_order),
                )
                tier_id = cur.lastrowid
                assert tier_id is not None

                for m_pos, movie in enumerate(tier.movies, start=1):
                    cur.execute(
                        """
                        INSERT INTO movies (tierlist_id, tier_id, position, title, year, confidence, notes, verified)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tierlist_id,
                            tier_id,
                            movie.position or m_pos,
                            movie.title,
                            movie.year,
                            movie.confidence.lower(),
                            movie.notes,
                            1 if movie.verified else 0,
                        ),
                    )

            return tierlist_id


def get_tierlist(tierlist_id: int, db_path: str | Path | None = None) -> Optional[TierListRecord]:
    """Retrieve full TierListRecord by ID."""
    init_db(db_path)
    with db_session(db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM tierlists WHERE id = ?", (tierlist_id,))
        tl_row = cur.fetchone()
        if not tl_row:
            return None

        record = TierListRecord(
            id=tl_row["id"],
            name=tl_row["name"],
            source_image=tl_row["source_image"],
            created_at=tl_row["created_at"],
            notes=tl_row["notes"],
            tiers=[],
        )

        cur.execute("SELECT * FROM tiers WHERE tierlist_id = ? ORDER BY rank_order ASC, id ASC", (tierlist_id,))
        tier_rows = cur.fetchall()

        for t_row in tier_rows:
            tier_obj = ExtractedTier(
                id=t_row["id"],
                tierlist_id=tierlist_id,
                tier_name=t_row["name"],
                tier_order=t_row["rank_order"],
                movies=[],
            )

            cur.execute(
                "SELECT * FROM movies WHERE tier_id = ? ORDER BY position ASC, id ASC",
                (t_row["id"],),
            )
            for m_row in cur.fetchall():
                tier_obj.movies.append(
                    ExtractedMovie(
                        id=m_row["id"],
                        tierlist_id=tierlist_id,
                        tier_id=t_row["id"],
                        position=m_row["position"],
                        title=m_row["title"],
                        year=m_row["year"] or "",
                        confidence=m_row["confidence"],
                        notes=m_row["notes"] or "",
                        verified=bool(m_row["verified"]),
                        tier_name=t_row["name"],
                    )
                )

            record.tiers.append(tier_obj)

        return record


def get_tierlist_by_name(name: str, db_path: str | Path | None = None) -> Optional[TierListRecord]:
    """Retrieve full TierListRecord by name (latest if duplicates)."""
    init_db(db_path)
    with db_session(db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM tierlists WHERE name = ? ORDER BY id DESC LIMIT 1", (name,))
        row = cur.fetchone()
        if not row:
            return None
        return get_tierlist(row["id"], db_path)


def list_tierlists(db_path: str | Path | None = None) -> List[Dict[str, Any]]:
    """List all saved tier lists with summary counts."""
    init_db(db_path)
    with db_session(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT
                tl.id,
                tl.name,
                tl.source_image,
                tl.created_at,
                tl.notes,
                COUNT(m.id) as movie_count,
                SUM(CASE WHEN LOWER(m.confidence) = 'low' THEN 1 ELSE 0 END) as low_conf_count,
                SUM(CASE WHEN m.verified = 1 THEN 1 ELSE 0 END) as verified_count
            FROM tierlists tl
            LEFT JOIN movies m ON tl.id = m.tierlist_id
            GROUP BY tl.id
            ORDER BY tl.id DESC
            """
        )
        results: List[Dict[str, Any]] = []
        for r in cur.fetchall():
            results.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "source_image": r["source_image"],
                    "created_at": r["created_at"],
                    "notes": r["notes"],
                    "movie_count": r["movie_count"] or 0,
                    "low_conf_count": r["low_conf_count"] or 0,
                    "verified_count": r["verified_count"] or 0,
                }
            )
        return results


def delete_tierlist(tierlist_id: int, db_path: str | Path | None = None) -> bool:
    """Delete a tier list and all associated tiers and movies."""
    init_db(db_path)
    with db_session(db_path) as conn:
        with conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM tierlists WHERE id = ?", (tierlist_id,))
            return cur.rowcount > 0


def update_movie(
    movie_id: int,
    title: str,
    year: str = "",
    confidence: str = "high",
    notes: str = "",
    verified: bool = False,
    tier_id: Optional[int] = None,
    db_path: str | Path | None = None,
) -> bool:
    """Update an existing movie record."""
    init_db(db_path)
    with db_session(db_path) as conn:
        with conn:
            cur = conn.cursor()
            if tier_id is not None:
                cur.execute(
                    """
                    UPDATE movies
                    SET title = ?, year = ?, confidence = ?, notes = ?, verified = ?, tier_id = ?
                    WHERE id = ?
                    """,
                    (title.strip(), year.strip(), confidence.lower(), notes.strip(), 1 if verified else 0, tier_id, movie_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE movies
                    SET title = ?, year = ?, confidence = ?, notes = ?, verified = ?
                    WHERE id = ?
                    """,
                    (title.strip(), year.strip(), confidence.lower(), notes.strip(), 1 if verified else 0, movie_id),
                )
            return cur.rowcount > 0


def move_movie_tier(movie_id: int, target_tier_id: int, db_path: str | Path | None = None) -> bool:
    """Move a movie to a different tier within the same tier list."""
    init_db(db_path)
    with db_session(db_path) as conn:
        with conn:
            cur = conn.cursor()
            # Find max position in target tier
            cur.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM movies WHERE tier_id = ?", (target_tier_id,))
            next_pos = cur.fetchone()[0]

            cur.execute(
                "UPDATE movies SET tier_id = ?, position = ? WHERE id = ?",
                (target_tier_id, next_pos, movie_id),
            )
            return cur.rowcount > 0


def add_movie(
    tierlist_id: int,
    tier_id: int,
    title: str,
    year: str = "",
    confidence: str = "high",
    notes: str = "",
    verified: bool = False,
    db_path: str | Path | None = None,
) -> int:
    """Insert a new movie into a tier."""
    init_db(db_path)
    with db_session(db_path) as conn:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM movies WHERE tier_id = ?", (tier_id,))
            next_pos = cur.fetchone()[0]

            cur.execute(
                """
                INSERT INTO movies (tierlist_id, tier_id, position, title, year, confidence, notes, verified)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tierlist_id, tier_id, next_pos, title.strip(), year.strip(), confidence.lower(), notes.strip(), 1 if verified else 0),
            )
            return cur.lastrowid or 0


def delete_movie(movie_id: int, db_path: str | Path | None = None) -> bool:
    """Delete a movie by ID."""
    init_db(db_path)
    with db_session(db_path) as conn:
        with conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM movies WHERE id = ?", (movie_id,))
            return cur.rowcount > 0


def search_movies(
    query: str = "",
    tierlist_id: Optional[int] = None,
    tier_id: Optional[int] = None,
    confidence: Optional[str] = None,
    verified: Optional[bool] = None,
    db_path: str | Path | None = None,
) -> List[Dict[str, Any]]:
    """Search and filter movies across tier lists."""
    init_db(db_path)
    with db_session(db_path) as conn:
        sql = """
            SELECT
                m.id,
                m.tierlist_id,
                tl.name as tierlist_name,
                m.tier_id,
                t.name as tier_name,
                t.rank_order as tier_order,
                m.position,
                m.title,
                m.year,
                m.confidence,
                m.notes,
                m.verified
            FROM movies m
            JOIN tiers t ON m.tier_id = t.id
            JOIN tierlists tl ON m.tierlist_id = tl.id
            WHERE 1=1
        """
        params: List[Any] = []

        if query.strip():
            sql += " AND (m.title LIKE ? OR m.notes LIKE ?)"
            pattern = f"%{query.strip()}%"
            params.extend([pattern, pattern])

        if tierlist_id is not None:
            sql += " AND m.tierlist_id = ?"
            params.append(tierlist_id)

        if tier_id is not None:
            sql += " AND m.tier_id = ?"
            params.append(tier_id)

        if confidence is not None and confidence.strip() and confidence.lower() != "all":
            sql += " AND LOWER(m.confidence) = ?"
            params.append(confidence.strip().lower())

        if verified is not None:
            sql += " AND m.verified = ?"
            params.append(1 if verified else 0)

        sql += " ORDER BY tl.id DESC, t.rank_order ASC, m.position ASC, m.id ASC"

        cur = conn.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall()

        return [dict(r) for r in rows]


def get_stats(db_path: str | Path | None = None) -> Dict[str, Any]:
    """Calculate summary statistics for catalogue."""
    init_db(db_path)
    with db_session(db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM tierlists")
        total_tierlists = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM movies")
        total_movies = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM movies WHERE verified = 1")
        total_verified = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM movies WHERE LOWER(confidence) = 'low'")
        total_low_conf = cur.fetchone()[0]

        return {
            "total_tierlists": total_tierlists,
            "total_movies": total_movies,
            "total_verified": total_verified,
            "total_low_conf": total_low_conf,
        }
