"""Where auto_supply's supply building goes: the shared placement. Moved here from copilot/bot.py
and copilot/macro/auto_supply.py (code audit, refactor batch 2); what it does is unchanged.

auto_supply asks for a spot (`placement_wanted`); after the pipeline the bot answers it
(`answer_placement`, an awaited query, so it runs outside on_step's timing and only when
wanted). The search point is `base_offset` from the start location, away from both the ramp and
the mineral line (`search_point`; Steven: in the main, away from the ramp). The spots are a grid
around it with SPOT_GAP (1 cell) of free ground between a supply building and every own
structure, mineral field and geyser (`spaced_spots`): depots stand in rows with lanes between
them, so they never close a pocket (2026-11-26: seven depots flush on a 2-cell grid walled an
SCV in; it stood idle 11 times from 7:12 to 9:39 and idle_worker could not get it out), never
stand in the path between a townhall and its minerals, and leave a production building's add-on
spot free. The game answers which of them can be placed (one `can_place` query for all), and
the nearest one is taken. Spots of depots ordered but not yet started are auto_supply's
`reserved`: they count as taken.

Race hook: an auto_supply with an async `find_spot(bot, near)` (`FindsSpot`) picks its own spot
(Protoss spreads its pylons: copilot/races/protoss_supply.py, protoss_placement.py) and may
fall back to the shared one, `CopilotBot.default_supply_spot`.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from copilot.macro.auto_supply import AutoSupply
from copilot.micro.geometry import add, normalize, scale, sub
from copilot.snapshot import BaseInfo, Point

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

    from copilot.bot import CopilotBot

__all__ = [
    "ADDON_MAKERS",
    "ADDON_OFFSET",
    "MAX_SPOTS",
    "MINING_LANE",
    "MINING_REACH",
    "SPOT_GAP",
    "FindsSpot",
    "Footprint",
    "answer_placement",
    "default_supply_spot",
    "footprints",
    "mining_lines",
    "search_point",
    "spaced_spots",
]

SPOT_GAP = 1.0  # cells of free ground around a supply building (the module docstring)
MAX_SPOTS = 64  # candidate spots in one placement query, nearest first
MINING_LANE = 1.5  # a spot this near the line from a townhall to its minerals is in the path
MINING_REACH = 12.0  # a mineral field this near a townhall is its (the path to it is kept)
# an add-on's spot: this far right and down of its building's center, 2x2 (burnysc2's
# addon_place); kept free next to a production building without one
ADDON_OFFSET = (2.5, -0.5)
ADDON_MAKERS = frozenset({"BARRACKS", "FACTORY", "STARPORT"})

Footprint = tuple[float, float, float]  # center x, y and half the side (a square)


@runtime_checkable
class FindsSpot(Protocol):
    """A race's auto_supply that picks its own spot (Protoss: ProtossSupply)."""

    async def find_spot(self, bot: CopilotBot, near: Point) -> Point | None: ...


# ------------------------------------------------------------------ the grid (pure)


def _to_segment(p: Point, a: Point, b: Point) -> float:
    ab = (b[0] - a[0], b[1] - a[1])
    length = ab[0] ** 2 + ab[1] ** 2
    t = 0.0 if length == 0 else ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / length
    t = max(0.0, min(1.0, t))
    return math.dist(p, (a[0] + t * ab[0], a[1] + t * ab[1]))


def spaced_spots(
    near: Point,
    size: float,
    reach: float,
    taken: list[Footprint],
    mining: Sequence[tuple[Point, Point]] = (),
    gap: float = SPOT_GAP,
) -> list[Point]:
    """Spots for a size x size building on a grid around `near` (pitch size + gap; centers on
    whole cells for an even size, half cells for an odd one, as the game places them), within
    `reach`, nearest first, at most MAX_SPOTS: each at least `gap` cells from every `taken`
    footprint and MINING_LANE plus its half from every (townhall, mineral) line in `mining`."""
    half = size / 2
    offset = 0.0 if round(size) % 2 == 0 else 0.5
    cx = round(near[0] - offset) + offset
    cy = round(near[1] - offset) + offset
    pitch = size + gap
    steps = int(reach // pitch)
    out: list[Point] = []
    for i in range(-steps, steps + 1):
        for j in range(-steps, steps + 1):
            p = (cx + i * pitch, cy + j * pitch)
            if math.dist(p, near) > reach:
                continue
            if any(max(abs(p[0] - x), abs(p[1] - y)) - half - h < gap for x, y, h in taken):
                continue
            if any(_to_segment(p, a, b) < half + MINING_LANE for a, b in mining):
                continue
            out.append(p)
    out.sort(key=lambda p: math.dist(p, near))
    return out[:MAX_SPOTS]


def search_point(base: BaseInfo, center: Point, offset: float) -> Point:
    """Where to look for a depot spot: `offset` (auto_supply's base_offset) from the start
    location, away from the mineral line and the ramp; toward the map's `center` when neither
    is known."""
    away = (0.0, 0.0)
    for p in (base.minerals, base.ramp):
        if p is not None:
            away = add(away, normalize(sub(base.start, p)) or (0.0, 0.0))
    direction = normalize(away)
    if direction is None:
        direction = normalize(sub(center, base.start)) or (1.0, 0.0)
    return add(base.start, scale(direction, offset))


# ------------------------------------------------------------------ the bot's part


def footprints(bot: BotAI) -> list[Footprint]:
    """What a supply building keeps its lane from: own structures on the ground (finished or
    not; a production building's add-on spot too), mineral fields and geysers."""
    out: list[Footprint] = []
    for s in bot.structures:
        radius = s.footprint_radius
        if s.is_flying or radius is None:
            continue
        x, y = s.position.x, s.position.y
        out.append((x, y, radius))
        if s.type_id.name in ADDON_MAKERS and not s.has_add_on:
            out.append((x + ADDON_OFFSET[0], y + ADDON_OFFSET[1], 1.0))
    out += [(m.position.x, m.position.y, 1.0) for m in bot.mineral_field]
    out += [(g.position.x, g.position.y, 1.5) for g in bot.vespene_geyser]
    return out


def mining_lines(bot: BotAI) -> list[tuple[Point, Point]]:
    """From each own townhall to each mineral field and geyser of its base: the path its
    workers walk."""
    out: list[tuple[Point, Point]] = []
    resources = [*bot.mineral_field, *bot.vespene_geyser]
    for hall in bot.townhalls:
        a = (hall.position.x, hall.position.y)
        for r in resources:
            if r.distance_to(hall) <= MINING_REACH:
                out.append((a, (r.position.x, r.position.y)))
    return out


async def default_supply_spot(bot: BotAI, supply: AutoSupply, near: Point) -> Point | None:
    """The shared placement: the nearest spot on a grid around `near` that keeps a lane to
    every own structure, mineral field and geyser, stays out of the mining paths and the
    add-on spots, is not `reserved` (depots ordered but not started yet), and that the game
    says can be placed."""
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2

    size = supply.race.supply_footprint  # a depot is 2x2
    taken = footprints(bot)
    taken += [(r[0], r[1], size / 2) for r in supply.reserved()]
    spots = spaced_spots(near, size, supply.supply.placement_distance, taken, mining_lines(bot))
    if not spots:
        return None
    placeable = await bot.can_place(UnitTypeId[supply.race.supply_item], [Point2(p) for p in spots])
    return next((p for p, ok in zip(spots, placeable, strict=False) if ok), None)


async def answer_placement(bot: CopilotBot) -> None:
    """auto_supply's `placement_wanted`, answered after the pipeline: the race's `find_spot`
    when it has one, otherwise the shared `bot.default_supply_spot`, near
    `bot.depot_search_point`; a `placement` event with the time it took. Read-only queries."""
    supply = bot.copilot.behaviors.get("auto_supply")
    if not isinstance(supply, AutoSupply) or not supply.placement_wanted:
        return
    if supply.placement is not None:
        return
    near = bot.depot_search_point(supply)
    started = time.perf_counter()
    if isinstance(supply, FindsSpot):
        supply.placement = await supply.find_spot(bot, near)
    else:
        supply.placement = await bot.default_supply_spot(supply, near)
    supply.placement_wanted = False
    bot.telemetry.emit(
        "placement",
        loop=bot.state.game_loop,
        near=near,
        spot=supply.placement,
        ms=round((time.perf_counter() - started) * 1000, 2),
    )
