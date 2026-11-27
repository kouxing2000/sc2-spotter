"""Small vector helpers for micro: safe points, repulsion, pathability (section 6)."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence

from copilot.snapshot import Point, Terrain, UnitView, distance

# Spec section 6: start straight away from the threat, then +-30, +-60, +-90 degrees.
FAN_DEGREES: tuple[float, ...] = (0.0, 30.0, -30.0, 60.0, -60.0, 90.0, -90.0)


def add(a: Point, b: Point) -> Point:
    return (a[0] + b[0], a[1] + b[1])


def sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def scale(a: Point, k: float) -> Point:
    return (a[0] * k, a[1] * k)


def length(a: Point) -> float:
    return math.hypot(a[0], a[1])


def gap(p: Point, p_radius: float, q: Point, q_radius: float) -> float:
    """Edge to edge between two circles; below 0 where they overlap."""
    return distance(p, q) - p_radius - q_radius


def edge(a: UnitView, b: UnitView) -> float:
    """Edge to edge between two units, as SC2 measures weapon range (0 where they touch)."""
    return max(0.0, gap(a.position, a.radius, b.position, b.radius))


def centroid(points: Sequence[Point]) -> Point:
    """The mean of the points (at least one)."""
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def normalize(a: Point) -> Point | None:
    n = length(a)
    if n < 1e-9:
        return None
    return (a[0] / n, a[1] / n)


def rotate(a: Point, degrees: float) -> Point:
    r = math.radians(degrees)
    c, s = math.cos(r), math.sin(r)
    return (a[0] * c - a[1] * s, a[0] * s + a[1] * c)


def away_from(origin: Point, threat: Point, facing: float = 0.0) -> Point:
    """Unit vector from threat to origin; along `facing` if they coincide."""
    v = normalize(sub(origin, threat))
    return v if v is not None else (math.cos(facing), math.sin(facing))


def repulsion(origin: Point, others: Iterable[Point], radius: float) -> Point:
    """Sum of pushes away from every point within `radius`, each stronger the closer it is
    (weight 1 at distance 0, falling linearly to 0 at `radius`)."""
    if radius <= 0:
        return (0.0, 0.0)
    total = (0.0, 0.0)
    for p in others:
        d = distance(origin, p)
        if d >= radius:
            continue
        direction = normalize(sub(origin, p))
        if direction is None:
            continue  # same spot: no direction to push in
        total = add(total, scale(direction, 1.0 - d / radius))
    return total


def path_clear(start: Point, end: Point, terrain: Terrain, samples: int = 3) -> bool:
    """`end` and `samples - 1` evenly spaced points before it are pathable."""
    for i in range(1, samples + 1):
        t = i / samples
        p = (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t)
        if not terrain.is_pathable(p):
            return False
    return True


def safe_point(
    origin: Point,
    direction: Point,
    dist: float,
    terrain: Terrain,
    fan: Sequence[float] = FAN_DEGREES,
    accept: Callable[[Point], bool] | None = None,
) -> Point | None:
    """The first point `dist` from origin, along direction rotated by each fan angle in turn, that
    is reachable on pathable ground and passes `accept` (e.g. outside every danger zone); None when
    every angle is blocked (give up, section 6)."""
    unit = normalize(direction)
    if unit is None:
        return None
    for degrees in fan:
        candidate = add(origin, scale(rotate(unit, degrees), dist))
        if path_clear(origin, candidate, terrain) and (accept is None or accept(candidate)):
            return candidate
    return None


def angle_between(a: Point, b: Point) -> float:
    """Unsigned angle in degrees between two vectors (180 when either is zero)."""
    na, nb = normalize(a), normalize(b)
    if na is None or nb is None:
        return 180.0
    dot = max(-1.0, min(1.0, na[0] * nb[0] + na[1] * nb[1]))
    return math.degrees(math.acos(dot))
