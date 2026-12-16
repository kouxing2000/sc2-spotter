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

The grid reaches `placement_distance` (12) from the search point; none placeable there, a wider
ring out to `placement_distance_max` (24), one more query (deviation 285): only spots at the
main's level (the start location's terrain height, give or take LEVEL_GAP: no depot below the
cliff) and at least RAMP_CLEAR from the main ramp's top. 2026-12-14, r3-terran-111: the area
within 12 held 12 depots (a building of the player's took 5 of the spots), from 7:12 every ask
found none, money held from 7:18, supply blocked 8 s at 126 of 126; 23 Terran simtests since
11-26 had run out the same way at 11 to 17 depots. No spot anywhere: the next ask ASK_AGAIN_S
later (that game asked 544 times in 49 s, every step).

Race hook: an auto_supply with an async `find_spot(bot, near)` (`FindsSpot`) picks its own spot
(Protoss spreads its pylons: copilot/races/protoss_supply.py, protoss_placement.py) and may
fall back to the shared one, `CopilotBot.default_supply_spot`.

auto_step (copilot/macro/auto_step.py, 2026-11-27) asks the same way (`wanted`), answered after
auto_supply's (`answer_step`): a building on the same grid with lanes around the depot search
point, its own size (the game data's footprint), the add-on spot of a barracks, factory or
starport free too, a Protoss one within a finished pylon's power field; a townhall at the next
expansion (burnysc2's get_next_expansion); a warp-in at a spot by a pylon with a warp gate whose
warp-in the game offers now.

Safe spots (deviation 295; Steven, 2026-12-14: "如果我们的建筑能被敌人轻易打到, 我们的农民却一直
孜孜不倦地在同一个位置修房子"): every building spot above (the supply building's, both rings, a
race's own, auto_step's building and townhall) is first put to the copilot's Danger
(copilot/macro/danger.py, `spot_check`): none within macro.placement.avoid_radius of a building
of ours lost in the last avoid_lost_s, none within reach of a visible enemy that hits ground.
Those are not asked of the game. No safe spot in the first ring: the wider ring (its safe
spots); none there either: None, asked again ASK_AGAIN_S later (auto_step: its own wait),
never an unsafe spot. The placement event counts the spots turned away (`unsafe`). A warp-in is
a unit, not a building: not checked.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from copilot.config import seconds_to_loops
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.danger import GROUND_CASTS, Danger, SpotCheck
from copilot.micro.geometry import add, normalize, scale, sub
from copilot.snapshot import BaseInfo, Point

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

    from copilot.bot import CopilotBot

__all__ = [
    "ADDON_MAKERS",
    "ADDON_OFFSET",
    "ASK_AGAIN_S",
    "LEVEL_GAP",
    "MAX_SPOTS",
    "MINING_LANE",
    "MINING_REACH",
    "RAMP_CLEAR",
    "SPOT_GAP",
    "TOWNHALL_HALF",
    "WIDER_SPOTS",
    "FindsSpot",
    "Footprint",
    "answer_placement",
    "answer_step",
    "building_spot",
    "danger_of",
    "default_supply_spot",
    "first_placeable",
    "footprints",
    "mining_lines",
    "search_point",
    "spaced_spots",
    "spot_check",
    "wider_ring",
]

SPOT_GAP = 1.0  # cells of free ground around a supply building (the module docstring)
MAX_SPOTS = 64  # candidate spots in one placement query, nearest first
WIDER_SPOTS = 256  # the wider ring's query (24 cells at a pitch of 3: about 150 spots)
LEVEL_GAP = 1.0  # terrain z: a wider ring's spot this far from the start location's is off the main
RAMP_CLEAR = 6.0  # a wider ring's spot at least this far from the main ramp's top (no wall)
ASK_AGAIN_S = 2.0  # no supply spot anywhere: the next ask this much later
MINING_LANE = 1.5  # a spot this near the line from a townhall to its minerals is in the path
MINING_REACH = 12.0  # a mineral field this near a townhall is its (the path to it is kept)
# an add-on's spot: this far right and down of its building's center, 2x2 (burnysc2's
# addon_place); kept free next to a production building without one
ADDON_OFFSET = (2.5, -0.5)
ADDON_MAKERS = frozenset({"BARRACKS", "FACTORY", "STARPORT"})
POWER_RADIUS = 6.5  # a pylon's power field (unverified: burnysc2's PSIONIC_MATRIX_RANGE is 6.5)
NO_POWER = frozenset({"NEXUS", "PYLON", "ASSIMILATOR", "ASSIMILATORRICH"})
TOWNHALL_HALF = 2.5  # a townhall's footprint is 5 x 5 (the safe-spot check of an expansion)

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
    beyond: float = 0.0,
    most: int = MAX_SPOTS,
) -> list[Point]:
    """Spots for a size x size building on a grid around `near` (pitch size + gap; centers on
    whole cells for an even size, half cells for an odd one, as the game places them), within
    `reach` and farther than `beyond` (a ring), nearest first, at most `most`: each at least
    `gap` cells from every `taken` footprint and MINING_LANE plus its half from every
    (townhall, mineral) line in `mining`."""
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
            d = math.dist(p, near)
            if d > reach or (beyond > 0 and d <= beyond):
                continue
            if any(max(abs(p[0] - x), abs(p[1] - y)) - half - h < gap for x, y, h in taken):
                continue
            if any(_to_segment(p, a, b) < half + MINING_LANE for a, b in mining):
                continue
            out.append(p)
    out.sort(key=lambda p: math.dist(p, near))
    return out[:most]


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
    add-on spots, is not `reserved` (depots ordered but not started yet), is safe (`spot_check`,
    deviation 295) and that the game says can be placed; none within placement_distance: the
    wider ring (`wider_ring`), its safe spots."""
    size = supply.race.supply_footprint  # a depot is 2x2
    taken = footprints(bot)
    taken += [(r[0], r[1], size / 2) for r in supply.reserved()]
    lines = mining_lines(bot)
    cfg = supply.supply
    check = spot_check(bot, size / 2)
    spots = spaced_spots(near, size, cfg.placement_distance, taken, lines)
    found = await first_placeable(bot, supply.race.supply_item, _safe(spots, check))
    if found is not None or cfg.placement_distance_max <= cfg.placement_distance:
        return found
    ring = spaced_spots(
        near,
        size,
        cfg.placement_distance_max,
        taken,
        lines,
        beyond=cfg.placement_distance,
        most=WIDER_SPOTS,
    )
    return await first_placeable(bot, supply.race.supply_item, _safe(wider_ring(bot, ring), check))


def danger_of(bot: Any) -> Danger | None:
    """The copilot's Danger while macro.placement.safe is on (None: off, or a test's bot
    without a copilot). Its ground casts' ranges come from the game data the first time."""
    danger = getattr(getattr(bot, "copilot", None), "danger", None)
    if not isinstance(danger, Danger) or not danger.cfg.safe:
        return None
    if not danger.casts_read:
        from sc2.ids.ability_id import AbilityId

        from copilot.micro.cast import cast_range

        danger.casts_read = True
        for name, ability in GROUND_CASTS.items():
            found = cast_range(bot, AbilityId[ability].value)
            if found is not None:
                danger.casts[name] = found
    return danger


def spot_check(bot: Any, half: float) -> SpotCheck | None:
    """The judge of one query for a building `half` wide (copilot/macro/danger.py): the lost
    spots and the enemies in this step's snapshot. None: no check (danger_of)."""
    danger = danger_of(bot)
    if danger is None:
        return None
    return danger.check(getattr(bot.copilot, "last_snapshot", None), half)


def _safe(spots: list[Point], check: SpotCheck | None) -> list[Point]:
    return spots if check is None else check.keep(spots)


def _fresh_counts(bot: Any) -> Danger | None:
    """A new query: the Danger's counts of spots turned away start from none."""
    danger = danger_of(bot)
    if danger is not None:
        danger.fresh_counts()
    return danger


def _unsafe(danger: Danger | None) -> dict[str, int]:
    """For the placement event: the spots turned away by reason ({} when none)."""
    return dict(danger.counts) if danger is not None else {}


def wider_ring(bot: BotAI, spots: list[Point]) -> list[Point]:
    """The wider ring's spots in the main (the module docstring): at the start location's
    level (terrain z within LEVEL_GAP) and RAMP_CLEAR or more from the main ramp's top."""
    from sc2.position import Point2

    level = bot.get_terrain_z_height(bot.start_location)
    try:
        top = bot.main_base_ramp.top_center
        ramp: Point | None = (top.x, top.y)
    except Exception:  # some maps have no ramp burnysc2 can find (bot._base_info)
        ramp = None
    return [
        p
        for p in spots
        if abs(bot.get_terrain_z_height(Point2(p)) - level) <= LEVEL_GAP
        and (ramp is None or math.dist(p, ramp) >= RAMP_CLEAR)
    ]


async def first_placeable(bot: BotAI, item: str, spots: list[Point]) -> Point | None:
    """The first of `spots` the game says `item` can be placed at (one query for all)."""
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2

    if not spots:
        return None
    placeable = await bot.can_place(UnitTypeId[item], [Point2(p) for p in spots])
    return next((p for p, ok in zip(spots, placeable, strict=False) if ok), None)


async def answer_placement(bot: CopilotBot) -> None:
    """auto_supply's `placement_wanted`, then auto_step's `wanted` (answer_step)."""
    await answer_supply(bot)
    await answer_step(bot)


async def answer_supply(bot: CopilotBot) -> None:
    """auto_supply's `placement_wanted`, answered after the pipeline: the race's `find_spot`
    when it has one, otherwise the shared `bot.default_supply_spot`, near
    `bot.depot_search_point`; a `placement` event with the time it took and the spots turned
    away as unsafe (`unsafe`, deviation 295). Read-only queries. None found: not asked again
    before ASK_AGAIN_S (`ask_after`)."""
    supply = bot.copilot.behaviors.get("auto_supply")
    if not isinstance(supply, AutoSupply) or not supply.placement_wanted:
        return
    if supply.placement is not None or bot.state.game_loop < supply.ask_after:
        return
    near = bot.depot_search_point(supply)
    started = time.perf_counter()
    danger = _fresh_counts(bot)
    own = isinstance(supply, FindsSpot)  # Protoss spreads its pylons: its own distances
    if isinstance(supply, FindsSpot):
        supply.placement = await supply.find_spot(bot, near)
    else:
        supply.placement = await bot.default_supply_spot(supply, near)
    spot = supply.placement
    supply.placement_wanted = False
    if spot is None:
        supply.ask_after = bot.state.game_loop + seconds_to_loops(ASK_AGAIN_S)
    reach = supply.supply.placement_distance
    wider = not own and spot is not None and math.dist(spot, near) > reach
    bot.telemetry.emit(
        "placement",
        loop=bot.state.game_loop,
        near=near,
        spot=spot,
        wider=wider,  # the wider ring's (deviation 285)
        unsafe=_unsafe(danger),  # spots turned away: {"lost": n, "enemy": m} (deviation 295)
        ms=round((time.perf_counter() - started) * 1000, 2),
    )


async def answer_step(bot: CopilotBot) -> None:
    """auto_step's `wanted` (module docstring): its `spot` (and for a warp-in `spot_unit`), or
    None, after which it waits a moment before it asks again; a `placement` event (`unsafe`:
    the spots turned away, deviation 295). Read-only queries. The next expansion while it is
    not safe: None (it waits)."""
    from copilot.macro.auto_step import AutoStep

    step = bot.copilot.behaviors.get("auto_step")
    if not isinstance(step, AutoStep) or step.wanted is None or step.spot is not None:
        return
    want = step.wanted
    started = time.perf_counter()
    danger = _fresh_counts(bot)
    unit: int | None = None
    if want.how == "expand":
        found = await bot.get_next_expansion()
        spot = (found.x, found.y) if found is not None else None
        check = spot_check(bot, TOWNHALL_HALF)
        if spot is not None and check is not None and not check(spot):
            spot = None
    elif want.how == "warp":
        spot, unit = await warp_spot(bot, want.ability)
    else:
        spot = await building_spot(bot, want.item, step.step_cfg.placement_distance)
    step.spot, step.spot_unit = spot, unit
    if spot is None:
        step.no_spot(bot.state.game_loop)
    bot.telemetry.emit(
        "placement",
        loop=bot.state.game_loop,
        item=want.item,
        spot=spot,
        unsafe=_unsafe(danger),
        ms=round((time.perf_counter() - started) * 1000, 2),
    )


def pylons(bot: BotAI) -> list[Point]:
    """Finished pylons, the one nearest the start location first."""
    start = bot.start_location
    ready = [s for s in bot.structures if s.type_id.name == "PYLON" and s.is_ready]
    ready.sort(key=lambda s: s.distance_to(start))
    return [(s.position.x, s.position.y) for s in ready]


async def building_spot(bot: BotAI, item: str, reach: float) -> Point | None:
    """A spot for `item` on the grid with lanes (spaced_spots), its own size, near the depot
    search point (Protoss: its pylons, each spot in one's power field), safe (`spot_check`,
    deviation 295); a production building that takes an add-on keeps the add-on spot
    placeable too."""
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2

    type_id = UnitTypeId[item]
    data = bot.game_data.units.get(type_id.value)
    radius = getattr(data, "footprint_radius", None) if data is not None else None
    size = 2 * radius if radius else 3.0
    taken = footprints(bot)
    lines = mining_lines(bot)
    powered = bot.race.name.lower() == "protoss" and item not in NO_POWER
    if powered:
        fields = pylons(bot)
        spots = [
            p
            for near in fields[:3]
            for p in spaced_spots(near, size, POWER_RADIUS, taken, lines)
            if any(math.dist(p, f) + size / 2 <= POWER_RADIUS for f in fields)
        ]
    else:
        supply = bot.copilot.behaviors.get("auto_supply")  # type: ignore[attr-defined]
        if isinstance(supply, AutoSupply):
            near = bot.depot_search_point(supply)  # type: ignore[attr-defined]
        else:
            near = (bot.start_location.x, bot.start_location.y)
        spots = spaced_spots(near, size, reach, taken, lines)
    spots = _safe(spots, spot_check(bot, size / 2))
    if not spots:
        return None
    placeable = await bot.can_place(type_id, [Point2(p) for p in spots])
    spots = [p for p, ok in zip(spots, placeable, strict=False) if ok]
    if item in ADDON_MAKERS and spots:
        addons = [Point2((p[0] + ADDON_OFFSET[0], p[1] + ADDON_OFFSET[1])) for p in spots]
        free = await bot.can_place(UnitTypeId.SUPPLYDEPOT, addons)  # a 2x2, as burnysc2 does
        spots = [p for p, ok in zip(spots, free, strict=False) if ok]
    return spots[0] if spots else None


async def warp_spot(bot: BotAI, ability: int) -> tuple[Point | None, int | None]:
    """A warp gate whose warp-in (`ability`) the game offers now, and a spot by a pylon for it
    (burnysc2's find_placement with the warp-in ability)."""
    from sc2.ids.ability_id import AbilityId
    from sc2.position import Point2

    gates = [s for s in bot.structures if s.type_id.name == "WARPGATE" and s.is_ready]
    fields = pylons(bot)
    if not gates or not fields:
        return None, None
    offered = await bot.get_available_abilities(gates)
    warp = AbilityId(ability)
    gate = next((g for g, can in zip(gates, offered, strict=False) if warp in can), None)
    if gate is None:
        return None, None
    found = await bot.find_placement(AbilityId(ability), Point2(fields[0]), placement_step=1)
    return ((found.x, found.y) if found is not None else None), gate.tag
