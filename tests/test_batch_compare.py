"""Tests for batch multi-image orchestration, error resilience, and comparison reports."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tierlist_extractor.catalogue import init_db, save_tierlist
from tierlist_extractor.exporters import export_comparison_report
from tierlist_extractor.gemini_vision import batch_extract_images
from tierlist_extractor.image_slicer import ImageMatrix
from tierlist_extractor.models import ExtractedMovie, ExtractedTier, ExtractionResult, TierListRecord


class TestBatchAndCompare(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

        # Create two small valid PNG files
        self.img1_path = self.temp_path / "tier1.png"
        self.img2_path = self.temp_path / "tier2.png"
        self.corrupt_img = self.temp_path / "corrupt.png"

        img_mat = ImageMatrix.create(200, 100, (10, 20, 30, 255))
        self.img1_path.write_bytes(img_mat.to_png())
        self.img2_path.write_bytes(img_mat.to_png())
        self.corrupt_img.write_bytes(b"NOT_A_VALID_PNG_FILE_DATA")

    def tearDown(self):
        self.temp_dir.cleanup()

    @patch("tierlist_extractor.gemini_vision.extract_from_tile")
    def test_batch_extraction_success_and_merge(self, mock_tile_extract):
        """Verify sequential processing of multiple images and merging."""
        # Mock extract_from_tile to return different movies for each tile
        mock_tile_extract.side_effect = [
            [
                ExtractedTier(
                    tier_name="S",
                    movies=[ExtractedMovie(title="The Dark Knight", year="2008", confidence="high")],
                )
            ],
            [
                ExtractedTier(
                    tier_name="S",
                    movies=[ExtractedMovie(title="Dark Knight", year="2008", confidence="medium")],
                ),
                ExtractedTier(
                    tier_name="A",
                    movies=[ExtractedMovie(title="Interstellar", year="2014", confidence="high")],
                ),
            ],
        ]

        images = [self.img1_path, self.img2_path]
        started_images = []

        def on_start(curr, total, name):
            started_images.append(name)

        indiv, merged = batch_extract_images(
            image_sources=images,
            api_key="test_key",
            merge_all=True,
            merged_name="Combined 2026",
            on_image_start=on_start,
        )

        self.assertEqual(len(indiv), 2)
        self.assertEqual(len(started_images), 2)
        self.assertIsNotNone(merged)
        self.assertEqual(merged.tierlist_name, "Combined 2026")

        # Due to deduplication, "The Dark Knight" and "Dark Knight" collapse into 1 movie in tier S
        s_tier = [t for t in merged.tiers if t.tier_name == "S"][0]
        self.assertEqual(len(s_tier.movies), 1)
        self.assertEqual(s_tier.movies[0].confidence, "high")

    @patch("tierlist_extractor.gemini_vision.extract_from_tile")
    def test_batch_resilience_to_partial_failures(self, mock_tile_extract):
        """Verify that a corrupted image in the batch does not abort other images."""
        mock_tile_extract.return_value = [
            ExtractedTier(
                tier_name="S",
                movies=[ExtractedMovie(title="Parasite", year="2019", confidence="high")],
            )
        ]

        # Queue: Good image 1, corrupt image, Good image 2
        images = [self.img1_path, self.corrupt_img, self.img2_path]

        indiv, merged = batch_extract_images(
            image_sources=images,
            api_key="test_key",
            merge_all=True,
        )

        self.assertEqual(len(indiv), 3)

        # Image 1 succeeded
        self.assertEqual(indiv[0].total_movies(), 1)
        self.assertEqual(len(indiv[0].errors), 0)

        # Image 2 (corrupted) failed and logged errors without throwing
        self.assertEqual(indiv[1].total_movies(), 0)
        self.assertGreater(len(indiv[1].errors), 0)

        # Image 3 succeeded despite image 2 failing
        self.assertEqual(indiv[2].total_movies(), 1)

        # Merged result contains the movies from image 1 and 3
        self.assertIsNotNone(merged)
        self.assertGreater(merged.total_movies(), 0)

    def test_comparison_report_markdown_and_txt(self):
        """Verify multi-tierlist comparison report formatting, agreements, and disagreements."""
        list_a = TierListRecord(
            id=1,
            name="Alice Rankings",
            tiers=[
                ExtractedTier(
                    tier_name="S",
                    movies=[
                        ExtractedMovie(title="Inception", year="2010"),
                        ExtractedMovie(title="Alien", year="1979"),
                    ],
                ),
                ExtractedTier(
                    tier_name="B",
                    movies=[ExtractedMovie(title="The Room", year="2003")],
                ),
            ],
        )

        list_b = TierListRecord(
            id=2,
            name="Bob Rankings",
            tiers=[
                ExtractedTier(
                    tier_name="S",
                    movies=[ExtractedMovie(title="Inception", year="2010")],  # Agreement
                ),
                ExtractedTier(
                    tier_name="C",
                    movies=[ExtractedMovie(title="Alien", year="1979")],  # Disagreement S vs C
                ),
                ExtractedTier(
                    tier_name="F",
                    movies=[ExtractedMovie(title="The Room", year="2003")],  # Disagreement B vs F
                ),
            ],
        )

        # Test Markdown Report
        md_file = self.temp_path / "comparison.md"
        export_comparison_report([list_a, list_b], md_file, format="md")
        self.assertTrue(md_file.exists())
        md_content = md_file.read_text(encoding="utf-8")

        self.assertIn("# Multi-List Movie Rank Comparison Report", md_content)
        self.assertIn("| Movie Title | Year | List: Alice Rankings | List: Bob Rankings | Disagreement? |", md_content)
        self.assertIn("✓ Same", md_content)  # For Inception (both S)
        self.assertIn("⚠️ Diff", md_content)  # For Alien and The Room

        # Test Plain Text Report
        txt_file = self.temp_path / "comparison.txt"
        export_comparison_report([list_a, list_b], txt_file, format="txt")
        self.assertTrue(txt_file.exists())
        txt_content = txt_file.read_text(encoding="utf-8")

        self.assertIn("MULTI-LIST MOVIE RANK COMPARISON REPORT", txt_content)
        self.assertIn("Alice Rankings: [S] | Bob Rankings: [S]", txt_content)
        self.assertIn("[RANK DISAGREEMENT]", txt_content)


if __name__ == "__main__":
    unittest.main()
