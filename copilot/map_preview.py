"""A map's preview for the window (copilot/gui.py): the minimap image and the number of start
locations, read from the .SC2Map file itself.

A .SC2Map is an MPQ archive (read with mpyq, which burnysc2 already depends on). Inside:
  Minimap.tga   the minimap the editor saved: TGA, true-color (type 2) or its RLE form (10),
                24 or 32 bits (the Melee maps here: 24-bit, 32x32 to 128x128, top-left origin)
  Objects       XML; each <ObjectPoint ... Position="x,y,z" Type="StartLoc"> is a start location
  MapInfo       binary ("IpaM"): the map's size, then its playable area (the camera bounds)
Tk shows PPM without any image library, so the TGA becomes PPM bytes (`ppm`).
Nothing here starts SC2 or changes a file; a map it cannot read has no preview (None).

A blank minimap (Steven, 2026-11-25, Flat32's solid dark square): the Melee pack's Flat and Empty
maps are bare test maps whose editor saved a minimap of one or two colors (Flat32 and Flat128
#060c24; Flat64 #191d31; Flat48, Flat96 and Empty128 two), while the Simple maps have 127-241.
A minimap of at most BLANK_COLORS colors is `blank`, and the window marks its start locations
on it (`marked`). The 9 Melee maps put the playable area 1:1 in the middle of the minimap
(Flat48: 48x48 at 8,8 of 64x64; Empty128: 108x100 at 10,14 of 128x128); `minimap_point` maps a
start location there, map y up, image rows down.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

START_LOC = re.compile(rb"<ObjectPoint\b[^>]*\bType=\"StartLoc\"[^>]*>")
POSITION = re.compile(rb"\bPosition=\"([-\d.]+),([-\d.]+)")
BLANK_COLORS = 4  # the test maps have 1 or 2, the Simple maps 127 and more
MARK_FILL = (80, 230, 120)  # a start location on a blank minimap: green, with a dark ring
MARK_RING = (10, 20, 10)

Point = tuple[float, float]
Area = tuple[int, int, int, int]  # left, bottom, right, top in map cells (y up)


@dataclass(frozen=True)
class Preview:
    width: int
    height: int
    rgb: bytes  # rows from the top, 3 bytes a pixel
    start_locations: int | None  # None: not known
    # where they are, in this image's pixels (empty: none, or no MapInfo to place them by)
    starts: tuple[Point, ...] = ()

    @property
    def colors(self) -> int:
        """How many different colors the image has."""
        import numpy as np

        pixels = np.frombuffer(self.rgb, np.uint8).reshape(-1, 3)
        return len(np.unique(pixels, axis=0))

    @property
    def blank(self) -> bool:
        """A minimap the editor saved without terrain (a bare test map)."""
        return self.colors <= BLANK_COLORS

    def ppm(self) -> bytes:
        return f"P6 {self.width} {self.height} 255\n".encode() + self.rgb

    def fit(self, size: int) -> Preview:
        """Scaled (bilinear, numpy) so its longer side is `size` pixels: a 64x64 minimap
        enlarged six times stays smooth instead of blocky."""
        import numpy as np

        scale = size / max(self.width, self.height)
        width, height = max(1, round(self.width * scale)), max(1, round(self.height * scale))
        if (width, height) == (self.width, self.height):
            return self
        image = np.frombuffer(self.rgb, np.uint8).reshape(self.height, self.width, 3)
        image = image.astype(np.float32)
        ys = np.linspace(0, self.height - 1, height)
        xs = np.linspace(0, self.width - 1, width)
        y0 = np.floor(ys).astype(int)
        x0 = np.floor(xs).astype(int)
        y1 = np.minimum(y0 + 1, self.height - 1)
        x1 = np.minimum(x0 + 1, self.width - 1)
        fy = (ys - y0)[:, None, None]
        fx = (xs - x0)[None, :, None]
        top = image[y0][:, x0] * (1 - fx) + image[y0][:, x1] * fx
        bottom = image[y1][:, x0] * (1 - fx) + image[y1][:, x1] * fx
        out = np.clip(top * (1 - fy) + bottom * fy + 0.5, 0, 255).astype(np.uint8)
        sx, sy = width / self.width, height / self.height
        starts = tuple((x * sx, y * sy) for x, y in self.starts)
        return Preview(width, height, out.tobytes(), self.start_locations, starts)

    def marked(self) -> Preview:
        """The start locations drawn on: a green dot with a dark ring each (the size of the
        image's longer side / 14, at least 3 pixels across)."""
        import numpy as np

        if not self.starts:
            return self
        image = np.frombuffer(self.rgb, np.uint8).reshape(self.height, self.width, 3).copy()
        radius = max(1.5, max(self.width, self.height) / 28)
        ys, xs = np.mgrid[0 : self.height, 0 : self.width]
        for x, y in self.starts:
            distance = np.hypot(xs + 0.5 - x, ys + 0.5 - y)
            image[distance <= radius + 1.5] = MARK_RING
            image[distance <= radius] = MARK_FILL
        return Preview(self.width, self.height, image.tobytes(), self.start_locations, self.starts)


def decode_tga(data: bytes) -> tuple[int, int, bytes]:
    """(width, height, RGB rows from the top) of a true-color TGA; ValueError for anything
    else (color-mapped, grayscale, 16-bit, cut short)."""
    if len(data) < 18:
        raise ValueError("not a TGA: too short")
    id_length, color_map, kind = data[0], data[1], data[2]
    width = int.from_bytes(data[12:14], "little")
    height = int.from_bytes(data[14:16], "little")
    bits, descriptor = data[16], data[17]
    if color_map != 0 or kind not in (2, 10) or bits not in (24, 32):
        raise ValueError(f"unsupported TGA: type {kind}, {bits} bits, color map {color_map}")
    if width == 0 or height == 0:
        raise ValueError("empty TGA")
    size = bits // 8
    count = width * height
    pos = 18 + id_length
    raw = data[pos : pos + count * size] if kind == 2 else _unrle(data, pos, count, size)
    if len(raw) < count * size:
        raise ValueError("TGA cut short")
    rgb = bytearray(count * 3)
    rgb[0::3] = raw[2 : count * size : size]  # stored as B, G, R(, A)
    rgb[1::3] = raw[1 : count * size : size]
    rgb[2::3] = raw[0 : count * size : size]
    row = width * 3
    rows = [rgb[i : i + row] for i in range(0, len(rgb), row)]
    if descriptor & 0x10:  # right to left
        rows = [bytearray(b"".join(r[x : x + 3] for x in range(row - 3, -3, -3))) for r in rows]
    if not descriptor & 0x20:  # bottom to top (the TGA default)
        rows.reverse()
    return width, height, b"".join(rows)


def _unrle(data: bytes, pos: int, count: int, size: int) -> bytes:
    out = bytearray()
    want = count * size
    while len(out) < want and pos < len(data):
        header = data[pos]
        pos += 1
        n = (header & 0x7F) + 1
        if header & 0x80:  # one pixel, n times
            out += data[pos : pos + size] * n
            pos += size
        else:  # n pixels as they are
            out += data[pos : pos + n * size]
            pos += n * size
    return bytes(out[:want])


def start_locations(objects: bytes) -> int:
    return len(START_LOC.findall(objects))


def start_points(objects: bytes) -> list[Point]:
    """Each start location's (x, y) in map cells, in the file's order."""
    out = []
    for tag in START_LOC.findall(objects):
        found = POSITION.search(tag)
        if found is not None:
            out.append((float(found.group(1)), float(found.group(2))))
    return out


def playable_area(map_info: bytes) -> Area | None:
    """The camera bounds from MapInfo (versions 0x18 and later); None when it does not read.
    After the magic and version: two numbers, the map's width and height, the two preview
    types (each with a path when it is 2), from 0x1f a string, from 0x26 another, from 0x1f a
    number, a number, the fog and tileset names, then left, bottom, right, top."""
    try:
        if map_info[:4] != b"IpaM":
            return None
        pos = 4

        def number() -> int:
            nonlocal pos
            (value,) = struct.unpack_from("<I", map_info, pos)
            pos += 4
            return int(value)

        def text() -> None:
            nonlocal pos
            pos = map_info.index(b"\0", pos) + 1

        version = number()
        if version < 0x18:
            return None
        number(), number()
        width, height = number(), number()
        for _ in range(2):  # small and large preview: a path when the type is 2 (custom)
            if number() == 2:
                text()
        if version >= 0x1F:
            text()
        if version >= 0x26:
            text()
        if version >= 0x1F:
            number()
        number()
        text()  # fog
        text()  # tileset
        left, bottom, right, top = number(), number(), number(), number()
    except (struct.error, ValueError):
        return None
    if not (0 <= left < right <= width and 0 <= bottom < top <= height):
        return None
    return left, bottom, right, top


PLAYER_ROW = 23  # a MapInfo player row: its number, its control, then 21 bytes (color, race...)
USER, NEUTRAL, HOSTILE = 1, 3, 4  # a row's control (2: a computer the map sets)


def player_slots(map_info: bytes) -> list[int] | None:
    """The players a person or a computer can take (control "user"), from MapInfo's player
    table; None when it cannot be found. A map has one row per player it defines, from Neutral
    (player 0) to Hostile (player 15). Found by that shape (a count, then the rows), not by
    reading every field before it: it is the one place in each of the 58 maps installed on
    2026-11-27 that fits, and the slots are the maps' own (1v1 maps 1-2, 2v2 1-4, 3v3 1-6, 4v4
    1-8). Old Sun Temple LE is a 1v1 map with 4 start locations ("one close spawn is
    disabled"): slots 1 and 2 only, so a 2v2 there has no players 3 and 4."""
    table = player_table(map_info)
    if table is None:
        return None
    at, count = table
    rows = [map_info[at + 4 + i * PLAYER_ROW : at + 6 + i * PLAYER_ROW] for i in range(count)]
    return [r[0] for r in rows if r[1] == USER]


def player_table(map_info: bytes) -> tuple[int, int] | None:
    """Where MapInfo's player table starts (its count) and its row count; None unless exactly
    one place fits (player_slots). The start locations' ids follow it (team_maps)."""
    found = []
    for at in range(8, len(map_info) - 4):
        (count,) = struct.unpack_from("<I", map_info, at)
        end = at + 4 + count * PLAYER_ROW
        if not 2 <= count <= 16 or end > len(map_info):
            continue
        rows = [map_info[at + 4 + i * PLAYER_ROW : at + 6 + i * PLAYER_ROW] for i in range(count)]
        ids = [r[0] for r in rows]
        if rows[0] != bytes([0, NEUTRAL]) or rows[-1] != bytes([15, HOSTILE]):
            continue
        if ids == sorted(set(ids)) and all(1 <= r[1] <= 4 for r in rows):
            found.append((at, count))
    return found[0] if len(found) == 1 else None


def minimap_point(point: Point, area: Area, width: int, height: int) -> Point:
    """A map cell's place in the minimap image: the playable area 1:1 in its middle (smaller
    when it would not fit), map y up, image rows down."""
    left, bottom, right, top = area
    across, up = right - left, top - bottom
    scale = min(1.0, width / across, height / up)
    x0 = (width - across * scale) / 2
    y0 = (height - up * scale) / 2
    return x0 + (point[0] - left) * scale, y0 + (top - point[1]) * scale


def read_preview(path: Path) -> Preview | None:
    """The map's minimap and start locations; None when the file has no readable minimap."""
    try:
        import mpyq

        archive = mpyq.MPQArchive(str(path), listfile=False)
        minimap = archive.read_file("Minimap.tga")
        if not minimap:
            return None
        width, height, rgb = decode_tga(minimap)
        objects = archive.read_file("Objects")
        info = archive.read_file("MapInfo")
    except Exception:  # not an MPQ, protected, unsupported image: no preview, never a crash
        return None
    # no Objects file in a map that reads (Empty128): nothing is placed, so no start location
    starts = start_locations(objects) if objects else 0
    area = playable_area(info) if info else None
    points: tuple[Point, ...] = ()
    if objects and area is not None:
        points = tuple(minimap_point(p, area, width, height) for p in start_points(objects))
    return Preview(width, height, rgb, starts, points)


def blank_text(preview: Preview, language: str = "en") -> str:
    """The note under a blank minimap (the window's small text, config/ui.<language>.yaml)."""
    from copilot.ui_text import ui_words

    if not preview.blank:
        return ""
    t = ui_words(language)
    return t("map_blank_marked") if preview.starts else t("map_blank")


def players_text(starts: int | None, team: bool = False, language: str = "en") -> str:
    """`team`: a team game's map (every start location is used)."""
    from copilot.ui_text import ui_words

    t = ui_words(language)
    if starts is None:
        return t("map_starts_unknown")
    if starts == 0:
        return t("map_no_starts")
    if starts == 2 or team:
        return t("map_starts", count=starts)
    return t("map_starts_1v1", count=starts)
