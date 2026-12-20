"""UI widgets, modern dark theme styling, custom dialogs, and Treeview helper utilities."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional

from ..gemini_vision import list_available_models
from ..settings import Settings, get_settings, redact_api_key

# Modern Design Palette (Slate / Zinc / Indigo)
PALETTE = {
    "bg_window": "#0B0F19",       # Deepest background
    "bg_card": "#1E293B",         # Card / surface background (Slate 800)
    "bg_card_alt": "#182234",     # Alternate table / row background
    "bg_input": "#0F172A",        # Input fields (Slate 900)
    "bg_accent": "#6366F1",       # Vibrant Indigo 500
    "bg_accent_hover": "#4F46E5", # Indigo 600
    "bg_secondary": "#334155",    # Slate 700
    "bg_secondary_hover": "#475569",
    "bg_success": "#10B981",      # Emerald 500
    "bg_danger": "#EF4444",       # Rose / Red 500
    "border": "#334155",          # Subtle border
    "border_focus": "#6366F1",
    "text_main": "#F8FAFC",       # Slate 50
    "text_muted": "#94A3B8",      # Slate 400
    "text_dim": "#64748B",        # Slate 500
}

# Tag color schemes for confidence in dark mode
TAG_STYLES = {
    "conf_low": {"background": "#381A1A", "foreground": "#FCA5A5"},       # Soft dark crimson alert
    "conf_medium": {"background": "#2F230E", "foreground": "#FCD34D"},    # Soft dark amber alert
    "conf_high": {"background": "#1E293B", "foreground": "#F8FAFC"},      # Crisp slate
    "verified": {"background": "#112C20", "foreground": "#86EFAC"},       # Soft dark emerald confirmed
}


def apply_modern_theme(root: tk.Tk | tk.Toplevel) -> None:
    """Apply a comprehensive sleek modern dark theme to the Tkinter/ttk environment."""
    root.configure(bg=PALETTE["bg_window"])

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    font_main = ("Segoe UI", 10)
    font_bold = ("Segoe UI", 10, "bold")
    font_small = ("Segoe UI", 9)
    font_heading = ("Segoe UI", 10, "bold")

    # Frames
    style.configure("TFrame", background=PALETTE["bg_window"])
    style.configure("Card.TFrame", background=PALETTE["bg_card"], relief="flat")
    style.configure("Toolbar.TFrame", background=PALETTE["bg_window"])

    # Labels
    style.configure("TLabel", background=PALETTE["bg_window"], foreground=PALETTE["text_main"], font=font_main)
    style.configure("Card.TLabel", background=PALETTE["bg_card"], foreground=PALETTE["text_main"], font=font_main)
    style.configure("Muted.TLabel", background=PALETTE["bg_window"], foreground=PALETTE["text_muted"], font=font_small)
    style.configure("CardMuted.TLabel", background=PALETTE["bg_card"], foreground=PALETTE["text_muted"], font=font_small)
    style.configure("Header.TLabel", background=PALETTE["bg_window"], foreground=PALETTE["text_main"], font=("Segoe UI", 14, "bold"))

    # LabelFrames
    style.configure(
        "TLabelframe",
        background=PALETTE["bg_card"],
        foreground=PALETTE["text_main"],
        bordercolor=PALETTE["border"],
        relief="solid",
        borderwidth=1,
    )
    style.configure(
        "TLabelframe.Label",
        background=PALETTE["bg_card"],
        foreground=PALETTE["bg_accent"],
        font=font_bold,
    )

    # Base Buttons
    style.configure(
        "TButton",
        background=PALETTE["bg_secondary"],
        foreground=PALETTE["text_main"],
        font=font_bold,
        borderwidth=0,
        focusthickness=0,
        padding=[12, 6],
    )
    style.map(
        "TButton",
        background=[("active", PALETTE["bg_secondary_hover"]), ("disabled", "#1E293B")],
        foreground=[("disabled", PALETTE["text_dim"])],
    )

    # Accent (Primary CTA) Button
    style.configure(
        "Accent.TButton",
        background=PALETTE["bg_accent"],
        foreground="#FFFFFF",
        font=font_bold,
        borderwidth=0,
        padding=[14, 7],
    )
    style.map(
        "Accent.TButton",
        background=[("active", PALETTE["bg_accent_hover"]), ("disabled", "#334155")],
        foreground=[("disabled", PALETTE["text_dim"])],
    )

    # Secondary Button
    style.configure(
        "Secondary.TButton",
        background="#283548",
        foreground=PALETTE["text_main"],
        font=font_main,
        borderwidth=0,
        padding=[10, 5],
    )
    style.map(
        "Secondary.TButton",
        background=[("active", "#37465B"), ("disabled", "#1E293B")],
        foreground=[("disabled", PALETTE["text_dim"])],
    )

    # Success Button
    style.configure(
        "Success.TButton",
        background=PALETTE["bg_success"],
        foreground="#FFFFFF",
        font=font_bold,
        borderwidth=0,
        padding=[12, 6],
    )
    style.map(
        "Success.TButton",
        background=[("active", "#059669"), ("disabled", "#334155")],
    )

    # Danger Button
    style.configure(
        "Danger.TButton",
        background="#B91C1C",
        foreground="#FFFFFF",
        font=font_main,
        borderwidth=0,
        padding=[10, 5],
    )
    style.map(
        "Danger.TButton",
        background=[("active", "#DC2626"), ("disabled", "#334155")],
    )

    # Notebook Tabs
    style.configure("TNotebook", background=PALETTE["bg_window"], borderwidth=0)
    style.configure(
        "TNotebook.Tab",
        background=PALETTE["bg_card"],
        foreground=PALETTE["text_muted"],
        font=("Segoe UI", 10, "bold"),
        padding=[20, 8],
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PALETTE["bg_accent"]), ("active", "#2C394F")],
        foreground=[("selected", "#FFFFFF"), ("active", PALETTE["text_main"])],
    )

    # Entry & Spinbox
    style.configure(
        "TEntry",
        fieldbackground=PALETTE["bg_input"],
        foreground=PALETTE["text_main"],
        bordercolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        insertcolor=PALETTE["text_main"],
        padding=5,
    )
    style.configure(
        "TSpinbox",
        fieldbackground=PALETTE["bg_input"],
        foreground=PALETTE["text_main"],
        background=PALETTE["bg_card"],
        bordercolor=PALETTE["border"],
        arrowcolor=PALETTE["text_main"],
        padding=4,
    )

    # Combobox
    style.configure(
        "TCombobox",
        fieldbackground=PALETTE["bg_input"],
        background=PALETTE["bg_card"],
        foreground=PALETTE["text_main"],
        bordercolor=PALETTE["border"],
        arrowcolor=PALETTE["text_main"],
        padding=4,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", PALETTE["bg_input"])],
        selectbackground=[("readonly", PALETTE["bg_accent"])],
        selectforeground=[("readonly", "#FFFFFF")],
    )

    # Treeview
    style.configure(
        "Treeview",
        background=PALETTE["bg_card"],
        foreground=PALETTE["text_main"],
        fieldbackground=PALETTE["bg_card"],
        font=("Segoe UI", 9),
        rowheight=28,
        borderwidth=0,
    )
    style.configure(
        "Treeview.Heading",
        background="#151E2E",
        foreground=PALETTE["text_muted"],
        font=font_heading,
        relief="flat",
        padding=[6, 6],
    )
    style.map(
        "Treeview.Heading",
        background=[("active", "#1E293B")],
        foreground=[("active", PALETTE["text_main"])],
    )
    style.map(
        "Treeview",
        background=[("selected", "#4338CA")],
        foreground=[("selected", "#FFFFFF")],
    )

    # Progressbar
    style.configure(
        "Horizontal.TProgressbar",
        troughcolor="#151E2E",
        background=PALETTE["bg_accent"],
        bordercolor=PALETTE["border"],
        lightcolor=PALETTE["bg_accent"],
        darkcolor=PALETTE["bg_accent"],
        thickness=10,
    )

    # Checkbutton
    style.configure(
        "TCheckbutton",
        background=PALETTE["bg_window"],
        foreground=PALETTE["text_main"],
        font=font_main,
    )
    style.map(
        "TCheckbutton",
        background=[("active", PALETTE["bg_window"])],
        foreground=[("active", PALETTE["text_main"])],
    )

    # Scrollbars
    style.configure(
        "Vertical.TScrollbar",
        background=PALETTE["bg_secondary"],
        troughcolor=PALETTE["bg_card"],
        bordercolor=PALETTE["bg_card"],
        arrowcolor=PALETTE["text_muted"],
        relief="flat",
        borderwidth=0,
    )
    style.map("Vertical.TScrollbar", background=[("active", PALETTE["bg_secondary_hover"])])


def apply_treeview_styles(tree: ttk.Treeview) -> None:
    """Apply row highlighting tags to a Treeview."""
    for tag_name, style in TAG_STYLES.items():
        tree.tag_configure(tag_name, **style)


class EditMovieDialog(tk.Toplevel):
    """Modern modal dialog to edit or create a movie entry."""

    def __init__(
        self,
        parent: tk.Tk | tk.Toplevel,
        title_text: str,
        initial_data: Optional[Dict[str, Any]] = None,
        tier_choices: Optional[List[str]] = None,
    ):
        super().__init__(parent)
        self.title(title_text)
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.configure(bg=PALETTE["bg_card"])

        self.initial_data = initial_data or {}
        self.tier_choices = tier_choices or ["S", "A", "B", "C", "D", "F"]
        self.result: Optional[Dict[str, Any]] = None

        self._build_ui()
        self.geometry("480x420")
        self.center_on_parent(parent)

    def center_on_parent(self, parent: tk.Tk | tk.Toplevel) -> None:
        self.update_idletasks()
        try:
            px = parent.winfo_rootx()
            py = parent.winfo_rooty()
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            w = self.winfo_width()
            h = self.winfo_height()
            x = px + (pw - w) // 2
            y = py + (ph - h) // 2
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 7}
        container = ttk.Frame(self, style="Card.TFrame", padding="20")
        container.pack(fill=tk.BOTH, expand=True)

        # Dialog header
        header = ttk.Label(container, text="Movie Details", font=("Segoe UI", 12, "bold"), style="Card.TLabel")
        header.grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))

        # Title
        ttk.Label(container, text="Movie Title:", style="Card.TLabel").grid(row=1, column=0, sticky=tk.W, **pad)
        self.title_var = tk.StringVar(value=self.initial_data.get("title", ""))
        self.title_entry = ttk.Entry(container, textvariable=self.title_var, width=32)
        self.title_entry.grid(row=1, column=1, sticky=tk.EW, **pad)

        # Year
        ttk.Label(container, text="Release Year:", style="Card.TLabel").grid(row=2, column=0, sticky=tk.W, **pad)
        self.year_var = tk.StringVar(value=self.initial_data.get("year", ""))
        ttk.Entry(container, textvariable=self.year_var, width=14).grid(row=2, column=1, sticky=tk.W, **pad)

        # Tier
        ttk.Label(container, text="Tier Rank:", style="Card.TLabel").grid(row=3, column=0, sticky=tk.W, **pad)
        self.tier_var = tk.StringVar(value=self.initial_data.get("tier_name", self.tier_choices[0]))
        self.tier_combo = ttk.Combobox(container, textvariable=self.tier_var, values=self.tier_choices, width=14)
        self.tier_combo.grid(row=3, column=1, sticky=tk.W, **pad)

        # Confidence
        ttk.Label(container, text="Confidence:", style="Card.TLabel").grid(row=4, column=0, sticky=tk.W, **pad)
        self.conf_var = tk.StringVar(value=self.initial_data.get("confidence", "high").lower())
        self.conf_combo = ttk.Combobox(container, textvariable=self.conf_var, values=["high", "medium", "low"], state="readonly", width=14)
        self.conf_combo.grid(row=4, column=1, sticky=tk.W, **pad)

        # Verified Checkbox
        self.verified_var = tk.BooleanVar(value=bool(self.initial_data.get("verified", False)))
        cb = ttk.Checkbutton(container, text="Verified (Confirmed title & rank)", variable=self.verified_var)
        cb.grid(row=5, column=1, sticky=tk.W, **pad)

        # Notes
        ttk.Label(container, text="Notes:", style="Card.TLabel").grid(row=6, column=0, sticky=tk.NW, **pad)
        self.notes_var = tk.StringVar(value=self.initial_data.get("notes", ""))
        ttk.Entry(container, textvariable=self.notes_var, width=32).grid(row=6, column=1, sticky=tk.EW, **pad)

        # Buttons
        btn_frame = ttk.Frame(container, style="Card.TFrame")
        btn_frame.grid(row=7, column=0, columnspan=2, pady=(20, 0), sticky=tk.E)

        ttk.Button(btn_frame, text="Cancel", style="Secondary.TButton", command=self.destroy).pack(side=tk.RIGHT, padx=6)
        ttk.Button(btn_frame, text="Save Changes", style="Accent.TButton", command=self._on_save).pack(side=tk.RIGHT, padx=6)

        self.title_entry.focus_set()

    def _on_save(self) -> None:
        title = self.title_var.get().strip()
        if not title:
            messagebox.showwarning("Validation Error", "Movie title cannot be empty.", parent=self)
            return

        self.result = {
            "title": title,
            "year": self.year_var.get().strip(),
            "tier_name": self.tier_var.get().strip(),
            "confidence": self.conf_var.get().strip().lower() or "high",
            "verified": self.verified_var.get(),
            "notes": self.notes_var.get().strip(),
        }
        self.destroy()


class SettingsDialog(tk.Toplevel):
    """Modern settings dialog for configuring Gemini API key, model, and export paths."""

    def __init__(self, parent: tk.Tk | tk.Toplevel, on_saved: Optional[Callable[[], None]] = None):
        super().__init__(parent)
        self.title("Settings — TierLens")
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.configure(bg=PALETTE["bg_card"])

        self.settings = get_settings()
        self.on_saved = on_saved

        self._build_ui()
        self.geometry("600x470")
        self.center_on_parent(parent)

    def center_on_parent(self, parent: tk.Tk | tk.Toplevel) -> None:
        self.update_idletasks()
        try:
            px = parent.winfo_rootx()
            py = parent.winfo_rooty()
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            w = self.winfo_width()
            h = self.winfo_height()
            x = px + (pw - w) // 2
            y = py + (ph - h) // 2
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 7}
        container = ttk.Frame(self, style="Card.TFrame", padding="20")
        container.pack(fill=tk.BOTH, expand=True)

        header = ttk.Label(container, text="Application Settings", font=("Segoe UI", 12, "bold"), style="Card.TLabel")
        header.grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))

        # Gemini API Key
        ttk.Label(container, text="Gemini API Key:", style="Card.TLabel").grid(row=1, column=0, sticky=tk.W, **pad)
        key_frame = ttk.Frame(container, style="Card.TFrame")
        key_frame.grid(row=1, column=1, sticky=tk.EW, **pad)

        self.key_var = tk.StringVar(value=self.settings.gemini_api_key)
        self.key_entry = ttk.Entry(key_frame, textvariable=self.key_var, show="*", width=30)
        self.key_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.show_key_var = tk.BooleanVar(value=False)
        def toggle_key_show():
            self.key_entry.configure(show="" if self.show_key_var.get() else "*")
        ttk.Checkbutton(key_frame, text="Reveal", variable=self.show_key_var, command=toggle_key_show).pack(side=tk.LEFT, padx=6)

        ttk.Label(
            container,
            text="Get your free API key at https://aistudio.google.com/apikey",
            style="CardMuted.TLabel",
        ).grid(row=2, column=1, sticky=tk.W, padx=12, pady=(0, 6))

        # Gemini Model
        ttk.Label(container, text="Vision Model:", style="Card.TLabel").grid(row=3, column=0, sticky=tk.W, **pad)
        model_frame = ttk.Frame(container, style="Card.TFrame")
        model_frame.grid(row=3, column=1, sticky=tk.EW, **pad)

        self.model_var = tk.StringVar(value=self.settings.gemini_model)
        self.model_combo = ttk.Combobox(model_frame, textvariable=self.model_var, width=24)
        self.model_combo["values"] = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
        self.model_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.refresh_btn = ttk.Button(model_frame, text="Fetch Online", style="Secondary.TButton", command=self._refresh_models)
        self.refresh_btn.pack(side=tk.LEFT, padx=6)

        # Slicing Parameters
        ttk.Label(container, text="Strip Height (px):", style="Card.TLabel").grid(row=4, column=0, sticky=tk.W, **pad)
        self.height_var = tk.IntVar(value=self.settings.strip_height)
        ttk.Spinbox(container, from_=300, to=2000, increment=50, textvariable=self.height_var, width=12).grid(row=4, column=1, sticky=tk.W, **pad)

        ttk.Label(container, text="Vertical Overlap (%):", style="Card.TLabel").grid(row=5, column=0, sticky=tk.W, **pad)
        self.overlap_var = tk.IntVar(value=self.settings.overlap_pct)
        ttk.Spinbox(container, from_=5, to=40, increment=5, textvariable=self.overlap_var, width=12).grid(row=5, column=1, sticky=tk.W, **pad)

        # Export Directory
        ttk.Label(container, text="Export Directory:", style="Card.TLabel").grid(row=6, column=0, sticky=tk.W, **pad)
        export_frame = ttk.Frame(container, style="Card.TFrame")
        export_frame.grid(row=6, column=1, sticky=tk.EW, **pad)

        self.export_var = tk.StringVar(value=self.settings.export_dir)
        ttk.Entry(export_frame, textvariable=self.export_var, width=24).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(export_frame, text="Browse...", style="Secondary.TButton", command=self._browse_export_dir).pack(side=tk.LEFT, padx=6)

        # Bottom Buttons
        btn_frame = ttk.Frame(container, style="Card.TFrame")
        btn_frame.grid(row=7, column=0, columnspan=2, pady=(25, 0), sticky=tk.E)

        ttk.Button(btn_frame, text="Cancel", style="Secondary.TButton", command=self.destroy).pack(side=tk.RIGHT, padx=6)
        ttk.Button(btn_frame, text="Save Settings", style="Accent.TButton", command=self._on_save).pack(side=tk.RIGHT, padx=6)

    def _browse_export_dir(self) -> None:
        chosen = filedialog.askdirectory(parent=self, initialdir=self.export_var.get())
        if chosen:
            self.export_var.set(chosen)

    def _refresh_models(self) -> None:
        key = self.key_var.get().strip()
        if not key:
            messagebox.showwarning("Key Required", "Please enter an API key first to query models.", parent=self)
            return
        try:
            self.refresh_btn.configure(state="disabled")
            models = list_available_models(key)
            self.model_combo["values"] = models
            messagebox.showinfo("Models Refreshed", f"Found {len(models)} vision-capable models.", parent=self)
        except Exception as exc:
            messagebox.showerror("Error Fetching Models", str(exc), parent=self)
        finally:
            self.refresh_btn.configure(state="normal")

    def _on_save(self) -> None:
        self.settings.gemini_api_key = self.key_var.get().strip()
        self.settings.gemini_model = self.model_var.get().strip() or "gemini-3.8-flash"
        self.settings.strip_height = self.height_var.get()
        self.settings.overlap_pct = self.overlap_var.get()
        self.settings.export_dir = self.export_var.get().strip() or "exports"
        self.settings.save()

        if self.on_saved:
            self.on_saved()
        self.destroy()
