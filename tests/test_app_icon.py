"""The copilot's icon (copilot/app_icon.py, deviation 354): StarCraft II's made gold, with a
green badge holding a white headset at the bottom right. Flat test pictures, never the game's."""

from __future__ import annotations

import pytest

from copilot.app_icon import BADGE, BADGE_R, BADGE_X, BADGE_Y, RIM, RIM_W, copilot_icon, gold
from copilot.images import ICON_SIZE, Picture


def flat(rgba: tuple[int, int, int, int], size: int = 256) -> Picture:
    return Picture(size, size, bytes(rgba) * (size * size))


def pixel(picture: Picture, x: float, y: float) -> tuple[int, ...]:
    return tuple(int(v) for v in picture.array()[int(y), int(x)])


def near(got: tuple[int, ...], want: tuple[float, ...], slack: int = 2) -> bool:
    return all(abs(g - round(w * 255)) <= slack for g, w in zip(got, want, strict=False))


STEEL = (90, 130, 180, 255)  # about the blue of StarCraft II's icon


def test_the_icon_is_gold_away_from_the_badge() -> None:
    icon = copilot_icon(flat(STEEL))
    assert (icon.width, icon.height) == (ICON_SIZE, ICON_SIZE)
    r, g, b, a = pixel(icon, 60, 60)
    assert r > g > b and r > 150 and a == 255  # blue made gold, still opaque


def test_gold_keeps_brightness_and_alpha() -> None:
    import numpy as np

    grey = [[0.1, 0.1, 0.1, 1.0], [0.5, 0.5, 0.5, 0.4], [0.9, 0.9, 0.9, 0.0]]
    shades = np.array([grey], np.float32)
    out = gold(shades)
    assert list(out[0, :, 3]) == pytest.approx([1.0, 0.4, 0.0])
    brightness = out[0, :, :3].sum(axis=-1)
    assert brightness[0] < brightness[1] < brightness[2]  # darker stays darker


def test_the_badge_rim_and_headset() -> None:
    icon = copilot_icon(flat(STEEL))
    assert near(pixel(icon, BADGE_X, BADGE_Y), BADGE)  # the middle: green (inside the band)
    assert near(pixel(icon, BADGE_X, BADGE_Y + 4 - 30), (1.0, 1.0, 1.0))  # the band's top: white
    assert near(pixel(icon, BADGE_X - 30, BADGE_Y + 12), (1.0, 1.0, 1.0))  # the left cup
    rim = pixel(icon, BADGE_X + BADGE_R + RIM_W / 2, BADGE_Y)
    assert near(rim, RIM) and rim[3] == 255


def test_the_badge_shows_where_the_icon_is_see_through() -> None:
    icon = copilot_icon(flat((0, 0, 0, 0)))
    assert pixel(icon, 10, 10)[3] == 0  # the icon's transparent corner stays so
    assert near(pixel(icon, BADGE_X, BADGE_Y), (*BADGE, 1.0))  # the badge is opaque on it


def test_any_size_comes_out_as_a_256_square() -> None:
    small = copilot_icon(flat(STEEL, 32))
    assert (small.width, small.height) == (ICON_SIZE, ICON_SIZE)
    assert near(pixel(small, BADGE_X, BADGE_Y), BADGE)
    wide = copilot_icon(Picture(200, 100, bytes(STEEL) * 20000))  # padded: the top is clear
    assert (wide.width, wide.height) == (ICON_SIZE, ICON_SIZE) and pixel(wide, 128, 10)[3] == 0
