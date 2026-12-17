"""What a map's ground looks like to you alone against two or three computers: a choke at the
natural to hold, rocks in the way, an island (Steven, 2026-12-15, `STEVEN` below; deviation 315).
Pure: it reads the dumps `copilot maps survey` writes (copilot/map_survey.py), starts no SC2.

Cells: the game's pathing grid, one cell a unit of map distance. A cell's clearance is its
distance to the nearest cell you cannot walk on (a 3-4 chamfer, `clearance`); a way's width at a
cell is 2 * clearance - 1 cells (a corridor of 3 free cells: 3).

Which start is ours is random (more starts than players on a 3v3 or 4v4 map, or a 2v2 map's
starts in pairs), so every start is measured as ours, every other one as a computer's:
  natural    the expansion nearest ours by ground (not our main's own)
  nat_exit   toward each other start: the narrowest point you must pass leaving the natural
             that way, within `zone` of the natural by ground (the widest way: the computers
             come by the widest). Measured only inside the zone, so their own ramp is not ours
  main_exit  the same from our main (its ramp, or a back door)
  island     no ground way to that start at all (rocks counted as passable: they can be broken)
  rocks      with every destructible rock gone: the natural's or the main's way out toward that
             start wider, or the ground way to it at least `rock_shorter` shorter: rocks block a
             way the computers would take
  near       the nearest other start by ground: on a 2v2 map one computer starts next door
  wall       buildable cells within WALL_REACH of the natural's narrowest point (a wall needs
             room for buildings)
Per map, the worst start of ours decides (`MapReport.worst`): you cannot choose it.

Since deviation 359 each launch pins the start locations: our side on one side of the map, every
enemy on the other (copilot/start_pins.py; which side is ours is drawn too). A 1v2, and a 1v3 on
six or eight start locations, has every computer across: the map's `across` line measures each
side's starts against the other side's only (every way the map splits in two: `tied_sides`), and
fits `far` when the nearest computer is at least rules.far_min by ground. Such a lineup fits a
map that fits either way (`Table.fits`); a 1v3 on four start locations has one computer on your
side, and only the first verdict counts.
"""

from __future__ import annotations

import base64
import heapq
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from copilot.config import TEAM_SIDES

Point = tuple[float, float]
STEVEN = (  # his words
    "我希望我们可以选一些特定的地图，不是所有地图都适合一打多的。我不是讲过吗？"
    "要有路口可守的，或者有障碍物可挡路的，或者就是岛图"
)
INF = math.inf
ORTH, DIAG = 1.0, math.sqrt(2.0)
NEIGHBORS = ((1, 0, ORTH), (-1, 0, ORTH), (0, 1, ORTH), (0, -1, ORTH),
             (1, 1, DIAG), (1, -1, DIAG), (-1, 1, DIAG), (-1, -1, DIAG))  # fmt: skip
OWN_BASE = 8.0  # an expansion this close to a start is that start's own
WALL_REACH = 5.0  # buildable cells this close to a choke: room for a wall
HOME = 7.0  # cells this close to the source by ground do not count: its town hall, its minerals


@dataclass(frozen=True)
class Terrain:
    """One map's dump: grids indexed [y, x]."""

    name: str
    pathable: np.ndarray  # bool
    buildable: np.ndarray  # bool
    height: np.ndarray  # uint8
    starts: tuple[tuple[float, float], ...]  # every start location, the dump's own first
    expansions: tuple[tuple[float, float], ...]
    rocks: tuple[tuple[float, float, float], ...]  # x, y, radius


def _grid(raw: dict[str, Any]) -> np.ndarray:
    cells = np.frombuffer(base64.b64decode(raw["cells"]), dtype=np.uint8)
    return cells.reshape(int(raw["h"]), int(raw["w"]))


def is_rock(name: str) -> bool:
    """A destructible that blocks a way: rocks and debris (not the street lights, search lights
    and the unbuildable plates the dumps list with them: those you walk past or over)."""
    return ("ROCK" in name or "DEBRIS" in name) and "UNBUILDABLE" not in name


def load(path: Path) -> Terrain:
    raw = json.loads(path.read_text(encoding="utf-8"))
    pt = lambda p: (float(p[0]), float(p[1]))  # noqa: E731
    return Terrain(
        name=str(raw["map"]),
        pathable=_grid(raw["pathing"]) != 0,
        buildable=_grid(raw["placement"]) != 0,
        height=_grid(raw["height"]),
        starts=(pt(raw["start"]), *(pt(p) for p in raw["others"])),
        expansions=tuple(pt(p) for p in raw["expansions"]),
        rocks=tuple(
            (float(r["at"][0]), float(r["at"][1]), max(float(r["radius"]), float(r["footprint"])))
            for r in raw["rocks"]
            if is_rock(str(r["name"]))
        ),
    )


def rock_cells(shape: tuple[int, int], rocks: Sequence[tuple[float, float, float]]) -> np.ndarray:
    """The cells under the rocks: a cell whose center is within its radius plus half a cell."""
    ys, xs = np.mgrid[0 : shape[0], 0 : shape[1]]
    under = np.zeros(shape, dtype=bool)
    for x, y, r in rocks:
        under |= (xs + 0.5 - x) ** 2 + (ys + 0.5 - y) ** 2 <= (r + 0.5) ** 2
    return under


def clearance(pathable: np.ndarray) -> np.ndarray:
    """Each walkable cell's distance to the nearest cell you cannot walk on, center to center
    (exact, Euclidean); 0 on those."""
    h, w = pathable.shape
    blocked = ~pathable
    edge = np.zeros_like(blocked)  # blocked cells next to a walkable one: the nearest is one
    padded = np.pad(pathable, 1, constant_values=False)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                edge |= blocked & padded[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]
    out = np.zeros((h, w))
    by, bx = np.nonzero(edge)
    py, px = np.nonzero(pathable)
    if not len(by):
        out[pathable] = INF
        return out
    bxf, byf = bx.astype(np.float32), by.astype(np.float32)
    chunk = 1024
    for i in range(0, len(py), chunk):
        cy, cx = py[i : i + chunk].astype(np.float32), px[i : i + chunk].astype(np.float32)
        d2 = (cx[:, None] - bxf[None, :]) ** 2 + (cy[:, None] - byf[None, :]) ** 2
        out[py[i : i + chunk], px[i : i + chunk]] = np.sqrt(d2.min(axis=1))
    return out


def width(clear: float) -> float:
    """A way's width at a cell of this clearance."""
    return max(0.0, 2.0 * clear - 1.0)


def cell(pathable: np.ndarray, p: tuple[float, float]) -> tuple[int, int] | None:
    """The walkable cell at or nearest `p` (a start's own cell is under its town hall)."""
    h, w = pathable.shape
    x0, y0 = int(p[0]), int(p[1])
    for r in range(0, 12):
        found = [
            (abs(dx) + abs(dy), x0 + dx, y0 + dy)
            for dx in range(-r, r + 1)
            for dy in range(-r, r + 1)
            if max(abs(dx), abs(dy)) == r
            and 0 <= x0 + dx < w
            and 0 <= y0 + dy < h
            and pathable[y0 + dy, x0 + dx]
        ]
        if found:
            _, x, y = min(found)
            return x, y
    return None


def _steps(walk: list[list[bool]], x: int, y: int, w: int, h: int) -> list[tuple[int, int, float]]:
    """The cells one step from (x, y): 8 ways, no cutting a corner past a blocked cell."""
    out = []
    for dx, dy, cost in NEIGHBORS:
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h and walk[ny][nx]:
            if dx and dy and not (walk[y][nx] and walk[ny][x]):
                continue
            out.append((nx, ny, cost))
    return out


def distances(pathable: np.ndarray, src: tuple[int, int], limit: float = INF) -> np.ndarray:
    """Ground distance from `src` to every cell (INF: no way; past `limit`: not looked at)."""
    h, w = pathable.shape
    walk = pathable.tolist()
    dist = [[INF] * w for _ in range(h)]
    sx, sy = src
    dist[sy][sx] = 0.0
    heap = [(0.0, sx, sy)]
    while heap:
        d, x, y = heapq.heappop(heap)
        if d > dist[y][x] or d > limit:
            continue
        for nx, ny, cost in _steps(walk, x, y, w, h):
            nd = d + cost
            if nd < dist[ny][nx]:
                dist[ny][nx] = nd
                heapq.heappush(heap, (nd, nx, ny))
    return np.array(dist)


def widest(
    pathable: np.ndarray, clear: np.ndarray, src: tuple[int, int]
) -> tuple[np.ndarray, np.ndarray]:
    """The widest way from `src` to every cell: the largest narrowest clearance on a way there
    (`clear`: INF where it does not count), and each cell's previous cell (flat index, -1)."""
    h, w = pathable.shape
    walk = pathable.tolist()
    room = clear.tolist()
    best = [[-1.0] * w for _ in range(h)]
    prev = [[-1] * w for _ in range(h)]
    sx, sy = src
    best[sy][sx] = INF
    heap = [(-INF, sx, sy)]
    while heap:
        neg, x, y = heapq.heappop(heap)
        b = -neg
        if b < best[y][x]:
            continue
        for nx, ny, _ in _steps(walk, x, y, w, h):
            nb = min(b, room[ny][nx])
            if nb > best[ny][nx]:
                best[ny][nx] = nb
                prev[ny][nx] = y * w + x
                heapq.heappush(heap, (-nb, nx, ny))
    return np.array(best), np.array(prev, dtype=np.int64)


@dataclass(frozen=True)
class Exit:
    """The way out of our natural (or main) toward one other start."""

    toward: int  # the other start's index in Terrain.starts
    width: float  # INF: no way (an island toward it)
    at: tuple[int, int] | None  # its narrowest cell
    open_width: float  # with every rock gone
    ground: float  # ground distance main to that start (INF: none)
    open_ground: float  # with every rock gone


@dataclass(frozen=True)
class StartReport:
    start: int
    natural: tuple[float, float] | None
    nat_exits: tuple[Exit, ...]
    main_exits: tuple[Exit, ...]
    wall_cells: int  # buildable cells near the natural's narrowest point (the widest exit's)

    def nat_width(self) -> float:
        """The natural's widest way out toward any reachable start (the computers come by it)."""
        return max((e.width for e in self.nat_exits if e.width < INF), default=INF)

    def main_width(self) -> float:
        return max((e.width for e in self.main_exits if e.width < INF), default=INF)

    def island(self) -> bool:
        return all(e.ground == INF for e in self.main_exits)

    def near(self) -> float:
        return min((e.ground for e in self.main_exits), default=INF)

    def rocks_block(self, shorter: float) -> bool:
        """A rock narrows a way out or makes a way to a start longer by `shorter` (a share)."""
        for e in (*self.nat_exits, *self.main_exits):
            if e.open_width > e.width + 0.5:
                return True
            if e.ground < INF and e.open_ground < e.ground * (1.0 - shorter):
                return True
        return False


@dataclass(frozen=True)
class MapReport:
    name: str
    starts: tuple[StartReport, ...]
    rocks: int
    size: tuple[int, int] = (0, 0)
    points: tuple[tuple[float, float], ...] = ()  # Terrain.starts
    notes: tuple[str, ...] = field(default=())

    def worst(self) -> dict[str, Any]:
        """Over our possible starts: the widest natural exit, the widest main exit, the nearest
        computer, the fewest wall cells; island and rocks only when true for every start."""
        s = self.starts
        return {
            "nat_width": max((r.nat_width() for r in s), default=INF),
            "main_width": max((r.main_width() for r in s), default=INF),
            "near": min((r.near() for r in s), default=INF),
            "wall_cells": min((r.wall_cells for r in s), default=0),
            "island": bool(s) and all(r.island() for r in s),
        }


def _zone_clear(clear: np.ndarray, dist: np.ndarray, zone: float) -> np.ndarray:
    """The clearance that counts: from HOME to `zone` by ground from the source."""
    out: np.ndarray = np.where((dist <= zone) & (dist >= HOME), clear, INF)
    return out


def _exits(
    terrain: Terrain,
    ours: int,
    src: tuple[int, int],
    zone: float,
    grids: dict[str, tuple[np.ndarray, np.ndarray]],
    ground: dict[str, np.ndarray],
) -> list[Exit]:
    """Toward every other start: the narrowest point leaving `src` within `zone`, with the rocks
    and without them (grids: "rocks" and "open": the pathable grid and its clearance)."""
    found: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for kind, (pathable, clear) in grids.items():
        near = distances(pathable, src, zone)
        best, prev = widest(pathable, _zone_clear(clear, near, zone), src)
        found[kind] = (best, prev, clear)
    out: list[Exit] = []
    for i, p in enumerate(terrain.starts):
        if i == ours:
            continue
        widths: dict[str, float] = {}
        at: tuple[int, int] | None = None
        for kind, (best, prev, clear) in found.items():
            to = cell(grids[kind][0], p)
            if to is None or best[to[1], to[0]] < 0:
                widths[kind] = INF
                continue
            b = float(best[to[1], to[0]])
            widths[kind] = width(b) if b < INF else INF
            if kind == "rocks" and b < INF:
                at = _narrowest_in(prev, clear, to, b)
        g = {kind: _ground(grids[kind][0], ground[kind], p) for kind in grids}
        out.append(Exit(i, widths["rocks"], at, widths["open"], g["rocks"], g["open"]))
    return out


def _narrowest_in(
    prev: np.ndarray, clear: np.ndarray, to: tuple[int, int], b: float
) -> tuple[int, int] | None:
    """The cell nearest the source on the widest way whose clearance is the way's narrowest."""
    w = prev.shape[1]
    x, y = to
    at: tuple[int, int] | None = None
    steps = 0
    while prev[y, x] >= 0 and steps < prev.size:
        if abs(float(clear[y, x]) - b) < 1e-9:
            at = (x, y)
        x, y = int(prev[y, x] % w), int(prev[y, x] // w)
        steps += 1
    return at


def _ground(pathable: np.ndarray, dist: np.ndarray, p: tuple[float, float]) -> float:
    to = cell(pathable, p)
    return float(dist[to[1], to[0]]) if to is not None else INF


def natural_of(
    terrain: Terrain, start: tuple[float, float], dist: np.ndarray, pathable: np.ndarray
) -> tuple[float, float] | None:
    """The expansion nearest `start` by ground that is not its own."""
    best: tuple[float, tuple[float, float]] | None = None
    for p in terrain.expansions:
        if math.dist(p, start) < OWN_BASE:
            continue
        d = _ground(pathable, dist, p)
        if d < INF and (best is None or d < best[0]):
            best = (d, p)
    return best[1] if best else None


def measure(
    terrain: Terrain, nat_zone: float = 25.0, main_zone: float = 20.0, first_only: bool = False
) -> MapReport:
    """Every start as ours (see the module's docstring); `first_only`: the first start alone."""
    rocks = rock_cells(terrain.pathable.shape, terrain.rocks)
    opened = terrain.pathable | rocks
    grids = {
        "rocks": (terrain.pathable, clearance(terrain.pathable)),
        "open": (opened, clearance(opened)),
    }
    reports: list[StartReport] = []
    for i, start in enumerate(terrain.starts):
        src = {kind: cell(g[0], start) for kind, g in grids.items()}
        if src["rocks"] is None or src["open"] is None:
            continue
        ground = {kind: distances(g[0], src[kind]) for kind, g in grids.items()}  # type: ignore[arg-type]
        natural = natural_of(terrain, start, ground["rocks"], terrain.pathable)
        main_exits = _exits(terrain, i, src["rocks"], main_zone, grids, ground)
        nat_exits: list[Exit] = []
        wall = 0
        if natural is not None:
            nat_src = cell(terrain.pathable, natural)
            if nat_src is not None:
                nat_exits = _exits(terrain, i, nat_src, nat_zone, grids, ground)
                widest_exit = max(
                    (e for e in nat_exits if e.width < INF and e.at is not None),
                    key=lambda e: e.width,
                    default=None,
                )
                if widest_exit is not None and widest_exit.at is not None:
                    wall = buildable_near(terrain.buildable, widest_exit.at, WALL_REACH)
        reports.append(StartReport(i, natural, tuple(nat_exits), tuple(main_exits), wall))
        if first_only:
            break
    h, w = terrain.pathable.shape
    return MapReport(terrain.name, tuple(reports), len(terrain.rocks), (w, h), terrain.starts)


def buildable_near(buildable: np.ndarray, at: tuple[int, int], reach: float) -> int:
    h, w = buildable.shape
    ys, xs = np.mgrid[0:h, 0:w]
    near = (xs - at[0]) ** 2 + (ys - at[1]) ** 2 <= reach**2
    return int(np.count_nonzero(buildable & near))


# ------------------------------------------------------------ the verdict, the saved table


@dataclass(frozen=True)
class Rules:
    """What makes a map fit for you alone against several (config/map_terrain.yaml `rules`)."""

    # the natural's widest way out at most this wide: a choke to hold. The 2026 1v1 ladder maps
    # installed, whose naturals players wall: 3.5 to 9.2, five of seven 7.9 to 9.2
    choke_max: float = 9.5
    rocks_shorter: float = 0.1  # rocks block a way: without them a way is this much shorter
    near_min: float = 60.0  # a computer nearer than this by ground: next door, no map for it
    # every computer across (deviations 358, 359): the nearest this far by ground fits, choke or
    # not. Mine (Steven has not set it): FearandFaithLE, which fits by its choke, has a computer
    # at 166 by ground; one next door is 26 to 38 away
    far_min: float = 120.0


def with_starts(terrain: Terrain, points: Sequence[tuple[float, float]]) -> Terrain:
    """Every start location: the dump's, and the map file's the game did not list (a 1v1 on a
    four-start map lists only some of them)."""
    starts = list(terrain.starts)
    for p in points:
        if all(math.dist(p, q) > OWN_BASE for q in starts):
            starts.append(p)
    return Terrain(
        terrain.name,
        terrain.pathable,
        terrain.buildable,
        terrain.height,
        tuple(starts),
        terrain.expansions,
        terrain.rocks,
    )


def verdict(report: MapReport, rules: Rules) -> tuple[list[str], str]:
    """Why the map fits (choke, rocks, island: true for every start of ours), and why not."""
    worst = report.worst()
    if worst["island"]:
        return ["island"], ""
    if worst["near"] < rules.near_min:
        return [], f"a computer {worst['near']:.0f} away by ground"
    why = []
    if worst["nat_width"] <= rules.choke_max:
        why.append("choke")
    if report.starts and all(s.rocks_block(rules.rocks_shorter) for s in report.starts):
        why.append("rocks")
    return why, "" if why else "open"


def measure_across(
    terrain: Terrain, splits: Sequence[tuple[Sequence[Point], Sequence[Point]]]
) -> MapReport:
    """Every computer across (deviation 359): each start of a side against the other side's
    starts only, both sides of every split given (start_pins.tied_sides)."""
    reports: list[StartReport] = []
    points: list[Point] = []
    for a, b in splits:
        for ours, theirs in ((a, b), (b, a)):
            for o in ours:
                report = measure(replace(terrain, starts=(o, *theirs)), first_only=True)
                reports += [replace(r, start=len(points)) for r in report.starts]
                points.append(o)
    h, w = terrain.pathable.shape
    return MapReport(terrain.name, tuple(reports), len(terrain.rocks), (w, h), tuple(points))


def across_row(report: MapReport, rules: Rules) -> dict[str, Any]:
    """A map's `across` line: the nearest computer by ground from either side, and whether that
    is far enough."""
    near = report.worst()["near"]
    fits = ["far"] if near >= rules.far_min else []
    against = "" if fits else f"a computer {near:.0f} away by ground"
    return {"near": round(float(near), 1) if near < INF else None, "fits": fits, "not": against}


def row(report: MapReport, rules: Rules, hosts: Sequence[str] = ("1v2", "1v3")) -> dict[str, Any]:
    """One map's line in config/map_terrain.yaml. `hosts`: the modes its player slots hold (a
    map with four start locations may have slots for two players only: OldSunTempleLE)."""
    worst = report.worst()
    why, against = verdict(report, rules)
    if not hosts:
        why, against = [], "player slots for 2 only"
    fin = lambda v: round(float(v), 1) if v < INF else None  # noqa: E731
    chokes = []
    for s in report.starts:
        exit_ = max((e for e in s.nat_exits if e.width < INF), key=lambda e: e.width, default=None)
        if exit_ is not None and exit_.at is not None and "choke" in why and s.natural:
            start = report.points[s.start] if s.start < len(report.points) else None
            if start is not None:
                chokes.append({"start": list(start), "at": [exit_.at[0] + 0.5, exit_.at[1] + 0.5]})
    return {
        "starts": len(report.starts),
        "hosts": list(hosts),
        "size": list(report.size),
        "nat_width": fin(worst["nat_width"]),
        "main_width": fin(worst["main_width"]),
        "near": fin(worst["near"]),
        "rocks": sum(s.rocks_block(rules.rocks_shorter) for s in report.starts),
        "island": worst["island"],
        "wall_cells": worst["wall_cells"],
        "fits": why,
        "not": against,
        "chokes": chokes,  # each start's natural's narrowest point (where a wall goes)
    }


def rank(rows: dict[str, dict[str, Any]]) -> list[str]:
    """The maps that fit, best first: a computer farthest away, then the narrowest natural; then
    the others by name."""
    fits = [n for n, r in rows.items() if r["fits"]]
    fits.sort(key=lambda n: (-(rows[n]["near"] or INF), rows[n]["nat_width"] or INF, n))
    return fits + sorted(n for n in rows if n not in fits)


TABLE = Path(__file__).resolve().parent.parent / "config" / "map_terrain.yaml"


def save(rows: dict[str, dict[str, Any]], rules: Rules, path: Path = TABLE) -> None:
    """config/map_terrain.yaml: the rules and a line a map, the ones that fit first."""
    import yaml

    head = (
        "# Written by `copilot maps survey` (copilot/map_terrain.py; deviation 315): each\n"
        "# installed map's ground for you alone against two or three computers. fits: choke (the\n"
        "# natural's widest way out at most rules.choke_max), rocks (rocks block a way, every\n"
        "# start), island. not: why not (open; a computer next door). Widths in cells, near: the\n"
        "# nearest other start by ground, worst over our starts. The window lists the 1v2 and\n"
        "# 1v3 maps that fit, in this order; the coach says once when you play one that does not.\n"
        "# across (deviation 359): every computer across the map (a 1v2; a 1v3 on six or eight\n"
        "# start locations), each side's starts measured against the other side's only; `far`\n"
        "# when the nearest is at least rules.far_min. Such a lineup fits either way.\n"
    )
    body = {
        "rules": {
            "choke_max": rules.choke_max,
            "rocks_shorter": rules.rocks_shorter,
            "near_min": rules.near_min,
            "far_min": rules.far_min,
        },
        "maps": {name: rows[name] for name in rank(rows)},
    }
    text = yaml.safe_dump(body, sort_keys=False, allow_unicode=True, default_flow_style=None)
    path.write_text(head + text, encoding="utf-8")


@dataclass(frozen=True)
class Table:
    """config/map_terrain.yaml, read: the maps in its order."""

    maps: dict[str, dict[str, Any]]

    def fits(self, name: str) -> bool | None:
        """`name` (a team map's base name: FearandFaithLE for FearandFaithLE_1v3) fits; None:
        not surveyed. Every computer across (deviation 359: a 1v2, a 1v3 on six or eight start
        locations): its `across` line fits too."""
        row = self.maps.get(base_name(name))
        if row is None:
            return None
        across = row.get("across")
        mode = name.rpartition("_")[2]
        if (
            isinstance(across, dict)
            and mode in ALONE
            and TEAM_SIDES[mode][1] <= int(row.get("starts") or 0) // 2
            and across.get("fits")
        ):
            return True
        return bool(row.get("fits"))

    def order(self, name: str) -> int:
        names = list(self.maps)
        base = base_name(name)
        return names.index(base) if base in names else len(names)

    def choke(self, name: str, start: tuple[float, float]) -> tuple[float, float] | None:
        """The natural's choke of the start nearest `start` on a map that fits by its choke."""
        row = self.maps.get(base_name(name)) or {}
        for c in row.get("chokes") or []:
            if math.dist(c["start"], start) < OWN_BASE:
                return float(c["at"][0]), float(c["at"][1])
        return None


ALONE = ("1v2", "1v3")


def open_for_alone(mode: str, name: str, table: Table | None = None) -> bool:
    """You alone against two or three computers on a map the table found open (the coach's
    open_map line); a map it does not have: False."""
    if mode not in ALONE:
        return False
    return (table or read_table()).fits(name) is False


def base_name(name: str) -> str:
    """A team map's source map: FearandFaithLE_1v3 -> FearandFaithLE."""
    head, _, tail = name.rpartition("_")
    return head if head and len(tail) == 3 and tail[1] == "v" else name


def read_raw(path: Path = TABLE) -> dict[str, dict[str, Any]]:
    """The saved lines, a map each (none saved: empty)."""
    import yaml

    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return dict(raw.get("maps") or {})


def read_table(path: Path = TABLE) -> Table:
    """The saved table; an empty one when there is none (nothing surveyed: nothing filtered)."""
    return Table(read_raw(path))
