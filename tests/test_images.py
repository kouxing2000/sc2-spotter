"""copilot/images.py: PNG read and written without an image library, scaled with transparency,
the images/ folder with its cache, and the StarCraft II icon read through Windows."""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import pytest

from copilot.images import Picture, exe_icon, fitted, map_file, race_file, read_png


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(
    width: int,
    height: int,
    color: int,
    rows: list[bytes],
    depth: int = 8,
    filters: list[int] | None = None,
    extra: bytes = b"",
    interlace: int = 0,
) -> bytes:
    """A PNG of these raw rows (each filtered with `filters[y]`, 0 when not given)."""
    step = max(1, {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color] * depth // 8)
    out, prior = b"", bytes(len(rows[0]))
    for y, row in enumerate(rows):
        kind = (filters or [0] * len(rows))[y]
        out += bytes([kind]) + filter_row(kind, row, prior, step)
        prior = row
    header = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, interlace)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + extra
        + chunk(b"IDAT", zlib.compress(out))
        + chunk(b"IEND", b"")
    )


def filter_row(kind: int, row: bytes, prior: bytes, step: int) -> bytes:
    out = bytearray()
    for i, value in enumerate(row):
        left = row[i - step] if i >= step else 0
        up = prior[i]
        corner = prior[i - step] if i >= step else 0
        if kind == 0:
            guess = 0
        elif kind == 1:
            guess = left
        elif kind == 2:
            guess = up
        elif kind == 3:
            guess = (left + up) >> 1
        else:
            p = left + up - corner
            pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
            guess = left if pa <= pb and pa <= pc else up if pb <= pc else corner
        out.append((value - guess) & 0xFF)
    return bytes(out)


RGB_ROWS = [bytes([10, 200, 30, 250, 5, 120]), bytes([255, 0, 128, 77, 66, 55])]


@pytest.mark.parametrize("kind", [0, 1, 2, 3, 4])
def test_each_filter_reads_back(kind: int) -> None:
    picture = read_png(png(2, 2, 2, RGB_ROWS, filters=[kind, kind]))
    assert picture.rgba == bytes(
        [10, 200, 30, 255, 250, 5, 120, 255, 255, 0, 128, 255, 77, 66, 55, 255]
    )


def test_color_types() -> None:
    rgba = read_png(png(1, 1, 6, [bytes([1, 2, 3, 4])]))
    assert rgba.rgba == bytes([1, 2, 3, 4])
    gray = read_png(png(2, 1, 0, [bytes([0, 200])]))
    assert gray.rgba == bytes([0, 0, 0, 255, 200, 200, 200, 255])
    gray_alpha = read_png(png(1, 1, 4, [bytes([90, 128])]))
    assert gray_alpha.rgba == bytes([90, 90, 90, 128])
    one_bit = read_png(png(3, 1, 0, [bytes([0b10100000])], depth=1))
    assert one_bit.rgba[0::4] == bytes([255, 0, 255])
    deep = read_png(png(1, 1, 2, [bytes([0x12, 0x34, 0xAB, 0xCD, 0xFF, 0x00])], depth=16))
    assert deep.rgba == bytes([0x12, 0xAB, 0xFF, 255])  # the high bytes


def test_palette_with_transparency() -> None:
    palette = chunk(b"PLTE", bytes([255, 0, 0, 0, 0, 255])) + chunk(b"tRNS", bytes([0]))
    # 4-bit indices 1, 0, 0: blue, then red twice; red (index 0) is transparent
    picture = read_png(png(3, 1, 3, [bytes([0b00010000, 0b00000000])], depth=4, extra=palette))
    assert picture.rgba == bytes([0, 0, 255, 255, 255, 0, 0, 0, 255, 0, 0, 0])


@pytest.mark.parametrize(
    "data",
    [
        b"not a png",
        png(1, 1, 2, [bytes(3)], interlace=1),
        png(1, 1, 3, [bytes(1)]),  # palette without PLTE
        png(1, 1, 2, [bytes(3)])[:40],  # cut short
    ],
)
def test_what_it_does_not_read(data: bytes) -> None:
    with pytest.raises((ValueError, zlib.error)):
        read_png(data)


def test_a_picture_round_trips_and_fits() -> None:
    picture = Picture(4, 2, bytes(range(32)))
    assert read_png(picture.png()) == picture
    assert picture.png().endswith(chunk(b"IEND", b""))  # Tk wants the end marker
    small = picture.fit(2)
    assert (small.width, small.height) == (2, 1)  # the shape kept
    assert picture.fit(4, 2) is picture
    assert picture.faded(0.5).rgba[3::4] == bytes(a // 2 for a in picture.rgba[3::4])


def test_shrinking_keeps_transparent_edges_bright() -> None:
    """A red logo on a transparent background: its edges stay red, not darkened by the
    (black) color of the transparent pixels around it."""
    red, clear = bytes([255, 0, 0, 255]), bytes([0, 0, 0, 0])
    big = Picture(8, 8, (red * 4 + clear * 4) * 8)
    small = big.fit(3)
    r, g, b, a = small.rgba[4:8]  # the middle column, half covered
    assert 0 < a < 255 and r == 255 and g == b == 0


# ---------------------------------------------------------------- the images/ folder


def test_fitted_reads_once_then_from_the_cache(tmp_path: Path) -> None:
    folder, cache = tmp_path / "images", tmp_path / "cache"
    path = race_file("zerg", folder)
    assert path == folder / "zerg.png" and map_file("Simple64", folder) == (
        folder / "maps" / "Simple64.png"
    )
    assert fitted(path, 10, cache=cache) is None  # no file: the drawn emblem stays
    folder.mkdir()
    path.write_bytes(Picture(40, 20, bytes([9, 8, 7, 255]) * 800).png())
    first = fitted(path, 10, cache=cache)
    assert first is not None and (first.width, first.height) == (10, 5)
    assert len(list(cache.iterdir())) == 1
    assert fitted(path, 10, cache=cache) == first
    path.write_bytes(b"broken")  # a file that cannot be read: skipped
    assert fitted(path, 10, cache=cache) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows icons")
def test_icons_through_windows(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("no icon", encoding="utf-8")
    assert exe_icon(tmp_path / "x.txt") is None and exe_icon(None) is None
    game = Path("C:/Program Files (x86)/StarCraft II/StarCraft II.exe")
    if not game.is_file():
        pytest.skip("StarCraft II is not installed here")
    icon = exe_icon(game, 64)
    assert icon is not None and (icon.width, icon.height) == (64, 64)
    alpha = icon.rgba[3::4]  # a shape on a transparent background (Windows scales this size
    assert alpha.count(0) > 0 and sum(a > 200 for a in alpha) > 100  # from 256: alpha <= 254)
