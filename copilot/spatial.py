"""Which points are near a point, without measuring to every one (deviation 281).

`Near` puts points in grid cells a little larger than the radius it answers for: a point within
the radius of a query can only be in the query's cell or the eight round it, and only those are
measured, with copilot.snapshot.distance itself, so the answers are exactly those of a scan of
every point (`any(distance(q, p) <= radius for p in points)`), at a fraction of the cost when
there are many points (the coach's plan: 130 of ours against 35 remembered enemies, 3000
distances every half second in a late game; scenario perf_late). Also the fights at home
(copilot/micro/home.py: the enemy army near any of ours, every step; deviation 283).
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from copilot.snapshot import Point, distance

# The cells are this much larger than the radius: a pair within the radius is then never two
# cells apart, however the divisions round
CELL_SLACK = 1e-6


class Near:
    def __init__(self, points: Iterable[Point], radius: float) -> None:
        self.radius = radius
        self.cell = radius + CELL_SLACK
        self._cells: dict[tuple[int, int], list[Point]] = {}
        for p in points:
            self._cells.setdefault(self._key(p), []).append(p)

    def _key(self, p: Point) -> tuple[int, int]:
        return math.floor(p[0] / self.cell), math.floor(p[1] / self.cell)

    def any_within(self, q: Point) -> bool:
        """Some point within the radius of `q` (distance(q, p) <= radius)."""
        cx, cy = self._key(q)
        cells, radius = self._cells, self.radius
        for x in (cx - 1, cx, cx + 1):
            for y in (cy - 1, cy, cy + 1):
                for p in cells.get((x, y), ()):
                    if distance(q, p) <= radius:
                        return True
        return False
