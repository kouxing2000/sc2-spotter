"""Minerals left at each base, from the mineral fields' contents (Steven, 2026-11-24: "主矿矿快干了,
就把农民拖到副矿, 不用补过多的农民" and "考虑到每个矿的资源情况, 需要一些农民调度"; deviation 98).

A base's fields are the mineral fields within MINERAL_RADIUS of its townhall that are nearer to it
than to any other own townhall, finished or not (a macro hatchery or an in-base command center
next to the main's fields takes none of them away from the main unless it is nearer). SC2 gives a
field's contents only while it is in sight (`Snapshot.mineral_left`); a base with a field out of
sight, or with no field at all, has no number (None).

`need`: how many mineral workers a base can use. SC2's ideal_harvesters is 2 a field however
little a field has left (a nearly empty base still says 16; unverified in game: a short test
cannot mine a field down), so with `minerals_per_worker` > 0 a base counts at most one worker per
that many minerals left. idle_worker's balancing and pre-transfer and auto_worker's target use
it (one instance per game, shared like the Budget: copilot/micro/registry.py). 0: the ideal.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from copilot.snapshot import Snapshot, UnitView, distance

MINERAL_RADIUS = 10.0  # a mineral field this close to a townhall is that base's (idle_worker's)
FIELD_WORKERS = 2  # SC2's ideal_harvesters per mineral field (for a base not finished yet)


def base_fields(snap: Snapshot, townhalls: Iterable[str]) -> dict[int, list[int]]:
    """Own townhall tag -> the tags of its mineral fields (every landed own townhall of these
    types, finished or not; flying ones have none)."""
    names = frozenset(townhalls)
    halls = [
        u for u in snap.own.values() if u.type_name in names and not u.is_flying and u.is_structure
    ]
    out: dict[int, list[int]] = {h.tag: [] for h in halls}
    if not halls:
        return out
    for tag, p in snap.mineral_fields.items():
        best: tuple[float, int] | None = None
        for h in halls:
            d = distance(h.position, p)
            if d <= MINERAL_RADIUS and (best is None or d < best[0]):
                best = (d, h.tag)
        if best is not None:
            out[best[1]].append(tag)
    return out


def minerals_left(snap: Snapshot, fields: list[int]) -> int | None:
    """What these fields have left; None when there is none or one is out of sight."""
    if not fields:
        return None
    left = snap.mineral_left
    total = 0
    for tag in fields:
        contents = left.get(tag)
        if contents is None:
            return None
        total += contents
    return total


class BaseMinerals:
    """Each base's fields, minerals left and need, worked out once a step (cached per
    snapshot: every macro behavior reads the same one in a step)."""

    def __init__(self, townhalls: Iterable[str], minerals_per_worker: int = 0) -> None:
        self.townhalls = frozenset(townhalls)
        self.minerals_per_worker = minerals_per_worker
        self._snap: Snapshot | None = None
        self._fields: dict[int, list[int]] = {}
        self._left: dict[int, int | None] = {}

    def _refresh(self, snap: Snapshot) -> None:
        if snap is not self._snap:
            self._snap = snap
            self._fields = base_fields(snap, self.townhalls)
            self._left = {tag: minerals_left(snap, f) for tag, f in self._fields.items()}

    def fields(self, snap: Snapshot, hall: UnitView) -> list[int]:
        self._refresh(snap)
        return self._fields.get(hall.tag, [])

    def left(self, snap: Snapshot, hall: UnitView) -> int | None:
        self._refresh(snap)
        return self._left.get(hall.tag)

    def need(self, snap: Snapshot, hall: UnitView) -> int:
        """SC2's ideal_harvesters, at most one per `minerals_per_worker` minerals left."""
        ideal = hall.ideal_harvesters
        per = self.minerals_per_worker
        if per <= 0 or ideal <= 0:
            return ideal
        left = self.left(snap, hall)
        if left is None:
            return ideal
        return min(ideal, math.ceil(left / per))

    def future_ideal(self, snap: Snapshot, hall: UnitView) -> int:
        """A townhall not finished yet (SC2 says 0 until then): 2 a field it will have, at most
        one per `minerals_per_worker` minerals left there."""
        fields = self.fields(snap, hall)
        ideal = FIELD_WORKERS * len(fields)
        left = self.left(snap, hall)
        per = self.minerals_per_worker
        if per <= 0 or left is None:
            return ideal
        return min(ideal, math.ceil(left / per))
