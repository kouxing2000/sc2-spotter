"""Minerals left at each base, from the mineral fields' contents: a base running dry needs fewer
workers, and its workers can move to a base with more left.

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
# minerals a second a field gives with two workers (scenario mineout: 107.5 a minute)
FIELD_RATE_S = 1.79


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
    snapshot: every macro behavior reads the same one in a step).

    Look-ahead (with a third base coming, a nearly mined-out main needs fewer new workers: its
    workers move to the new base): `need_ahead` is the base's need `lookahead_s` from now.
    Each field is taken as mined at `field_rate_s` (two workers on it); a field that would be
    empty by then counts 0, and the minerals_per_worker cap is on what is left then. A fresh
    base is unchanged; a base whose small fields are nearly done counts as half a base.
    auto_worker's target uses it. `need` (the balancing, a base with
    room) stays the need now: a field's workers stay until it is done, else it is never done
    (scenario mineout_moves: minerals left behind). `lookahead_moves` uses the look-ahead
    there too. 0: the need now everywhere."""

    def __init__(
        self,
        townhalls: Iterable[str],
        minerals_per_worker: int = 0,
        lookahead_s: float = 0.0,
        field_rate_s: float = FIELD_RATE_S,
        lookahead_moves: bool = False,
    ) -> None:
        self.townhalls = frozenset(townhalls)
        self.minerals_per_worker = minerals_per_worker
        self.lookahead_s = lookahead_s
        self.field_rate_s = field_rate_s
        self.lookahead_moves = lookahead_moves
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

    def ahead(self, snap: Snapshot, hall: UnitView) -> tuple[int, int] | None:
        """(fields still there, minerals left) `lookahead_s` from now; None without numbers."""
        if self.left(snap, hall) is None:
            return None
        mined = self.field_rate_s * self.lookahead_s
        then = [c - mined for t in self.fields(snap, hall) if (c := snap.mineral_left[t]) > mined]
        return len(then), math.ceil(sum(then))

    def _capped(self, ideal: int, snap: Snapshot, hall: UnitView, ahead_s: float) -> int:
        per = self.minerals_per_worker
        if (per <= 0 and ahead_s <= 0) or ideal <= 0:
            return ideal
        if self.left(snap, hall) is None:
            return ideal
        mined = self.field_rate_s * ahead_s
        then = [c - mined for t in self.fields(snap, hall) if (c := snap.mineral_left[t]) > mined]
        if ahead_s > 0:
            ideal = min(ideal, FIELD_WORKERS * len(then))
        return min(ideal, math.ceil(sum(then) / per)) if per > 0 else ideal

    def need(self, snap: Snapshot, hall: UnitView) -> int:
        """What the base can use: SC2's ideal_harvesters, at most one per
        `minerals_per_worker` minerals left (balancing, idle workers, a base with room). With
        `lookahead_moves`, the look-ahead need instead (`need_ahead`)."""
        ahead_s = self.lookahead_s if self.lookahead_moves else 0.0
        return self._capped(hall.ideal_harvesters, snap, hall, ahead_s)

    def need_ahead(self, snap: Snapshot, hall: UnitView) -> int:
        """The base's need `lookahead_s` from now: without the fields two workers would
        empty by then, at most one per `minerals_per_worker` minerals left then
        (auto_worker's target: it trains only what the drying bases will not free)."""
        return self._capped(hall.ideal_harvesters, snap, hall, self.lookahead_s)

    def future_ideal(self, snap: Snapshot, hall: UnitView) -> int:
        """A townhall not finished yet (SC2 says 0 until then): 2 a field it will have, capped
        the same way as `need`."""
        ahead_s = self.lookahead_s if self.lookahead_moves else 0.0
        return self._capped(FIELD_WORKERS * len(self.fields(snap, hall)), snap, hall, ahead_s)
