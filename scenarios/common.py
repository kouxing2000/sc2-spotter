"""Helpers shared by the scenarios: finding open ground, spawn points, debug owners."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Literal, cast

from sc2.position import Point2

if TYPE_CHECKING:
    from copilot.bot import CopilotBot


def find_pathable(bot: CopilotBot, near: Point2, max_radius: int = 12) -> Point2:
    """The pathable grid point closest to `near` (rings of growing radius)."""
    if bot.in_pathing_grid(near):
        return near
    for r in range(1, max_radius + 1):
        for i in range(16):
            a = 2 * math.pi * i / 16
            p = Point2((near.x + r * math.cos(a), near.y + r * math.sin(a)))
            if bot.in_map_bounds(p) and bot.in_pathing_grid(p):
                return p
    raise RuntimeError(f"no pathable ground within {max_radius} of {near}")


# The gate runs (no `toward`) were measured with this order: +x, then -x (taken on Simple64).
SPAWN_DIRECTIONS_DEG = (0, 180, 90, 270, 45, 135, 225, 315)
# The drill fans out from `toward` (the map center) so banelings do not come from the base side.
TOWARD_DIRECTIONS_DEG = (0, 45, -45, 90, -90, 135, -135, 180)


def spawn_spot(bot: CopilotBot, center: Point2, gap: float, toward: Point2 | None = None) -> Point2:
    """A point exactly `gap` from center with pathable ground all the way between, so the
    banelings charge straight in (a nudged or walled-off spot changes the test: the first runs'
    "6.0" was really 7.0). Directions are tried from `toward` (or +x) round the compass."""
    base = 0.0
    if toward is not None and toward.distance_to(center) > 0.5:
        base = math.degrees(math.atan2(toward.y - center.y, toward.x - center.x))
    steps = max(2, int(gap / 0.5))
    directions = TOWARD_DIRECTIONS_DEG if toward is not None else SPAWN_DIRECTIONS_DEG
    for offset in directions:
        a = math.radians(base + offset)
        spot = Point2((center.x + gap * math.cos(a), center.y + gap * math.sin(a)))
        line = [
            Point2(
                (
                    center.x + (spot.x - center.x) * i / steps,
                    center.y + (spot.y - center.y) * i / steps,
                )
            )
            for i in range(steps + 1)
        ]
        if all(bot.in_map_bounds(p) and bot.in_pathing_grid(p) for p in line):
            return spot
    raise RuntimeError(f"no open straight line of length {gap} from {center}")


def player(player_id: int) -> Literal[1, 2]:
    """debug_create_unit's owner argument (a 1v1 game has players 1 and 2)."""
    if player_id not in (1, 2):
        raise ValueError(f"player id {player_id} in a 1v1 game")
    return cast(Literal[1, 2], player_id)


def mean(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None
