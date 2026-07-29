from __future__ import annotations

import binascii
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from osd_png_font import (
    DisplayFontInfo,
    FontLoadError,
    NUM_CHARS,
    OsdGlyphCache,
    copy_rgba_to_premultiplied_bgra,
    get_font_path_with_extension,
    load_font_from_file,
    premultiply,
    try_infer_font_size,
    try_open_font_file,
)


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)
    )


def _make_png(
    width: int,
    height: int,
    rows: list[bytes],
    *,
    color_type: int = 6,
    bit_depth: int = 8,
    palette: bytes | None = None,
    transparency: bytes | None = None,
    filter_type: int = 0,
) -> bytes:
    raw = b"".join(bytes([filter_type]) + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", _chunk(b"IHDR", ihdr)]
    if palette is not None:
        parts.append(_chunk(b"PLTE", palette))
    if transparency is not None:
        parts.append(_chunk(b"tRNS", transparency))
    parts.extend((_chunk(b"IDAT", zlib.compress(raw)), _chunk(b"IEND", b"")))
    return b"".join(parts)


class FontInferenceTests(unittest.TestCase):
    def test_filename_rules_take_precedence(self) -> None:
        self.assertEqual(try_infer_font_size("font_24", 48, 9216), (24, 36))
        self.assertEqual(try_infer_font_size("font_36", 72, 13824), (36, 54))
        self.assertEqual(try_infer_font_size("font_540p", 18, 6912), (18, 27))
        self.assertEqual(try_infer_font_size("font_720p", 24, 9216), (24, 36))
        self.assertEqual(try_infer_font_size("font_1080p", 36, 13824), (36, 54))
        self.assertEqual(try_infer_font_size("font_1440p", 48, 18432), (48, 72))
        self.assertEqual(try_infer_font_size("font_2160p", 72, 27648), (72, 108))

    def test_fallback_uses_256_rows_and_hd_width(self) -> None:
        self.assertEqual(try_infer_font_size("plain", 48, 512), (24, 2))
        self.assertEqual(try_infer_font_size("plain", 25, 512), (25, 2))
        self.assertIsNone(try_infer_font_size("plain", 25, 513))

    def test_invalid_named_dimensions_fail(self) -> None:
        self.assertIsNone(try_infer_font_size("font_24", 25, 512))
        self.assertIsNone(try_infer_font_size("font_24", 24, 9217))


class PixelConverterTests(unittest.TestCase):
    def test_rgba_is_converted_to_premultiplied_bgra(self) -> None:
        source = bytes((100, 50, 200, 128, 1, 2, 3, 0))
        destination = bytearray(b"\xff" * 12)
        copy_rgba_to_premultiplied_bgra(source, 0, 2, 1, 8, destination, 12)
        self.assertEqual(
            destination,
            bytes((premultiply(200, 128), premultiply(50, 128), premultiply(100, 128), 128, 0, 0, 0, 0, 0, 0, 0, 0)),
        )

    def test_invalid_buffer_sizes_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            copy_rgba_to_premultiplied_bgra(b"\x00" * 3, 0, 1, 1, 4, bytearray(4), 4)
        with self.assertRaises(ValueError):
            copy_rgba_to_premultiplied_bgra(b"\x00" * 4, 0, 1, 1, 4, bytearray(3), 4)


class FontLoadingTests(unittest.TestCase):
    def _write_font_png(self, path: Path, width: int = 4, height: int = 256) -> None:
        rows = []
        for char_index in range(NUM_CHARS):
            rows.append(bytes((255, 0, 0, 255)) * 2 + bytes((0, 255, 0, 255)) * 2)
        path.write_bytes(_make_png(width, height, rows))

    def test_single_page_is_split_into_256_glyphs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "font.png"
            rows = [bytes((char_index, 0, 0, 255)) for char_index in range(NUM_CHARS)]
            path.write_bytes(_make_png(1, NUM_CHARS, rows))
            info = DisplayFontInfo(1, 1)
            self.assertTrue(try_open_font_file(path, info))
            self.assertEqual(info.fonts[0][:4], bytes((0, 0, 0, 255)))
            self.assertEqual(info.fonts[0][-4:], bytes((255, 0, 0, 255)))
            self.assertIsNone(info.fonts[1])

    def test_pages_are_numbered_left_to_right(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "font.png"
            self._write_font_png(path)
            info = DisplayFontInfo(2, 1)
            self.assertTrue(try_open_font_file(path, info))
            self.assertEqual(info.fonts[0][:4], bytes((255, 0, 0, 255)))
            self.assertEqual(info.fonts[1][:4], bytes((0, 255, 0, 255)))

    def test_two_dimensional_pages_are_numbered_row_major(self) -> None:
        colors = (
            bytes((255, 0, 0, 255)),
            bytes((0, 255, 0, 255)),
            bytes((0, 0, 255, 255)),
            bytes((255, 255, 0, 255)),
        )
        rows = []
        for page_row in range(2):
            for _char_index in range(NUM_CHARS):
                rows.append(colors[page_row * 2] + colors[page_row * 2 + 1])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "font.png"
            path.write_bytes(_make_png(2, NUM_CHARS * 2, rows))
            info = DisplayFontInfo(1, 1)
            self.assertTrue(try_open_font_file(path, info))
            self.assertEqual([page[:4] for page in info.fonts[:4]], list(colors))

    def test_more_than_sixteen_pages_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "font.png"
            row = bytes((1, 2, 3, 255)) * 17
            path.write_bytes(_make_png(17, NUM_CHARS, [row] * NUM_CHARS))
            info = DisplayFontInfo(1, 1)
            self.assertFalse(try_open_font_file(path, info))
            self.assertTrue(all(page is None for page in info.fonts))
    def test_invalid_png_clears_partially_loaded_font(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "font.png"
            path.write_bytes(b"not a png")
            info = DisplayFontInfo(1, 1, [b"old"] + [None] * 15)
            self.assertFalse(try_open_font_file(path, info))
            self.assertTrue(all(page is None for page in info.fonts))

    def test_load_from_empty_path_returns_false(self) -> None:
        info = DisplayFontInfo(1, 1)
        self.assertFalse(load_font_from_file(info, "  "))

    def test_indexed_png_palette_and_transparency_are_decoded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "font.png"
            rows = [bytes((0,)) for _ in range(NUM_CHARS)]
            palette = bytes((10, 20, 30, 40, 50, 60))
            path.write_bytes(_make_png(1, NUM_CHARS, rows, color_type=3, bit_depth=8, palette=palette, transparency=bytes((0, 128))))
            info = DisplayFontInfo(1, 1)
            self.assertTrue(try_open_font_file(path, info))
            self.assertEqual(info.fonts[0][:4], bytes((10, 20, 30, 0)))


class GlyphCacheTests(unittest.TestCase):
    def test_glyphs_are_cached_and_converted_on_demand(self) -> None:
        page = bytearray(4)
        page[:] = bytes((100, 50, 200, 128))
        info = DisplayFontInfo(1, 1, [bytes(page)] + [None] * 15)
        cache = OsdGlyphCache(info)
        first = cache.get_glyph(0, 0)
        second = cache.get_glyph(0, 0)
        self.assertIs(first, second)
        self.assertEqual(first.pixels, bytes((premultiply(200, 128), premultiply(50, 128), premultiply(100, 128), 128)))
        self.assertIsNone(cache.get_glyph(1, 0))
        self.assertIsNone(cache.get_glyph(0, 256))
        cache.dispose()
        with self.assertRaises(RuntimeError):
            cache.get_glyph(0, 0)


class PathHelperTests(unittest.TestCase):
    def test_font_path_matches_csharp_naming(self) -> None:
        self.assertEqual(get_font_path_with_extension("/font", ".png", True, "btfl"), "/font_btfl_hd.png")
        self.assertEqual(get_font_path_with_extension("/font", ".png", False, ""), "/font.png")


if __name__ == "__main__":
    unittest.main()