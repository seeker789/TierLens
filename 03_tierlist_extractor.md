# TierList Movie Extractor & Rank Catalogue — Standalone OpenCode Build Spec

> **Instructions for OpenCode:**
> Build this complete Windows **desktop application (`tkinter` / `ttk`) + CLI** **from scratch** inside the current working directory.
> Work through **Phases 1 → 4** in order. After each phase, run `python -m unittest discover -s tests -v` and fix any failures before moving on.
>
> **Hard rules:**
> - **NOT a web app:** Build a desktop app (`tkinter`/`ttk`) + CLI. Do **not** create a web server or browser UI.
> - **Zero required external dependencies:** Python 3.11+ standard library only (`tkinter`, `sqlite3`, `urllib`, `zlib`, `struct`, `difflib`, `csv`, `json`, `threading`, `unittest`). `Pillow` (`PIL`) may be imported optionally (`try: import PIL`) as a fast path when installed, but **every feature and test must work cleanly with PNG images using pure stdlib when `Pillow` is absent**.
> - **Do not leave incomplete stubs or placeholder comments.** Every file must be complete and runnable.
> - **Never create fake executable wrappers or shims** (do **not** create `python.exe`, `python.bat`, `python.cmd`, etc.) inside the project folder.
> - **Offline tests only:** Never call the live Gemini API in tests. Mock `urllib.request.urlopen` (or run a local fake server on a free port in `127.0.0.1`, `4300-4309`). Guard any `tkinter` UI test by catching `tkinter.TclError` (`skipUnless` display available) and always `withdraw()` and `destroy()` created windows cleanly.
> - **API key hygiene:** Never print, log, commit, or write `GEMINI_API_KEY` into SQLite DB, exports, logs, exception messages, or test fixtures. Keep `settings.json`, `.env`, `data/`, `exports/`, and `*.db` in `.gitignore`.
> - **Do not run `git commit` or `git push`.**

---

## 1. Goal & Overview

Build **TierList Movie Extractor & Rank Catalogue**, a desktop tool designed specifically for **large movie tier-list images containing hundreds of movie posters** (e.g., `2000×6000` TierMaker screenshots with 200+ posters):

Sending a huge tier-list screenshot in one vision call causes missed posters, skipped ranks, and hallucinations. This app solves that with a 4-stage pipeline:
1. **Smart Image Slicer (`image_slicer.py`)** — breaks huge images into clear overlapping PNG tiles (auto tier-band detection or fixed horizontal strips + wide-row sub-tiling keeping the left rank badge/context).
2. **Gemini Vision Extractor (`gemini_vision.py`)** — sends each tile to Google AI Studio (default `gemini-3.8-flash`) with structured JSON output capturing rank label, movie title, optional year, and `high`/`medium`/`low` confidence.
3. **Cross-Tile Merger & Deduplicator (`merger.py`)** — preserves tier ordering and collapses overlap duplicates using normalized titles + `difflib.SequenceMatcher >= 0.88`, keeping the highest-confidence entry.
4. **SQLite Rank Catalogue & Exporters (`catalogue.py`, `exporters.py`)** — saves multiple tier lists in `data/catalogue.db`, lets the user review/edit/verify/move movies across ranks, search instantly, compare rankings across lists, and export clean `.txt`, `.md`, `.csv`, and `.json` files.

---

## 2. Directory Layout to Create

```text
.
├── .env.example             # GEMINI_API_KEY= (get key at https://aistudio.google.com/apikey)
├── .gitignore               # .env, settings.json, data/, exports/, *.db, __pycache__/, *.pyc, *.tmp
├── run_app.bat              # @echo off / cd /d "%~dp0" / python -m tierlist_extractor
├── README.md                # Setup, API key, optional Pillow install, CLI usage, accuracy tips for 200+ movies
├── tierlist_extractor/
│   ├── __init__.py
│   ├── __main__.py          # No args -> GUI; --selftest -> exit 0; CLI: extract, export, list, compare
│   ├── models.py            # dataclasses: Tile, ExtractedMovie, ExtractedTier, ExtractionResult, TierListRecord
│   ├── settings.py          # settings.json (api key, gemini model, strip height, overlap, export dir); env override
│   ├── image_slicer.py      # Pure-stdlib PNG reader/cropper/writer + optional Pillow + Windows System.Drawing fallback
│   ├── gemini_vision.py     # Google AI Studio multimodal REST client (urllib), structured JSON, retries, progress/cancel
│   ├── merger.py            # Cross-tile tier alignment & fuzzy deduplication (difflib.SequenceMatcher)
│   ├── catalogue.py         # SQLite3 Rank Catalogue persistence, search, filtering, CRUD, stats
│   ├── exporters.py         # .txt, .md, .csv (optional UTF-8 BOM), .json, and multi-list comparison report
│   └── ui/
│       ├── __init__.py
│       ├── app.py           # Resizable tkinter/ttk desktop app (>= 1100x750): Extract tab + Catalogue tab + Settings
│       └── widgets.py       # Filterable Treeview helpers, tier/confidence styling, progress bar
└── tests/
    ├── __init__.py
    ├── test_slicer_merger.py
    ├── test_vision_catalogue.py
    ├── test_ui.py
    └── test_batch_compare.py
```

---

## 3. Pipeline & Exact Specifications

### 3.1. Image Loader & Slicer (`tierlist_extractor/image_slicer.py`)
- Accepts `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`.
- **Zero-dependency PNG core:** Pure-Python stdlib PNG decoder/cropper/encoder using `zlib` + `struct` so PNG tier lists and unit tests run with **zero pip installs**.
- **Optional Pillow fast-path:** If `Pillow` (`PIL`) is installed (`try: import PIL`), use it for fast decoding/cropping across all formats.
- **Windows fallback:** For JPEG/BMP when `Pillow` is absent, convert the image to a temp PNG using a clean PowerShell `System.Drawing` helper before slicing.
- **Slicing modes:**
  - *Auto Tier-Band Detection:* Detects horizontal tier divider bands using row-color/dark-border heuristics (TierMaker-style dark horizontal divider bars + left-column colored tier label boxes).
  - *Fixed Horizontal Strips:* Fixed-height horizontal strips (default `~900px` height with `15%` vertical overlap).
- **Wide-row sub-tiling:** When a strip exceeds `1600px` width, split it horizontally with `10%` overlap while **prepending/attaching the left tier-label badge** (or passing the detected tier label as context) so every tile clearly identifies its rank row.

### 3.2. Gemini Vision Extractor (`tierlist_extractor/gemini_vision.py`)
- **Generate endpoint:** `POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`
- **List models endpoint:** `GET https://generativelanguage.googleapis.com/v1beta/models` (filtered to `supportedGenerationMethods` containing `"generateContent"`; default `gemini-3.8-flash`).
- **Auth header:** `x-goog-api-key: <api_key>` (**never** in URL query string, logs, exceptions, SQLite DB, or exports).
- **Payload:** Base64-encoded PNG tile via `inlineData: {"mimeType": "image/png", "data": "<b64>"}` + clear scanning instructions + structured JSON `responseSchema`:
  ```json
  {
    "type": "OBJECT",
    "properties": {
      "tiers": {
        "type": "ARRAY",
        "items": {
          "type": "OBJECT",
          "properties": {
            "tier_name": {"type": "STRING"},
            "tier_order": {"type": "INTEGER"},
            "movies": {
              "type": "ARRAY",
              "items": {
                "type": "OBJECT",
                "properties": {
                  "title": {"type": "STRING"},
                  "year": {"type": "STRING"},
                  "confidence": {"type": "STRING", "enum": ["high", "medium", "low"]},
                  "notes": {"type": "STRING"}
                },
                "required": ["title", "confidence"]
              }
            }
          },
          "required": ["tier_name", "movies"]
        }
      }
    },
    "required": ["tiers"]
  }
  ```
- **Prompt guidance:** Instruct Gemini to scan posters strictly left-to-right, top-to-bottom within each rank row; identify iconic posters even when title text is tiny or cropped; preserve exact rank labels from the left column (`S`, `A`, `B`, `Masterpiece`, `Great`, etc.); and mark uncertain readings as `confidence: "low"`.
- **Reliability:** `120s` HTTP timeout, retry `429` / `5xx` up to 3 times with exponential backoff (respect `Retry-After` if present), clear key-safe errors on `400` / `403`. Supports `on_progress(tile_index, total_tiles, extracted_count)` callback and `cancel_event`.

### 3.3. Cross-Tile Merger & Deduplicator (`tierlist_extractor/merger.py`)
- Preserves detected top-to-bottom tier order (and recognizes standard orderings like `S+, S, S-, A, B, C, D, E, F` when combining across tiles).
- Normalizes titles (lowercase, strip punctuation and leading `"The "`) and deduplicates within the same tier using stdlib `difflib.SequenceMatcher` (`>= 0.88`).
- Keeps the highest-confidence entry, merging missing `year` / `notes` if another tile caught them.

### 3.4. SQLite Rank Catalogue (`tierlist_extractor/catalogue.py`)
- Default DB path: `data/catalogue.db` (SQLite3, gitignored).
- Tables:
  - `tierlists`: `id`, `name`, `source_image`, `created_at`, `notes`
  - `tiers`: `id`, `tierlist_id`, `name`, `rank_order`
  - `movies`: `id`, `tierlist_id`, `tier_id`, `position`, `title`, `year`, `confidence`, `notes`, `verified`
- Operations: import extracted tier list, add/rename/reorder tiers, add/edit/delete/move movies between tiers, mark verified, search across all saved tier lists, filter by tier/confidence/verified, compute stats (total movies, counts per tier, low-confidence count).

### 3.5. Exporters (`tierlist_extractor/exporters.py`)
- **Plain Text (`.txt`):** Clean human-readable ranked list grouped by tier (optional numbering, years, and summary header).
- **Markdown Catalogue (`.md`):** Formatted tier headings + summary table of rank counts.
- **CSV (`.csv`):** `tierlist,rank_order,tier,position,title,year,confidence,verified,notes` (UTF-8 with optional BOM for Excel).
- **JSON (`.json`):** Full structured archive with metadata.
- **Multi-List Comparison Report (`.md` / `.txt`):** Compares movies appearing across multiple saved tier lists, showing each list's assigned rank and flagging rank differences.

### 3.6. Settings (`tierlist_extractor/settings.py`)
Stored in `settings.json` (gitignored):
- `gemini_api_key` (overridden by non-empty `GEMINI_API_KEY` env var)
- `gemini_model` (default `"gemini-3.8-flash"`)
- `strip_height` (default `900`)
- `overlap_pct` (default `15`)
- `export_dir` (default `"exports"`)

### 3.7. Desktop UI Layout (`tierlist_extractor/ui/app.py`, `tkinter` / `ttk`, >= 1100×750)
- **Tab 1 — Extract from Image:**
  - Pick one or multiple tier-list images (`.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`), queue list for batch mode, Tier List Name entry.
  - Slicing mode (`Auto Tier-Band Detection` / `Fixed Horizontal Strips`), strip height & overlap controls, Gemini model combobox + **Refresh**.
  - **Extract** button (daemon worker thread), live progress bar (`Tile 3/12 — 48 movies found`), **Cancel** button.
  - Review `ttk.Treeview` grouped/sortable by Tier with **`low`-confidence rows highlighted**; double-click to edit title/year/tier/notes, Add Movie, Delete.
  - **Save to Catalogue** button + quick **Export (`.txt` / `.md` / `.csv` / `.json`)** buttons.
- **Tab 2 — Rank Catalogue:**
  - Left sidebar: saved tier lists + `"All Tier Lists"` combined view + tier count summary.
  - Filter bar: instant title search box, Tier filter dropdown, Confidence/Verified filter (`All` / `Needs Review (Low)` / `Verified`).
  - Main `ttk.Treeview`: Tier, `#`, Movie Title, Year, Confidence, Verified, Source Tier List — Edit dialog, Move to Tier, Delete, **Export Filtered / Full Catalogue**, **Export Comparison Report**.
- **Menu / Bottom bar:** Settings dialog (masked `GEMINI_API_KEY`, Gemini model, default export dir, default strip height/overlap) and status bar.
- Marshal **all** background thread UI updates through `root.after(...)`.

### 3.8. CLI Subcommands (`python -m tierlist_extractor`)
- No args -> launches Desktop GUI (`tkinter`).
- `--selftest` -> non-GUI sanity check, exits `0`.
- `extract <image...> [--name NAME] [--mode auto|fixed] [--out FILE] [--save-db] [--merge]` -> runs extraction from terminal (supports batch multi-image).
- `export [--tierlist NAME|ID] --format txt|md|csv|json --out FILE` -> exports from SQLite catalogue.
- `list [--json]` -> lists saved tier lists and tier counts.
- `compare --format md|txt --out FILE` -> exports multi-list rank comparison report.

---

## 4. Build Phases (Execute in Order)

### Phase 1 — Core Models, Pure-Python PNG Slicer & Cross-Tile Merger
- Create `tierlist_extractor/` skeleton (`__init__.py`, `__main__.py` with `--selftest`), `models.py`, `image_slicer.py`, `merger.py`, `.env.example`, `.gitignore`.
- Write `tests/test_slicer_merger.py` generating synthetic multi-row tier-list PNG fixtures in temp dirs, verifying PNG round-trip, slicing overlap/bounds, auto tier-band detection, wide-row horizontal sub-tiling, and cross-tile fuzzy deduplication.
- Verify: `python -m unittest discover -s tests -v` and `python -m tierlist_extractor --selftest`.

### Phase 2 — Gemini Vision Client, Settings, SQLite Catalogue & Exporters
- Implement `settings.py`, `gemini_vision.py`, `catalogue.py`, `exporters.py`, and CLI subcommands (`extract`, `export`, `list`).
- Write `tests/test_vision_catalogue.py` (fully mocked) covering request payload/headers (key in `x-goog-api-key` header, not URL), 429 retry, 403 key-safe error, key redaction, SQLite CRUD/search/filtering, CLI subcommands, and all 4 export formats.
- Verify: `python -m unittest discover -s tests -v`.

### Phase 3 — Desktop App UI (`tkinter`): Extractor & Rank Catalogue
- Implement `tierlist_extractor/ui/__init__.py`, `widgets.py`, `app.py`, wire `python -m tierlist_extractor` (no args) to launch the GUI, and create `run_app.bat`.
- Write `tests/test_ui.py` with guarded tkinter smoke tests (skip cleanly on `tkinter.TclError`) verifying window build, loading a stubbed extraction into the review table, saving to a temp SQLite catalogue, filtering, and exporting `.txt`/`.md`.
- Verify: `python -m unittest discover -s tests -v`.

### Phase 4 — Batch Multi-Image Import, Comparison Report & README
- Add multi-image batch extraction (queue multiple tier-list screenshots sequentially into separate or merged tier lists, with per-image progress and error resilience so one failed image does not abort the batch).
- Add **Export Summary Comparison Report** in `exporters.py`, CLI (`compare`), and Catalogue tab.
- Polish CLI `--help` output and write `README.md` (Python requirement, optional `pip install Pillow` for faster JPEG/WEBP decoding, getting a Gemini key at https://aistudio.google.com/apikey, launching via `run_app.bat` or CLI, and practical tips for best accuracy on 200+ movie tier lists).
- Write `tests/test_batch_compare.py` verifying batch orchestration (including partial failure resilience) and multi-tierlist comparison reports.
- Verify: `python -m unittest discover -s tests -v`.

---

## 5. Definition of Done
- `python -m unittest discover -s tests -v` passes completely offline with zero third-party packages required.
- `python -m tierlist_extractor --selftest` exits `0`.
- Launching `run_app.bat` or `python -m tierlist_extractor` opens the desktop app (not a web app), slices large PNG tier lists, extracts titles & ranks with Gemini Vision, lets the user review/edit/search in SQLite, and exports `.txt`, `.md`, `.csv`, and `.json`.
