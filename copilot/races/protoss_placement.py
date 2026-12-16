"""Protoss pylon placement: auto_supply's pylons spread out, so gateways fit (Steven,
2026-11-23: spread the probes' pylons out, not crowded together, or the gateways are hard to
place; his words are in config/races/protoss.yaml). Deviation 100 in docs/progress.md;
docs/races/protoss.md.

The shared placement (copilot/bot.py `default_supply_spot`: a grid around the depot search
point, a 1-cell lane around each) puts each new pylon one lane from the last. Terran depots
keep it. For
Protoss the bot asks `ProtossSupply.find_spot` instead, which uses this module. Only the
copilot's own pylons follow it. A pylon the human places is left where it is; it is one more
pylon to keep the spacing from, and one more structure.

The first pylon (none standing or planned) goes where the shared placement puts it
(`shared_first`; copilot/races/protoss_supply.py says why). From the second one on, a spot,
within `search_radius` of the search point, is a 2x2 pylon that:
  - is on the main's plateau (`main_area`: from the start location, same height; the first
    game showed spots below the main's cliff, in reach of the radius: the probe walked round
    by the ramp, its 8 s lease ran out, and the spot was given again and again);
  - is not a spot given `spot_tries` (2) times before that never got its pylon;
  - is buildable on the map's placement grid and on no cell of a structure: own and enemy
    buildings, finished or not, resources and rocks (footprints from the game data); and of
    the buildings planned: workers' build orders (the human's too) and pylons just ordered;
  - has `structure_gap` (1) free cells between it and any structure, so it does not hug one;
  - is at least `min_spacing` (6) from every other pylon (own, any progress, and planned);
    once the main has no spot that far, the spacing steps down by SPACING_STEP (1) to
    `min_spacing_floor` (4): a small main (Simple64's is 572 cells) takes five or six pylons
    6 apart, and the next ones are still not crowded;
  - is out of every townhall's mining area: `mining_clearance` (2.5) from each line from the
    townhall to a mineral field or geyser within MINING_REACH (the mineral line, gas paths);
  - is off the main ramp and its approach: `ramp_clearance` (4) from the line from the ramp's
    bottom to `ramp_approach` (5) past its top, into the main;
  - leaves room for `gateway_slots` (2) 3x3 gateways in its power field: centers within the
    power radius (from the API's power sources once a pylon stands; `power_radius` 6.5 until
    then), on usable cells (not taken, out of the mining area and the ramp's way), not on the
    pylon and not overlapping each other.
For each spacing, from `min_spacing` down, the `verify` (8) spots nearest to the search point
with room, then as many with only the spacing (later pylons are for supply), go to the game in
one batched placement query (`can_place`); the first it accepts is the spot. If it takes none,
a second query tries spots "packed": no spacing and no room, every other rule kept. If there is
still none, the shared placement decides, so this rule never causes a supply block. Each
answer is a `pylon_spot` telemetry event with its tier: room or spaced (at `min_spacing`),
closer (a lower spacing, `spacing` says which), packed, or shared.

Safe spots (deviation 295, copilot/macro/danger.py): `is_safe` (placement.spot_check)
turns away a spot near a building of ours lost lately or in a visible enemy's reach, in every
tier and for a repower pylon, before the game is asked; none left: None, as when the game
takes none.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from copilot.snapshot import Point, distance

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

Cell = tuple[int, int]
Segment = tuple[Point, Point, float]  # a, b, clearance

EPS = 1e-6
MINING_REACH = 10.0  # resources this close to a townhall are its mining area
SLOT_MARGIN = 0.25  # a gateway's center this far inside the power radius (no edge cases)
HEIGHT_TOLERANCE = 4  # terrain_height units (0-255; one cliff level is about 16): the plateau
START_CELLS = 3  # cells this close to the start location count as open (under the nexus)
SPACING_STEP = 1.0  # the spacing steps down by this once the main has no spot left


class PylonPlacementConfig(BaseModel):
    """config/races/protoss.yaml `pylon_placement`."""

    enabled: bool = True  # False: the shared placement (each pylon next to the last)
    min_spacing: float = Field(default=6.0, ge=0.0)  # center to center, from every other pylon
    min_spacing_floor: float = Field(default=4.0, ge=0.0)  # the main full: down to this, by 1
    power_radius: float = Field(default=6.5, gt=0.0)  # until the API shows one; 待核实 (6.5)
    gateway_slots: int = Field(default=2, ge=0)  # free 3x3 spots in the new pylon's field
    structure_gap: int = Field(default=1, ge=0)  # free cells between the pylon and a structure
    mining_clearance: float = Field(default=2.5, ge=0.0)  # from townhall-to-resource lines
    ramp_clearance: float = Field(default=4.0, ge=0.0)
    ramp_approach: float = Field(default=5.0, ge=0.0)  # past the ramp's top, into the main
    search_radius: int = Field(default=14, ge=2)  # around the depot search point
    verify: int = Field(default=8, ge=1)  # spots sent to the game in one placement query
    spot_tries: int = Field(default=2, ge=1)  # a spot given this often and never built: skip it
    shared_first: bool = True  # the first pylon (none standing or planned): the shared spot


def footprint_cells(center: Point, half: float) -> list[Cell]:
    """The grid cells under a square building of half-size `half` centered at `center`
    (2x2: center on integers, cells x-1 and x; 3x3: center on .5)."""
    x0, x1 = math.floor(center[0] - half + EPS), math.ceil(center[0] + half - EPS)
    y0, y1 = math.floor(center[1] - half + EPS), math.ceil(center[1] + half - EPS)
    return [(x, y) for x in range(x0, x1) for y in range(y0, y1)]


def box_cells(center: Point, half_x: float, half_y: float) -> list[Cell]:
    """Same for a rectangle (a mineral field is 2x1)."""
    x0, x1 = math.floor(center[0] - half_x + EPS), math.ceil(center[0] + half_x - EPS)
    y0, y1 = math.floor(center[1] - half_y + EPS), math.ceil(center[1] + half_y - EPS)
    return [(x, y) for x in range(x0, x1) for y in range(y0, y1)]


def segment_distance(p: Point, a: Point, b: Point) -> float:
    ax, ay = b[0] - a[0], b[1] - a[1]
    length2 = ax * ax + ay * ay
    if length2 <= EPS:
        return distance(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / length2))
    return distance(p, (a[0] + ax * t, a[1] + ay * t))


def _grid_offset(half: float) -> float:
    """Where a footprint's center sits on the grid: 0 for an even size, 0.5 for an odd one."""
    return 0.0 if round(2 * half) % 2 == 0 else 0.5


@dataclass
class Site:
    """What the planner needs to know about the map, read from the bot (`read_site`)."""

    buildable: Callable[[int, int], bool]  # the map's placement grid (no buildings)
    blocked: set[Cell]  # cells under a structure, standing or planned
    pylons: list[Point]  # own pylons (any progress) and planned ones
    keep_clear: list[Segment]  # the mining areas and the ramp's way
    power_radius: float
    pylon_half: float = 1.0
    gateway_half: float = 1.5
    area: frozenset[Cell] | None = None  # the main's plateau (`main_area`); None: anywhere
    avoid: list[Point] = field(default_factory=list)  # spots tried before, never built
    _usable: dict[Cell, bool] = field(default_factory=dict, repr=False)

    def usable(self, cell: Cell) -> bool:
        """In the main, buildable, not taken, and its center out of every keep-clear area."""
        known = self._usable.get(cell)
        if known is not None:
            return known
        ok = (
            (self.area is None or cell in self.area)
            and cell not in self.blocked
            and self.buildable(*cell)
        )
        if ok:
            center = (cell[0] + 0.5, cell[1] + 0.5)
            ok = all(segment_distance(center, a, b) >= c for a, b, c in self.keep_clear)
        self._usable[cell] = ok
        return ok


@dataclass(frozen=True)
class Candidate:
    spot: Point
    slots: int  # gateway spots found in its field (counted up to the setting)
    gap: float  # to the nearest other pylon (inf: none)
    room: bool  # slots >= gateway_slots
    spacing: float = 0.0  # the spacing it keeps (min_spacing, or a step below it)


def gateway_offsets(site: Site) -> list[Point]:
    """Gateway centers relative to a pylon center, inside the power radius, nearest first."""
    shift = _grid_offset(site.gateway_half) - _grid_offset(site.pylon_half)
    reach = site.power_radius - SLOT_MARGIN
    span = math.ceil(reach) + 1
    found = []
    for i in range(-span, span + 1):
        for j in range(-span, span + 1):
            d = (i + shift, j + shift)
            if math.hypot(*d) <= reach:
                found.append(d)
    return sorted(found, key=lambda d: (math.hypot(*d), d))


def count_slots(site: Site, spot: Point, want: int, offsets: list[Point]) -> int:
    """Gateway spots in the pylon's field, greedily and not overlapping, up to `want`."""
    if want <= 0:
        return 0
    own = set(footprint_cells(spot, site.pylon_half))
    taken: set[Cell] = set()
    count = 0
    for dx, dy in offsets:
        cells = footprint_cells((spot[0] + dx, spot[1] + dy), site.gateway_half)
        if any(c in own or c in taken for c in cells):
            continue
        if all(site.usable(c) for c in cells):
            taken.update(cells)
            count += 1
            if count >= want:
                break
    return count


def spacing_levels(cfg: PylonPlacementConfig) -> list[float]:
    """min_spacing, then SPACING_STEP less each time, down to the floor (at most min_spacing)."""
    floor = min(cfg.min_spacing_floor, cfg.min_spacing)
    levels = [cfg.min_spacing]
    while levels[-1] - SPACING_STEP >= floor - EPS:
        levels.append(levels[-1] - SPACING_STEP)
    if levels[-1] > floor + EPS:
        levels.append(floor)
    return levels


def spaced(site: Site, spot: Point, cfg: PylonPlacementConfig, floor: float) -> float | None:
    """The gap to the nearest other pylon if it is at least `floor` and the spot passes every
    other rule but the room; None if it does not."""
    gap = min((distance(spot, p) for p in site.pylons), default=math.inf)
    if gap < floor - EPS:
        return None
    if any(distance(spot, p) < 1.0 for p in site.avoid):
        return None
    cells = footprint_cells(spot, site.pylon_half)
    if not all(site.usable(c) for c in cells):
        return None
    ring = footprint_cells(spot, site.pylon_half + cfg.structure_gap)
    if any(c in site.blocked for c in ring):
        return None
    return gap


def candidates(
    site: Site,
    near: Point,
    cfg: PylonPlacementConfig,
    is_safe: Callable[[Point], bool] | None = None,
) -> list[Candidate]:
    """Spots by preference: for each spacing level from min_spacing down, those with room
    nearest to `near` first, then those without; at most `verify` of each. Stops once the top
    level has `verify` spots with room (enough for one query). Only safe ones (`is_safe`,
    deviation 295)."""
    shift = _grid_offset(site.pylon_half)
    r = cfg.search_radius
    cx, cy = round(near[0] - shift), round(near[1] - shift)
    spots = [
        (x + shift, y + shift)
        for x in range(cx - r, cx + r + 1)
        for y in range(cy - r, cy + r + 1)
        if distance((x + shift, y + shift), near) <= r
    ]
    spots.sort(key=lambda p: (distance(p, near), p))
    offsets = gateway_offsets(site)
    levels = spacing_levels(cfg)
    buckets: dict[float, tuple[list[Candidate], list[Candidate]]] = {lv: ([], []) for lv in levels}
    top_room = buckets[levels[0]][0]
    for spot in spots:
        gap = spaced(site, spot, cfg, levels[-1])
        if gap is None or (is_safe is not None and not is_safe(spot)):
            continue
        level = next(lv for lv in levels if gap >= lv - EPS)
        room, other = buckets[level]
        if len(room) >= cfg.verify:
            continue  # this level has enough; nearer ones came first
        slots = count_slots(site, spot, cfg.gateway_slots, offsets)
        found = Candidate(spot, slots, gap, slots >= cfg.gateway_slots, level)
        if found.room:
            room.append(found)
        elif len(other) < cfg.verify:
            other.append(found)
        if len(top_room) >= cfg.verify:
            break
    return [c for lv in levels for c in (*buckets[lv][0], *buckets[lv][1])]


def snap_center(p: Point | list[float], half: float) -> Point:
    """Where the game puts a building ordered at `p`: its center on the grid (a 2x2 on whole
    cells, a 3x3 on halves)."""
    off = _grid_offset(half)
    return (round(float(p[0]) - off) + off, round(float(p[1]) - off) + off)


def pairwise_min(points: list[Point]) -> float | None:
    """The smallest distance between any two of the points (None: fewer than two)."""
    best: float | None = None
    for i, p in enumerate(points):
        for q in points[i + 1 :]:
            d = distance(p, q)
            best = d if best is None or d < best else best
    return best


# ------------------------------------------------------------------ reading the bot


def _footprint(bot: CopilotBot, unit: Any) -> tuple[float, float]:
    """Half-sizes (x, y) of a structure, resource or rock from the game data."""
    if unit.is_mineral_field:
        return 1.0, 0.5  # 2x1
    half = unit.footprint_radius
    if half is None:  # rich assimilators, rocks: the geyser's 3x3, or the unit's radius
        half = 1.5 if unit.is_vespene_geyser else max(0.5, round(unit.radius * 2) / 2)
    return float(half), float(half)


def read_site(
    bot: CopilotBot,
    cfg: PylonPlacementConfig,
    pylon_types: frozenset[str],
    reserved: list[Point],
    area: frozenset[Cell] | None = None,
    avoid: list[Point] | None = None,
) -> Site:
    """The planner's view of the map: read-only, no request."""
    from sc2.ids.unit_typeid import UnitTypeId

    grid = bot.game_info.placement_grid.data_numpy  # [y, x]
    height, width = grid.shape

    def buildable(x: int, y: int) -> bool:
        return 0 <= x < width and 0 <= y < height and bool(grid[y, x])

    blocked: set[Cell] = set()
    for unit in (
        *bot.structures,
        *bot.enemy_structures,
        *bot.mineral_field,
        *bot.vespene_geyser,
        *bot.destructables,
    ):
        if unit.is_flying:
            continue
        hx, hy = _footprint(bot, unit)
        blocked.update(box_cells((unit.position.x, unit.position.y), hx, hy))

    pylons = [(u.position.x, u.position.y) for u in bot.structures if u.type_id.name in pylon_types]
    pylon_ability = bot.game_data.units[UnitTypeId.PYLON.value].creation_ability
    pylon_build = pylon_ability.id.value if pylon_ability is not None else -1
    for worker in bot.workers:  # planned buildings: build orders with a point (human's too)
        for order in worker._proto.orders:
            if not order.HasField("target_world_space_pos"):
                continue
            ability = bot.game_data.abilities.get(order.ability_id)
            half = ability._proto.footprint_radius if ability is not None else 0.0
            if half <= 0:
                continue
            point = (order.target_world_space_pos.x, order.target_world_space_pos.y)
            blocked.update(footprint_cells(point, half))
            if order.ability_id == pylon_build:
                pylons.append(point)
    pylon_half = _type_half(bot, UnitTypeId.PYLON, 1.0)
    for spot in reserved:  # ordered by auto_supply, not seen as an order yet
        blocked.update(footprint_cells(spot, pylon_half))
        pylons.append(spot)

    keep_clear: list[Segment] = []
    resources = [*bot.mineral_field, *bot.vespene_geyser]
    for hall in bot.townhalls:
        h = (hall.position.x, hall.position.y)
        for res in resources:
            if res.distance_to(hall) <= MINING_REACH:
                keep_clear.append((h, (res.position.x, res.position.y), cfg.mining_clearance))
    ramp = _ramp_way(bot, cfg)
    if ramp is not None:
        keep_clear.append(ramp)

    return Site(
        buildable=buildable,
        blocked=blocked,
        pylons=pylons,
        keep_clear=keep_clear,
        power_radius=power_radius(bot, cfg, pylon_types),
        pylon_half=pylon_half,
        gateway_half=_type_half(bot, UnitTypeId.GATEWAY, 1.5),
        area=area,
        avoid=list(avoid or []),
    )


def any_pylon(bot: CopilotBot, pylon_types: frozenset[str], reserved: list[Point]) -> bool:
    """A pylon stands (any progress), is planned (a worker's pylon build order, the human's
    too) or was just ordered by auto_supply (`reserved`). Read-only, no request."""
    if reserved or any(u.type_id.name in pylon_types for u in bot.structures):
        return True
    from sc2.ids.ability_id import AbilityId

    build = AbilityId.PROTOSSBUILD_PYLON.value
    return any(o.ability_id == build for w in bot.workers for o in w._proto.orders)


def _type_half(bot: CopilotBot, type_id: Any, default: float) -> float:
    try:
        half = bot.game_data.units[type_id.value].footprint_radius
    except KeyError:
        half = None
    return float(half) if half else default


def _ramp_way(bot: CopilotBot, cfg: PylonPlacementConfig) -> Segment | None:
    """From the main ramp's bottom to `ramp_approach` past its top (None: no ramp found)."""
    try:
        ramp = bot.main_base_ramp
        top, bottom = ramp.top_center, ramp.bottom_center
    except Exception:  # some maps have no ramp burnysc2 can find
        return None
    dx, dy = top.x - bottom.x, top.y - bottom.y
    length = math.hypot(dx, dy) or 1.0
    end = (top.x + dx / length * cfg.ramp_approach, top.y + dy / length * cfg.ramp_approach)
    return (bottom.x, bottom.y), end, cfg.ramp_clearance


def power_radius(bot: CopilotBot, cfg: PylonPlacementConfig, pylon_types: frozenset[str]) -> float:
    """A pylon's power radius as the API reports it (rule 3); the setting until one stands."""
    tags = {u.tag for u in bot.structures if u.type_id.name in pylon_types}
    radii = [s.radius for s in bot.state.psionic_matrix.sources if s.unit_tag in tags]
    return max(radii) if radii else cfg.power_radius


def main_area(bot: CopilotBot) -> frozenset[Cell]:
    """The cells of the main's plateau: from the start location, through pathable or buildable
    cells within HEIGHT_TOLERANCE of its height (the ramp's slope and the low ground stop it).
    Static: read once a game."""
    heights = bot.game_info.terrain_height.data_numpy  # [y, x]
    place = bot.game_info.placement_grid.data_numpy
    path = bot.game_info.pathing_grid.data_numpy
    rows, cols = heights.shape
    sx, sy = math.floor(bot.start_location.x), math.floor(bot.start_location.y)
    level = int(heights[sy, sx])
    seen = {(sx, sy)}
    todo = [(sx, sy)]
    while todo:
        x, y = todo.pop()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if (nx, ny) in seen or not (0 <= nx < cols and 0 <= ny < rows):
                continue
            near_start = abs(nx - sx) <= START_CELLS and abs(ny - sy) <= START_CELLS
            open_cell = bool(place[ny, nx]) or bool(path[ny, nx]) or near_start
            if open_cell and abs(int(heights[ny, nx]) - level) <= HEIGHT_TOLERANCE:
                seen.add((nx, ny))
                todo.append((nx, ny))
    return frozenset(seen)


async def find_pylon_spot(
    bot: CopilotBot,
    near: Point,
    cfg: PylonPlacementConfig,
    pylon_types: frozenset[str],
    reserved: list[Point],
    area: frozenset[Cell] | None = None,
    avoid: list[Point] | None = None,
    is_safe: Callable[[Point], bool] | None = None,
) -> tuple[Point | None, dict[str, Any]]:
    """The spot (None: none by the rule) and what the `pylon_spot` event records. Tiers, each
    `verify` spots at most, best first: "room" (every rule), "spaced" (no gateway room), and,
    only if the game took none of those, "packed" (no spacing either; still in the main, out of
    the mining area and the ramp's way, not hugging a building). Only spots `is_safe` takes
    (the module docstring) are asked."""
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2

    started = time.perf_counter()
    site = read_site(bot, cfg, pylon_types, reserved, area, avoid)
    ranked = candidates(site, near, cfg, is_safe)
    full = [c for c in ranked if c.spacing >= cfg.min_spacing - EPS]
    info: dict[str, Any] = {
        "near": (round(near[0], 1), round(near[1], 1)),
        "power_radius": site.power_radius,
        "pylons": len(site.pylons),
        "with_room": sum(1 for c in full if c.room),
        "spaced_only": sum(1 for c in full if not c.room),
        "closer": len(ranked) - len(full),
    }
    refused = 0
    chosen: tuple[str, Candidate] | None = None
    tiers = [[(_tier(c, cfg), c) for c in ranked]]
    for i in range(2):
        if i == 1:  # the game took none: drop the spacing and the room
            packed = cfg.model_copy(
                update={"min_spacing": 0.0, "min_spacing_floor": 0.0, "gateway_slots": 0}
            )
            tiers.append(
                [("packed", c) for c in candidates(site, near, packed, is_safe)[: cfg.verify]]
            )
        batch = tiers[i]
        if not batch:
            continue
        answers = await bot.can_place(UnitTypeId.PYLON, [Point2(c.spot) for _, c in batch])
        for entry, ok in zip(batch, answers, strict=False):
            if ok:
                chosen = entry
                break
            refused += 1
        if chosen is not None:
            break
    info["refused_by_game"] = refused
    info["ms"] = round((time.perf_counter() - started) * 1000, 2)
    if chosen is None:
        info.update(spot=None, tier="none")
        return None, info
    tier, best = chosen
    gap = None if math.isinf(best.gap) else round(best.gap, 2)
    info.update(spot=best.spot, tier=tier, slots=best.slots, gap=gap, spacing=best.spacing)
    return best.spot, info


def _tier(c: Candidate, cfg: PylonPlacementConfig) -> str:
    if c.spacing < cfg.min_spacing - EPS:
        return "closer"
    return "room" if c.room else "spaced"


async def repower_spot(
    bot: CopilotBot,
    targets: list[Point],
    cfg: PylonPlacementConfig,
    margin: float,
    pylon_types: frozenset[str],
    reserved: list[Point],
    is_safe: Callable[[Point], bool] | None = None,
) -> tuple[Point | None, dict[str, Any]]:
    """A pylon spot that powers again as many of `targets` (centers of buildings that lost
    their power) as it can: each within the power radius - `margin` of it. Buildable, on no
    structure, out of the mining area and the ramp's way (the spacing, the room and the main's
    plateau do not count here: the buildings are where they are), safe (`is_safe`). The nearest to
    their middle of those that cover the most; the first of the best `verify` the game
    accepts."""
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2

    started = time.perf_counter()
    site = read_site(bot, cfg, pylon_types, reserved)
    reach = site.power_radius - margin
    middle = (sum(t[0] for t in targets) / len(targets), sum(t[1] for t in targets) / len(targets))
    shift = _grid_offset(site.pylon_half)
    span = math.ceil(reach)
    seen: set[Point] = set()
    scored: list[tuple[int, float, Point]] = []
    for t in targets:
        for i in range(-span, span + 1):
            for j in range(-span, span + 1):
                spot = (round(t[0]) + i + shift, round(t[1]) + j + shift)
                if spot in seen:
                    continue
                seen.add(spot)
                cover = sum(1 for b in targets if distance(spot, b) <= reach)
                if cover == 0:
                    continue
                if not all(site.usable(c) for c in footprint_cells(spot, site.pylon_half)):
                    continue
                if is_safe is not None and not is_safe(spot):
                    continue
                scored.append((-cover, distance(spot, middle), spot))
    scored.sort()
    top = scored[: cfg.verify]
    info: dict[str, Any] = {"targets": len(targets), "candidates": len(scored)}
    chosen: tuple[int, float, Point] | None = None
    if top:
        answers = await bot.can_place(UnitTypeId.PYLON, [Point2(s) for _, _, s in top])
        for entry, ok in zip(top, answers, strict=False):
            if ok:
                chosen = entry
                break
    info["ms"] = round((time.perf_counter() - started) * 1000, 2)
    if chosen is None:
        info.update(spot=None, tier="none")
        return None, info
    info.update(spot=chosen[2], tier="repower", covers=-chosen[0])
    return chosen[2], info
