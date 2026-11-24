"""copilot/map_preview.py: the minimap TGA inside a .SC2Map, decoded to RGB for Tk (PPM), and the
start locations. Synthetic TGAs; the installed Simple64 when it is there (read only)."""

from __future__ import annotations

from pathlib import Path

import pytest

from copilot.map_preview import (
    Preview,
    decode_tga,
    players_text,
    read_preview,
    start_locations,
)

RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)


def tga(
    rows_top_down: list[list[tuple[int, int, int]]],
    bits: int = 24,
    top_left: bool = True,
    rle: bool = False,
) -> bytes:
    """A TGA of these pixels (stored BGR(A), bottom-up unless top_left)."""
    height, width = len(rows_top_down), len(rows_top_down[0])
    rows = rows_top_down if top_left else list(reversed(rows_top_down))
    size = bits // 8
    pixels = [bytes((b, g, r, 255)[:size]) for row in rows for (r, g, b) in row]
    if rle:  # one run of the first pixel twice, then the rest raw
        body = bytes([0x81]) + pixels[0] + bytes([len(pixels) - 3]) + b"".join(pixels[2:])
    else:
        body = b"".join(pixels)
    header = bytes([0, 0, 10 if rle else 2]) + bytes(9)
    header += width.to_bytes(2, "little") + height.to_bytes(2, "little")
    header += bytes([bits, 0x20 if top_left else 0x00])
    return header + body


IMAGE = [[RED, GREEN], [BLUE, WHITE]]
EXPECTED = bytes([*RED, *GREEN, *BLUE, *WHITE])


@pytest.mark.parametrize("bits", [24, 32])
@pytest.mark.parametrize("top_left", [True, False])
def test_true_color_tgas_decode_to_rgb_rows_from_the_top(bits: int, top_left: bool) -> None:
    assert decode_tga(tga(IMAGE, bits, top_left)) == (2, 2, EXPECTED)


def test_rle_tgas_decode_too() -> None:
    image = [[RED, RED], [BLUE, WHITE]]
    assert decode_tga(tga(image, 32, rle=True)) == (2, 2, bytes([*RED, *RED, *BLUE, *WHITE]))


@pytest.mark.parametrize(
    "data",
    [
        b"short",
        bytes([0, 1, 1]) + bytes(15),  # color-mapped
        tga(IMAGE)[:-3],  # cut short
        tga(IMAGE)[:16] + bytes([16, 0x20]) + bytes(8),  # 16-bit
    ],
)
def test_other_images_are_refused(data: bytes) -> None:
    with pytest.raises(ValueError):
        decode_tga(data)


def test_a_preview_fits_its_box_smoothly() -> None:
    small = Preview(2, 2, EXPECTED, 2)
    big = small.fit(8)
    assert (big.width, big.height, len(big.rgb)) == (8, 8, 8 * 8 * 3)
    assert big.rgb[:3] == bytes(RED) and big.rgb[-3:] == bytes(WHITE)  # corners kept
    middle = big.rgb[(4 * 8 + 4) * 3 : (4 * 8 + 4) * 3 + 3]
    assert all(0 < v < 255 for v in middle[:2])  # blended, not blocky
    assert big.ppm().startswith(b"P6 8 8 255\n") and small.fit(2) is small
    wide = Preview(4, 2, bytes(4 * 2 * 3), None).fit(8)
    assert (wide.width, wide.height) == (8, 4)  # the shape is kept


def test_start_locations_are_counted() -> None:
    objects = (
        b'<ObjectPoint Id="1" Position="28.5,60.5,0" Type="StartLoc" Name="Start Location 002"/>'
        b'<ObjectUnit Id="2" Position="66,71.5,0" UnitType="MineralField"/>'
        b'<ObjectPoint Id="3" Position="59.5,27.5,0" Scale="1,1,1" Type="StartLoc"/>'
    )
    assert start_locations(objects) == 2 and start_locations(b"") == 0
    assert players_text(2) == "2 start locations"
    assert "a 1v1 uses two" in players_text(4) and "test map" in players_text(0)
    assert "unknown" in players_text(None)


def test_a_file_that_is_not_a_map_has_no_preview(tmp_path: Path) -> None:
    (tmp_path / "x.SC2Map").write_bytes(b"not an MPQ archive")
    assert read_preview(tmp_path / "x.SC2Map") is None
    assert read_preview(tmp_path / "missing.SC2Map") is None


SIMPLE64 = Path("C:/Program Files (x86)/StarCraft II/Maps/Melee/Simple64.SC2Map")


@pytest.mark.skipif(not SIMPLE64.is_file(), reason="the Melee map pack is not installed")
def test_the_installed_simple64() -> None:
    preview = read_preview(SIMPLE64)
    assert preview is not None
    assert (preview.width, preview.height, preview.start_locations) == (64, 64, 2)
    assert len(preview.rgb) == 64 * 64 * 3 and len(set(preview.rgb)) > 10  # a real picture
