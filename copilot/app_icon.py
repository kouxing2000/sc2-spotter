"""The copilot's own icon: StarCraft II's, turned gold, with a green badge holding a white
headset (the coach's voice) at the bottom right. Steven, 2026-12-17: "我们 Copilot 的图标能不能
稍微在 StarCraft 图标的基础上再加点东西？要不然这两个看起来一模一样"; of five drawn options
he chose "E 金色加耳机" (deviation 354).

It is drawn from the icon of the StarCraft II.exe the user installed (copilot.images.exe_icon)
whenever the window opens or the shortcut is made, in a few milliseconds; no Blizzard picture
is kept in the repo. images/icon.png, when there is one, is used instead (copilot/gui.py).

The shapes are signed distances (negative inside) made into coverage with a one-pixel soft
edge, so the badge is smooth at 256 pixels and still a green dot at 16. Sizes are for a
256-pixel icon (FRAME) and scaled to the picture's.
"""  # noqa: RUF002 (his words, with their full-width question mark)

from __future__ import annotations

from typing import Any

from copilot.images import ICON_SIZE, Picture

FRAME = 256.0  # the sizes below are for an icon this big
# gold: each pixel's brightness picks a colour on dark brown -> gold -> pale gold
GOLD_DARK = (0.18, 0.10, 0.02)
GOLD = (0.85, 0.58, 0.12)
GOLD_LIGHT = (1.0, 0.96, 0.78)
LUMA = (0.299, 0.587, 0.114)
BADGE = (0.13, 0.62, 0.33)  # green
RIM = (0.05, 0.05, 0.08)  # the badge's dark edge, so it shows on a white desktop too
GLYPH = (1.0, 1.0, 1.0)  # the headset
BADGE_X = BADGE_Y = 189.0  # the badge's middle: bottom right, its rim just inside the edge
BADGE_R, RIM_W = 60.0, 6.0
OUTSIDE = 1e3  # a distance that covers nothing


def copilot_icon(game: Picture) -> Picture:
    """StarCraft II's icon as the copilot's: a square of ICON_SIZE, gold, with the badge."""
    import numpy as np

    image = game.square(ICON_SIZE).array().astype(np.float32) / 255.0
    image = with_badge(gold(image))
    out = (np.clip(image, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    return Picture(ICON_SIZE, ICON_SIZE, out.tobytes())


def gold(image: Any) -> Any:
    """An RGBA float image (0..1) in gold: brightness kept, colour from the ramp; alpha kept."""
    import numpy as np

    light = (image[..., :3] @ np.array(LUMA, np.float32))[..., None]
    dark, mid, pale = (np.array(c, np.float32) for c in (GOLD_DARK, GOLD, GOLD_LIGHT))
    lower = dark + (mid - dark) * (light / 0.5)
    upper = mid + (pale - mid) * ((light - 0.5) / 0.5)
    out = image.copy()
    out[..., :3] = np.where(light < 0.5, lower, upper)
    return out


def with_badge(image: Any) -> Any:
    """The green badge with the white headset painted over the bottom right corner."""
    import numpy as np

    height, width = image.shape[:2]
    scale = min(width, height) / FRAME
    # only the corner the badge is in (a third of the work of the whole picture)
    reach = BADGE_R + RIM_W + 1
    top, left = (max(0, int((c - reach) * scale)) for c in (BADGE_Y, BADGE_X))
    ys, xs = (np.mgrid[top:height, left:width].astype(np.float32) + 0.5) / scale

    def cover(distance: Any) -> Any:
        return np.clip(0.5 - distance * scale, 0.0, 1.0)

    cx, cy = BADGE_X, BADGE_Y
    corner = image[top:, left:]
    corner = paint(corner, RIM, cover(_circle(xs, ys, cx, cy, BADGE_R + RIM_W)))
    corner = paint(corner, BADGE, cover(_circle(xs, ys, cx, cy, BADGE_R)))
    out = image.copy()
    out[top:, left:] = paint(corner, GLYPH, cover(_headset(xs, ys, cx, cy)))
    return out


def paint(image: Any, rgb: tuple[float, float, float], coverage: Any) -> Any:
    """A colour laid over an RGBA float image where `coverage` (0..1) says."""
    import numpy as np

    a = coverage[..., None]
    alpha = image[..., 3:4] * (1 - a) + a
    color = image[..., :3] * image[..., 3:4] * (1 - a) + np.array(rgb, np.float32) * a
    out = image.copy()
    out[..., :3] = color / np.maximum(alpha, 1e-6)
    out[..., 3:4] = alpha
    return out


# ---------------------------------------------------------------- shapes (frame units)


def _circle(x: Any, y: Any, cx: float, cy: float, r: float) -> Any:
    import numpy as np

    return np.hypot(x - cx, y - cy) - r


def _box(x: Any, y: Any, cx: float, cy: float, hw: float, hh: float, r: float) -> Any:
    """A box of half-width hw and half-height hh with corners rounded by r."""
    import numpy as np

    qx, qy = np.abs(x - cx) - hw + r, np.abs(y - cy) - hh + r
    outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
    return outside + np.minimum(np.maximum(qx, qy), 0) - r


def _capsule(x: Any, y: Any, start: tuple[float, float], end: tuple[float, float], r: float) -> Any:
    """A line from start to end, r thick on each side, round ends."""
    import numpy as np

    px, py = x - start[0], y - start[1]
    bx, by = end[0] - start[0], end[1] - start[1]
    t = np.clip((px * bx + py * by) / (bx * bx + by * by), 0, 1)
    return np.hypot(px - bx * t, py - by * t) - r


def _headset(x: Any, y: Any, cx: float, cy: float) -> Any:
    """A headset: the band over the top, two ear cups, the microphone at the left cup."""
    import numpy as np

    band = np.abs(np.hypot(x - cx, y - cy - 4) - 30) - 5
    band = np.where(y > cy + 8, OUTSIDE, band)  # its top half only
    left, right = (_box(x, y, cx + side, cy + 12, 9, 15, 5) for side in (-30, 30))
    cups = np.minimum(left, right)
    boom = _capsule(x, y, (cx - 30, cy + 22), (cx - 8, cy + 34), 3.5)
    mic = np.minimum(boom, _circle(x, y, cx - 6, cy + 35, 6))
    return np.minimum(np.minimum(band, cups), mic)
