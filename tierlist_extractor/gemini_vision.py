"""Multimodal Gemini Vision REST client for structured movie tier list extraction."""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from .image_slicer import slice_image
from .merger import merge_tiers
from .models import ExtractedMovie, ExtractedTier, ExtractionResult, Tile

logger = logging.getLogger("tierlist_extractor.vision")

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.8-flash"

SYSTEM_PROMPT = """You are an expert movie poster identifier and tier list visual analyzer.
Analyze this tier list image slice carefully:
1. Scan the rank rows from top to bottom, and within each row from left to right.
2. The leftmost column contains the tier rank badge (e.g. 'S', 'A', 'B', 'C', 'D', 'Masterpiece', 'Great', etc.). Identify the tier rank for each row.
3. Identify each movie poster in that row accurately by title and release year.
4. If a poster is iconic or well-known, identify it even if the text on the poster is small, blurred, or cropped.
5. Set confidence to:
   - 'high': clearly recognized title/poster.
   - 'medium': probable title based on visual cues or partial title.
   - 'low': uncertain, obscured, or guessed poster.
6. Return only valid JSON conforming strictly to the requested schema.
"""

TIERLIST_RESPONSE_SCHEMA = {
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
                                "confidence": {
                                    "type": "STRING",
                                    "enum": ["high", "medium", "low"],
                                },
                                "notes": {"type": "STRING"},
                            },
                            "required": ["title", "confidence"],
                        },
                    },
                },
                "required": ["tier_name", "movies"],
            },
        }
    },
    "required": ["tiers"],
}


class VisionError(Exception):
    """Clean error class that guarantees no API key is leaked."""
    pass


def _sanitize_error_message(msg: str, api_key: str) -> str:
    """Strip any accidental leakage of the API key from error strings."""
    if api_key and api_key in msg:
        msg = msg.replace(api_key, "[REDACTED_API_KEY]")
    # Also remove common URL query params pattern if present
    msg = re.sub(r"key=[A-Za-z0-9_-]+", "key=[REDACTED]", msg)
    return msg


def _make_api_request(
    url: str,
    payload: Optional[Dict[str, Any]],
    api_key: str,
    method: str = "POST",
    timeout: int = 120,
    max_retries: int = 3,
) -> Dict[str, Any]:
    """Execute authenticated HTTP request with retry logic and error sanitization."""
    if not api_key:
        raise VisionError("Gemini API key is not configured. Please set GEMINI_API_KEY or configure in Settings.")

    headers = {
        "x-goog-api-key": api_key,
        "User-Agent": "TierListExtractor/1.0",
    }
    body_bytes = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        body_bytes = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)

    attempt = 0
    backoff = 1.5

    while attempt <= max_retries:
        attempt += 1
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp_bytes = resp.read()
                return json.loads(resp_bytes.decode("utf-8"))
        except urllib.error.HTTPError as http_err:
            status = http_err.code
            err_body = ""
            try:
                err_body = http_err.read().decode("utf-8", errors="ignore")
            except Exception:
                pass

            sanitized_body = _sanitize_error_message(err_body, api_key)

            if status in (429, 500, 502, 503, 504):
                if attempt <= max_retries:
                    # Check Retry-After header
                    retry_after = http_err.headers.get("Retry-After")
                    sleep_time = backoff
                    if retry_after:
                        try:
                            sleep_time = float(retry_after)
                        except ValueError:
                            pass
                    time.sleep(sleep_time)
                    backoff *= 2
                    continue
                else:
                    raise VisionError(
                        f"Gemini API rate limit or server error (HTTP {status}) after {max_retries} retries: {sanitized_body}"
                    )
            elif status in (400, 401, 403):
                raise VisionError(f"Gemini API authentication or request error (HTTP {status}): {sanitized_body}")
            else:
                raise VisionError(f"Gemini API returned HTTP {status}: {sanitized_body}")

        except urllib.error.URLError as url_err:
            sanitized = _sanitize_error_message(str(url_err.reason), api_key)
            if attempt <= max_retries:
                time.sleep(backoff)
                backoff *= 2
                continue
            raise VisionError(f"Network error connecting to Gemini API: {sanitized}")
        except Exception as exc:
            sanitized = _sanitize_error_message(str(exc), api_key)
            raise VisionError(f"Unexpected vision request error: {sanitized}")

    raise VisionError(f"Request failed after {max_retries} retries")


def list_available_models(api_key: str) -> List[str]:
    """Fetch list of available Gemini models that support generateContent."""
    url = f"{GEMINI_API_BASE}/models"
    data = _make_api_request(url, payload=None, api_key=api_key, method="GET")

    models: List[str] = []
    for m in data.get("models", []):
        methods = m.get("supportedGenerationMethods", [])
        if "generateContent" in methods:
            name = m.get("name", "")
            if name.startswith("models/"):
                name = name[len("models/") :]
            models.append(name)

    # Put gemini-3.8-flash, gemini-2.5-flash, gemini-1.5-flash near the top if present
    preferred = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
    sorted_models: List[str] = []
    for p in preferred:
        if p in models:
            sorted_models.append(p)
    for m in sorted(models):
        if m not in sorted_models:
            sorted_models.append(m)

    return sorted_models if sorted_models else [DEFAULT_MODEL]


def extract_from_tile(
    tile: Tile,
    api_key: str,
    model: str = DEFAULT_MODEL,
    timeout: int = 120,
) -> List[ExtractedTier]:
    """Send a single PNG tile to Gemini generateContent with structured JSON schema."""
    url = f"{GEMINI_API_BASE}/models/{model}:generateContent"

    b64_image = base64.b64encode(tile.data).decode("ascii")

    prompt_text = SYSTEM_PROMPT
    if tile.tier_hint:
        prompt_text += f"\nNote: The primary tier rank in this slice appears to be '{tile.tier_hint}'."
    if tile.badge_attached:
        prompt_text += "\nNote: The leftmost badge from the rank row has been attached to the left of this tile for rank context."

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt_text},
                    {
                        "inlineData": {
                            "mimeType": "image/png",
                            "data": b64_image,
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": TIERLIST_RESPONSE_SCHEMA,
            "temperature": 0.1,
        },
    }

    resp = _make_api_request(url, payload=payload, api_key=api_key, method="POST", timeout=timeout)

    # Parse candidate text
    candidates = resp.get("candidates", [])
    if not candidates:
        return []

    content = candidates[0].get("content", {})
    parts = content.get("parts", [])
    if not parts:
        return []

    raw_text = parts[0].get("text", "")
    if not raw_text.strip():
        return []

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        # Fallback: extract json between fences if present
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw_text)
        if match:
            parsed = json.loads(match.group(1))
        else:
            raise VisionError(f"Failed to parse structured JSON response from Gemini Vision")

    tiers: List[ExtractedTier] = []
    for t_data in parsed.get("tiers", []):
        tier_obj = ExtractedTier.from_dict(t_data)
        if tier_obj.movies:
            tiers.append(tier_obj)

    return tiers


def extract_from_image(
    image_source: Any,
    api_key: str,
    model: str = DEFAULT_MODEL,
    tierlist_name: str = "",
    mode: str = "auto",
    strip_height: int = 900,
    overlap_pct: int = 15,
    on_progress: Optional[Callable[[int, int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> ExtractionResult:
    """Slice an image, extract movie rankings with Gemini multimodal vision, and merge across tiles."""
    result = ExtractionResult(
        tierlist_name=tierlist_name,
        source_image=str(image_source) if isinstance(image_source, (str, bytes)) else "image",
    )

    # 1. Slice image
    tiles = slice_image(image_source, mode=mode, strip_height=strip_height, overlap_pct=overlap_pct)
    result.total_tiles = len(tiles)

    if not tiles:
        result.errors.append("No tiles could be generated from the source image.")
        return result

    raw_tiers: List[ExtractedTier] = []
    extracted_movies_count = 0

    # 2. Extract each tile
    for i, tile in enumerate(tiles, start=1):
        if cancel_event and cancel_event.is_set():
            result.errors.append("Extraction was cancelled by user.")
            break

        try:
            tile_tiers = extract_from_tile(tile, api_key=api_key, model=model)
            raw_tiers.extend(tile_tiers)
            for t in tile_tiers:
                extracted_movies_count += len(t.movies)
        except Exception as exc:
            err_msg = _sanitize_error_message(str(exc), api_key)
            result.errors.append(f"Tile {i}/{len(tiles)} failed: {err_msg}")

        result.processed_tiles = i
        if on_progress:
            on_progress(i, len(tiles), extracted_movies_count)

    # 3. Cross-tile merger and deduplication
    result.tiers = merge_tiers(raw_tiers)
    return result


def batch_extract_images(
    image_sources: List[Any],
    api_key: str,
    model: str = DEFAULT_MODEL,
    mode: str = "auto",
    strip_height: int = 900,
    overlap_pct: int = 15,
    merge_all: bool = False,
    merged_name: str = "Merged Tier List",
    on_image_start: Optional[Callable[[int, int, str], None]] = None,
    on_tile_progress: Optional[Callable[[int, int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[List[ExtractionResult], Optional[ExtractionResult]]:
    """Batch extract multiple tier list images sequentially with partial failure resilience.

    Returns a tuple of (individual_results, merged_result_if_merge_all).
    If one image encounters an error or fails, the batch continues processing
    the remaining images and records the error in the result.
    """
    individual_results: List[ExtractionResult] = []
    total = len(image_sources)

    for idx, src in enumerate(image_sources, start=1):
        if cancel_event and cancel_event.is_set():
            break

        src_str = str(getattr(src, "name", src))
        if on_image_start:
            on_image_start(idx, total, src_str)

        try:
            res = extract_from_image(
                image_source=src,
                api_key=api_key,
                model=model,
                tierlist_name=getattr(src, "stem", f"TierList_{idx}"),
                mode=mode,
                strip_height=strip_height,
                overlap_pct=overlap_pct,
                on_progress=on_tile_progress,
                cancel_event=cancel_event,
            )
            individual_results.append(res)
        except Exception as exc:
            err_sanitized = _sanitize_error_message(str(exc), api_key)
            logger.warning(f"Failed processing image {src_str}: {err_sanitized}")
            failed_res = ExtractionResult(
                tierlist_name=getattr(src, "stem", f"TierList_{idx}"),
                source_image=src_str,
                errors=[f"Failed image extraction: {err_sanitized}"],
            )
            individual_results.append(failed_res)

    merged_res: Optional[ExtractionResult] = None
    if merge_all and individual_results:
        all_tiers = [t for r in individual_results for t in r.tiers]
        merged_tiers = merge_tiers(all_tiers)
        merged_res = ExtractionResult(
            tierlist_name=merged_name,
            source_image="; ".join(r.source_image for r in individual_results),
            tiers=merged_tiers,
            total_tiles=sum(r.total_tiles for r in individual_results),
            processed_tiles=sum(r.processed_tiles for r in individual_results),
            errors=[err for r in individual_results for err in r.errors],
        )

    return individual_results, merged_res
