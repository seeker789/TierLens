"""Export routines for tier lists: TXT, Markdown, CSV, JSON, and Multi-List Comparison Reports."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Union

from .merger import is_title_match, normalize_title
from .models import ExtractionResult, TierListRecord


def _get_record_data(record: Union[TierListRecord, ExtractionResult]) -> Dict[str, Any]:
    """Uniform dictionary converter for record or extraction result."""
    if isinstance(record, TierListRecord):
        return record.to_dict()
    elif isinstance(record, ExtractionResult):
        return record.to_dict()
    raise ValueError(f"Unsupported record type: {type(record)}")


def export_txt(
    record: Union[TierListRecord, ExtractionResult],
    out_path: Union[str, Path],
    include_years: bool = True,
    numbered: bool = True,
) -> Path:
    """Export tier list to clean human-readable plain text."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = _get_record_data(record)
    name = data.get("name") or data.get("tierlist_name") or "Tier List"
    tiers = data.get("tiers", [])

    total_movies = sum(len(t.get("movies", [])) for t in tiers)
    lines: List[str] = [
        "=" * 60,
        f"  TIER LIST: {name}",
        f"  Total Movies: {total_movies}  |  Total Tiers: {len(tiers)}",
        "=" * 60,
        "",
    ]

    for t in tiers:
        tier_name = t.get("tier_name", "Unknown")
        movies = t.get("movies", [])
        lines.append(f"[{tier_name}] ({len(movies)} movies)")
        lines.append("-" * 40)

        if not movies:
            lines.append("  (empty)")
        else:
            for idx, m in enumerate(movies, start=1):
                title = m.get("title", "")
                year = m.get("year", "")
                conf = m.get("confidence", "high").lower()
                notes = m.get("notes", "")

                movie_str = title
                if include_years and year:
                    movie_str += f" ({year})"
                if conf == "low":
                    movie_str += " [?]"
                if notes:
                    movie_str += f" - {notes}"

                prefix = f"  {idx:2d}. " if numbered else "  - "
                lines.append(f"{prefix}{movie_str}")

        lines.append("")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).strip() + "\n")

    return path


def export_md(
    record: Union[TierListRecord, ExtractionResult],
    out_path: Union[str, Path],
    include_summary_table: bool = True,
) -> Path:
    """Export tier list to formatted Markdown with optional summary table."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = _get_record_data(record)
    name = data.get("name") or data.get("tierlist_name") or "Tier List"
    tiers = data.get("tiers", [])

    total_movies = sum(len(t.get("movies", [])) for t in tiers)
    lines: List[str] = [
        f"# {name}",
        "",
        f"**Total Movies:** {total_movies} | **Tiers:** {len(tiers)}",
        "",
    ]

    if include_summary_table and tiers:
        lines.extend([
            "## Summary",
            "",
            "| Tier | Movie Count | Sample Titles |",
            "| :--- | :---: | :--- |",
        ])
        for t in tiers:
            t_name = t.get("tier_name", "")
            movies = t.get("movies", [])
            sample = ", ".join(m.get("title", "") for m in movies[:3])
            if len(movies) > 3:
                sample += f", ... (+{len(movies) - 3} more)"
            lines.append(f"| **{t_name}** | {len(movies)} | {sample} |")
        lines.append("")

    lines.append("## Rankings")
    lines.append("")

    for t in tiers:
        tier_name = t.get("tier_name", "Unknown")
        movies = t.get("movies", [])
        lines.append(f"### Tier {tier_name} ({len(movies)})")
        lines.append("")

        if not movies:
            lines.append("_No movies in this tier._")
        else:
            for idx, m in enumerate(movies, start=1):
                title = m.get("title", "")
                year = m.get("year", "")
                conf = m.get("confidence", "high").lower()
                notes = m.get("notes", "")

                line = f"{idx}. **{title}**"
                if year:
                    line += f" ({year})"
                if conf == "low":
                    line += " `[Needs Review]`"
                if notes:
                    line += f" — *{notes}*"
                lines.append(line)

        lines.append("")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).strip() + "\n")

    return path


def export_csv(
    record: Union[TierListRecord, ExtractionResult],
    out_path: Union[str, Path],
    with_bom: bool = True,
) -> Path:
    """Export tier list to CSV (tierlist,rank_order,tier,position,title,year,confidence,verified,notes)."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = _get_record_data(record)
    name = data.get("name") or data.get("tierlist_name") or "Tier List"
    tiers = data.get("tiers", [])

    encoding = "utf-8-sig" if with_bom else "utf-8"

    with open(path, "w", newline="", encoding=encoding) as f:
        writer = csv.writer(f)
        writer.writerow(["tierlist", "rank_order", "tier", "position", "title", "year", "confidence", "verified", "notes"])

        for t in tiers:
            rank_order = t.get("tier_order", 0)
            tier_name = t.get("tier_name", "")
            for m_idx, m in enumerate(t.get("movies", []), start=1):
                pos = m.get("position") or m_idx
                writer.writerow([
                    name,
                    rank_order,
                    tier_name,
                    pos,
                    m.get("title", ""),
                    m.get("year", ""),
                    m.get("confidence", "high"),
                    "yes" if m.get("verified") else "no",
                    m.get("notes", ""),
                ])

    return path


def export_json(
    record: Union[TierListRecord, ExtractionResult],
    out_path: Union[str, Path],
    indent: int = 2,
) -> Path:
    """Export tier list to structured JSON."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = _get_record_data(record)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False)

    return path


def export_comparison_report(
    records: List[TierListRecord],
    out_path: Union[str, Path],
    format: str = "md",
) -> Path:
    """Generate multi-tierlist comparison report.

    Compares movies appearing across multiple saved tier lists, showing
    assigned rank in each list and flagging rank disagreements.
    """
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if not records:
        empty_text = "No tier lists selected for comparison."
        path.write_text(empty_text, encoding="utf-8")
        return path

    list_names = [r.name or f"List #{r.id}" for r in records]

    # Map normalized title -> { 'title': canonical_title, 'year': canonical_year, 'ranks': {list_idx: tier_name} }
    movie_map: Dict[str, Dict[str, Any]] = {}

    for list_idx, rec in enumerate(records):
        for t in rec.tiers:
            for m in t.movies:
                norm = normalize_title(m.title)
                if not norm:
                    continue

                # Check if matches existing fuzzy title
                matched_key = None
                for existing_norm in movie_map:
                    if is_title_match(norm, existing_norm, threshold=0.88):
                        matched_key = existing_norm
                        break

                if matched_key is None:
                    matched_key = norm
                    movie_map[matched_key] = {
                        "title": m.title,
                        "year": m.year,
                        "ranks": {},
                    }

                # Record rank for this tier list
                movie_map[matched_key]["ranks"][list_idx] = t.tier_name
                if not movie_map[matched_key]["year"] and m.year:
                    movie_map[matched_key]["year"] = m.year

    # Sort movies by how many lists they appear in (descending), then title
    sorted_movies = sorted(
        movie_map.values(),
        key=lambda item: (-len(item["ranks"]), item["title"].lower()),
    )

    if format.lower() == "md":
        lines = [
            "# Multi-List Movie Rank Comparison Report",
            "",
            f"**Compared Tier Lists ({len(records)}):** " + ", ".join(f"`{name}`" for name in list_names),
            f"**Total Unique Movies Analyzed:** {len(sorted_movies)}",
            "",
            "### Cross-List Comparison Table",
            "",
        ]

        # Table header
        header_cols = ["Movie Title", "Year"] + [f"List: {name}" for name in list_names] + ["Disagreement?"]
        lines.append("| " + " | ".join(header_cols) + " |")
        lines.append("| " + " | ".join([":---", ":---:"] + [":---:"] * len(list_names) + [":---:"]) + " |")

        for m_data in sorted_movies:
            title = m_data["title"]
            year = m_data["year"] or "-"
            ranks = m_data["ranks"]

            rank_cols = []
            distinct_ranks = set()
            for i in range(len(records)):
                if i in ranks:
                    r_val = ranks[i]
                    rank_cols.append(r_val)
                    distinct_ranks.add(r_val.upper())
                else:
                    rank_cols.append("-")

            disagree = "⚠️ Diff" if len(distinct_ranks) > 1 else ("✓ Same" if len(distinct_ranks) == 1 and len(ranks) > 1 else "")

            row_cols = [f"**{title}**", year] + rank_cols + [disagree]
            lines.append("| " + " | ".join(row_cols) + " |")

        lines.append("")

    else:  # Plain text
        lines = [
            "=" * 80,
            "  MULTI-LIST MOVIE RANK COMPARISON REPORT",
            "=" * 80,
            f"Lists: {', '.join(list_names)}",
            f"Unique Movies: {len(sorted_movies)}",
            "-" * 80,
            "",
        ]
        for m_data in sorted_movies:
            title = m_data["title"]
            year = f" ({m_data['year']})" if m_data["year"] else ""
            ranks = m_data["ranks"]
            rank_parts = []
            distinct_ranks = set()
            for i, name in enumerate(list_names):
                if i in ranks:
                    rank_parts.append(f"{name}: [{ranks[i]}]")
                    distinct_ranks.add(ranks[i].upper())
                else:
                    rank_parts.append(f"{name}: [-]")

            flag = " [RANK DISAGREEMENT]" if len(distinct_ranks) > 1 else ""
            lines.append(f"* {title}{year}{flag}")
            lines.append("    " + " | ".join(rank_parts))

        lines.append("")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).strip() + "\n")

    return path
