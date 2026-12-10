"""Flying units in the micro behaviors (Steven, 2026-12-10, about battlecruisers and other air
units that "可以边跑边打"; kite, low_hp_retreat and auto_join take flyers: deviations 240-242).
One place for what they share:

  ranges    the game data's (UnitView.ground_range / air_range: burnysc2's reading; its 6 for a
            battlecruiser is its own, the data has no weapon for one) or, for a type the data
            gives no weapon at all, `threats.weapon_ranges` (ground, air): a void ray, a carrier
            (its interceptors' launch range), a bunker (the marines inside). Those are 待核实:
            the air_moving scenario found no weapon in the data for them (rule 3, deviation 240)
  anti-air  what can shoot a flyer: enemy units with an air range, and enemy structures with
            one: a photon cannon or a bunker in sight or remembered (Snapshot.enemy_defense,
            the ground shooters and bunkers), a missile turret or a spore crawler only while in
            sight (Snapshot.enemy_structures: enemy_defense would make ground units keep off
            them too)
  flight    a flyer needs no pathing grid: a point is fine inside the playable area (EDGE from
            its border: Terrain.in_playable, the game's playable_area) on a straight line that
            enters no anti-air's reach + margin it is not in now and gets no closer to one it is
            in (sampled every SAMPLE map units)
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence

from copilot.micro.geometry import FAN_DEGREES, add, normalize, rotate, scale
from copilot.snapshot import Point, Snapshot, Terrain, UnitView, distance

EDGE = 1.5  # a flyer stays this far inside the playable area (map units)
SAMPLE = 1.0  # a flight is checked every this many map units
CLOSER = 0.25  # "no closer" allows this much (a step is never exactly along a circle)


def in_playable(terrain: Terrain, p: Point, margin: float = EDGE) -> bool:
    """Inside the playable area, `margin` from its border; everywhere for a terrain that does
    not know it (tests' OpenTerrain, a stand-in)."""
    check = getattr(terrain, "in_playable", None)
    return True if check is None else bool(check(p, margin))


class Air:
    """Ranges, anti-air and flight for flyers (the module docstring)."""

    def __init__(self, ranges: Mapping[str, Sequence[float]] | None = None) -> None:
        self.ranges = {name: (float(r[0]), float(r[1])) for name, r in (ranges or {}).items()}
        self._aa: tuple[Snapshot, list[UnitView]] | None = None

    @classmethod
    def of_config(cls, threats: object | None) -> Air:
        """`threats.weapon_ranges` (copilot.config.ThreatsConfig); none without it."""
        return cls(getattr(threats, "weapon_ranges", None))

    # ------------------------------------------------------------ ranges

    def ground(self, u: UnitView) -> float:
        """Its range against ground units (0: it cannot shoot them)."""
        if u.ground_range > 0 or u.air_range > 0:
            return u.ground_range
        return self.ranges.get(u.type_name, (0.0, 0.0))[0]

    def air(self, u: UnitView) -> float:
        """Its range against flying units (0: it cannot shoot them)."""
        if u.ground_range > 0 or u.air_range > 0:
            return u.air_range
        return self.ranges.get(u.type_name, (0.0, 0.0))[1]

    def against(self, u: UnitView, target: UnitView) -> float:
        """u's range against this target (0: u cannot shoot it)."""
        return self.air(u) if target.is_flying else self.ground(u)

    def best(self, u: UnitView) -> float:
        """Its longer range."""
        return max(self.ground(u), self.air(u))

    def armed(self, u: UnitView) -> bool:
        return self.best(u) > 0

    # ------------------------------------------------------------ the enemy's anti-air

    def anti_air(self, snap: Snapshot) -> list[UnitView]:
        """Enemy units and structures that can shoot a flyer (once per step)."""
        if self._aa is not None and self._aa[0] is snap:
            return self._aa[1]
        seen: dict[int, UnitView] = {}
        for e in (*snap.enemies, *snap.enemy_defense, *snap.enemy_structures):
            if e.tag not in seen and self.air(e) > 0 and not e.is_burrowed:
                seen[e.tag] = e
        out = list(seen.values())
        self._aa = (snap, out)
        return out

    def reach(self, a: UnitView, flyer: UnitView, margin: float = 0.0) -> float:
        """How close (center to center) a flyer may be to anti-air `a` before it is in its
        range + margin."""
        return self.air(a) + a.radius + flyer.radius + margin

    def exposed(self, p: Point, flyer: UnitView, snap: Snapshot, margin: float = 0.0) -> bool:
        """A flyer at p is within some anti-air's range + margin."""
        return any(
            distance(a.position, p) <= self.reach(a, flyer, margin) for a in self.anti_air(snap)
        )

    # ------------------------------------------------------------ flight

    def clear(
        self,
        flyer: UnitView,
        end: Point,
        snap: Snapshot,
        margin: float,
        avoid: Iterable[UnitView] | None = None,
    ) -> bool:
        """The straight flight from where the flyer is to `end` stays inside the playable area
        and enters no anti-air's range + margin it is not in now, nor gets closer to one it is
        in (`avoid`: these anti-air; default every one)."""
        start = flyer.position
        sources = list(self.anti_air(snap) if avoid is None else avoid)
        now = {a.tag: distance(a.position, start) for a in sources}
        length = distance(start, end)
        n = max(1, int(length / SAMPLE + 0.999))
        for i in range(1, n + 1):
            t = i / n
            p = (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t)
            if not in_playable(snap.terrain, p):
                return False
            for a in sources:
                d = distance(a.position, p)
                if d <= self.reach(a, flyer, margin) and d < now[a.tag] - CLOSER:
                    return False
        return True

    def fly_point(
        self,
        flyer: UnitView,
        direction: Point,
        dist: float,
        snap: Snapshot,
        margin: float,
        accept: Callable[[Point], bool] | None = None,
        fan: Sequence[float] = FAN_DEGREES,
    ) -> Point | None:
        """geometry.safe_point for a flyer: the first point `dist` away along direction rotated
        by each fan angle whose flight is clear (above) and that passes `accept`; None when
        every angle is blocked."""
        unit = normalize(direction)
        if unit is None:
            return None
        for degrees in fan:
            candidate = add(flyer.position, scale(rotate(unit, degrees), dist))
            if self.clear(flyer, candidate, snap, margin) and (accept is None or accept(candidate)):
                return candidate
        return None
