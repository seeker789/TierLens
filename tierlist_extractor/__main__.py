"""Main entry point for TierList Movie Extractor & Rank Catalogue."""

from __future__ import annotations

import argparse
import sys


def run_selftest() -> int:
    """Non-GUI sanity check: verifies stdlib modules, models, slicer, and merger."""
    try:
        from .models import ExtractedMovie, ExtractedTier, ExtractionResult, Tile, TierListRecord
        from .image_slicer import ImageMatrix, slice_image
        from .merger import merge_tiers, normalize_title, is_title_match

        # Test ImageMatrix creation and PNG encode/decode
        img = ImageMatrix.create(100, 100, (255, 0, 0, 255))
        png_bytes = img.to_png()
        decoded = ImageMatrix.from_png(png_bytes)
        assert decoded.width == 100
        assert decoded.height == 100
        assert decoded.get_pixel(0, 0) == (255, 0, 0, 255)

        # Test title matching
        assert is_title_match("The Shawshank Redemption", "Shawshank Redemption")
        assert normalize_title("The Godfather: Part II") == "godfather part ii"

        # Test merger
        t1 = ExtractedTier(
            tier_name="S",
            movies=[
                ExtractedMovie(title="Inception", year="2010", confidence="high"),
                ExtractedMovie(title="The Dark Knight", year="", confidence="medium"),
            ],
        )
        t2 = ExtractedTier(
            tier_name="S",
            movies=[
                ExtractedMovie(title="Dark Knight", year="2008", confidence="high"),
                ExtractedMovie(title="Interstellar", year="2014", confidence="high"),
            ],
        )
        merged = merge_tiers([t1, t2])
        assert len(merged) == 1
        assert len(merged[0].movies) == 3
        dk = [m for m in merged[0].movies if "Dark Knight" in m.title][0]
        assert dk.year == "2008"
        assert dk.confidence == "high"

        print("Self-test passed successfully.")
        return 0
    except Exception as exc:
        print(f"Self-test failed: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    parser = argparse.ArgumentParser(
        prog="tierlist_extractor",
        description="TierList Movie Extractor & Rank Catalogue (Desktop & CLI)",
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="Run non-GUI self-test sanity checks and exit",
    )

    subparsers = parser.add_subparsers(dest="subcommand", help="Available subcommands")

    # Extract subcommand
    extract_p = subparsers.add_parser("extract", help="Extract movies and ranks from tier list image(s)")
    extract_p.add_argument("images", nargs="+", help="Path(s) to tier-list images (.png, .jpg, .webp, .bmp)")
    extract_p.add_argument("--name", help="Name for the tier list (defaults to image file name)")
    extract_p.add_argument("--mode", choices=["auto", "fixed"], default="auto", help="Slicing mode (default: auto)")
    extract_p.add_argument("--out", help="Output file path (.txt, .md, .csv, .json)")
    extract_p.add_argument("--save-db", action="store_true", help="Save extracted results to SQLite catalogue")
    extract_p.add_argument("--merge", action="store_true", help="Merge all input images into a single tier list")

    # Export subcommand
    export_p = subparsers.add_parser("export", help="Export saved tier list from SQLite catalogue")
    export_p.add_argument("--tierlist", help="Name or ID of saved tier list (omit for all)")
    export_p.add_argument("--format", choices=["txt", "md", "csv", "json"], required=True, help="Export format")
    export_p.add_argument("--out", required=True, help="Output destination file path")

    # List subcommand
    list_p = subparsers.add_parser("list", help="List saved tier lists and summary counts")
    list_p.add_argument("--json", action="store_true", help="Output list in JSON format")

    # Compare subcommand
    compare_p = subparsers.add_parser("compare", help="Compare rankings across multiple saved tier lists")
    compare_p.add_argument("--format", choices=["md", "txt"], default="md", help="Comparison report format")
    compare_p.add_argument("--out", required=True, help="Output file path for comparison report")

    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if args.subcommand is None:
        # Launch Desktop UI
        from .ui.app import run_app
        return run_app()

    if args.subcommand == "extract":
        from .cli import handle_extract
        return handle_extract(args)
    elif args.subcommand == "export":
        from .cli import handle_export
        return handle_export(args)
    elif args.subcommand == "list":
        from .cli import handle_list
        return handle_list(args)
    elif args.subcommand == "compare":
        from .cli import handle_compare
        return handle_compare(args)

    return 0


if __name__ == "__main__":
    sys.exit(main())
