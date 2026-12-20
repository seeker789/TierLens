"""Unit tests for Image Slicer (pure stdlib) and Cross-Tile Merger."""

import os
import tempfile
import unittest
from pathlib import Path

from tierlist_extractor.image_slicer import (
    ImageMatrix,
    detect_badge_width,
    detect_tier_bands,
    load_image_matrix,
    slice_image,
)
from tierlist_extractor.merger import (
    CONFIDENCE_RANK,
    is_title_match,
    merge_tiers,
    normalize_tier_name,
    normalize_title,
)
from tierlist_extractor.models import ExtractedMovie, ExtractedTier


class TestPNGCodecAndSlicer(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_png_roundtrip(self):
        """Test encoding ImageMatrix to PNG bytes and decoding back with pure stdlib."""
        w, h = 120, 80
        img = ImageMatrix.create(w, h, (30, 40, 50, 255))
        # Draw some distinct pixels
        img.set_pixel(0, 0, (255, 0, 0, 255))
        img.set_pixel(w - 1, 0, (0, 255, 0, 255))
        img.set_pixel(0, h - 1, (0, 0, 255, 255))
        img.set_pixel(w - 1, h - 1, (255, 255, 0, 255))

        png_bytes = img.to_png()
        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        # Save to file and reload
        file_path = self.temp_path / "roundtrip.png"
        file_path.write_bytes(png_bytes)

        loaded = load_image_matrix(file_path)
        self.assertEqual(loaded.width, w)
        self.assertEqual(loaded.height, h)
        self.assertEqual(loaded.get_pixel(0, 0), (255, 0, 0, 255))
        self.assertEqual(loaded.get_pixel(w - 1, 0), (0, 255, 0, 255))
        self.assertEqual(loaded.get_pixel(0, h - 1), (0, 0, 255, 255))
        self.assertEqual(loaded.get_pixel(w - 1, h - 1), (255, 255, 0, 255))
        self.assertEqual(loaded.get_pixel(50, 50), (30, 40, 50, 255))

    def test_fixed_strip_slicing(self):
        """Test fixed horizontal strip slicing with overlap."""
        w, h = 800, 1800
        img = ImageMatrix.create(w, h, (100, 100, 100, 255))
        tiles = slice_image(img, mode="fixed", strip_height=600, overlap_pct=20)

        # Height 1800 with 600px height and 20% (120px) overlap -> step is 480px
        # Tile 0: y=0..600
        # Tile 1: y=480..1080
        # Tile 2: y=960..1560
        # Tile 3: y=1440..1800
        self.assertGreaterEqual(len(tiles), 3)
        self.assertEqual(tiles[0].y, 0)
        self.assertEqual(tiles[0].height, 600)
        self.assertEqual(tiles[0].width, 800)

        # Check all tile data are valid PNGs
        for t in tiles:
            self.assertTrue(t.data.startswith(b"\x89PNG\r\n\x1a\n"))
            decoded = ImageMatrix.from_png(t.data)
            self.assertEqual(decoded.width, t.width)
            self.assertEqual(decoded.height, t.height)

    def test_auto_tier_band_detection(self):
        """Test auto detection of tier rows separated by dark horizontal divider lines."""
        w, h = 600, 320
        img = ImageMatrix.create(w, h, (200, 200, 200, 255))

        # Row 1: y=0..99
        # Divider 1: y=100..105 (dark black bar)
        for y in range(100, 105):
            for x in range(w):
                img.set_pixel(x, y, (10, 10, 10, 255))

        # Row 2: y=106..209
        # Divider 2: y=210..215 (dark black bar)
        for y in range(210, 215):
            for x in range(w):
                img.set_pixel(x, y, (10, 10, 10, 255))

        # Row 3: y=216..319

        bands = detect_tier_bands(img)
        self.assertEqual(len(bands), 3)

        tiles = slice_image(img, mode="auto")
        self.assertEqual(len(tiles), 3)
        self.assertEqual(tiles[0].row_index, 0)
        self.assertEqual(tiles[1].row_index, 1)
        self.assertEqual(tiles[2].row_index, 2)

    def test_wide_row_subtiling_with_badge_prepending(self):
        """Test wide image (>1600px) sub-tiling with left badge prepended."""
        w, h = 2400, 200
        img = ImageMatrix.create(w, h, (180, 180, 180, 255))

        # Draw a distinct colored badge on the left (x=0..150: bright red)
        for y in range(h):
            for x in range(150):
                img.set_pixel(x, y, (255, 0, 0, 255))
            # Dark vertical divider at x=150
            img.set_pixel(150, y, (0, 0, 0, 255))

        tiles = slice_image(img, mode="fixed", strip_height=200, max_tile_width=1600)
        # Should be split into at least 2 horizontal tiles
        self.assertGreaterEqual(len(tiles), 2)

        # Tile 0 has col_index 0, badge_attached = False
        self.assertEqual(tiles[0].col_index, 0)
        self.assertFalse(tiles[0].badge_attached)

        # Tile 1 has col_index 1, badge_attached = True
        self.assertEqual(tiles[1].col_index, 1)
        self.assertTrue(tiles[1].badge_attached)

        # Verify tile 1 decoded image starts with the red badge!
        t1_img = ImageMatrix.from_png(tiles[1].data)
        pixel_left = t1_img.get_pixel(10, 10)
        # First pixels should be the red badge color
        self.assertEqual(pixel_left[0], 255)
        self.assertEqual(pixel_left[1], 0)
        self.assertEqual(pixel_left[2], 0)


class TestMergerAndDeduplication(unittest.TestCase):
    def test_title_normalization(self):
        self.assertEqual(normalize_title("The Shawshank Redemption"), "shawshank redemption")
        self.assertEqual(normalize_title("A Clockwork Orange"), "clockwork orange")
        self.assertEqual(normalize_title("An American Werewolf in London"), "american werewolf in london")
        self.assertEqual(normalize_title("Spider-Man: Into the Spider-Verse!"), "spider man into the spider verse")
        self.assertEqual(normalize_title("  The   Godfather   "), "godfather")

    def test_fuzzy_matching(self):
        # Exact match after normalization
        self.assertTrue(is_title_match("The Matrix", "Matrix"))
        # Minor typo or punctuation difference
        self.assertTrue(is_title_match("Lord of the Rings: Fellowship", "Lord of the Rings Fellowship"))
        self.assertTrue(is_title_match("Everything Everywhere All At Once", "Everything Everywhere All at Once"))
        # Completely different movies
        self.assertFalse(is_title_match("The Godfather", "The Dark Knight"))
        self.assertFalse(is_title_match("Star Wars: A New Hope", "Star Wars: The Empire Strikes Back"))

    def test_merge_tiers_deduplication_and_confidence(self):
        t1 = ExtractedTier(
            tier_name="S",
            movies=[
                ExtractedMovie(title="Inception", year="", confidence="medium", notes="Nolan"),
                ExtractedMovie(title="The Dark Knight", year="2008", confidence="high"),
            ],
        )
        t2 = ExtractedTier(
            tier_name="S",
            movies=[
                # Duplicate with higher confidence and year
                ExtractedMovie(title="Inception", year="2010", confidence="high", notes="Sci-Fi"),
                # New movie
                ExtractedMovie(title="Interstellar", year="2014", confidence="high"),
            ],
        )
        merged = merge_tiers([t1, t2])
        self.assertEqual(len(merged), 1)
        self.assertEqual(len(merged[0].movies), 3)

        # Inception should be merged with confidence='high', year='2010', notes containing both
        inception = [m for m in merged[0].movies if "Inception" in m.title][0]
        self.assertEqual(inception.confidence, "high")
        self.assertEqual(inception.year, "2010")
        self.assertIn("Nolan", inception.notes)
        self.assertIn("Sci-Fi", inception.notes)

    def test_tier_order_and_positions(self):
        t_b = ExtractedTier(
            tier_name="B",
            movies=[ExtractedMovie(title="Movie B1", confidence="high")],
        )
        t_s = ExtractedTier(
            tier_name="S",
            movies=[ExtractedMovie(title="Movie S1", confidence="high")],
        )
        t_a = ExtractedTier(
            tier_name="A",
            movies=[ExtractedMovie(title="Movie A1", confidence="high")],
        )
        # Passed in arbitrary order: B, S, A
        merged = merge_tiers([t_b, t_s, t_a])
        # Standard tier order should reorder to S, A, B
        tier_names = [t.tier_name for t in merged]
        self.assertEqual(tier_names, ["S", "A", "B"])
        self.assertEqual(merged[0].tier_order, 1)
        self.assertEqual(merged[1].tier_order, 2)
        self.assertEqual(merged[2].tier_order, 3)

        # Check positions are 1-based
        for t in merged:
            for idx, m in enumerate(t.movies, 1):
                self.assertEqual(m.position, idx)


if __name__ == "__main__":
    unittest.main()
