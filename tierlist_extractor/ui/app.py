"""Main Desktop Application Window (tkinter / ttk) for TierLens."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional

from ..catalogue import (
    add_movie,
    delete_movie,
    delete_tierlist,
    get_stats,
    get_tierlist,
    list_tierlists,
    move_movie_tier,
    save_tierlist,
    search_movies,
    update_movie,
)
from ..exporters import export_comparison_report, export_csv, export_json, export_md, export_txt
from ..gemini_vision import batch_extract_images, extract_from_image, list_available_models
from ..merger import merge_tiers
from ..models import ExtractedMovie, ExtractedTier, ExtractionResult, TierListRecord
from ..settings import get_settings
from .widgets import (
    PALETTE,
    EditMovieDialog,
    SettingsDialog,
    apply_modern_theme,
    apply_treeview_styles,
)


class TierListApp(tk.Tk):
    """Modern Desktop Application Window."""

    def __init__(self):
        super().__init__()
        self.title("TierLens — AI Tier List Extractor & Rank Catalogue")
        self.geometry("1200x820")
        self.minsize(1050, 720)

        self.settings = get_settings()

        # State
        self.queued_images: List[Path] = []
        self.active_extraction: Optional[ExtractionResult] = None
        self.extraction_thread: Optional[threading.Thread] = None
        self.cancel_event: threading.Event = threading.Event()
        self.selected_catalogue_tl_id: Optional[int] = None  # None means "All"

        apply_modern_theme(self)
        self._build_menu()
        self._build_ui()
        self._update_status_bar()

        # Initial load of catalogue
        self.refresh_catalogue_lists()

    def _build_menu(self) -> None:
        menubar = tk.Menu(self, bg=PALETTE["bg_card"], fg=PALETTE["text_main"], activebackground=PALETTE["bg_accent"])

        # File Menu
        file_menu = tk.Menu(menubar, tearoff=0, bg=PALETTE["bg_card"], fg=PALETTE["text_main"])
        file_menu.add_command(label="Open Images...", command=self._browse_images)
        file_menu.add_command(label="Save Review to Catalogue", command=self._save_review_to_catalogue)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.quit)
        menubar.add_cascade(label="File", menu=file_menu)

        # Tools Menu
        tools_menu = tk.Menu(menubar, tearoff=0, bg=PALETTE["bg_card"], fg=PALETTE["text_main"])
        tools_menu.add_command(label="Settings...", command=self._open_settings)
        tools_menu.add_command(label="Fetch Online Gemini Models", command=self._refresh_models)
        menubar.add_cascade(label="Tools", menu=tools_menu)

        # Help Menu
        help_menu = tk.Menu(menubar, tearoff=0, bg=PALETTE["bg_card"], fg=PALETTE["text_main"])
        help_menu.add_command(label="About TierLens", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menubar)

    def _build_ui(self) -> None:
        # Top Branding Banner
        brand_bar = ttk.Frame(self, padding=(16, 12, 16, 8))
        brand_bar.pack(fill=tk.X)

        title_box = ttk.Frame(brand_bar)
        title_box.pack(side=tk.LEFT)
        ttk.Label(title_box, text="TierLens", font=("Segoe UI", 15, "bold"), foreground=PALETTE["bg_accent"]).pack(anchor=tk.W)
        ttk.Label(
            title_box,
            text="Multimodal Vision Slicer & Movie Rank Intelligence",
            font=("Segoe UI", 9),
            foreground=PALETTE["text_muted"],
        ).pack(anchor=tk.W)

        # Quick settings button on top right
        ttk.Button(brand_bar, text="⚙ Settings", style="Secondary.TButton", command=self._open_settings).pack(side=tk.RIGHT, pady=2)

        # Main Tab Notebook
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=12, pady=(4, 0))

        # Tab 1: Extract from Image
        self.tab_extract = ttk.Frame(self.notebook, padding="12")
        self.notebook.add(self.tab_extract, text="   ⚡ Vision Extractor   ")
        self._build_extract_tab()

        # Tab 2: Rank Catalogue
        self.tab_catalogue = ttk.Frame(self.notebook, padding="12")
        self.notebook.add(self.tab_catalogue, text="   📚 Rank Catalogue   ")
        self._build_catalogue_tab()

        # Bottom Status Bar
        self.status_bar = ttk.Frame(self, padding=(12, 6))
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)

        status_left = ttk.Frame(self.status_bar)
        status_left.pack(side=tk.LEFT)

        self.status_dot = ttk.Label(status_left, text="●", foreground=PALETTE["bg_success"], font=("Segoe UI", 11))
        self.status_dot.pack(side=tk.LEFT, padx=(0, 6))

        self.status_label = ttk.Label(status_left, text="Ready", font=("Segoe UI", 9), foreground=PALETTE["text_muted"])
        self.status_label.pack(side=tk.LEFT)

        self.key_status_label = ttk.Label(self.status_bar, text="", font=("Segoe UI", 9), foreground=PALETTE["text_muted"])
        self.key_status_label.pack(side=tk.RIGHT)

    def _update_status_bar(self) -> None:
        masked = self.settings.masked_gemini_api_key
        if masked:
            self.key_status_label.config(
                text=f"API Key: {masked}  •  Model: {self.settings.gemini_model}",
                foreground=PALETTE["text_muted"],
            )
        else:
            self.key_status_label.config(
                text=f"API Key: Missing (Configure in ⚙ Settings)  •  Model: {self.settings.gemini_model}",
                foreground=PALETTE["bg_danger"],
            )

    # =========================================================================
    # TAB 1: EXTRACT FROM IMAGE
    # =========================================================================

    def _build_extract_tab(self) -> None:
        # Card container for controls
        control_card = ttk.LabelFrame(self.tab_extract, text="Image Slicing & Vision Pipeline", padding="12")
        control_card.pack(fill=tk.X, pady=(0, 10))

        # Row 0: Images & List Name
        r0 = ttk.Frame(control_card, style="Card.TFrame")
        r0.pack(fill=tk.X, pady=(0, 8))

        ttk.Button(r0, text="Browse Images...", style="Accent.TButton", command=self._browse_images).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(r0, text="Clear Queue", style="Secondary.TButton", command=self._clear_queue).pack(side=tk.LEFT, padx=(0, 14))

        self.queue_label = ttk.Label(r0, text="0 images queued", font=("Segoe UI", 9, "bold"), foreground=PALETTE["bg_accent"], style="Card.TLabel")
        self.queue_label.pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(r0, text="Tier List Name:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.tierlist_name_var = tk.StringVar(value="")
        self.name_entry = ttk.Entry(r0, textvariable=self.tierlist_name_var, width=30)
        self.name_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 12))

        self.merge_images_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(r0, text="Merge Multi-Images", variable=self.merge_images_var).pack(side=tk.RIGHT)

        # Row 1: Slicing Parameters
        r1 = ttk.Frame(control_card, style="Card.TFrame")
        r1.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(r1, text="Mode:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.slice_mode_var = tk.StringVar(value="Auto Tier-Band Detection")
        slice_combo = ttk.Combobox(
            r1,
            textvariable=self.slice_mode_var,
            values=["Auto Tier-Band Detection", "Fixed Horizontal Strips"],
            state="readonly",
            width=24,
        )
        slice_combo.pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(r1, text="Strip Height:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.strip_height_var = tk.IntVar(value=self.settings.strip_height)
        ttk.Spinbox(r1, from_=400, to=1800, increment=50, textvariable=self.strip_height_var, width=6).pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(r1, text="Overlap %:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.overlap_var = tk.IntVar(value=self.settings.overlap_pct)
        ttk.Spinbox(r1, from_=5, to=40, increment=5, textvariable=self.overlap_var, width=5).pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(r1, text="Model:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.model_var = tk.StringVar(value=self.settings.gemini_model)
        self.model_combo = ttk.Combobox(r1, textvariable=self.model_var, width=18)
        self.model_combo["values"] = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
        self.model_combo.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(r1, text="Refresh", style="Secondary.TButton", command=self._refresh_models).pack(side=tk.LEFT)

        # Row 2: Execution & Progress
        r2 = ttk.Frame(control_card, style="Card.TFrame")
        r2.pack(fill=tk.X, pady=(4, 0))

        self.btn_extract = ttk.Button(r2, text="▶  Start Vision Extraction", style="Accent.TButton", command=self._start_extraction)
        self.btn_extract.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_cancel = ttk.Button(r2, text="⏹ Cancel", style="Danger.TButton", command=self._cancel_extraction, state="disabled")
        self.btn_cancel.pack(side=tk.LEFT, padx=(0, 16))

        self.progress_bar = ttk.Progressbar(r2, mode="determinate")
        self.progress_bar.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 12))

        self.progress_text_label = ttk.Label(r2, text="Idle", font=("Segoe UI", 9, "bold"), foreground=PALETTE["text_muted"], style="Card.TLabel")
        self.progress_text_label.pack(side=tk.RIGHT)

        # Middle: Review Table Card
        review_frame = ttk.LabelFrame(self.tab_extract, text="Extracted Movies Review (Double-click any row to edit)", padding="8")
        review_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        columns = ("tier", "pos", "title", "year", "conf", "verified", "notes")
        self.review_tree = ttk.Treeview(review_frame, columns=columns, show="headings", selectmode="browse")
        apply_treeview_styles(self.review_tree)

        self.review_tree.heading("tier", text="Tier", command=lambda: self._sort_tree(self.review_tree, "tier", False))
        self.review_tree.heading("pos", text="#", command=lambda: self._sort_tree(self.review_tree, "pos", False))
        self.review_tree.heading("title", text="Movie Title", command=lambda: self._sort_tree(self.review_tree, "title", False))
        self.review_tree.heading("year", text="Year", command=lambda: self._sort_tree(self.review_tree, "year", False))
        self.review_tree.heading("conf", text="Confidence", command=lambda: self._sort_tree(self.review_tree, "conf", False))
        self.review_tree.heading("verified", text="Verified", command=lambda: self._sort_tree(self.review_tree, "verified", False))
        self.review_tree.heading("notes", text="Notes", command=lambda: self._sort_tree(self.review_tree, "notes", False))

        self.review_tree.column("tier", width=75, anchor=tk.CENTER)
        self.review_tree.column("pos", width=55, anchor=tk.CENTER)
        self.review_tree.column("title", width=360, anchor=tk.W)
        self.review_tree.column("year", width=75, anchor=tk.CENTER)
        self.review_tree.column("conf", width=110, anchor=tk.CENTER)
        self.review_tree.column("verified", width=80, anchor=tk.CENTER)
        self.review_tree.column("notes", width=260, anchor=tk.W)

        scroll_y = ttk.Scrollbar(review_frame, orient=tk.VERTICAL, command=self.review_tree.yview)
        self.review_tree.configure(yscrollcommand=scroll_y.set)

        self.review_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll_y.pack(side=tk.RIGHT, fill=tk.Y)

        self.review_tree.bind("<Double-1>", lambda evt: self._edit_review_selected())

        # Review Actions Toolbar
        btn_bar = ttk.Frame(self.tab_extract)
        btn_bar.pack(fill=tk.X)

        ttk.Button(btn_bar, text="+ Add Movie", style="Secondary.TButton", command=self._add_review_movie).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_bar, text="✎ Edit Selected", style="Secondary.TButton", command=self._edit_review_selected).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_bar, text="🗑 Delete", style="Danger.TButton", command=self._delete_review_selected).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_bar, text="✓ Toggle Verified", style="Secondary.TButton", command=self._toggle_review_verified).pack(side=tk.LEFT, padx=(0, 16))

        self.review_summary_label = ttk.Label(btn_bar, text="0 movies (0 low confidence)", font=("Segoe UI", 9, "bold"), foreground=PALETTE["text_muted"])
        self.review_summary_label.pack(side=tk.LEFT)

        # Right side: Export & Save to Catalogue
        ttk.Button(btn_bar, text=".JSON", style="Secondary.TButton", command=lambda: self._quick_export("json")).pack(side=tk.RIGHT, padx=3)
        ttk.Button(btn_bar, text=".CSV", style="Secondary.TButton", command=lambda: self._quick_export("csv")).pack(side=tk.RIGHT, padx=3)
        ttk.Button(btn_bar, text=".MD", style="Secondary.TButton", command=lambda: self._quick_export("md")).pack(side=tk.RIGHT, padx=3)
        ttk.Button(btn_bar, text=".TXT", style="Secondary.TButton", command=lambda: self._quick_export("txt")).pack(side=tk.RIGHT, padx=3)
        ttk.Button(btn_bar, text="💾 Save to Catalogue", style="Success.TButton", command=self._save_review_to_catalogue).pack(side=tk.RIGHT, padx=(0, 12))

    def _browse_images(self) -> None:
        files = filedialog.askopenfilenames(
            parent=self,
            title="Select Tier List Screenshot(s)",
            filetypes=[
                ("Supported Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"),
                ("PNG Images", "*.png"),
                ("JPEG Images", "*.jpg;*.jpeg"),
                ("All Files", "*.*"),
            ],
        )
        if files:
            self.queued_images = [Path(f) for f in files]
            count = len(self.queued_images)
            self.queue_label.config(text=f"{count} image(s) queued")
            if not self.tierlist_name_var.get() and count > 0:
                self.tierlist_name_var.set(self.queued_images[0].stem)
            self.status_label.config(text=f"Queued {count} images ready for extraction.")

    def _clear_queue(self) -> None:
        self.queued_images = []
        self.queue_label.config(text="0 images queued")
        self.status_label.config(text="Image queue cleared.")

    def _start_extraction(self) -> None:
        if not self.queued_images:
            messagebox.showwarning("No Images", "Please browse and select at least one tier list image.", parent=self)
            return

        api_key = self.settings.gemini_api_key
        if not api_key:
            messagebox.showerror(
                "API Key Missing",
                "Gemini API key is not configured. Please open Tools -> Settings or set the GEMINI_API_KEY environment variable.",
                parent=self,
            )
            return

        self.btn_extract.config(state="disabled")
        self.btn_cancel.config(state="normal")
        self.cancel_event.clear()

        # Run extraction in daemon background thread
        self.extraction_thread = threading.Thread(target=self._worker_extract, daemon=True)
        self.extraction_thread.start()

    def _cancel_extraction(self) -> None:
        self.cancel_event.set()
        self.status_label.config(text="Cancelling extraction...")
        self.progress_text_label.config(text="Cancelling...")

    def _worker_extract(self) -> None:
        mode_val = "auto" if "auto" in self.slice_mode_var.get().lower() else "fixed"
        h = self.strip_height_var.get()
        ov = self.overlap_var.get()
        model = self.model_var.get().strip() or self.settings.gemini_model
        api_key = self.settings.gemini_api_key
        name = self.tierlist_name_var.get().strip() or "Tier List"
        merge_all = self.merge_images_var.get()

        def on_img_start(curr_img: int, total_imgs: int, filename: str):
            msg = f"Processing image {curr_img}/{total_imgs}: {filename}"
            self.after(0, lambda m=msg: self.status_label.config(text=m))

        def on_progress(tile_i: int, total_t: int, count: int):
            pct = int((tile_i / max(1, total_t)) * 100)
            msg = f"Tile {tile_i}/{total_t} — {count} movies"
            self.after(0, lambda p=pct, m=msg: self._update_progress_ui(p, m))

        individual_results, merged_res = batch_extract_images(
            image_sources=self.queued_images,
            api_key=api_key,
            model=model,
            mode=mode_val,
            strip_height=h,
            overlap_pct=ov,
            merge_all=merge_all,
            merged_name=name,
            on_image_start=on_img_start,
            on_tile_progress=on_progress,
            cancel_event=self.cancel_event,
        )

        final_res: ExtractionResult
        if not individual_results:
            final_res = ExtractionResult(tierlist_name=name)
        elif merge_all and merged_res is not None:
            final_res = merged_res
        else:
            final_res = individual_results[0]

        self.after(0, lambda r=final_res: self._finish_extraction(r))

    def _update_progress_ui(self, pct: int, text: str) -> None:
        self.progress_bar["value"] = pct
        self.progress_text_label.config(text=text)
        self.status_label.config(text=text)

    def _finish_extraction(self, result: ExtractionResult) -> None:
        self.active_extraction = result
        self.btn_extract.config(state="normal")
        self.btn_cancel.config(state="disabled")
        self.progress_bar["value"] = 100

        self.load_extraction_into_review(result)

        if self.cancel_event.is_set():
            self.status_label.config(text="Extraction was cancelled.")
            self.progress_text_label.config(text="Cancelled")
        else:
            self.status_label.config(
                text=f"Extraction complete! {result.total_movies()} movies found across {len(result.tiers)} tiers."
            )
            self.progress_text_label.config(text=f"Done ({result.total_movies()} movies)")

    def load_extraction_into_review(self, result: ExtractionResult) -> None:
        """Populate review Treeview with movies from ExtractionResult."""
        self.active_extraction = result
        for item in self.review_tree.get_children():
            self.review_tree.delete(item)

        total_movies = 0
        low_conf = 0

        for tier in result.tiers:
            t_name = tier.tier_name
            for m in tier.movies:
                total_movies += 1
                conf = m.confidence.lower()
                if conf == "low":
                    low_conf += 1
                tag = f"conf_{conf}"
                if m.verified:
                    tag = "verified"

                self.review_tree.insert(
                    "",
                    tk.END,
                    values=(
                        t_name,
                        m.position,
                        m.title,
                        m.year,
                        m.confidence.capitalize(),
                        "✓" if m.verified else "",
                        m.notes,
                    ),
                    tags=(tag,),
                )

        self.review_summary_label.config(text=f"{total_movies} movies ({low_conf} low confidence / need review)")

    def _edit_review_selected(self) -> None:
        sel = self.review_tree.selection()
        if not sel:
            return
        item_id = sel[0]
        vals = self.review_tree.item(item_id, "values")
        tier_choices = [t.tier_name for t in self.active_extraction.tiers] if self.active_extraction else ["S", "A", "B", "C", "D"]

        init_data = {
            "tier_name": vals[0],
            "title": vals[2],
            "year": vals[3],
            "confidence": vals[4].lower(),
            "verified": vals[5] == "✓",
            "notes": vals[6],
        }

        dlg = EditMovieDialog(self, "Edit Movie", initial_data=init_data, tier_choices=tier_choices)
        self.wait_window(dlg)

        if dlg.result:
            r = dlg.result
            conf_tag = "verified" if r["verified"] else f"conf_{r['confidence']}"
            self.review_tree.item(
                item_id,
                values=(
                    r["tier_name"],
                    vals[1],
                    r["title"],
                    r["year"],
                    r["confidence"].capitalize(),
                    "✓" if r["verified"] else "",
                    r["notes"],
                ),
                tags=(conf_tag,),
            )
            self._sync_review_tree_to_active_extraction()

    def _add_review_movie(self) -> None:
        tier_choices = [t.tier_name for t in self.active_extraction.tiers] if self.active_extraction and self.active_extraction.tiers else ["S", "A", "B", "C", "D"]
        dlg = EditMovieDialog(self, "Add Movie", tier_choices=tier_choices)
        self.wait_window(dlg)

        if dlg.result:
            r = dlg.result
            conf_tag = "verified" if r["verified"] else f"conf_{r['confidence']}"
            self.review_tree.insert(
                "",
                tk.END,
                values=(
                    r["tier_name"],
                    "99",
                    r["title"],
                    r["year"],
                    r["confidence"].capitalize(),
                    "✓" if r["verified"] else "",
                    r["notes"],
                ),
                tags=(conf_tag,),
            )
            self._sync_review_tree_to_active_extraction()

    def _delete_review_selected(self) -> None:
        sel = self.review_tree.selection()
        if not sel:
            return
        if messagebox.askyesno("Confirm Delete", "Remove selected movie from review?", parent=self):
            for s in sel:
                self.review_tree.delete(s)
            self._sync_review_tree_to_active_extraction()

    def _toggle_review_verified(self) -> None:
        sel = self.review_tree.selection()
        if not sel:
            return
        for s in sel:
            vals = list(self.review_tree.item(s, "values"))
            is_ver = vals[5] == "✓"
            vals[5] = "" if is_ver else "✓"
            tag = "verified" if not is_ver else f"conf_{vals[4].lower()}"
            self.review_tree.item(s, values=vals, tags=(tag,))
        self._sync_review_tree_to_active_extraction()

    def _sync_review_tree_to_active_extraction(self) -> None:
        """Sync changes in review Treeview back into self.active_extraction."""
        tier_dict: Dict[str, ExtractedTier] = {}
        order_idx = 1
        total_movies = 0
        low_conf = 0

        for item in self.review_tree.get_children():
            vals = self.review_tree.item(item, "values")
            t_name = str(vals[0])
            if t_name not in tier_dict:
                tier_dict[t_name] = ExtractedTier(tier_name=t_name, tier_order=order_idx, movies=[])
                order_idx += 1

            t_obj = tier_dict[t_name]
            conf = str(vals[4]).lower()
            if conf == "low":
                low_conf += 1
            total_movies += 1

            movie = ExtractedMovie(
                title=str(vals[2]),
                year=str(vals[3]),
                confidence=conf,
                notes=str(vals[6]),
                position=len(t_obj.movies) + 1,
                verified=vals[5] == "✓",
                tier_name=t_name,
            )
            t_obj.movies.append(movie)

        if self.active_extraction is None:
            self.active_extraction = ExtractionResult(tierlist_name=self.tierlist_name_var.get() or "Tier List")
        self.active_extraction.tiers = list(tier_dict.values())
        self.review_summary_label.config(text=f"{total_movies} movies ({low_conf} low confidence / need review)")

    def _save_review_to_catalogue(self) -> None:
        self._sync_review_tree_to_active_extraction()
        if not self.active_extraction or not self.active_extraction.tiers:
            messagebox.showwarning("Empty", "No extracted movies to save. Extract an image first.", parent=self)
            return

        name = self.tierlist_name_var.get().strip() or self.active_extraction.tierlist_name or "My Tier List"
        tl_id = save_tierlist(
            name=name,
            tiers=self.active_extraction.tiers,
            source_image=self.active_extraction.source_image,
            notes=f"Extracted using {self.settings.gemini_model}",
        )

        messagebox.showinfo(
            "Saved",
            f"Successfully saved '{name}' ({self.active_extraction.total_movies()} movies) to Rank Catalogue!",
            parent=self,
        )
        self.refresh_catalogue_lists()
        # Switch to catalogue tab
        self.notebook.select(self.tab_catalogue)

    def _quick_export(self, fmt: str) -> None:
        self._sync_review_tree_to_active_extraction()
        if not self.active_extraction or not self.active_extraction.tiers:
            messagebox.showwarning("Empty", "No movies to export.", parent=self)
            return

        name = self.tierlist_name_var.get().strip() or "tierlist"
        safe_name = "".join(c for c in name if c.isalnum() or c in (" ", "-", "_")).strip()
        default_filename = f"{safe_name}.{fmt}"

        out_path = filedialog.asksaveasfilename(
            parent=self,
            title=f"Export as .{fmt.upper()}",
            initialdir=self.settings.export_dir,
            initialfile=default_filename,
            filetypes=[(f"{fmt.upper()} File", f"*.{fmt}")],
        )
        if not out_path:
            return

        p = Path(out_path)
        if fmt == "md":
            export_md(self.active_extraction, p)
        elif fmt == "csv":
            export_csv(self.active_extraction, p)
        elif fmt == "json":
            export_json(self.active_extraction, p)
        else:
            export_txt(self.active_extraction, p)

        messagebox.showinfo("Export Successful", f"Exported to:\n{p.resolve()}", parent=self)

    # =========================================================================
    # TAB 2: RANK CATALOGUE
    # =========================================================================

    def _build_catalogue_tab(self) -> None:
        paned = ttk.PanedWindow(self.tab_catalogue, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        # LEFT SIDEBAR
        left_frame = ttk.Frame(paned, style="Card.TFrame", padding="10")
        paned.add(left_frame, weight=1)

        ttk.Label(left_frame, text="Saved Tier Lists", font=("Segoe UI", 10, "bold"), foreground=PALETTE["bg_accent"], style="Card.TLabel").pack(anchor=tk.W, pady=(0, 6))

        # Styled Listbox
        self.catalogue_listbox = tk.Listbox(
            left_frame,
            font=("Segoe UI", 9),
            selectmode=tk.SINGLE,
            bg=PALETTE["bg_input"],
            fg=PALETTE["text_main"],
            selectbackground=PALETTE["bg_accent"],
            selectforeground="#FFFFFF",
            relief="flat",
            highlightthickness=1,
            highlightcolor=PALETTE["border_focus"],
            highlightbackground=PALETTE["border"],
        )
        self.catalogue_listbox.pack(fill=tk.BOTH, expand=True)
        self.catalogue_listbox.bind("<<ListboxSelect>>", self._on_catalogue_list_select)

        left_btn_bar = ttk.Frame(left_frame, style="Card.TFrame")
        left_btn_bar.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(left_btn_bar, text="🗑 Delete List", style="Danger.TButton", command=self._delete_selected_tierlist).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        ttk.Button(left_btn_bar, text="⟳", style="Secondary.TButton", width=3, command=self.refresh_catalogue_lists).pack(side=tk.LEFT, padx=2)

        # Tier breakdown stats frame
        self.breakdown_frame = ttk.LabelFrame(left_frame, text="Tier Breakdown", padding="8")
        self.breakdown_frame.pack(fill=tk.X, pady=(10, 0))
        self.breakdown_label = ttk.Label(self.breakdown_frame, text="Select a tier list to view details", font=("Segoe UI", 8), style="CardMuted.TLabel")
        self.breakdown_label.pack(anchor=tk.W)

        # RIGHT MAIN AREA
        right_frame = ttk.Frame(paned, padding="8")
        paned.add(right_frame, weight=4)

        # Filter row card
        filter_card = ttk.Frame(right_frame, style="Card.TFrame", padding="10")
        filter_card.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(filter_card, text="Search:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(filter_card, textvariable=self.search_var, width=22)
        self.search_entry.pack(side=tk.LEFT, padx=(0, 14))
        self.search_entry.bind("<KeyRelease>", lambda evt: self.refresh_catalogue_movies())

        ttk.Label(filter_card, text="Tier:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.filter_tier_var = tk.StringVar(value="All")
        self.filter_tier_combo = ttk.Combobox(filter_card, textvariable=self.filter_tier_var, width=10, state="readonly")
        self.filter_tier_combo["values"] = ["All"]
        self.filter_tier_combo.pack(side=tk.LEFT, padx=(0, 14))
        self.filter_tier_combo.bind("<<ComboboxSelected>>", lambda evt: self.refresh_catalogue_movies())

        ttk.Label(filter_card, text="Status:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.filter_status_var = tk.StringVar(value="All")
        self.filter_status_combo = ttk.Combobox(
            filter_card,
            textvariable=self.filter_status_var,
            values=["All", "Needs Review (Low)", "Verified", "Unverified"],
            width=18,
            state="readonly",
        )
        self.filter_status_combo.pack(side=tk.LEFT, padx=(0, 12))
        self.filter_status_combo.bind("<<ComboboxSelected>>", lambda evt: self.refresh_catalogue_movies())

        ttk.Button(filter_card, text="Reset", style="Secondary.TButton", command=self._reset_catalogue_filters).pack(side=tk.LEFT)

        # Movies Treeview
        cat_tree_frame = ttk.Frame(right_frame)
        cat_tree_frame.pack(fill=tk.BOTH, expand=True)

        cat_cols = ("tier", "pos", "title", "year", "conf", "verified", "tierlist", "notes")
        self.cat_tree = ttk.Treeview(cat_tree_frame, columns=cat_cols, show="headings", selectmode="browse")
        apply_treeview_styles(self.cat_tree)

        self.cat_tree.heading("tier", text="Tier", command=lambda: self._sort_tree(self.cat_tree, "tier", False))
        self.cat_tree.heading("pos", text="#", command=lambda: self._sort_tree(self.cat_tree, "pos", False))
        self.cat_tree.heading("title", text="Movie Title", command=lambda: self._sort_tree(self.cat_tree, "title", False))
        self.cat_tree.heading("year", text="Year", command=lambda: self._sort_tree(self.cat_tree, "year", False))
        self.cat_tree.heading("conf", text="Confidence", command=lambda: self._sort_tree(self.cat_tree, "conf", False))
        self.cat_tree.heading("verified", text="Verified", command=lambda: self._sort_tree(self.cat_tree, "verified", False))
        self.cat_tree.heading("tierlist", text="Source Tier List", command=lambda: self._sort_tree(self.cat_tree, "tierlist", False))
        self.cat_tree.heading("notes", text="Notes", command=lambda: self._sort_tree(self.cat_tree, "notes", False))

        self.cat_tree.column("tier", width=65, anchor=tk.CENTER)
        self.cat_tree.column("pos", width=50, anchor=tk.CENTER)
        self.cat_tree.column("title", width=300, anchor=tk.W)
        self.cat_tree.column("year", width=70, anchor=tk.CENTER)
        self.cat_tree.column("conf", width=95, anchor=tk.CENTER)
        self.cat_tree.column("verified", width=70, anchor=tk.CENTER)
        self.cat_tree.column("tierlist", width=170, anchor=tk.W)
        self.cat_tree.column("notes", width=220, anchor=tk.W)

        cat_scroll_y = ttk.Scrollbar(cat_tree_frame, orient=tk.VERTICAL, command=self.cat_tree.yview)
        self.cat_tree.configure(yscrollcommand=cat_scroll_y.set)

        self.cat_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        cat_scroll_y.pack(side=tk.RIGHT, fill=tk.Y)

        self.cat_tree.bind("<Double-1>", lambda evt: self._edit_catalogue_movie())

        # Movie Actions Row
        actions_bar = ttk.Frame(right_frame)
        actions_bar.pack(fill=tk.X, pady=(8, 0))

        ttk.Button(actions_bar, text="✎ Edit Movie", style="Secondary.TButton", command=self._edit_catalogue_movie).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(actions_bar, text="✓ Toggle Verified", style="Secondary.TButton", command=self._toggle_catalogue_verified).pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(actions_bar, text="Move to Tier:").pack(side=tk.LEFT, padx=(0, 6))
        self.move_tier_var = tk.StringVar()
        self.move_tier_combo = ttk.Combobox(actions_bar, textvariable=self.move_tier_var, width=8, state="readonly")
        self.move_tier_combo.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(actions_bar, text="Move", style="Secondary.TButton", command=self._move_catalogue_movie).pack(side=tk.LEFT, padx=(0, 16))

        ttk.Button(actions_bar, text="🗑 Delete Movie", style="Danger.TButton", command=self._delete_catalogue_movie).pack(side=tk.LEFT)

        # Export row
        export_bar = ttk.Frame(right_frame)
        export_bar.pack(fill=tk.X, pady=(8, 0))

        self.catalogue_summary_label = ttk.Label(export_bar, text="", font=("Segoe UI", 9, "bold"), foreground=PALETTE["text_muted"])
        self.catalogue_summary_label.pack(side=tk.LEFT)

        ttk.Button(export_bar, text="📊 Multi-List Comparison Report", style="Accent.TButton", command=self._export_comparison).pack(side=tk.RIGHT, padx=4)
        ttk.Button(export_bar, text="Export .MD", style="Secondary.TButton", command=lambda: self._export_catalogue_view("md")).pack(side=tk.RIGHT, padx=2)
        ttk.Button(export_bar, text="Export .CSV", style="Secondary.TButton", command=lambda: self._export_catalogue_view("csv")).pack(side=tk.RIGHT, padx=2)

    def refresh_catalogue_lists(self) -> None:
        """Reload saved tier lists from SQLite database into the left sidebar."""
        self.catalogue_listbox.delete(0, tk.END)
        self.catalogue_list_data = list_tierlists()

        self.catalogue_listbox.insert(tk.END, "★ [ All Tier Lists ]")
        for rec in self.catalogue_list_data:
            display = f"{rec['name']} ({rec['movie_count']} movies)"
            self.catalogue_listbox.insert(tk.END, display)

        # Select first or previously selected
        self.catalogue_listbox.selection_clear(0, tk.END)
        self.catalogue_listbox.selection_set(0)
        self.selected_catalogue_tl_id = None
        self.refresh_catalogue_movies()

    def _on_catalogue_list_select(self, evt=None) -> None:
        sel = self.catalogue_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx == 0:
            self.selected_catalogue_tl_id = None
            self.breakdown_label.config(text="Viewing combined movies from all saved tier lists.")
        else:
            rec = self.catalogue_list_data[idx - 1]
            self.selected_catalogue_tl_id = rec["id"]
            tl = get_tierlist(rec["id"])
            if tl:
                tier_counts = [f"{t.tier_name}: {len(t.movies)}" for t in tl.tiers]
                self.breakdown_label.config(text="Tiers:\n" + "\n".join(tier_counts))

        self._update_tier_filter_options()
        self.refresh_catalogue_movies()

    def _update_tier_filter_options(self) -> None:
        if self.selected_catalogue_tl_id is not None:
            tl = get_tierlist(self.selected_catalogue_tl_id)
            if tl:
                tiers = [t.tier_name for t in tl.tiers]
                self.filter_tier_combo["values"] = ["All"] + tiers
                self.move_tier_combo["values"] = tiers
                if tiers:
                    self.move_tier_var.set(tiers[0])
                return

        self.filter_tier_combo["values"] = ["All", "S", "A", "B", "C", "D", "F"]
        self.move_tier_combo["values"] = ["S", "A", "B", "C", "D", "F"]

    def _reset_catalogue_filters(self) -> None:
        self.search_var.set("")
        self.filter_tier_var.set("All")
        self.filter_status_var.set("All")
        self.refresh_catalogue_movies()

    def refresh_catalogue_movies(self) -> None:
        """Query SQLite catalogue and render filtered rows in main Treeview."""
        query = self.search_var.get().strip()
        tier_filter = self.filter_tier_var.get()
        status_filter = self.filter_status_var.get()

        conf_filter = None
        ver_filter = None
        if status_filter == "Needs Review (Low)":
            conf_filter = "low"
        elif status_filter == "Verified":
            ver_filter = True
        elif status_filter == "Unverified":
            ver_filter = False

        rows = search_movies(
            query=query,
            tierlist_id=self.selected_catalogue_tl_id,
            confidence=conf_filter,
            verified=ver_filter,
        )

        # Filter by tier name in python if specified and not 'All'
        if tier_filter and tier_filter != "All":
            rows = [r for r in rows if r["tier_name"].upper() == tier_filter.upper()]

        for item in self.cat_tree.get_children():
            self.cat_tree.delete(item)

        low_count = 0
        for r in rows:
            conf = r["confidence"].lower()
            if conf == "low":
                low_count += 1
            tag = "verified" if r["verified"] else f"conf_{conf}"

            self.cat_tree.insert(
                "",
                tk.END,
                iid=str(r["id"]),
                values=(
                    r["tier_name"],
                    r["position"],
                    r["title"],
                    r["year"] or "",
                    r["confidence"].capitalize(),
                    "✓" if r["verified"] else "",
                    r["tierlist_name"],
                    r["notes"] or "",
                ),
                tags=(tag,),
            )

        self.catalogue_summary_label.config(text=f"Showing {len(rows)} movies ({low_count} low confidence)")

    def _edit_catalogue_movie(self) -> None:
        sel = self.cat_tree.selection()
        if not sel:
            return
        m_id = int(sel[0])
        vals = self.cat_tree.item(sel[0], "values")

        tier_choices = list(self.move_tier_combo["values"]) or ["S", "A", "B", "C", "D"]
        init_data = {
            "tier_name": vals[0],
            "title": vals[2],
            "year": vals[3],
            "confidence": vals[4].lower(),
            "verified": vals[5] == "✓",
            "notes": vals[7],
        }

        dlg = EditMovieDialog(self, "Edit Catalogue Movie", initial_data=init_data, tier_choices=tier_choices)
        self.wait_window(dlg)

        if dlg.result:
            r = dlg.result
            update_movie(
                movie_id=m_id,
                title=r["title"],
                year=r["year"],
                confidence=r["confidence"],
                notes=r["notes"],
                verified=r["verified"],
            )
            self.refresh_catalogue_movies()

    def _toggle_catalogue_verified(self) -> None:
        sel = self.cat_tree.selection()
        if not sel:
            return
        for item_id in sel:
            m_id = int(item_id)
            vals = self.cat_tree.item(item_id, "values")
            cur_ver = vals[5] == "✓"
            update_movie(
                movie_id=m_id,
                title=vals[2],
                year=vals[3],
                confidence=vals[4].lower(),
                notes=vals[7],
                verified=not cur_ver,
            )
        self.refresh_catalogue_movies()

    def _move_catalogue_movie(self) -> None:
        sel = self.cat_tree.selection()
        if not sel:
            messagebox.showwarning("Select Movie", "Please select a movie to move.", parent=self)
            return

        target_tier_name = self.move_tier_var.get().strip()
        if not target_tier_name or not self.selected_catalogue_tl_id:
            messagebox.showwarning("Move Notice", "Please select a specific tier list in the sidebar to move tiers.", parent=self)
            return

        tl = get_tierlist(self.selected_catalogue_tl_id)
        if not tl:
            return

        target_tier = next((t for t in tl.tiers if t.tier_name.upper() == target_tier_name.upper()), None)
        if not target_tier or not target_tier.id:
            messagebox.showerror("Error", f"Could not locate tier '{target_tier_name}'.", parent=self)
            return

        for s in sel:
            m_id = int(s)
            move_movie_tier(m_id, target_tier.id)

        self.refresh_catalogue_movies()

    def _delete_catalogue_movie(self) -> None:
        sel = self.cat_tree.selection()
        if not sel:
            return
        if messagebox.askyesno("Confirm Delete", f"Delete selected movie from catalogue?", parent=self):
            for s in sel:
                delete_movie(int(s))
            self.refresh_catalogue_movies()
            self.refresh_catalogue_lists()

    def _delete_selected_tierlist(self) -> None:
        if self.selected_catalogue_tl_id is None:
            messagebox.showwarning("Select Tier List", "Select a specific tier list to delete.", parent=self)
            return

        tl = get_tierlist(self.selected_catalogue_tl_id)
        if not tl:
            return

        if messagebox.askyesno("Confirm Delete", f"Are you sure you want to delete '{tl.name}' and all its movies?", parent=self):
            delete_tierlist(tl.id)
            self.refresh_catalogue_lists()

    def _export_catalogue_view(self, fmt: str) -> None:
        rows = []
        for item_id in self.cat_tree.get_children():
            v = self.cat_tree.item(item_id, "values")
            rows.append({
                "tier": v[0],
                "pos": v[1],
                "title": v[2],
                "year": v[3],
                "conf": v[4],
                "verified": v[5] == "✓",
                "notes": v[7],
            })

        if not rows:
            messagebox.showwarning("Empty", "No movies to export.", parent=self)
            return

        tier_groups: Dict[str, List[ExtractedMovie]] = {}
        for r in rows:
            t_name = r["tier"]
            if t_name not in tier_groups:
                tier_groups[t_name] = []
            tier_groups[t_name].append(
                ExtractedMovie(
                    title=r["title"],
                    year=r["year"],
                    confidence=r["conf"].lower(),
                    notes=r["notes"],
                    verified=r["verified"],
                )
            )

        export_tiers = [ExtractedTier(tier_name=name, tier_order=i, movies=m_list) for i, (name, m_list) in enumerate(tier_groups.items(), 1)]
        record = TierListRecord(name="Catalogue Export", tiers=export_tiers)

        out_path = filedialog.asksaveasfilename(
            parent=self,
            title=f"Export Filtered Catalogue as .{fmt.upper()}",
            initialdir=self.settings.export_dir,
            initialfile=f"catalogue_export.{fmt}",
            filetypes=[(f"{fmt.upper()} File", f"*.{fmt}")],
        )
        if not out_path:
            return

        p = Path(out_path)
        if fmt == "md":
            export_md(record, p)
        elif fmt == "csv":
            export_csv(record, p)
        else:
            export_txt(record, p)

        messagebox.showinfo("Export Successful", f"Saved to:\n{p.resolve()}", parent=self)

    def _export_comparison(self) -> None:
        records_data = list_tierlists()
        if len(records_data) < 2:
            messagebox.showwarning("Need 2+ Lists", "Comparison report requires at least 2 saved tier lists.", parent=self)
            return

        records = [get_tierlist(d["id"]) for d in records_data]
        records = [r for r in records if r is not None]

        out_path = filedialog.asksaveasfilename(
            parent=self,
            title="Export Multi-List Comparison Report",
            initialdir=self.settings.export_dir,
            initialfile="rank_comparison_report.md",
            filetypes=[("Markdown", "*.md"), ("Text File", "*.txt")],
        )
        if not out_path:
            return

        fmt = "md" if out_path.endswith(".md") else "txt"
        export_comparison_report(records, out_path, format=fmt)
        messagebox.showinfo("Comparison Report Saved", f"Comparison report exported to:\n{Path(out_path).resolve()}", parent=self)

    # =========================================================================
    # HELPERS & UTILITIES
    # =========================================================================

    def _sort_tree(self, tree: ttk.Treeview, col: str, reverse: bool) -> None:
        l = [(tree.set(k, col), k) for k in tree.get_children("")]
        try:
            l.sort(key=lambda t: int(t[0]), reverse=reverse)
        except ValueError:
            l.sort(key=lambda t: str(t[0]).lower(), reverse=reverse)

        for index, (val, k) in enumerate(l):
            tree.move(k, "", index)

        tree.heading(col, command=lambda: self._sort_tree(tree, col, not reverse))

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self, on_saved=self._on_settings_saved)
        self.wait_window(dlg)

    def _on_settings_saved(self) -> None:
        self._update_status_bar()
        self.strip_height_var.set(self.settings.strip_height)
        self.overlap_var.set(self.settings.overlap_pct)
        self.model_var.set(self.settings.gemini_model)

    def _refresh_models(self) -> None:
        key = self.settings.gemini_api_key
        if not key:
            messagebox.showwarning("Key Required", "Please configure your Gemini API Key in Tools -> Settings first.", parent=self)
            return
        try:
            self.status_label.config(text="Fetching available Gemini models...")
            models = list_available_models(key)
            self.model_combo["values"] = models
            self.status_label.config(text=f"Fetched {len(models)} vision models.")
            messagebox.showinfo("Models Refreshed", f"Found {len(models)} vision-capable models.", parent=self)
        except Exception as exc:
            messagebox.showerror("Error", str(exc), parent=self)
            self.status_label.config(text="Error fetching models.")

    def _show_about(self) -> None:
        messagebox.showinfo(
            "About TierLens",
            "TierLens — AI Tier List Extractor & Rank Catalogue\n\n"
            "Desktop application & CLI for extracting large movie tier lists\n"
            "using smart image slicing and Gemini Multimodal Vision.\n\n"
            "Zero required pip dependencies (Python stdlib).\n"
            "Optional: pip install Pillow for accelerated image decoding.",
            parent=self,
        )


def run_app() -> int:
    """Launch the Desktop GUI application."""
    app = TierListApp()
    app.mainloop()
    return 0
