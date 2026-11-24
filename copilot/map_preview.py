"""A map's preview for the window (copilot/gui.py): the minimap image and the number of start
locations, read from the .SC2Map file itself.

A .SC2Map is an MPQ archive (read with mpyq, which burnysc2 already depends on). Inside:
  Minimap.tga   the minimap the editor saved: TGA, true-color (type 2) or its RLE form (10),
                24 or 32 bits (the Melee maps here: 24-bit, 32x32 to 128x128, top-left origin)
  Objects       XML; each <ObjectPoint ... Type="StartLoc"> is a start location
Tk shows PPM without any image library, so the TGA becomes PPM bytes (`ppm`).
Nothing here starts SC2 or changes a file; a map it cannot read has no preview (None).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

START_LOC = re.compile(rb"<ObjectPoint\b[^>]*\bType=\"StartLoc\"")


@dataclass(frozen=True)
class Preview:
    width: int
    height: int
    rgb: bytes  # rows from the top, 3 bytes a pixel
    start_locations: int | None  # None: the map has no Objects file we could read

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
        return Preview(width, height, out.tobytes(), self.start_locations)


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
    except Exception:  # not an MPQ, protected, unsupported image: no preview, never a crash
        return None
    starts = start_locations(objects) if objects is not None else None  # b"": none placed
    return Preview(width, height, rgb, starts)


def players_text(starts: int | None) -> str:
    if starts is None:
        return "start locations: unknown"
    if starts == 0:
        return "no start locations: a test map, not for a game"
    if starts == 2:
        return "2 start locations"
    return f"{starts} start locations (a 1v1 uses two)"
