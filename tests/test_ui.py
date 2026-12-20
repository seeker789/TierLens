"""Unit and smoke tests for Desktop App UI (tkinter / ttk)."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import tkinter as tk
    from tierlist_extractor.ui.app import TierListApp
    _TK_AVAILABLE = True
except Exception:
    _TK_AVAILABLE = False

from tierlist_extractor.catalogue import init_db, list_tierlists, save_tierlist
from tierlist_extractor.models import ExtractedMovie, ExtractedTier, ExtractionResult


class TestDesktopUI(unittest.TestCase):
    def setUp(self):
        if not _TK_AVAILABLE:
            self.skipTest("tkinter is not available in this environment")

        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_ui.db"
        init_db(self.db_path)

        self.db_patcher = patch("tierlist_extractor.catalogue.DEFAULT_DB_PATH", self.db_path)
        self.db_patcher.start()

        # Patch modal messageboxes so tests run non-interactively
        self.msgbox_patcher = patch("tierlist_extractor.ui.app.messagebox")
        self.mock_msgbox = self.msgbox_patcher.start()
        self.mock_msgbox.askyesno.return_value = True

        try:
            self.app = TierListApp()
            self.app.withdraw()  # Never pop up real GUI during automated test
        except tk.TclError as exc:
            self.msgbox_patcher.stop()
            self.db_patcher.stop()
            self.temp_dir.cleanup()
            self.skipTest(f"Skipping GUI test because display/Tcl is unavailable: {exc}")

    def tearDown(self):
        if hasattr(self, "app") and self.app:
            try:
                self.app.destroy()
            except Exception:
                pass
        if hasattr(self, "msgbox_patcher"):
            self.msgbox_patcher.stop()
        if hasattr(self, "db_patcher"):
            self.db_patcher.stop()
        if hasattr(self, "temp_dir"):
            self.temp_dir.cleanup()

    def test_window_build_and_tabs(self):
        """Verify window, notebook tabs, and treeviews are constructed properly."""
        self.assertEqual(self.app.notebook.index("end"), 2)
        self.assertIsNotNone(self.app.review_tree)
        self.assertIsNotNone(self.app.cat_tree)
        self.assertIsNotNone(self.app.catalogue_listbox)

    def test_load_extraction_into_review_and_save(self):
        """Verify loading an ExtractionResult into review Treeview and saving to DB."""
        sample_extraction = ExtractionResult(
            tierlist_name="Epic Movies",
            source_image="sample.png",
            tiers=[
                ExtractedTier(
                    tier_name="S",
                    tier_order=1,
                    movies=[
                        ExtractedMovie(title="Gladiator", year="2000", confidence="high"),
                        ExtractedMovie(title="Braveheart", year="1995", confidence="low", notes="Check year"),
                    ],
                ),
                ExtractedTier(
                    tier_name="A",
                    tier_order=2,
                    movies=[
                        ExtractedMovie(title="Kingdom of Heaven", year="2005", confidence="medium"),
                    ],
                ),
            ],
        )

        self.app.load_extraction_into_review(sample_extraction)
        self.app.update_idletasks()

        # Check items in review tree
        items = self.app.review_tree.get_children()
        self.assertEqual(len(items), 3)

        # Check first movie
        vals_0 = self.app.review_tree.item(items[0], "values")
        self.assertEqual(vals_0[0], "S")
        self.assertEqual(vals_0[2], "Gladiator")
        self.assertEqual(vals_0[4], "High")

        # Save to catalogue
        self.app.tierlist_name_var.set("Epic Movies")
        self.app._save_review_to_catalogue()

        # Verify saved in SQLite database
        saved_lists = list_tierlists(db_path=self.db_path)
        self.assertEqual(len(saved_lists), 1)
        self.assertEqual(saved_lists[0]["name"], "Epic Movies")
        self.assertEqual(saved_lists[0]["movie_count"], 3)

    def test_catalogue_filtering(self):
        """Verify search and tier filtering in Rank Catalogue tab."""
        save_tierlist(
            "SciFi Classics",
            [
                ExtractedTier(
                    tier_name="S",
                    movies=[ExtractedMovie(title="2001: A Space Odyssey", year="1968", confidence="high")],
                ),
                ExtractedTier(
                    tier_name="B",
                    movies=[ExtractedMovie(title="The Core", year="2003", confidence="low")],
                ),
            ],
            db_path=self.db_path,
        )

        self.app.refresh_catalogue_lists()
        self.app.update_idletasks()

        # Initial view: both movies present
        items = self.app.cat_tree.get_children()
        self.assertEqual(len(items), 2)

        # Search for "Space"
        self.app.search_var.set("Space")
        self.app.refresh_catalogue_movies()
        filtered_items = self.app.cat_tree.get_children()
        self.assertEqual(len(filtered_items), 1)
        vals = self.app.cat_tree.item(filtered_items[0], "values")
        self.assertIn("2001", vals[2])

        # Filter by Needs Review (low confidence)
        self.app.search_var.set("")
        self.app.filter_status_var.set("Needs Review (Low)")
        self.app.refresh_catalogue_movies()
        low_items = self.app.cat_tree.get_children()
        self.assertEqual(len(low_items), 1)
        vals_low = self.app.cat_tree.item(low_items[0], "values")
        self.assertEqual(vals_low[2], "The Core")


if __name__ == "__main__":
    unittest.main()
