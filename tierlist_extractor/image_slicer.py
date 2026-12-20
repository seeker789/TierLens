"""Pure-Python standard library PNG decoder, cropper, and encoder with optional Pillow fast-path.

Includes auto tier-band detection, fixed horizontal strip slicing, and
wide-row sub-tiling with left-column badge prepending.
"""

from __future__ import annotations

import io
import os
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import List, Optional, Tuple, Union

from .models import Tile

# Check optional Pillow
try:
    from PIL import Image as PILImage  # type: ignore
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class ImageMatrix:
    """In-memory 8-bit RGBA image representation for pure stdlib manipulation."""

    def __init__(self, width: int, height: int, data: Optional[bytearray] = None):
        self.width = max(1, width)
        self.height = max(1, height)
        expected_len = self.width * self.height * 4
        if data is not None:
            if len(data) != expected_len:
                raise ValueError(f"Data length mismatch: expected {expected_len}, got {len(data)}")
            self.data = data
        else:
            self.data = bytearray(expected_len)

    @classmethod
    def create(cls, width: int, height: int, color: Tuple[int, int, int, int] = (255, 255, 255, 255)) -> ImageMatrix:
        """Create an image filled with a solid RGBA color."""
        img = cls(width, height)
        pixel = bytes(color)
        row = pixel * width
        img.data = bytearray(row * height)
        return img

    def get_pixel(self, x: int, y: int) -> Tuple[int, int, int, int]:
        if not (0 <= x < self.width and 0 <= y < self.height):
            return (0, 0, 0, 0)
        idx = (y * self.width + x) * 4
        return (self.data[idx], self.data[idx + 1], self.data[idx + 2], self.data[idx + 3])

    def set_pixel(self, x: int, y: int, color: Tuple[int, int, int, int]) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            idx = (y * self.width + x) * 4
            self.data[idx : idx + 4] = bytes(color)

    def crop(self, x: int, y: int, w: int, h: int) -> ImageMatrix:
        """Crop a sub-rectangle (clamped to bounds)."""
        x = max(0, min(x, self.width - 1))
        y = max(0, min(y, self.height - 1))
        w = max(1, min(w, self.width - x))
        h = max(1, min(h, self.height - y))

        cropped = ImageMatrix(w, h)
        src_stride = self.width * 4
        dst_stride = w * 4
        crop_bytes = w * 4

        for row in range(h):
            src_start = ((y + row) * self.width + x) * 4
            dst_start = row * dst_stride
            cropped.data[dst_start : dst_start + crop_bytes] = self.data[src_start : src_start + crop_bytes]

        return cropped

    def attach_left(self, badge: ImageMatrix) -> ImageMatrix:
        """Stitch a badge image to the left of this image."""
        if badge.height != self.height:
            # Resample / stretch badge to match height or pad
            badge = badge.rescale_height(self.height)
        new_w = badge.width + self.width
        new_h = self.height
        out = ImageMatrix(new_w, new_h)

        badge_stride = badge.width * 4
        tile_stride = self.width * 4
        out_stride = new_w * 4

        for row in range(new_h):
            b_src = row * badge_stride
            t_src = row * tile_stride
            o_dst = row * out_stride

            out.data[o_dst : o_dst + badge_stride] = badge.data[b_src : b_src + badge_stride]
            out.data[o_dst + badge_stride : o_dst + out_stride] = self.data[t_src : t_src + tile_stride]

        return out

    def rescale_height(self, target_height: int) -> ImageMatrix:
        """Nearest-neighbor rescale height while keeping width."""
        if target_height == self.height:
            return self
        out = ImageMatrix(self.width, target_height)
        stride = self.width * 4
        for y in range(target_height):
            orig_y = int(y * self.height / target_height)
            src_start = orig_y * stride
            dst_start = y * stride
            out.data[dst_start : dst_start + stride] = self.data[src_start : src_start + stride]
        return out

    def to_png(self) -> bytes:
        """Encode this ImageMatrix into valid PNG bytes."""
        # IHDR: width(4), height(4), bit_depth(1=8), color_type(1=6: RGBA), comp(0), filter(0), interlace(0)
        ihdr_data = struct.pack(">IIBBBBB", self.width, self.height, 8, 6, 0, 0, 0)
        ihdr_chunk = _make_png_chunk(b"IHDR", ihdr_data)

        # IDAT scanlines with filter byte 0 (None)
        stride = self.width * 4
        raw_scanlines = bytearray(self.height * (1 + stride))
        scanline_stride = 1 + stride

        for y in range(self.height):
            dest_offset = y * scanline_stride
            raw_scanlines[dest_offset] = 0  # Filter type: None
            src_offset = y * stride
            raw_scanlines[dest_offset + 1 : dest_offset + 1 + stride] = self.data[src_offset : src_offset + stride]

        compressed = zlib.compress(bytes(raw_scanlines), level=6)
        idat_chunk = _make_png_chunk(b"IDAT", compressed)
        iend_chunk = _make_png_chunk(b"IEND", b"")

        return PNG_MAGIC + ihdr_chunk + idat_chunk + iend_chunk

    @classmethod
    def from_png(cls, raw: bytes) -> ImageMatrix:
        """Decode PNG bytes into ImageMatrix using stdlib."""
        if not raw.startswith(PNG_MAGIC):
            raise ValueError("Not a valid PNG file signature")

        offset = 8
        width = height = bit_depth = color_type = 0
        palette: List[Tuple[int, int, int]] = []
        idat_parts: List[bytes] = []

        while offset < len(raw):
            if offset + 8 > len(raw):
                break
            length = struct.unpack(">I", raw[offset : offset + 4])[0]
            chunk_type = raw[offset + 4 : offset + 8]
            chunk_data = raw[offset + 8 : offset + 8 + length]
            offset += 12 + length

            if chunk_type == b"IHDR":
                width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                    ">IIBBBBB", chunk_data
                )
                if comp != 0 or filt != 0:
                    raise ValueError("Unsupported PNG compression or filter method")
                if interlace != 0:
                    # Non-interlaced is required for pure-python decoder simplicity
                    # If interlaced and PIL is available, fallback to PIL
                    pass
            elif chunk_type == b"PLTE":
                palette = [
                    (chunk_data[i], chunk_data[i + 1], chunk_data[i + 2])
                    for i in range(0, len(chunk_data), 3)
                ]
            elif chunk_type == b"IDAT":
                idat_parts.append(chunk_data)
            elif chunk_type == b"IEND":
                break

        if not idat_parts:
            raise ValueError("No IDAT chunk found in PNG")

        decompressed = zlib.decompress(b"".join(idat_parts))

        # Channels based on color_type
        if color_type == 6:  # RGBA
            bpp = 4
        elif color_type == 2:  # RGB
            bpp = 3
        elif color_type == 0:  # Grayscale
            bpp = 1
        elif color_type == 3:  # Indexed
            bpp = 1
        elif color_type == 4:  # Grayscale + Alpha
            bpp = 2
        else:
            raise ValueError(f"Unsupported PNG color type: {color_type}")

        # Unfilter scanlines
        row_len = width * bpp
        expected_scanline_len = 1 + row_len
        expected_total = height * expected_scanline_len

        if len(decompressed) < expected_total:
            # Handle possible partial / padded
            pass

        matrix = cls(width, height)
        prev_row = bytearray(row_len)
        decomp_offset = 0

        for y in range(height):
            if decomp_offset >= len(decompressed):
                break
            filter_type = decompressed[decomp_offset]
            decomp_offset += 1
            raw_row = bytearray(decompressed[decomp_offset : decomp_offset + row_len])
            decomp_offset += row_len

            curr_row = bytearray(row_len)

            if filter_type == 0:  # None
                curr_row[:] = raw_row
            elif filter_type == 1:  # Sub
                for x in range(row_len):
                    left = curr_row[x - bpp] if x >= bpp else 0
                    curr_row[x] = (raw_row[x] + left) & 0xFF
            elif filter_type == 2:  # Up
                for x in range(row_len):
                    up = prev_row[x]
                    curr_row[x] = (raw_row[x] + up) & 0xFF
            elif filter_type == 3:  # Average
                for x in range(row_len):
                    left = curr_row[x - bpp] if x >= bpp else 0
                    up = prev_row[x]
                    curr_row[x] = (raw_row[x] + ((left + up) // 2)) & 0xFF
            elif filter_type == 4:  # Paeth
                for x in range(row_len):
                    a = curr_row[x - bpp] if x >= bpp else 0
                    b = prev_row[x]
                    c = prev_row[x - bpp] if x >= bpp else 0
                    p = a + b - c
                    pa = abs(p - a)
                    pb = abs(p - b)
                    pc = abs(p - c)
                    if pa <= pb and pa <= pc:
                        pr = a
                    elif pb <= pc:
                        pr = b
                    else:
                        pr = c
                    curr_row[x] = (raw_row[x] + pr) & 0xFF
            else:
                curr_row[:] = raw_row

            prev_row = curr_row

            # Convert curr_row to RGBA in matrix.data
            dst_idx = y * width * 4
            if color_type == 6:  # RGBA
                matrix.data[dst_idx : dst_idx + row_len] = curr_row
            elif color_type == 2:  # RGB -> RGBA
                src_i = 0
                for _ in range(width):
                    matrix.data[dst_idx] = curr_row[src_i]
                    matrix.data[dst_idx + 1] = curr_row[src_i + 1]
                    matrix.data[dst_idx + 2] = curr_row[src_i + 2]
                    matrix.data[dst_idx + 3] = 255
                    dst_idx += 4
                    src_i += 3
            elif color_type == 3:  # Indexed -> RGBA
                for i in range(width):
                    color_idx = curr_row[i]
                    if color_idx < len(palette):
                        r, g, b = palette[color_idx]
                    else:
                        r, g, b = (0, 0, 0)
                    matrix.data[dst_idx] = r
                    matrix.data[dst_idx + 1] = g
                    matrix.data[dst_idx + 2] = b
                    matrix.data[dst_idx + 3] = 255
                    dst_idx += 4
            elif color_type == 0:  # Grayscale -> RGBA
                for i in range(width):
                    v = curr_row[i]
                    matrix.data[dst_idx] = v
                    matrix.data[dst_idx + 1] = v
                    matrix.data[dst_idx + 2] = v
                    matrix.data[dst_idx + 3] = 255
                    dst_idx += 4
            elif color_type == 4:  # Grayscale + Alpha -> RGBA
                src_i = 0
                for _ in range(width):
                    v = curr_row[src_i]
                    a = curr_row[src_i + 1]
                    matrix.data[dst_idx] = v
                    matrix.data[dst_idx + 1] = v
                    matrix.data[dst_idx + 2] = v
                    matrix.data[dst_idx + 3] = a
                    dst_idx += 4
                    src_i += 2

        return matrix


def _make_png_chunk(chunk_type: bytes, chunk_data: bytes) -> bytes:
    """Create a formatted PNG chunk with 4-byte length and CRC32."""
    length = struct.pack(">I", len(chunk_data))
    type_and_data = chunk_type + chunk_data
    crc = struct.pack(">I", zlib.crc32(type_and_data) & 0xFFFFFFFF)
    return length + type_and_data + crc


def _convert_with_windows_powershell(src_path: str) -> bytes:
    """Fallback: convert non-PNG image to PNG bytes using PowerShell System.Drawing."""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_png = tmp.name

    try:
        script = (
            f"[System.Reflection.Assembly]::LoadWithPartialName('System.Drawing') | Out-Null; "
            f"$img = [System.Drawing.Image]::FromFile('{src_path}'); "
            f"$img.Save('{tmp_png}', [System.Drawing.Imaging.ImageFormat]::Png); "
            f"$img.Dispose()"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise RuntimeError(f"PowerShell image conversion failed: {res.stderr.decode('utf-8', errors='ignore')}")
        with open(tmp_png, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(tmp_png):
            try:
                os.remove(tmp_png)
            except OSError:
                pass


def load_image_matrix(source: Union[str, Path, bytes]) -> ImageMatrix:
    """Load an image from file path or bytes into an ImageMatrix.

    Uses pure stdlib for PNGs. Uses Pillow if installed.
    Uses Windows PowerShell System.Drawing fallback for other formats if Pillow is missing.
    """
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            raise FileNotFoundError(f"Image not found: {source}")

        suffix = path.suffix.lower()

        # Try fast Pillow first if available
        if _HAS_PIL:
            with PILImage.open(path) as img:
                rgba = img.convert("RGBA")
                w, h = rgba.size
                return ImageMatrix(w, h, bytearray(rgba.tobytes()))

        # If PNG, pure stdlib handles it
        if suffix == ".png":
            with open(path, "rb") as f:
                return ImageMatrix.from_png(f.read())

        # For non-PNG and no Pillow: Windows PowerShell System.Drawing fallback
        png_bytes = _convert_with_windows_powershell(str(path.resolve()))
        return ImageMatrix.from_png(png_bytes)

    elif isinstance(source, bytes):
        if source.startswith(PNG_MAGIC):
            return ImageMatrix.from_png(source)
        elif _HAS_PIL:
            with PILImage.open(io.BytesIO(source)) as img:
                rgba = img.convert("RGBA")
                w, h = rgba.size
                return ImageMatrix(w, h, bytearray(rgba.tobytes()))
        else:
            # Write temp file and use Windows PowerShell
            with tempfile.NamedTemporaryFile(suffix=".tmp", delete=False) as tmp:
                tmp.write(source)
                tmp_path = tmp.name
            try:
                png_bytes = _convert_with_windows_powershell(tmp_path)
                return ImageMatrix.from_png(png_bytes)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass

    raise ValueError(f"Unsupported source type: {type(source)}")


def detect_tier_bands(img: ImageMatrix) -> List[Tuple[int, int]]:
    """Detect horizontal tier divider bands using row-color/dark-border heuristics.

    TierMaker lists typically have:
    - Left badge column (x=0 to ~150-250px) with distinct solid colors.
    - Dark/black horizontal divider lines between tiers spanning the width.
    - Or sharp horizontal edges separating distinct tier blocks.
    Returns a list of (start_y, end_y) ranges for each detected tier row.
    """
    if img.height < 50:
        return [(0, img.height)]

    # Sample rows to find horizontal divider lines (near black or very uniform dark line)
    # Divider lines in TierMaker are typically 2-10px thick with RGB < 45 across >80% of width
    stride = img.width * 4
    is_divider_row = [False] * img.height

    for y in range(img.height):
        row_offset = y * stride
        dark_count = 0
        samples = 0
        # Check every 4th pixel across the row
        for x in range(0, img.width, 4):
            idx = row_offset + x * 4
            r = img.data[idx]
            g = img.data[idx + 1]
            b = img.data[idx + 2]
            samples += 1
            if r < 40 and g < 40 and b < 40:
                dark_count += 1
        if samples > 0 and (dark_count / samples) >= 0.75:
            is_divider_row[y] = True

    # Group divider rows into divider intervals
    dividers: List[int] = []
    in_divider = False
    start_d = 0
    for y in range(img.height):
        if is_divider_row[y]:
            if not in_divider:
                in_divider = True
                start_d = y
        else:
            if in_divider:
                in_divider = False
                dividers.append((start_d + y) // 2)

    # Filter out dividers that are too close (min tier height e.g. 50px)
    valid_dividers = [0]
    for d in dividers:
        if d - valid_dividers[-1] >= 50 and (img.height - d) >= 50:
            valid_dividers.append(d)
    valid_dividers.append(img.height)

    if len(valid_dividers) < 3:
        # Fallback: couldn't find clear dividers, return single band
        return [(0, img.height)]

    bands: List[Tuple[int, int]] = []
    for i in range(len(valid_dividers) - 1):
        sy = valid_dividers[i]
        ey = valid_dividers[i + 1]
        bands.append((sy, ey))

    return bands


def detect_badge_width(img: ImageMatrix) -> int:
    """Detect the width of the left-hand tier label badge column (typically 120-250px)."""
    # Look for the vertical divider line between left badge and poster area in the range [80..300]
    max_search = min(320, img.width // 3)
    best_x = 180  # Default reasonable guess
    best_darkness = 0.0

    stride = img.width * 4
    for x in range(80, max_search, 2):
        dark_count = 0
        samples = 0
        for y in range(0, img.height, 5):
            idx = y * stride + x * 4
            r = img.data[idx]
            g = img.data[idx + 1]
            b = img.data[idx + 2]
            samples += 1
            if r < 40 and g < 40 and b < 40:
                dark_count += 1
        ratio = dark_count / max(1, samples)
        if ratio > best_darkness and ratio >= 0.5:
            best_darkness = ratio
            best_x = x

    return max(100, min(best_x, 300))


def slice_image(
    source: Union[str, Path, bytes, ImageMatrix],
    mode: str = "auto",
    strip_height: int = 900,
    overlap_pct: int = 15,
    max_tile_width: int = 1600,
) -> List[Tile]:
    """Slice an image into overlapping PNG tiles.

    Modes:
      - 'auto': detects tier bands; falls back to fixed if < 2 bands detected.
      - 'fixed': fixed vertical strips with overlap_pct.

    Wide-row sub-tiling:
      - If width > max_tile_width, sub-tiles horizontally with 10% overlap
        and attaches the left tier-label badge to subsequent sub-tiles.
    """
    if isinstance(source, ImageMatrix):
        img = source
    else:
        img = load_image_matrix(source)

    w, h = img.width, img.height
    tiles: List[Tile] = []

    # 1. Determine vertical bands
    vertical_bands: List[Tuple[int, int]] = []
    if mode == "auto":
        detected = detect_tier_bands(img)
        if len(detected) >= 2:
            vertical_bands = detected
        else:
            mode = "fixed"

    if mode == "fixed":
        overlap_px = int(strip_height * (overlap_pct / 100.0))
        step = max(50, strip_height - overlap_px)
        curr_y = 0
        while curr_y < h:
            end_y = min(h, curr_y + strip_height)
            vertical_bands.append((curr_y, end_y))
            if end_y >= h:
                break
            curr_y += step

    badge_w = detect_badge_width(img)
    tile_index = 0

    # 2. Sub-tile horizontally if needed
    for row_idx, (sy, ey) in enumerate(vertical_bands):
        band_h = ey - sy
        if band_h <= 0:
            continue

        if w <= max_tile_width:
            # Entire row fits in one tile
            cropped = img.crop(0, sy, w, band_h)
            tiles.append(
                Tile(
                    index=tile_index,
                    row_index=row_idx,
                    col_index=0,
                    x=0,
                    y=sy,
                    width=w,
                    height=band_h,
                    data=cropped.to_png(),
                    badge_attached=False,
                    metadata={"band_y": sy, "band_h": band_h},
                )
            )
            tile_index += 1
        else:
            # Horizontal sub-tiling
            sub_w = 1200
            h_overlap = int(sub_w * 0.10)  # 10% overlap
            step_x = max(100, sub_w - h_overlap)

            badge_img = img.crop(0, sy, badge_w, band_h)

            col_idx = 0
            curr_x = 0
            while curr_x < w:
                end_x = min(w, curr_x + sub_w)
                actual_w = end_x - curr_x
                cropped_sub = img.crop(curr_x, sy, actual_w, band_h)

                if col_idx == 0:
                    # Already includes the left badge
                    png_data = cropped_sub.to_png()
                    badge_attached = False
                    final_w = actual_w
                else:
                    # Attach the left badge so AI knows the rank row
                    stitched = cropped_sub.attach_left(badge_img)
                    png_data = stitched.to_png()
                    badge_attached = True
                    final_w = stitched.width

                tiles.append(
                    Tile(
                        index=tile_index,
                        row_index=row_idx,
                        col_index=col_idx,
                        x=curr_x,
                        y=sy,
                        width=final_w,
                        height=band_h,
                        data=png_data,
                        badge_attached=badge_attached,
                        metadata={"orig_x": curr_x, "orig_w": actual_w, "band_y": sy, "band_h": band_h},
                    )
                )
                tile_index += 1
                col_idx += 1

                if end_x >= w:
                    break
                curr_x += step_x

    return tiles
