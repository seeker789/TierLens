# TierLens — AI Movie TierList Extractor & Rank Catalogue

A sleek, modern desktop application (`tkinter` / `ttk`) and CLI designed specifically for **massive movie tier-list images containing hundreds of movie posters** (e.g. `2000×6000` TierMaker screenshots with 200+ posters).

---

## Highlights

- **Modern Dark Interface:** Clean obsidian / slate theme with responsive cards, instant visual status indicators, and row highlighting.
- **Desktop GUI & CLI:** Complete native desktop app (>= 1200×800 resizable) and full-featured CLI.
- **Zero Required External Dependencies:** Runs on Python 3.11+ standard library only (`tkinter`, `sqlite3`, `urllib`, `zlib`, `struct`, `difflib`, `json`, `csv`, `threading`).
- **Optional Fast Path:** `Pillow` (`PIL`) is supported if installed (`pip install Pillow`), with pure stdlib fallback for PNGs and PowerShell `System.Drawing` fallback for other formats.
- **Smart 4-Stage Slicing Pipeline:**
  1. **Smart Image Slicer** — Breaks huge tier lists into overlapping PNG tiles (Auto Tier-Band Detection or Fixed Horizontal Strips with wide-row horizontal sub-tiling that prepends the rank badge).
  2. **Multimodal Gemini Vision** — Calls Google AI Studio (`gemini-3.8-flash` default) with structured JSON schemas capturing rank, movie title, year, confidence (`high`/`medium`/`low`), and notes.
  3. **Cross-Tile Merger & Deduplicator** — Normalizes titles and collapses overlap duplicates via `difflib.SequenceMatcher >= 0.88`, keeping the highest-confidence reading and backfilling missing years.
  4. **SQLite Rank Catalogue & Exporters** — Persists multiple lists in `data/catalogue.db`, provides full review/search/filter/CRUD, and exports `.txt`, `.md`, `.csv` (Excel BOM), and `.json`.
- **Multi-List Comparison Reports:** Cross-compares movie rankings across saved tier lists, highlighting rank agreements and flagging rank discrepancies.

---

## Quick Start

### 1. Requirements & API Key

- **Python 3.11+**
- Get a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

Set your API key in either of two ways:
1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`:
   ```bash
   GEMINI_API_KEY=your_gemini_api_key_here
   ```
2. Or configure it directly inside the desktop app: **Tools → Settings**.

### 2. Optional Accelerated Image Decoding

The application has full zero-dependency PNG support out of the box. For faster JPEG/WEBP decoding on large images, you can optionally install Pillow:

```bash
pip install Pillow
```

### 3. Launching the Desktop App

Double-click `run_app.bat` or run:

```bash
python -m tierlist_extractor
```

---

## CLI Usage

The package provides subcommands for automation, headless extraction, catalogue querying, and reporting:

### Non-GUI Self-Test
```bash
python -m tierlist_extractor --selftest
```

### Extract from Image(s)
Extract movies from single or multiple tier list images:
```bash
# Single image with auto-slicing
python -m tierlist_extractor extract my_tierlist.png --save-db --out results.md

# Batch multi-image extraction merged into a single catalogue record
python -m tierlist_extractor extract part1.png part2.png --merge --name "All-Time Cinema" --save-db --out full_list.csv

# Fixed-strip slicing mode
python -m tierlist_extractor extract huge_tierlist.png --mode fixed --out output.txt
```

### List Saved Tier Lists
```bash
python -m tierlist_extractor list
python -m tierlist_extractor list --json
```

### Export from Catalogue
Export any saved list to `.txt`, `.md`, `.csv`, or `.json`:
```bash
# Export by name
python -m tierlist_extractor export --tierlist "Sci-Fi Ranking" --format md --out exports/scifi.md

# Export by ID
python -m tierlist_extractor export --tierlist 1 --format csv --out exports/scifi.csv
```

### Generate Multi-List Comparison Report
Compare rankings across all saved tier lists:
```bash
python -m tierlist_extractor compare --format md --out exports/rank_comparison.md
python -m tierlist_extractor compare --format txt --out exports/rank_comparison.txt
```

---

## Accuracy Tips for 200+ Movie Tier Lists

1. **Resolution & Crop:** Ensure screenshots are clear and uncompressed. TierMaker lists with 1500–2500px width and 4000–8000px height work optimally.
2. **Auto Tier-Band Detection vs Fixed Strips:**
   - Use **Auto Tier-Band Detection** for standard TierMaker templates with dark horizontal dividing lines between tiers.
   - Use **Fixed Horizontal Strips** (e.g. 800–1000px height with 15–20% overlap) if the image has irregular rows or no divider lines.
3. **Wide-Row Sub-Tiling:** For rows wider than 1600px, sub-tiling automatically attaches the tier badge to secondary tiles so Gemini never loses rank context.
4. **Reviewing `low`-Confidence Entries:**
   - Rows marked `low` confidence are highlighted in reddish alert tint in the review Treeview.
   - Double-click any row to edit the title, release year, or rank, or click "Toggle Verified" once confirmed.
5. **Model Selection:**
   - `gemini-3.8-flash` (default): Fast, multimodal, with high accuracy on iconic posters.
   - `gemini-1.5-pro`: Recommended for very dense or blurry posters. Use **Tools → Fetch Online Gemini Models** to query available models.

---

## Architecture & Directory Layout

```text
.
├── .env.example             # Environment template for GEMINI_API_KEY
├── .gitignore               # Ignores .env, settings.json, data/, exports/, *.db
├── run_app.bat              # One-click Windows desktop launcher
├── README.md                # Documentation and user guide
├── tierlist_extractor/
│   ├── __init__.py
│   ├── __main__.py          # GUI launcher, CLI subcommands & --selftest
│   ├── models.py            # Dataclasses: Tile, ExtractedMovie, ExtractedTier, ExtractionResult
│   ├── settings.py          # Settings storage & key hygiene
│   ├── image_slicer.py      # Pure-stdlib PNG decoder/cropper/encoder + tier-band detection
│   ├── gemini_vision.py     # Multimodal REST client, retries, schemas, batch orchestration
│   ├── merger.py            # difflib fuzzy deduplication & rank alignment
│   ├── catalogue.py         # SQLite3 storage, search, filter, and CRUD operations
│   ├── exporters.py         # TXT, Markdown, CSV (BOM), JSON, and comparison reports
│   ├── cli.py               # CLI handlers for extract, export, list, compare
│   └── ui/
│       ├── __init__.py
│       ├── app.py           # Resizable tkinter/ttk desktop application
│       └── widgets.py       # Modal dialogs, styles, treeview helpers
└── tests/
    ├── __init__.py
    ├── test_slicer_merger.py       # PNG codec, slicing, tier bands, fuzzy merger
    ├── test_vision_catalogue.py    # Offline vision client, SQLite CRUD, exporters
    ├── test_ui.py                  # Guarded non-interactive tkinter tests
    └── test_batch_compare.py       # Multi-image batch orchestration & comparison reports
```

---

## Running Offline Unit Tests

Every feature and test is 100% offline and requires zero pip packages:

```bash
python -m unittest discover -s tests -v
```
