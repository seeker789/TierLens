"""Command-line interface subcommand handlers."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

from .catalogue import get_stats, get_tierlist, get_tierlist_by_name, list_tierlists, save_tierlist
from .exporters import export_comparison_report, export_csv, export_json, export_md, export_txt
from .gemini_vision import extract_from_image
from .merger import merge_tiers
from .models import ExtractionResult, TierListRecord
from .settings import get_settings


def handle_extract(args: argparse.Namespace) -> int:
    settings = get_settings()
    api_key = settings.gemini_api_key

    if not api_key:
        print("Error: Gemini API key is not set. Set GEMINI_API_KEY environment variable or save in settings.", file=sys.stderr)
        return 1

    images: List[str] = args.images
    mode = getattr(args, "mode", "auto")
    merge_all = getattr(args, "merge", False)
    custom_name = getattr(args, "name", None)
    out_file = getattr(args, "out", None)
    save_db = getattr(args, "save_db", False)

    from .gemini_vision import batch_extract_images

    print(f"Starting extraction for {len(images)} image(s) using model '{settings.gemini_model}'...")

    def on_img_start(curr: int, total: int, filename: str) -> None:
        print(f"[{curr}/{total}] Slicing and extracting: {filename}")

    def on_prog(curr: int, total: int, count: int) -> None:
        print(f"  -> Tile {curr}/{total} processed ({count} movie candidates found)", end="\r", flush=True)

    image_paths = [Path(p) for p in images]
    individual_results, merged_res = batch_extract_images(
        image_sources=image_paths,
        api_key=api_key,
        model=settings.gemini_model,
        mode=mode,
        strip_height=settings.strip_height,
        overlap_pct=settings.overlap_pct,
        merge_all=merge_all,
        merged_name=custom_name or "Merged Tier List",
        on_image_start=on_img_start,
        on_tile_progress=on_prog,
    )
    print()

    for r in individual_results:
        print(f"  Finished '{r.tierlist_name}': {r.total_movies()} movies across {len(r.tiers)} tiers.")
        for err in r.errors:
            print(f"  [Warning] {err}", file=sys.stderr)

    if not individual_results or all(r.total_movies() == 0 and r.errors for r in individual_results):
        print("No images were successfully processed.", file=sys.stderr)
        return 1

    final_result: ExtractionResult = merged_res if (merge_all and merged_res is not None) else individual_results[0]
    if merge_all and merged_res:
        print(f"\nMerged Result: {final_result.total_movies()} unique movies across {len(final_result.tiers)} tiers.")

    # Save to SQLite catalogue if requested
    if save_db:
        targets_to_save = [final_result] if merge_all else individual_results
        for r in targets_to_save:
            if r.tiers:
                db_id = save_tierlist(
                    name=r.tierlist_name or "Extracted Tier List",
                    tiers=r.tiers,
                    source_image=r.source_image,
                    notes=f"Extracted with Gemini Vision ({settings.gemini_model})",
                )
                print(f"Saved '{r.tierlist_name}' to catalogue database with ID #{db_id}")

    # Export to file if requested
    if out_file:
        out_p = Path(out_file)
        ext = out_p.suffix.lower()
        if ext == ".md":
            export_md(final_result, out_p)
        elif ext == ".csv":
            export_csv(final_result, out_p)
        elif ext == ".json":
            export_json(final_result, out_p)
        else:
            export_txt(final_result, out_p)
        print(f"Exported to: {out_p.resolve()}")

    return 0


def handle_export(args: argparse.Namespace) -> int:
    target = getattr(args, "tierlist", None)
    fmt = getattr(args, "format", "txt").lower()
    out_file = getattr(args, "out", "")

    if not out_file:
        print("Error: --out path is required.", file=sys.stderr)
        return 1

    record: TierListRecord | None = None
    if target:
        if target.isdigit():
            record = get_tierlist(int(target))
        if record is None:
            record = get_tierlist_by_name(target)
        if record is None:
            print(f"Error: Tier list '{target}' not found in catalogue.", file=sys.stderr)
            return 1
    else:
        # Default to most recent tier list
        lists = list_tierlists()
        if not lists:
            print("Error: No tier lists found in catalogue.", file=sys.stderr)
            return 1
        record = get_tierlist(lists[0]["id"])
        assert record is not None

    out_p = Path(out_file)
    if fmt == "md":
        export_md(record, out_p)
    elif fmt == "csv":
        export_csv(record, out_p)
    elif fmt == "json":
        export_json(record, out_p)
    else:
        export_txt(record, out_p)

    print(f"Exported '{record.name}' ({record.total_movies()} movies) to: {out_p.resolve()}")
    return 0


def handle_list(args: argparse.Namespace) -> int:
    records = list_tierlists()
    if getattr(args, "json", False):
        print(json.dumps(records, indent=2))
        return 0

    if not records:
        print("Catalogue is currently empty. Run 'extract' or launch the app to import tier lists.")
        return 0

    print("=" * 75)
    print(f"{'ID':<4} | {'Name':<30} | {'Movies':<7} | {'Low Conf':<8} | {'Date':<19}")
    print("-" * 75)
    for r in records:
        print(f"{r['id']:<4} | {r['name'][:30]:<30} | {r['movie_count']:<7} | {r['low_conf_count']:<8} | {r['created_at']}")
    print("=" * 75)
    stats = get_stats()
    print(f"Total Tier Lists: {stats['total_tierlists']} | Total Movies: {stats['total_movies']} | Verified: {stats['total_verified']}")
    return 0


def handle_compare(args: argparse.Namespace) -> int:
    lists = list_tierlists()
    if len(lists) < 2:
        print("Comparison requires at least 2 saved tier lists in the catalogue.", file=sys.stderr)
        return 1

    records: List[TierListRecord] = []
    for item in lists:
        rec = get_tierlist(item["id"])
        if rec:
            records.append(rec)

    fmt = getattr(args, "format", "md").lower()
    out_file = getattr(args, "out", "comparison_report.md")

    export_comparison_report(records, out_file, format=fmt)
    print(f"Comparison report comparing {len(records)} tier lists exported to: {Path(out_file).resolve()}")
    return 0
