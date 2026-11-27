"""copilot/map_preview.py: the minimap TGA inside a .SC2Map, decoded to RGB for Tk (PPM), and the
start locations. Synthetic TGAs; the installed Simple64 when it is there (read only)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from fakes import player_table

from copilot.map_preview import (
    BLANK_COLORS,
    MARK_FILL,
    Preview,
    blank_text,
    decode_tga,
    minimap_point,
    playable_area,
    player_slots,
    players_text,
    read_preview,
    start_locations,
    start_points,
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


# ---------------------------------------------------------------- blank minimaps (2026-11-25)


def solid(width: int, height: int, *colors: bytes) -> Preview:
    """A minimap of these colors, one after another."""
    pixels = [colors[i % len(colors)] for i in range(width * height)]
    return Preview(width, height, b"".join(pixels), 2)


def test_a_minimap_of_a_few_colors_is_blank() -> None:
    assert solid(4, 4, b"\x06\x0c\x24").colors == 1 and solid(4, 4, b"\x06\x0c\x24").blank
    assert solid(4, 4, b"\x19\x1d\x31", b"\x00\x00\x00").blank  # Flat48: and black around it
    many = solid(8, 8, *(bytes([i, i, i]) for i in range(BLANK_COLORS + 1)))
    assert many.colors == BLANK_COLORS + 1 and not many.blank


def map_info(
    width: int, height: int, area: tuple[int, int, int, int], version: int = 0x27
) -> bytes:
    """A MapInfo as the 9 Melee maps have it: no custom previews, empty strings."""
    out = b"IpaM" + struct.pack("<I", version) + struct.pack("<II", 0, 0)
    out += struct.pack("<II", width, height) + struct.pack("<II", 1, 1)
    out += b"\0\0" + struct.pack("<II", 0, 0) + b"Dark\0ShakurasCity\0"
    return out + struct.pack("<IIII", *area) + b"\0" * 40


def test_the_playable_area_from_map_info() -> None:
    assert playable_area(map_info(72, 80, (12, 10, 60, 58))) == (12, 10, 60, 58)
    assert playable_area(map_info(32, 32, (0, 0, 32, 32))) == (0, 0, 32, 32)
    assert playable_area(map_info(32, 32, (0, 0, 40, 32))) is None  # past the map's edge
    assert playable_area(map_info(32, 32, (0, 0, 32, 32), version=0x10)) is None
    assert playable_area(b"IpaM\x27\0\0\0") is None and playable_area(b"nothing") is None


def test_a_start_location_in_the_minimap() -> None:
    """The playable area 1:1 in the middle; map y up, image rows down."""
    assert minimap_point((24.5, 45.5), (12, 10, 60, 58), 64, 64) == (20.5, 20.5)  # Flat48
    assert minimap_point((11.5, 20.5), (0, 0, 32, 32), 32, 32) == (11.5, 11.5)  # Flat32
    x, y = minimap_point((10.0, 108.0), (10, 8, 118, 108), 128, 128)  # Empty128's corner
    assert (x, y) == (10.0, 14.0)
    big = minimap_point((0.0, 0.0), (0, 0, 256, 128), 128, 128)  # too big: scaled down
    assert big == (0.0, 96.0)
    objects = (
        b'<ObjectPoint Id="1" Position="11.5,20.5,0" Type="StartLoc"/>'
        b'<ObjectUnit Id="2" Position="66,71.5,0" UnitType="MineralField"/>'
        b'<ObjectPoint Id="3" Position="20.5,11.5,0" Rotation="3.1" Type="StartLoc"/>'
    )
    assert start_points(objects) == [(11.5, 20.5), (20.5, 11.5)]


def test_the_marks_and_the_note() -> None:
    plain = solid(32, 32, b"\x06\x0c\x24")
    assert plain.marked() is plain and blank_text(plain) == "test map: no terrain in its minimap"
    one = Preview(32, 32, plain.rgb, 1, ((8.0, 8.0),))
    big = one.fit(64)
    assert big.starts == ((16.0, 16.0),)  # scaled with the image
    marked = big.marked()
    at = (16 * 64 + 16) * 3
    assert marked.rgb[at : at + 3] == bytes(MARK_FILL) and marked.rgb[:3] == plain.rgb[:3]
    assert (
        "start locations marked" in blank_text(one)
        and blank_text(solid(4, 4, *(bytes([i, 0, 0]) for i in range(10)))) == ""
    )
    assert all(ord(c) < 128 for c in blank_text(one))  # ASCII: the window's small text


MELEE = Path("C:/Program Files (x86)/StarCraft II/Maps/Melee")
MAPS = ["Simple64", "Simple96", "Simple128", "Flat32", "Flat48", "Flat64", "Flat96", "Flat128"]


@pytest.mark.skipif(not MELEE.is_dir(), reason="the Melee map pack is not installed")
@pytest.mark.parametrize("name", [*MAPS, "Empty128"])
def test_the_installed_melee_maps(name: str) -> None:
    """The Simple maps have terrain and two start locations; the Flat maps are blank, with
    their start locations placed inside the picture; Empty128 is blank with none (it has no
    Objects file at all)."""
    path = MELEE / f"{name}.SC2Map"
    if not path.is_file():
        pytest.skip(f"{name} is not installed")
    preview = read_preview(path)
    assert preview is not None
    assert preview.blank == (not name.startswith("Simple"))
    if name == "Empty128":
        assert preview.start_locations == 0 and preview.starts == ()
        return
    assert preview.start_locations == len(preview.starts) in (2, 4)
    if name.startswith("Simple"):
        assert preview.start_locations == 2
    for x, y in preview.starts:
        assert 0 <= x < preview.width and 0 <= y < preview.height


def test_the_player_slots_from_mapinfo() -> None:
    """The table found by its shape: Neutral (0) first, Hostile (15) last, the users between;
    no table, or two that fit, is None (not a guess)."""
    assert player_slots(player_table(1, 2, 3, 4)) == [1, 2, 3, 4]
    assert player_slots(player_table(1, 2)) == [1, 2]  # Old Sun Temple LE: a 1v1 map, 4 spawns
    junk = b"IpaM'\x00\x00\x00" + bytes(range(256)) * 3
    assert player_slots(player_table(1, 2, before=junk)) == [1, 2]
    assert player_slots(junk) is None
    assert player_slots(player_table(1, 2) + player_table(1, 2, 3, 4)) is None
