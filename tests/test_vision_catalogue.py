"""Offline unit tests for Gemini Vision client, SQLite Catalogue, and Exporters."""

import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

from tierlist_extractor.__main__ import main
from tierlist_extractor.catalogue import (
    add_movie,
    delete_movie,
    delete_tierlist,
    get_stats,
    get_tierlist,
    get_tierlist_by_name,
    init_db,
    list_tierlists,
    move_movie_tier,
    save_tierlist,
    search_movies,
    update_movie,
)
from tierlist_extractor.exporters import (
    export_comparison_report,
    export_csv,
    export_json,
    export_md,
    export_txt,
)
from tierlist_extractor.gemini_vision import (
    DEFAULT_MODEL,
    VisionError,
    _sanitize_error_message,
    extract_from_tile,
    list_available_models,
)
from tierlist_extractor.models import ExtractedMovie, ExtractedTier, ExtractionResult, Tile, TierListRecord
from tierlist_extractor.settings import Settings, redact_api_key


class TestGeminiVisionMocked(unittest.TestCase):
    def setUp(self):
        self.secret_key = "AIzaSySecretTestKey123456789"
        self.tile = Tile(
            index=0,
            row_index=0,
            col_index=0,
            x=0,
            y=0,
            width=200,
            height=100,
            data=b"\x89PNG\r\n\x1a\n" + b"\x00" * 50,
        )

    def test_key_redaction(self):
        masked = redact_api_key(self.secret_key)
        self.assertNotIn(self.secret_key, masked)
        self.assertTrue(masked.startswith("AIza..."))
        self.assertTrue(masked.endswith("6789"))

        # Sanitize error message
        leak_msg = f"Forbidden: key={self.secret_key} was rejected for url https://..."
        sanitized = _sanitize_error_message(leak_msg, self.secret_key)
        self.assertNotIn(self.secret_key, sanitized)

    @patch("urllib.request.urlopen")
    def test_extract_from_tile_request_format(self, mock_urlopen):
        """Verify headers contain x-goog-api-key, key is not in URL, and payload has inlineData."""
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps({
                                    "tiers": [
                                        {
                                            "tier_name": "S",
                                            "tier_order": 1,
                                            "movies": [
                                                {"title": "Pulp Fiction", "year": "1994", "confidence": "high"},
                                                {"title": "Fight Club", "year": "1999", "confidence": "medium"},
                                            ],
                                        }
                                    ]
                                })
                            }
                        ]
                    }
                }
            ]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        tiers = extract_from_tile(self.tile, api_key=self.secret_key, model=DEFAULT_MODEL)

        self.assertEqual(len(tiers), 1)
        self.assertEqual(tiers[0].tier_name, "S")
        self.assertEqual(len(tiers[0].movies), 2)
        self.assertEqual(tiers[0].movies[0].title, "Pulp Fiction")

        # Inspect request
        call_args = mock_urlopen.call_args[0]
        req: urllib.request.Request = call_args[0]

        # 1. API key in header
        self.assertEqual(req.headers.get("X-goog-api-key"), self.secret_key)

        # 2. Key NOT in URL
        self.assertNotIn(self.secret_key, req.full_url)
        self.assertNotIn("key=", req.full_url)

        # 3. Payload has inlineData base64 image
        body = json.loads(req.data.decode("utf-8"))
        parts = body["contents"][0]["parts"]
        inline_part = [p for p in parts if "inlineData" in p][0]
        self.assertEqual(inline_part["inlineData"]["mimeType"], "image/png")
        self.assertTrue(len(inline_part["inlineData"]["data"]) > 0)

    @patch("time.sleep", return_value=None)
    @patch("urllib.request.urlopen")
    def test_retry_on_429_rate_limit(self, mock_urlopen, mock_sleep):
        """Verify 429 triggers retry and succeeds on subsequent try."""
        http_429 = urllib.error.HTTPError(
            url="https://generativelanguage.googleapis.com",
            code=429,
            msg="Too Many Requests",
            hdrs={"Retry-After": "1"},
            fp=io.BytesIO(b'{"error": "rate limit exceeded"}'),
        )

        mock_ok = MagicMock()
        mock_ok.read.return_value = json.dumps({
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": json.dumps({"tiers": [{"tier_name": "A", "movies": [{"title": "Alien", "confidence": "high"}]}]})}
                        ]
                    }
                }
            ]
        }).encode("utf-8")

        # First call fails with 429, second succeeds
        mock_urlopen.side_effect = [http_429, MagicMock(__enter__=MagicMock(return_value=mock_ok))]

        tiers = extract_from_tile(self.tile, api_key=self.secret_key)
        self.assertEqual(len(tiers), 1)
        self.assertEqual(tiers[0].movies[0].title, "Alien")
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch("urllib.request.urlopen")
    def test_key_safe_error_on_403(self, mock_urlopen):
        """Verify 403 raises VisionError without leaking secret API key."""
        http_403 = urllib.error.HTTPError(
            url="https://generativelanguage.googleapis.com",
            code=403,
            msg="Forbidden",
            hdrs={},
            fp=io.BytesIO(f'{{"error": "API key {self.secret_key} expired"}}'.encode("utf-8")),
        )
        mock_urlopen.side_effect = http_403

        with self.assertRaises(VisionError) as ctx:
            extract_from_tile(self.tile, api_key=self.secret_key)

        err_str = str(ctx.exception)
        self.assertNotIn(self.secret_key, err_str)
        self.assertIn("403", err_str)

    @patch("urllib.request.urlopen")
    def test_list_available_models(self, mock_urlopen):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({
            "models": [
                {"name": "models/gemini-1.5-pro", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            ]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        models = list_available_models(api_key=self.secret_key)
        self.assertIn("gemini-3.8-flash", models)
        self.assertIn("gemini-1.5-pro", models)
        self.assertNotIn("text-embedding-004", models)


class TestSQLiteCatalogue(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_catalogue.db"
        init_db(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_save_and_retrieve_tierlist(self):
        tiers = [
            ExtractedTier(
                tier_name="S",
                tier_order=1,
                movies=[
                    ExtractedMovie(title="Inception", year="2010", confidence="high"),
                    ExtractedMovie(title="Interstellar", year="2014", confidence="medium", notes="Nolan epic"),
                ],
            ),
            ExtractedTier(
                tier_name="A",
                tier_order=2,
                movies=[
                    ExtractedMovie(title="Memento", year="2000", confidence="low"),
                ],
            ),
        ]

        tl_id = save_tierlist("Sci-Fi Ranking", tiers, source_image="test.png", notes="Test list", db_path=self.db_path)
        self.assertGreater(tl_id, 0)

        record = get_tierlist(tl_id, db_path=self.db_path)
        self.assertIsNotNone(record)
        self.assertEqual(record.name, "Sci-Fi Ranking")
        self.assertEqual(record.total_movies(), 3)
        self.assertEqual(record.low_confidence_count(), 1)
        self.assertEqual(len(record.tiers), 2)
        self.assertEqual(record.tiers[0].movies[0].title, "Inception")

        # Test lookup by name
        rec_by_name = get_tierlist_by_name("Sci-Fi Ranking", db_path=self.db_path)
        self.assertIsNotNone(rec_by_name)
        self.assertEqual(rec_by_name.id, tl_id)

    def test_movie_crud_and_search(self):
        tiers = [
            ExtractedTier(
                tier_name="S",
                tier_order=1,
                movies=[
                    ExtractedMovie(title="The Matrix", year="1999", confidence="high"),
                ],
            ),
            ExtractedTier(
                tier_name="B",
                tier_order=2,
                movies=[],
            ),
        ]
        tl_id = save_tierlist("Action Classics", tiers, db_path=self.db_path)
        record = get_tierlist(tl_id, db_path=self.db_path)
        tier_s_id = record.tiers[0].id
        tier_b_id = record.tiers[1].id
        movie_matrix = record.tiers[0].movies[0]

        # Add a movie
        new_m_id = add_movie(tl_id, tier_s_id, "Speed", year="1994", confidence="medium", db_path=self.db_path)
        self.assertGreater(new_m_id, 0)

        # Update movie
        update_movie(movie_matrix.id, title="The Matrix (Remastered)", year="1999", confidence="high", verified=True, notes="Fixed", db_path=self.db_path)

        # Move movie to tier B
        move_movie_tier(new_m_id, tier_b_id, db_path=self.db_path)

        # Search movies by query
        search_res = search_movies("Matrix", db_path=self.db_path)
        self.assertEqual(len(search_res), 1)
        self.assertEqual(search_res[0]["title"], "The Matrix (Remastered)")
        self.assertEqual(search_res[0]["verified"], 1)

        # Filter by tier
        b_movies = search_movies(tier_id=tier_b_id, db_path=self.db_path)
        self.assertEqual(len(b_movies), 1)
        self.assertEqual(b_movies[0]["title"], "Speed")

        # Stats
        stats = get_stats(db_path=self.db_path)
        self.assertEqual(stats["total_tierlists"], 1)
        self.assertEqual(stats["total_movies"], 2)
        self.assertEqual(stats["total_verified"], 1)

        # Delete movie
        delete_movie(new_m_id, db_path=self.db_path)
        stats_after = get_stats(db_path=self.db_path)
        self.assertEqual(stats_after["total_movies"], 1)

        # Delete tierlist
        delete_tierlist(tl_id, db_path=self.db_path)
        self.assertEqual(len(list_tierlists(db_path=self.db_path)), 0)


class TestExporters(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

        self.sample_record = TierListRecord(
            id=1,
            name="Greatest Movies",
            source_image="movies.png",
            tiers=[
                ExtractedTier(
                    tier_name="S",
                    tier_order=1,
                    movies=[
                        ExtractedMovie(title="The Godfather", year="1972", confidence="high"),
                        ExtractedMovie(title="12 Angry Men", year="1957", confidence="low", notes="Needs check"),
                    ],
                ),
                ExtractedTier(
                    tier_name="A",
                    tier_order=2,
                    movies=[
                        ExtractedMovie(title="Casablanca", year="1942", confidence="high"),
                    ],
                ),
            ],
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_export_txt(self):
        out_file = self.temp_path / "export.txt"
        export_txt(self.sample_record, out_file)
        self.assertTrue(out_file.exists())
        content = out_file.read_text(encoding="utf-8")
        self.assertIn("TIER LIST: Greatest Movies", content)
        self.assertIn("[S] (2 movies)", content)
        self.assertIn("The Godfather (1972)", content)
        self.assertIn("12 Angry Men (1957) [?]", content)

    def test_export_md(self):
        out_file = self.temp_path / "export.md"
        export_md(self.sample_record, out_file)
        self.assertTrue(out_file.exists())
        content = out_file.read_text(encoding="utf-8")
        self.assertIn("# Greatest Movies", content)
        self.assertIn("| **S** | 2 |", content)
        self.assertIn("### Tier S (2)", content)
        self.assertIn("**The Godfather** (1972)", content)

    def test_export_csv(self):
        out_file = self.temp_path / "export.csv"
        export_csv(self.sample_record, out_file, with_bom=True)
        self.assertTrue(out_file.exists())
        content = out_file.read_text(encoding="utf-8-sig")
        self.assertIn("tierlist,rank_order,tier,position,title,year,confidence,verified,notes", content)
        self.assertIn("Greatest Movies,1,S,1,The Godfather,1972,high,no,", content)

    def test_export_json(self):
        out_file = self.temp_path / "export.json"
        export_json(self.sample_record, out_file)
        self.assertTrue(out_file.exists())
        with open(out_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["name"], "Greatest Movies")
        self.assertEqual(len(data["tiers"]), 2)
        self.assertEqual(data["tiers"][0]["movies"][0]["title"], "The Godfather")

    def test_multi_list_comparison_report(self):
        rec2 = TierListRecord(
            id=2,
            name="Critic Rankings",
            tiers=[
                ExtractedTier(
                    tier_name="S",
                    tier_order=1,
                    movies=[ExtractedMovie(title="Casablanca", year="1942")],
                ),
                ExtractedTier(
                    tier_name="B",  # Disagreement with rec1 where it was 'S'
                    tier_order=2,
                    movies=[ExtractedMovie(title="The Godfather", year="1972")],
                ),
            ],
        )

        md_file = self.temp_path / "compare.md"
        export_comparison_report([self.sample_record, rec2], md_file, format="md")
        self.assertTrue(md_file.exists())
        content = md_file.read_text(encoding="utf-8")
        self.assertIn("Multi-List Movie Rank Comparison Report", content)
        self.assertIn("Greatest Movies", content)
        self.assertIn("Critic Rankings", content)
        self.assertIn("⚠️ Diff", content)  # Godfather has rank difference S vs B


class TestCLISubcommands(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        self.db_path = self.temp_path / "cli_test.db"
        init_db(self.db_path)

        # Patch default db path for CLI tests
        self.patcher = patch("tierlist_extractor.catalogue.DEFAULT_DB_PATH", self.db_path)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temp_dir.cleanup()

    def test_cli_list_and_export(self):
        save_tierlist(
            "CLI List Test",
            [
                ExtractedTier(
                    tier_name="S",
                    movies=[ExtractedMovie(title="Citizen Kane", year="1941", confidence="high")],
                )
            ],
            db_path=self.db_path,
        )

        # Test list subcommand
        exit_code = main(["list", "--json"])
        self.assertEqual(exit_code, 0)

        # Test export subcommand
        out_txt = self.temp_path / "cli_out.txt"
        export_code = main(["export", "--tierlist", "CLI List Test", "--format", "txt", "--out", str(out_txt)])
        self.assertEqual(export_code, 0)
        self.assertTrue(out_txt.exists())
        self.assertIn("Citizen Kane", out_txt.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
