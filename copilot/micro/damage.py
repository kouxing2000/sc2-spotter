"""Who was hit lately, and which units fight, from the Snapshot alone (code audit, 2026-11-26:
moved from Protoss's protoss_combat.py, for every behavior that watches damage; the module that
passed the names on is gone, 2026-11-30).

`DamageWatch` keeps each watched unit's hit points (life plus shields) from one step to the
next: a drop of more than `min_drop` is a hit at that loop (the Snapshot has no damage events).
A unit that is new, or was not watched last step, or regains shields is not hit. `drops` has
this step's loss of each unit watched both steps. With `skip_self` the step a self-damage buff
starts (a stim: snapshot.SELF_DAMAGE_BUFFS) is neither a drop nor a hit (deviation 184). One per
behavior; `observe` is cheap (a dict per step) and is a no-op on a loop it has already seen.
"""

from __future__ import annotations

from collections.abc import Iterable

from copilot.snapshot import WORKERS, Point, Snapshot, UnitView, distance, self_inflicted

__all__ = ["DROP_EPS", "DamageWatch", "enemy_army", "near", "own_army"]

DROP_EPS = 0.5  # hit points lost less than this is rounding, not a hit


class DamageWatch:
    def __init__(self, min_drop: float = DROP_EPS, skip_self: bool = False) -> None:
        self.min_drop = min_drop
        self.skip_self = skip_self
        self._last: dict[int, float] = {}  # tag -> hit points at the last step seen
        self._buffs: dict[int, frozenset[str]] = {}  # tag -> its buffs then (skip_self)
        self._hit: dict[int, int] = {}  # tag -> loop it last lost life or shields
        self.drops: dict[int, float] = {}  # this step: tag -> hit points lost since the last
        self._loop = -1

    def observe(self, snap: Snapshot, units: Iterable[UnitView] | None = None) -> None:
        """This step's hit points of `units` (every own unit by default), once a loop."""
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        now: dict[int, float] = {}
        buffs: dict[int, frozenset[str]] = {}
        drops: dict[int, float] = {}
        for u in snap.own.values() if units is None else units:
            value = now[u.tag] = u.hit_points
            if self.skip_self:
                buffs[u.tag] = u.buffs
            before = self._last.get(u.tag)
            if before is None:
                continue
            if self.skip_self and self_inflicted(self._buffs.get(u.tag), u.buffs):
                continue  # its own stim
            drops[u.tag] = before - value
            if value < before - self.min_drop:
                self._hit[u.tag] = snap.loop
        self._last, self._buffs, self.drops = now, buffs, drops
        self._hit = {t: at for t, at in self._hit.items() if t in now}

    @property
    def watched(self) -> Iterable[int]:
        """The units watched at the last step."""
        return self._last.keys()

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
