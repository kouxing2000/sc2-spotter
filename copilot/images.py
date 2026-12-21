"""Pictures for the window (copilot/gui.py): the user's own in `images/` (not in the repo since
the open-source release; Blizzard's race emblems are downloaded there when the user asks,
copilot/official_emblems.py), and the StarCraft II app icon read from the install. No image
library: PNG is read and written with zlib, scaled with numpy (both already here through
burnysc2).

  images/terran.png  protoss.png  zerg.png  random.png    the race cards (instead of the drawn
                                                           emblems; the window's EMBLEMS switch
                                                           flips between the two)
  images/maps/<map name>.png                               a map's picture (instead of its minimap)
  images/icon.png                                          the window, taskbar and header icon,
                                                           and the desktop shortcut's (as an ICO)

Any size; transparent PNGs keep their transparency. A file that cannot be read is skipped (the
drawn emblem or the minimap stays). A scaled picture is kept in runs/image-cache/, so a big PNG
is decoded once. Without icon.png the icon is the copilot's (copilot/app_icon.py), drawn from
`StarCraft II.exe`'s in the install preflight finds, read through Windows (PrivateExtractIconsW).
The shortcut cannot show a PNG: `write_ico` makes a Windows .ico of PNG entries (Vista and later
read those).
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from copilot.config import REPO_ROOT

IMAGES_DIR = REPO_ROOT / "images"
CACHE_DIR = REPO_ROOT / "runs" / "image-cache"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}  # PNG color type -> samples a pixel
# An icon whose alpha never reaches this has none (seen: StarCraft II.exe at 64 px gives alpha
# 0 and 1 only); its 1-bit mask says what shows.
ALPHA_IN_USE = 16
ICON_SIZE = 256  # the biggest a Windows icon is drawn: images/icon.png is fitted to this first
# the shortcut's .ico: what Explorer asks for at 100-200 % (large icons, the desktop, the lists)
ICO_SIZES = (256, 64, 48, 32, 16)


@dataclass(frozen=True)
class Picture:
    width: int
    height: int
    rgba: bytes  # rows from the top, 4 bytes a pixel

    def array(self) -> Any:
        import numpy as np

        return np.frombuffer(self.rgba, np.uint8).reshape(self.height, self.width, 4)

    def fit(self, width: int, height: int | None = None) -> Picture:
        """Scaled to fit a width x height box (square when no height), the shape kept."""
        height = width if height is None else height
        scale = min(width / self.width, height / self.height)
        w, h = max(1, round(self.width * scale)), max(1, round(self.height * scale))
        if (w, h) == (self.width, self.height):
            return self
        return Picture(w, h, resize(self.array(), w, h).tobytes())

    def square(self, size: int) -> Picture:
        """Fitted to size x size and centred on a transparent square: an icon (Windows
        stretches one that is not square)."""
        import numpy as np

        fit = self.fit(size)
        if fit.width == fit.height == size:
            return fit
        out = np.zeros((size, size, 4), np.uint8)
        top, left = (size - fit.height) // 2, (size - fit.width) // 2
        out[top : top + fit.height, left : left + fit.width] = fit.array()
        return Picture(size, size, out.tobytes())

    def faded(self, share: float) -> Picture:
        """`share` (0..1) more see-through: a disabled race card."""
        import numpy as np

        out = self.array().copy()
        out[..., 3] = (out[..., 3].astype(np.float32) * (1 - share)).astype(np.uint8)
        return Picture(self.width, self.height, out.tobytes())

    def png(self) -> bytes:
        rows = self.width * 4
        raw = b"".join(b"\x00" + self.rgba[y * rows : (y + 1) * rows] for y in range(self.height))
        header = struct.pack(">IIBBBBB", self.width, self.height, 8, 6, 0, 0, 0)
        return (
            PNG_SIGNATURE
            + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(raw, 6))
            + _chunk(b"IEND", b"")
        )


def _chunk(kind: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def resize(image: Any, width: int, height: int) -> Any:
    """An RGBA uint8 array scaled to width x height: averaged down by a whole factor first
    (no jagged edges from a big picture), then bilinear; colors weighted by alpha so the
    edges of a transparent logo do not go dark."""
    import numpy as np

    src = image.astype(np.float32)
    src[..., :3] *= src[..., 3:4] / 255.0
    h, w = src.shape[:2]
    k = max(1, int(min(w / width, h / height)))
    if k > 1:
        src = src[: h - h % k, : w - w % k]
        src = src.reshape(src.shape[0] // k, k, src.shape[1] // k, k, 4).mean(axis=(1, 3))
        h, w = src.shape[:2]
    ys, xs = np.linspace(0, h - 1, height), np.linspace(0, w - 1, width)
    y0, x0 = np.floor(ys).astype(int), np.floor(xs).astype(int)
    y1, x1 = np.minimum(y0 + 1, h - 1), np.minimum(x0 + 1, w - 1)
    fy, fx = (ys - y0)[:, None, None], (xs - x0)[None, :, None]
    top = src[y0][:, x0] * (1 - fx) + src[y0][:, x1] * fx
    bottom = src[y1][:, x0] * (1 - fx) + src[y1][:, x1] * fx
    out = top * (1 - fy) + bottom * fy
    alpha = out[..., 3:4]
    out[..., :3] = np.where(alpha > 0, out[..., :3] * 255.0 / np.maximum(alpha, 1e-6), 0)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- reading PNG


def read_png(data: bytes) -> Picture:
    """A PNG as RGBA; ValueError for what this does not read (interlaced, broken)."""
    import numpy as np

    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG")
    pos, idat, palette, trns = 8, [], b"", b""
    width = height = depth = color = interlace = -1
    while pos + 8 <= len(data):
        (length,), kind = struct.unpack(">I", data[pos : pos + 4]), data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if width <= 0 or height <= 0 or color not in CHANNELS:
        raise ValueError("PNG without a usable header")
    if interlace:
        raise ValueError("interlaced PNG")
    if depth not in (1, 2, 4, 8, 16) or (depth < 8 and color not in (0, 3)):
        raise ValueError(f"PNG bit depth {depth} with color type {color}")
    channels = CHANNELS[color]
    row_bytes = (width * channels * depth + 7) // 8
    step = max(1, channels * depth // 8)  # bytes a pixel, for the filters
    raw = zlib.decompress(b"".join(idat))
    if len(raw) < height * (row_bytes + 1):
        raise ValueError("PNG cut short")
    rows = _unfilter(raw, height, row_bytes, step)
    if depth == 16:
        samples = rows.reshape(height, -1)[:, 0::2]  # the high byte of each sample
    elif depth < 8:
        bits = np.unpackbits(rows.reshape(height, row_bytes), axis=1)
        bits = bits.reshape(height, -1, depth)[:, :width]
        weights = 1 << np.arange(depth - 1, -1, -1)
        samples = (bits * weights).sum(axis=2).astype(np.uint8)
        if color == 0:  # gray at 1/2/4 bits: spread over 0..255
            samples = (samples.astype(np.uint16) * 255 // ((1 << depth) - 1)).astype(np.uint8)
    else:
        samples = rows.reshape(height, -1)
    pixels = samples.reshape(height, width, channels)
    out = np.empty((height, width, 4), np.uint8)
    if color == 3:
        if not palette:
            raise ValueError("palette PNG without a palette")
        table = np.zeros((256, 4), np.uint8)
        colors = np.frombuffer(palette, np.uint8).reshape(-1, 3)[:256]
        table[: len(colors), :3] = colors
        table[:, 3] = 255
        alpha = np.frombuffer(trns, np.uint8)[:256]
        table[: len(alpha), 3] = alpha
        out[:] = table[pixels[..., 0]]
    elif color in (0, 4):
        out[..., :3] = pixels[..., :1]
        out[..., 3] = pixels[..., 1] if color == 4 else 255
    else:
        out[..., :3] = pixels[..., :3]
        out[..., 3] = pixels[..., 3] if color == 6 else 255
    if trns and color in (0, 2) and depth == 8:  # one color (16-bit samples) is transparent
        key = np.frombuffer(trns[: len(trns) // 2 * 2], ">u2").astype(np.uint8)
        n = 3 if color == 2 else 1
        if len(key) >= n:
            out[np.all(out[..., :n] == key[:n], axis=2), 3] = 0
    return Picture(width, height, out.tobytes())


def _unfilter(raw: bytes, height: int, row_bytes: int, step: int) -> Any:
    """PNG's per-row filters undone (None, Sub, Up, Average, Paeth); Sub and Up with numpy,
    Average and Paeth (each byte needs the one before it) in a plain loop."""
    import numpy as np

    out = np.zeros((height, row_bytes), np.uint8)
    prior = np.zeros(row_bytes, np.uint8)
    for y in range(height):
        start = y * (row_bytes + 1)
        kind = raw[start]
        line = np.frombuffer(raw, np.uint8, row_bytes, start + 1).copy()
        if kind == 1 and row_bytes % step == 0:
            line = np.cumsum(line.reshape(-1, step), axis=0, dtype=np.uint8).reshape(-1)
        elif kind == 2:
            line = line + prior  # uint8 wraps, as PNG wants
        elif kind in (1, 3, 4):
            line = np.frombuffer(
                _slow_filter(kind, bytearray(line), prior.tobytes(), step), np.uint8
            )
        elif kind != 0:
            raise ValueError(f"PNG filter {kind}")
        out[y] = line
        prior = out[y]
    return out


def _slow_filter(kind: int, line: bytearray, prior: bytes, step: int) -> bytes:
    for i in range(len(line)):
        left = line[i - step] if i >= step else 0
        up = prior[i]
        if kind == 1:
            value = left
        elif kind == 3:
            value = (left + up) >> 1
        else:
            corner = prior[i - step] if i >= step else 0
            p = left + up - corner
            pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
            value = left if pa <= pb and pa <= pc else up if pb <= pc else corner
        line[i] = (line[i] + value) & 0xFF
    return bytes(line)


# ---------------------------------------------------------------- the images/ folder


def race_file(race: str, folder: Path = IMAGES_DIR) -> Path:
    return folder / f"{race}.png"


def map_file(name: str, folder: Path = IMAGES_DIR) -> Path:
    return folder / "maps" / f"{name}.png"


def fitted(
    path: Path, width: int, height: int | None = None, cache: Path = CACHE_DIR
) -> Picture | None:
    """The picture in `path` fitted to the box, from the cache when it is there; None when
    there is no such file or it cannot be read (the window then draws its own)."""
    try:
        stat = path.stat()
    except OSError:
        return None
    key = f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|{width}x{height}"
    cached = cache / f"{hashlib.sha1(key.encode()).hexdigest()[:20]}.png"
    try:
        return read_png(cached.read_bytes())
    except (OSError, ValueError):
        pass
    try:
        picture = read_png(path.read_bytes()).fit(width, height)
    except (OSError, ValueError, zlib.error):
        return None
    try:
        cache.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(picture.png())
    except OSError:
        pass  # no cache this time
    return picture


# ---------------------------------------------------------------- your own icon


def icon_file(folder: Path = IMAGES_DIR) -> Path:
    return folder / "icon.png"


def own_icon(folder: Path = IMAGES_DIR, cache: Path = CACHE_DIR) -> Picture | None:
    """images/icon.png fitted to ICON_SIZE (the shape kept); None when there is none or it
    cannot be read (then the copilot's, drawn from StarCraft II's: copilot/app_icon.py)."""
    return fitted(icon_file(folder), ICON_SIZE, cache=cache)


def ico(picture: Picture, sizes: tuple[int, ...] = ICO_SIZES) -> bytes:
    """A Windows .ico of the picture, each size a square PNG entry (transparent padding for a
    picture that is not square). A size byte of 0 means 256."""
    entries = [picture.square(size).png() for size in sizes]
    head = struct.pack("<HHH", 0, 1, len(entries))  # reserved, 1 = icon, how many
    offset = len(head) + 16 * len(entries)
    directory = b""
    for size, data in zip(sizes, entries, strict=True):
        side = size % 256
        # width, height, palette colors, reserved, color planes, bits a pixel, bytes, where
        directory += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return head + directory + b"".join(entries)


def write_ico(picture: Picture, path: Path) -> Path:
    """`ico(picture)` in `path`, written beside it first and then moved over it, so a
    half-written icon is never left there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.part")
    try:
        part.write_bytes(ico(picture))
        os.replace(part, path)
    except OSError:
        with contextlib.suppress(OSError):
            part.unlink()
        raise
    return path


# ---------------------------------------------------------------- the StarCraft II icon


def game_exe() -> Path | None:
    """`StarCraft II.exe` in the install preflight finds (resolve_root: SC2PATH, the default
    folder, or Battle.net's record)."""
    import os

    from copilot.preflight import current_layout, resolve_root

    layout = current_layout()
    if layout is None:
        return None
    exe = resolve_root(os.environ, layout)[0] / "StarCraft II.exe"
    return exe if exe.is_file() else None


def exe_icon(exe: Path | None, size: int = 256) -> Picture | None:
    """The icon of a Windows program at `size` pixels, through Windows itself; None elsewhere
    or when it has none."""
    if exe is None or sys.platform != "win32" or not exe.is_file():
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    class IconInfo(ctypes.Structure):
        _fields_ = [
            ("fIcon", wintypes.BOOL),
            ("xHotspot", wintypes.DWORD),
            ("yHotspot", wintypes.DWORD),
            ("hbmMask", wintypes.HBITMAP),
            ("hbmColor", wintypes.HBITMAP),
        ]

    class BitmapInfoHeader(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    extract = user32.PrivateExtractIconsW
    extract.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HICON),
        ctypes.POINTER(wintypes.UINT),
        wintypes.UINT,
        wintypes.UINT,
    ]
    extract.restype = wintypes.UINT
    user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(IconInfo)]
    user32.GetIconInfo.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

    icon = wintypes.HICON()
    found = extract(str(exe), 0, size, size, ctypes.byref(icon), None, 1, 0)
    if found in (0, 0xFFFFFFFF) or not icon:
        return None
    info = IconInfo()
    try:
        if not user32.GetIconInfo(icon, ctypes.byref(info)) or not info.hbmColor:
            return None

        def bits(bitmap: Any) -> bytes | None:
            """A bitmap as top-down 32-bit BGRA rows."""
            header = BitmapInfoHeader(40, size, -size, 1, 32, 0, 0, 0, 0, 0, 0)
            buffer = ctypes.create_string_buffer(size * size * 4)
            dc = user32.GetDC(None)
            try:
                lines = gdi32.GetDIBits(dc, bitmap, 0, size, buffer, ctypes.byref(header), 0)
            finally:
                user32.ReleaseDC(None, dc)
            return buffer.raw if lines == size else None

        bgra = bits(info.hbmColor)
        if bgra is None:
            return None
        rgba = bytearray(len(bgra))
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = (
            bgra[2::4],
            bgra[1::4],
            bgra[0::4],
            bgra[3::4],
        )
        if max(rgba[3::4]) < ALPHA_IN_USE:  # no real alpha (an older icon): use its mask
            mask = bits(info.hbmMask) if info.hbmMask else None
            # the mask is white where the icon is see-through
            rgba[3::4] = (
                bytes(0 if m else 255 for m in mask[0::4]) if mask else b"\xff" * (size * size)
            )
        return Picture(size, size, bytes(rgba))
    finally:
        for bitmap in (info.hbmColor, info.hbmMask):
            if bitmap:
                gdi32.DeleteObject(bitmap)
        user32.DestroyIcon(icon)


def photo(tk_module: Any, picture: Picture) -> Any:
    """A Tk PhotoImage of the picture (Tk 8.6 reads PNG with its transparency)."""
    return tk_module.PhotoImage(data=picture.png(), format="png")
