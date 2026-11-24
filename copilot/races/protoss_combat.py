"""What a Protoss caster (auto_shield; a battery caster later) reads about a fight, from the
Snapshot alone: who was hit recently, and which enemies count.

`DamageWatch` keeps each own unit's life plus shields from one step to the next: a drop is a
hit at that loop (the Snapshot has no damage events). A unit that is new or regains shields is
not hit. One per behavior; `observe` is cheap (a dict per step) and is a no-op on a loop it has
already seen.
"""

from __future__ import annotations

from collections.abc import Iterable

from copilot.snapshot import Point, Snapshot, UnitView, distance

WORKERS = frozenset({"SCV", "MULE", "PROBE", "DRONE"})
DROP_EPS = 0.5  # life + shields lost less than this is rounding, not a hit


class DamageWatch:
    def __init__(self) -> None:
        self._last: dict[int, float] = {}  # tag -> life + shields at the last step seen
        self._hit: dict[int, int] = {}  # tag -> loop it last lost life or shields
        self._loop = -1

    def observe(self, snap: Snapshot) -> None:
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        now: dict[int, float] = {}
        for tag, u in snap.own.items():
            value = u.health_percentage * u.health_max + u.shield
            before = self._last.get(tag)
            if before is not None and value < before - DROP_EPS:
                self._hit[tag] = snap.loop
            now[tag] = value
        self._last = now
        self._hit = {t: at for t, at in self._hit.items() if t in now}

    def hit_since(self, tag: int, loop: int) -> bool:
        at = self._hit.get(tag)
        return at is not None and at >= loop

    def any_hit(self, tags: Iterable[int], loop: int) -> bool:
        return any(self.hit_since(t, loop) for t in tags)


def enemy_army(snap: Snapshot) -> list[UnitView]:
    """Visible enemy units that fight: no workers, nothing never-army (larva, eggs...)."""
    skip = snap.enemy_non_army
    return [e for e in snap.enemies if e.type_name not in WORKERS and e.type_name not in skip]


def own_army(snap: Snapshot) -> list[UnitView]:
    """Own units that fight: not structures, not workers, nothing never-army."""
    skip = snap.non_army
    return [
        u
        for u in snap.own.values()
        if not u.is_structure
        and u.type_name not in WORKERS
        and u.type_name not in skip
        and snap.alive(u.tag)
    ]


def near(units: Iterable[UnitView], p: Point, radius: float) -> list[UnitView]:
    return [u for u in units if distance(u.position, p) <= radius]
